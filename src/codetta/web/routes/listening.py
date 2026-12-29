"""Listening: stars, ratings, play counts and playlists (kept for music apps and Codetta's own
player), ListenBrainz scrobbling, and plays reported by Codetta's player."""

from __future__ import annotations

import contextlib
import dataclasses
import heapq
import json
import re
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from collections import Counter
from typing import Literal

from fastapi import HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from codetta.core.hidden import PerView
from codetta.core.library import LibraryPathError
from codetta.core.lastfm import HEX32, LastfmApp, LastfmError, LastfmScrobbler
from codetta.core.listenbrainz import ListenBrainzError, ListenBrainzServer, Scrobbler, clean_server
from codetta.core.listening import Listening, moves_in
from codetta.core.people import ForPerson, PerPerson, current_person
from codetta.core import listexport, mixcovers, playlistcovers
from codetta.core.organize import safe_name
from codetta.core.albumfacts import album_facts
from codetta.core.audiomuse import AudioMuseError
from codetta.core import mixes as mixes_mod
from codetta.core import smartplaylists as smart
from codetta.core.quality import album_quality, quality
from codetta.web.common import MAX_PATH_CHARS, VERSION, attachment, FavouriteIn, MixesIn, MixRecreateIn, CustomMixIn, GenreRenameIn, QuietIn, HeartsIn, LastfmAppIn, ListenBrainzIn, PlayedIn, ListOrderIn, PlaylistChangeIn, QueueIn, MAX_PATHS_PER_REQUEST, PlaylistIn, SmartIn, RatingIn, StarIn

LIST_SIZE = 100  # most played / recently played
SONGS_MAX = 10_000  # Your music → Songs lists this many at most (search finds the rest)
TASTE_UNTIL = 100  # plays: until then, the artists someone favourited steer their mixes too
PREVIEW = 12  # albums and songs on the Your music overview


def _first(tags: dict, key: str) -> str:
    v = tags.get(key)
    return str((v[0] if isinstance(v, list) and v else v) or "").strip()


def tagged_library(cat) -> dict:
    """Your music's Albums and Songs, from the music apps' catalogue: only what's properly tagged.
    An album needs an album title and an album artist (so leftover tracks and untagged folders
    stay out); a song needs a title and an artist."""
    from posixpath import commonpath, dirname

    from codetta.core.subsonic import sfold

    albums = []
    for a in cat.albums.values():
        if not (_first(a.tags, "album") and _first(a.tags, "albumartist")):
            continue
        paths = [cat.songs[s].path for s in a.songs]
        # Where it opens: the album's folder (its disc folders' parent), or, when copies sit in unrelated
        # folders, the one holding most of it.
        counts = Counter(dirname(p) for p in paths)
        try:
            folder = commonpath(list(counts)) if len(counts) > 1 else next(iter(counts))
        except ValueError:
            folder = ""
        if not folder or folder.count("/") < min(d.count("/") for d in counts) - 1:
            folder = counts.most_common(1)[0][0]
        cover = cat.songs[next((s for s in a.songs if cat.songs[s].path == a.cover), a.songs[0])].track if a.cover else None
        albums.append({"id": a.id, "name": a.name, "artist": a.artist, "year": a.year, "folder": folder, "songs": len(a.songs),
                       "added": int(a.created), "updated": int(a.updated), "cover": {"path": a.cover, "hash": (cover.get("art") or {}).get("hash")} if a.cover else None,
                       "sortname": _first(a.tags, "albumartistsort") or a.artist,  # the A–Z letters go by it, as the order does
                       "_sort": (sfold(_first(a.tags, "albumartistsort") or a.artist), a.year or 0, sfold(a.name))})
    albums.sort(key=lambda x: x.pop("_sort"))
    songs = []
    for a in sorted(cat.albums.values(), key=lambda a: (sfold(a.artist), a.year or 0, sfold(a.name))):
        for sid in a.songs:
            s = cat.songs[sid]
            t = s.track.get("tags") or {}
            if _first(t, "title") and _first(t, "artist"):
                songs.append(s)
    return {
        "albums": albums,
        "songs": songs,
        "recent_albums": heapq.nlargest(PREVIEW, albums, key=lambda a: a["added"]),
        "updated_albums": heapq.nlargest(PREVIEW, albums, key=lambda a: a["updated"]),
        "recent_songs": [song_out(s) for s in heapq.nlargest(PREVIEW, songs, key=lambda s: s.added)],
        "updated_songs": [song_out(s) for s in heapq.nlargest(PREVIEW, songs, key=lambda s: s.mtime)],
        **_genres(albums, songs),
    }


def _in_order(items: list, key, reverse: bool) -> list:
    """``items`` by ``key``, and those without one (None) last, whichever way round. Equals keep their order."""
    keyed = [(key(x), x) for x in items]
    have = sorted((kx for kx in keyed if kx[0] is not None), key=lambda kx: kx[0], reverse=reverse)
    return [x for _k, x in have] + [x for k, x in keyed if k is None]


def _released(date: str, year: int | None) -> str | None:
    """A release date to sort by: the whole date when it's the year shown, else just that year."""
    return None if not year else date if date.startswith(str(year)) else str(year)


def sort_albums(albums: list[dict], by: str, turned: bool, cat, plays: dict[str, int], ratings: dict[str, int]) -> list[dict]:
    """Home's albums sorted: newest, latest released and most played come first, names from A, or
    ``turned`` the other way round."""
    from codetta.core.subsonic import sfold

    if by == "artist":
        return albums[::-1] if turned else albums
    if by == "rated":
        return _in_order(albums, lambda a: ratings.get(a["id"]), not turned)
    if by == "title":
        return _in_order(albums, lambda a: sfold(a["name"]), turned)
    if by == "added":
        return _in_order(albums, lambda a: a["added"], not turned)
    if by == "released":
        return _in_order(albums, lambda a: _released(_first(cat.albums[a["id"]].tags, "date"), a["year"]), not turned)
    return _in_order(albums, lambda a: sum(plays.get(cat.songs[s].path, 0) for s in cat.albums[a["id"]].songs), not turned)


def sort_songs(songs: list, by: str, turned: bool, cat, plays: dict[str, int], ratings: dict[str, int]) -> list:
    """Home's songs the same way. By date added, an album's songs that came the same day stay together and
    in its own order, instead of its last track first."""
    from codetta.core.subsonic import sfold

    if by == "artist":
        return songs[::-1] if turned else songs
    if by == "rated":
        return _in_order(songs, lambda s: ratings.get(s.path), not turned)
    if by == "title":
        return _in_order(songs, lambda s: sfold(_first(s.track.get("tags") or {}, "title")), turned)
    if by == "added":
        came: dict[tuple, float] = {}
        for s in songs:
            k = (s.album_id, int(s.added // 86400))
            came[k] = max(came.get(k, 0.0), s.added)
        return _in_order(songs, lambda s: (came[(s.album_id, int(s.added // 86400))], s.album_id), not turned)
    if by == "released":
        return _in_order(songs, lambda s: _released(_first(s.track.get("tags") or {}, "date"), a.year if (a := cat.albums.get(s.album_id)) else None), not turned)
    return _in_order(songs, lambda s: plays.get(s.path, 0), not turned)


def _genres(albums: list[dict], songs: list) -> dict:
    """Your music's Genres, from the properly tagged songs: each genre with its songs and the albums
    they're on. "Hip-Hop", "Hip Hop" and "hiphop" are one genre (core/genres.py ``genre_key``), named
    the way most songs spell it."""
    from codetta.core.genres import genre_key
    from codetta.core.subsonic import _split, sfold

    by_id = {a["id"]: a for a in albums}
    groups: dict[str, dict] = {}
    for s in songs:
        tags = s.track.get("tags") or {}
        values = tags.get("genre") or []
        for g in _split(values if isinstance(values, list) else [values]):
            key = genre_key(g)
            grp = groups.setdefault(key, {"spellings": Counter(), "songs": [], "albums": Counter(), "seen": set()})
            grp["spellings"][g] += 1
            if s.path in grp["seen"]:  # tagged with two spellings of it: still one song
                continue
            grp["seen"].add(s.path)
            grp["songs"].append(s)
            if s.album_id in by_id:
                grp["albums"][s.album_id] += 1
    genres, songs_of, albums_of = [], {}, {}
    for key, grp in groups.items():
        name = grp["spellings"].most_common(1)[0][0]
        on = [by_id[aid] for aid, _ in grp["albums"].most_common()]
        covers = [a["cover"] for a in on if a["cover"]][:4]
        genres.append({"name": name, "key": key, "songs": len(grp["songs"]), "albums": len(on), "covers": covers,
                       "spellings": [{"name": n, "songs": c} for n, c in grp["spellings"].most_common(8)]})
        songs_of[key] = grp["songs"]
        albums_of[key] = sorted(on, key=lambda a: (sfold(a["artist"]), a["year"] or 0, sfold(a["name"])))
    genres.sort(key=lambda g: (-g["songs"], sfold(g["name"])))
    for i, g in enumerate(genres):
        g["tone"] = i % 10  # the page's colour for it: neighbours always differ
    return {"genres": genres, "genre_songs": songs_of, "genre_albums": albums_of,
            **_families(genres, songs_of, albums_of)}


def _families(genres: list[dict], songs_of: dict, albums_of: dict) -> dict:
    """Genres as a family tree (core/genretree.py): each family with every song of its genres (a song
    tagged Trap and Hip-Hop counted once), their albums, and its genres, most songs first. A family is
    only one when it holds more than one genre; a genre of its own stays as it is."""
    from codetta.core.genretree import family_key, family_of
    from codetta.core.subsonic import sfold

    members: dict[str, list[dict]] = {}
    for g in genres:
        fam = family_of(g["name"])
        g["family"] = fam
        if fam:
            members.setdefault(fam, []).append(g)
    families, fam_songs, fam_albums = [], {}, {}
    for fam, gs in members.items():
        if len(gs) < 2:
            gs[0]["family"] = None  # one genre isn't a family: it stays a genre of its own
            continue
        seen, songs = set(), []
        for g in gs:
            for s in songs_of[g["key"]]:
                if s.path not in seen:
                    seen.add(s.path)
                    songs.append(s)
        albums = list({a["id"]: a for g in gs for a in albums_of[g["key"]]}.values())
        albums.sort(key=lambda a: (sfold(a["artist"]), a["year"] or 0, sfold(a["name"])))
        key = family_key(fam)
        fam_songs[key], fam_albums[key] = songs, albums
        covers = [c for g in gs for c in g["covers"]]
        families.append({"name": fam, "key": key, "songs": len(songs), "albums": len(albums),
                         "covers": list({(c or {}).get("path"): c for c in covers if c}.values())[:4],
                         "members": [{"name": g["name"], "key": g["key"], "songs": g["songs"]} for g in gs]})
    families.sort(key=lambda f: (-f["songs"], sfold(f["name"])))
    for i, f in enumerate(families):
        f["tone"] = i % 10
    return {"families": families, "family_songs": fam_songs, "family_albums": fam_albums}


# Tags the page never shows in a list of songs: IDs, sort names and credits, levels, checksums. Left out
# of Home's lists (5,000 songs were 10 MB); the editor reads a song's every tag when it opens it ("partial").
_LIST_SKIP = re.compile(r"^(musicbrainz_|acoustid|replaygain_|itunes|encod|isrc$|barcode$|asin$|script$)|(sort|_sort|_credit)$")


def song_out(s) -> dict:
    tags = s.track.get("tags") or {}
    out = {k: v for k, v in s.track.items() if k != "audio_md5"}
    out["tags"] = {k: v for k, v in tags.items() if not _LIST_SKIP.search(k)}
    out["path"], out["partial"] = s.path, True
    return out


def song_meta(tags: dict, duration: float | None) -> dict:
    """What ListenBrainz wants to know about a song, from its tags."""
    def first(key: str) -> str:
        v = tags.get(key)
        return str((v[0] if isinstance(v, list) and v else v) or "").strip()

    return {"artist": first("artist") or first("albumartist"), "title": first("title"), "album": first("album"),
            "albumartist": first("albumartist"),
            "recording_mbid": first("musicbrainz_trackid"), "release_mbid": first("musicbrainz_albumid"),
            "artist_mbids": [x for x in (tags.get("musicbrainz_artistid") or []) if x][:10],
            "tracknumber": first("tracknumber").split("/")[0], "duration": duration or 0}


def register(app, shared) -> None:
    settings = shared.settings
    connections = shared.connections
    library = shared.library
    people = shared.people
    post = {"post": shared.listenbrainz_post} if shared.listenbrainz_post else {}
    lb_server = ListenBrainzServer(settings.config_dir / "listenbrainz-server.json", settings.listenbrainz_url)
    server_url = lambda: lb_server.url  # noqa: E731
    owner_scrobbler = Scrobbler(settings.config_dir, lambda: connections.enabled("listenbrainz"),
                                env_token=settings.listenbrainz_token, server_url=server_url, version=VERSION, **post)
    # Each listener's own: their favourites, plays, playlists, queue and ListenBrainz, in people/<id>/.
    # A listener's ListenBrainz is theirs to set up, so it isn't behind the owner's switch (only
    # offline mode stops it).
    listening_hub = PerPerson(Listening(settings.config_dir / "listening.sqlite3"),
                              lambda pid: Listening(people.data_dir(pid) / "listening.sqlite3"),
                              lambda: [p.id for p in people.list()])
    scrobbler_hub = PerPerson(owner_scrobbler,
                              lambda pid: Scrobbler(people.data_dir(pid), lambda: not settings.offline, server_url=server_url,
                                                    version=VERSION, **post),
                              lambda: [p.id for p in people.list()])
    listening = ForPerson(listening_hub)
    app.state.listening = listening  # tests bring in history directly
    scrobbler = ForPerson(scrobbler_hub)
    # Last.fm: the owner's API key for everyone, and each person's own account. A listener's isn't
    # behind the owner's switch either (only offline mode, or no key, stops it).
    lfm_post = {"post": shared.lastfm_post} if shared.lastfm_post else {}
    lastfm_app = LastfmApp(settings.config_dir, settings.lastfm_key, settings.lastfm_secret)
    owner_lastfm = LastfmScrobbler(settings.config_dir, lambda: connections.enabled("lastfm"), lastfm_app, **lfm_post)
    lastfm_hub = PerPerson(owner_lastfm,
                           lambda pid: LastfmScrobbler(people.data_dir(pid), lambda: not settings.offline, lastfm_app, **lfm_post),
                           lambda: [p.id for p in people.list()])
    lastfm = ForPerson(lastfm_hub)

    def is_owner() -> bool:
        return current_person.get() is None

    def lb_enabled() -> bool:
        return connections.enabled("listenbrainz") if is_owner() else not settings.offline

    def lfm_enabled() -> bool:
        return connections.enabled("lastfm") if is_owner() else not settings.offline

    def forget_person(pid: str) -> None:
        listening_hub.forget(pid)
        scrobbler_hub.forget(pid)
        lastfm_hub.forget(pid)
        app.state.favourite_sync.forget(pid)

    def scrobble_problem(error: str | None) -> None:
        if error is None:
            shared.notices.fixed("listenbrainz")
        else:
            shared.notices.problem("listenbrainz", "ListenBrainz no longer accepts your token",
                                   "Your plays are kept and sent once you add a new token in Settings → Listening.",
                                   {"open": "settings", "section": "listening"})

    owner_scrobbler.on_problem = scrobble_problem  # a listener sees theirs in their own Settings

    def lastfm_problem(error: str | None) -> None:
        if error is None:
            shared.notices.fixed("lastfm")
        else:
            shared.notices.problem("lastfm", "Last.fm stopped taking your plays",
                                   "Your plays are kept and sent once you connect Last.fm again in Settings → Listening.",
                                   {"open": "settings", "section": "listening"})

    owner_lastfm.on_problem = lastfm_problem

    mix_cache: dict = {}  # person -> (day, settings, catalogue, [Mix], "new", whole library?); "new" follows the library separately

    def follow_moves(entry: dict) -> None:
        pairs = moves_in(entry.get("undo"))
        if pairs:
            for hit in list(mix_cache.values()):  # today's mixes too, or a song would be gone from them until tomorrow
                for old, new in pairs:
                    for m in hit[3]:
                        if old in m.paths:
                            m.paths = [new if p == old else p for p in m.paths]
            for store in listening_hub.all():  # everyone's stars and playlists follow the file
                store.move(pairs)

    shared.activity.listeners.append(follow_moves)
    shared.share(listening=listening, scrobbler=scrobbler, lastfm=lastfm, song_meta=song_meta, forget_person=forget_person,
                 listening_hub=listening_hub, lb_enabled=lb_enabled, lastfm_hub=lastfm_hub, lfm_enabled=lfm_enabled)

    def lb_out() -> dict:
        return {"enabled": lb_enabled(), "has_token": bool(scrobbler.token),
                "locked": scrobbler.locked, "url": lb_server.url, "url_locked": lb_server.locked,
                "user_name": scrobbler.user_name, "error": scrobbler.last_error,
                "pending": scrobbler.pending(), "sent": scrobbler.sent}

    @app.get("/api/listenbrainz")
    def get_listenbrainz() -> dict:
        """ListenBrainz scrobbling: is it set up (never the token itself)."""
        return lb_out()

    @app.put("/api/listenbrainz")
    def put_listenbrainz(body: ListenBrainzIn) -> dict:
        if body.url is not None and not is_owner():
            raise HTTPException(403, "Only the server's owner can change the ListenBrainz server address.")
        token = body.token.strip() if body.token is not None else None
        if token and (len(token) < 20 or any(c.isspace() for c in token) or not token.isprintable()):
            raise HTTPException(422, "That doesn't look like a ListenBrainz user token (listenbrainz.org → Settings).")
        if body.url is not None and not lb_server.locked:
            try:
                clean_server(body.url)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
        try:
            if body.url is not None:
                lb_server.set(body.url)
            if token is not None:
                scrobbler.set_token(token)
        except OSError as exc:
            raise HTTPException(500, f"Could not save to the config folder: {exc}") from exc
        if lb_enabled() and scrobbler.token and (token or body.url is not None):  # off, or offline: nothing leaves the server
            try:
                scrobbler.validate()
                scrobbler.last_error = None
            except ListenBrainzError as exc:
                scrobbler.last_error = str(exc)
        return lb_out()

    @app.post("/api/listenbrainz/test")
    def test_listenbrainz() -> dict:
        if not lb_enabled():
            shared.require_connection("listenbrainz")
        try:
            scrobbler.validate()
            scrobbler.last_error = None
        except ListenBrainzError as exc:
            scrobbler.last_error = str(exc)
        return lb_out()

    # --- Last.fm: the owner adds the API key once; each person connects their own account -----------

    def lastfm_out() -> dict:
        return {"enabled": lfm_enabled(), "has_app": lastfm_app.ready, "app_locked": lastfm_app.locked,
                "connected": lastfm.connected, "waiting": lastfm.waiting, "user_name": lastfm.user_name,
                "error": lastfm.last_error, "pending": lastfm.pending(), "sent": lastfm.sent}

    def lastfm_on() -> None:
        if not lfm_enabled():
            shared.require_connection("lastfm")
        if not lastfm_app.ready:
            raise HTTPException(409, "Last.fm needs its API key first (the server's owner adds it in Settings → Listening).")

    @app.get("/api/lastfm")
    def get_lastfm() -> dict:
        """Last.fm scrobbling: is the key there, is this person's account connected (never the secrets)."""
        return lastfm_out()

    @app.put("/api/lastfm/app")
    def put_lastfm_app(body: LastfmAppIn) -> dict:
        """The owner's Last.fm API key and shared secret, for everyone on this server."""
        key, secret = body.key.strip(), body.secret.strip()
        if (key or secret) and not (HEX32.match(key) and HEX32.match(secret)):
            raise HTTPException(422, "A Last.fm API key and shared secret are each 32 letters and numbers (last.fm/api/accounts).")
        try:
            lastfm_app.set(key, secret)
        except OSError as exc:
            raise HTTPException(500, f"Could not save to the config folder: {exc}") from exc
        return lastfm_out()

    @app.post("/api/lastfm/connect")
    def connect_lastfm() -> dict:
        """Start connecting this person's Last.fm: the page to approve Codetta on."""
        lastfm_on()
        try:
            url = lastfm.start()
        except LastfmError as exc:
            raise HTTPException(502, str(exc)) from None
        return {**lastfm_out(), "url": url}

    @app.post("/api/lastfm/finish")
    def finish_lastfm() -> dict:
        """After approving on last.fm: the account is connected (or why not yet)."""
        lastfm_on()
        try:
            lastfm.finish()
        except LastfmError as exc:
            raise HTTPException(409, str(exc)) from None
        return lastfm_out()

    @app.delete("/api/lastfm")
    def disconnect_lastfm() -> dict:
        """Stop scrobbling to Last.fm for this person (their plays still count here)."""
        lastfm.disconnect()
        return lastfm_out()

    @app.post("/api/played")
    def played(body: PlayedIn) -> dict:
        """Codetta's own player finished (most of) a song: count it, and scrobble it when set up. One still in
        the Inbox was only being tried out: it isn't in the library, so it counts nowhere."""
        try:
            target = library.resolve(body.path)
        except (LibraryPathError, ValueError):
            raise HTTPException(400, "That file isn't in your music folder") from None
        if not target.is_file():
            raise HTTPException(404, "No such file")
        if shared.inbox.holds(body.path):
            return {"ok": True}
        # Told later: when it was heard, within the last month (a phone's clock can be wrong).
        when = body.at if body.at and time.time() - 30 * 86400 < body.at <= time.time() else None
        known = shared.lib_index.stored([body.path]).get(body.path)
        track = known[2] if known else {}
        tags = track.get("tags") or {}
        if not tags:
            try:
                tags = shared.engine.load_metadata(target).tags
            except Exception:  # noqa: BLE001 - count it anyway
                tags = {}
        from codetta.core.subsonic import album_id_of, artist_id, fingerprint
        # Its album and that album's artists, the same ones a play in a music app counts for.
        album, artists = album_and_artists(body.path)
        if album is None:  # not in the catalogue yet: what its own tags say
            album = album_id_of(body.path, tags)
            artists = [artist_id((tags.get("albumartist") or tags.get("artist") or ["Unknown artist"])[0])]
        also = [("a", album), *(("r", a) for a in artists)]
        meta = song_meta(tags, track.get("duration"))
        if album in album_rules("untracked_albums"):
            return {"ok": True}  # an album this person doesn't track: no play, no scrobble, nothing kept
        if album not in album_rules("uncounted_albums"):
            listening.played(body.path, when, fp=fingerprint(tags, track.get("duration") or 0), also=also, client="Codetta")
        if album not in quiet_albums():
            scrobbler.listened(meta, when, player="Codetta")
        if album not in album_rules("lastfm_quiet_albums"):
            lastfm.listened(meta, when, player="Codetta")
        return {"ok": True}

    # --- Where each album's plays go (each person's own) -------------------------------------------
    # Lists of album IDs: kept out of ListenBrainz, kept out of Last.fm, not counted here (no play
    # count, Stats, Mixes or Most played), and not tracked at all (all three, plus no "now playing" in
    # music apps: the album still plays and turns up in search, but leaves no trace). By album ID, the
    # same one Home and music apps use, so tag edits and moves don't undo it.

    def album_rules(pref: str) -> set[str]:
        return set(listening.pref(pref, []) or [])

    def quiet_albums() -> set[str]:
        return album_rules("quiet_albums")

    def album_and_artists(path: str) -> tuple[str | None, list[str]]:
        try:
            from codetta.core.subsonic import make_id
            cat = shared.music_catalog.get()
            song = cat.songs.get(make_id("s", path))
        except Exception:  # noqa: BLE001 - no catalogue yet: everything goes everywhere as usual
            return None, []
        return (song.album_id, list(cat.albums[song.album_id].artist_ids)) if song else (None, [])

    def album_of(path: str) -> str | None:
        return album_and_artists(path)[0]

    shared.share(quiet_albums=quiet_albums, album_rules=album_rules)

    def quiet_out() -> dict:
        lb = bool(scrobbler.token) and lb_enabled()
        return {"quiet": sorted(quiet_albums()), "lastfm_quiet": sorted(album_rules("lastfm_quiet_albums")),
                "uncounted": sorted(album_rules("uncounted_albums")), "untracked": sorted(album_rules("untracked_albums")),
                "connected": lb, "services": {"listenbrainz": lb, "lastfm": lastfm.connected and lastfm_app.ready and lfm_enabled()}}

    @app.get("/api/yours/scrobble")
    def get_quiet() -> dict:
        """Where this person's plays go, album by album, and which services are set up for them."""
        return quiet_out()

    @app.put("/api/yours/scrobble")
    def put_quiet(body: QuietIn) -> dict:
        """Send an album's plays to ListenBrainz (``send``) or Last.fm (``lastfm``), or count them here
        (``count``), or track it at all (``track``); false stops it. What isn't given stays as it is."""
        for value, pref in ((body.send, "quiet_albums"), (body.lastfm, "lastfm_quiet_albums"), (body.count, "uncounted_albums"),
                            (body.track, "untracked_albums")):
            if value is None:
                continue
            ids = album_rules(pref)
            if value:
                ids.discard(body.album)
            else:
                ids.add(body.album)
            listening.set_pref(pref, sorted(ids)[:2000])
        return quiet_out()

    def album_songs(album: str) -> tuple[list[str], list[str]]:
        """An album's song paths and its artists' IDs (404 when there's no such album)."""
        cat = shared.music_catalog.get()
        found = cat.albums.get(album)
        if not found:
            raise HTTPException(404, "No such album")
        return [cat.songs[s].path for s in found.songs if s in cat.songs], list(found.artist_ids)

    @app.get("/api/yours/scrobble/history")
    def album_history(album: str = Query(min_length=3, max_length=400, pattern=r"^a-[A-Za-z0-9_-]+$")) -> dict:
        """How many of this person's plays are of this album."""
        return {"plays": listening.plays_of(album_songs(album)[0])}

    @app.delete("/api/yours/scrobble/history")
    def forget_album(album: str = Query(min_length=3, max_length=400, pattern=r"^a-[A-Za-z0-9_-]+$")) -> dict:
        """Wipe this person's past listening to this album, here in Codetta (its plays, play counts,
        and its part in Stats, Mixes and Most played). What was already sent to ListenBrainz or
        Last.fm stays there: that's removed on their sites. Stars and ratings stay."""
        paths, artists = album_songs(album)
        return {"forgotten": listening.forget_plays(paths, album, artists), "plays": 0}

    # --- Pick up where you left off: the queue Codetta's player (or a music app) last saved ----------

    QUEUE_TAGS = frozenset({"title", "artist", "artists", "album", "albumartist", "albumartists", "tracknumber",
                            "discnumber", "discsubtitle", "date", "genre",
                            "replaygain_track_gain", "replaygain_album_gain"})  # the iPhone app evens out the volume

    @app.get("/api/queue")
    def saved_queue() -> dict:
        """The queue this person last saved, from Codetta's own player on any device or from a music app
        (they share it): its songs, which one was playing and how far in. ``changed``: when, and it's
        what a player compares to know whether the save was its own."""
        shared.require_library()
        q = listening.queue()
        if not q:
            return {"tracks": [], "current": 0, "position": 0, "changed": 0, "device": ""}
        paths, current, position, changed, client = q
        at = current if current is not None and 0 <= current < len(paths) else None
        # A music app's queue can be longer than the page takes: from a little before the song that's playing.
        start = max(0, min((at or 0) - 100, len(paths) - MAX_PATHS_PER_REQUEST))
        window = paths[start:start + MAX_PATHS_PER_REQUEST]
        playing = None if at is None else paths[at]
        there = set(existing(list(dict.fromkeys(window))))  # songs deleted or moved since just drop out
        found = {t.path: t for t in shared.tracks_out(list(there)) if not t.error}
        # The player shows a song's name, artists, album and numbers; the rest of its tags (IDs, sort names,
        # labels…) made a thousand-song queue 1.9 MB, fetched on every launch of the app.
        slim = {p: {**d, "tags": {k: v for k, v in d["tags"].items() if k in QUEUE_TAGS}} for p, d in ((p, t.model_dump()) for p, t in found.items())}
        tracks = [slim[p] for p in window if p in slim]
        # By its place, not its name: the same song can be in the queue twice.
        here = sum(1 for p in window[:at - start] if p in found) if playing in found else 0
        return {"tracks": tracks, "current": here, "position": position / 1000 if playing in found else 0,
                "changed": changed, "device": client}

    @app.put("/api/queue")
    def save_queue(body: QueueIn) -> dict:
        """Save what's playing. Only songs inside the music folder are kept."""
        # A player saves the same queue again and again as the song moves on: songs already in the saved
        # queue were checked when they went in (and are checked again when it's read), so only new ones
        # are looked up on disk. A thousand-song queue costs one small write, not a thousand lookups.
        before = listening.queue()
        waiting = {p for p in body.paths if shared.inbox.holds(p)}  # not in the library yet
        if waiting and len(waiting) == len(set(body.paths)):  # only listening to the Inbox: the queue you had stays
            return {"changed": before[3] if before else 0}
        known = (set(before[0]) if before else set()) - waiting
        fresh = set(existing([p for p in dict.fromkeys(body.paths) if p not in known and p not in waiting]))
        good = known | fresh
        paths = [p for p in body.paths if p in good]
        playing = body.paths[body.current] if body.current < len(body.paths) else None
        # By its place, not its name: the same song can be in the queue twice.
        current = sum(1 for p in body.paths[:body.current] if p in good) if playing in good else 0
        listening.save_queue(paths, current if paths else None, int(body.position * 1000) if playing in good else 0,
                             body.device.strip() or "Codetta")
        if body.playing is not None:
            shown = body.playing and playing in good and album_of(playing) not in album_rules("untracked_albums")
            listening.playing_here(body.device.strip() or "Codetta", playing if shown else None)
        q = listening.queue()
        return {"changed": q[3] if q else 0}

    # --- Your music: favourites, most and recently played, playlists (the same ones music apps see) ----

    def existing(paths: list[str]) -> list[str]:
        out = []
        for p in paths:
            try:
                if library.resolve(p).is_file():
                    out.append(p)
            except (LibraryPathError, ValueError):
                continue
        return out

    def checked(paths: list[str]) -> list[str]:
        good = existing(list(dict.fromkeys(paths)))
        if len(good) != len(set(paths)):
            raise HTTPException(400, "Some of those files aren't in your music folder")
        return paths

    memo = PerView()

    def library_now() -> dict:
        """Albums and songs as the catalogue has them now (worked out once per catalogue)."""
        try:
            cat = shared.music_catalog.get()
        except Exception:  # noqa: BLE001 - Your music still shows lists and playlists
            return {"albums": [], "songs": [], "genres": [], "genre_songs": {}, "genre_albums": {}, "families": [], "family_songs": {}, "family_albums": {},
                    "recent_albums": [], "updated_albums": [], "recent_songs": [], "updated_songs": []}
        if memo.get("cat") is not cat.key:
            memo["cat"], memo["lib"] = cat.key, tagged_library(cat)
        return memo["lib"]

    def genre_pages() -> tuple[dict[str, str], set[str]]:
        """Every genre with a page of its own (key -> name), and which of them are only a family's page."""
        lib = library_now()
        own = {g["key"]: g["name"] for g in lib["genres"]}
        fams = {f["key"]: f["name"] for f in lib["families"] if f["key"] not in own}
        return {**own, **fams}, set(fams)
    shared.genre_pages = genre_pages  # a genre's description links to them (routes/artists.py)

    def artist_pages() -> dict:
        """Home's artist pages (core/artistpages.py), worked out once per catalogue."""
        from codetta.core import artistpages
        from codetta.core.artists import top_folders

        lib = library_now()
        try:
            cat = shared.music_catalog.get()
        except Exception:  # noqa: BLE001 - no catalogue yet: no artist pages
            return {}
        if memo.get("artists_for") is not cat.key:
            memo["artists"] = artistpages.build(cat, lib["albums"], lib["songs"], top_folders(settings.music_dir))
            memo["artists_for"] = cat.key
        return memo["artists"]

    shared.share(artist_pages=artist_pages)

    def artist_list(plays: dict[str, int]) -> list[dict]:
        """Every artist with an album, single or EP of their own here (not those who are only a guest), A to Z."""
        from codetta.core import artistpages
        from codetta.core.artists import top_folders
        from codetta.core.subsonic import sfold

        added = {a["id"]: a["added"] for a in library_now()["albums"]}
        folders = top_folders(settings.music_dir)
        out = [{"id": p.id, "page": p.id, "name": p.name, "sortname": artistpages.letters(p.name), "folder": folders.get(sfold(p.name)), "albums": len(p.albums), "songs": len(p.songs),
                "plays": sum(plays.get(s, 0) for s in p.songs), "added": max((added.get(a, 0) for a in p.albums), default=0)}
               for p in artist_pages().values() if p.albums]
        return sorted(out, key=lambda a: a["sortname"])

    def artist_page(artist: str, songs: dict) -> dict:
        """One artist's page in Home: their albums (singles and EPs apart), the albums they're on, their
        top songs by your plays, and an order for Play (an artist mix: your favourites and most played
        first, never long on one album)."""
        import random

        from codetta.core import artistpages
        from codetta.core.artists import top_folders
        from codetta.core.subsonic import make_id, sfold

        pg = artist_pages().get(artist)
        if pg is None:
            raise HTTPException(404, "No songs by that artist in your library")
        lib = library_now()
        cat = shared.music_catalog.get()
        by_id = {a["id"]: a for a in lib["albums"]}
        newest = lambda ids: sorted((i for i in ids if i in by_id), key=lambda i: (-(by_id[i]["year"] or 0), -by_id[i]["added"]))  # noqa: E731
        own, singles = [], []
        for aid in newest(pg.albums):
            card = {**by_id[aid], "with": pg.with_.get(aid, [])}
            (own if artistpages.kind_of(cat.albums[aid].tags or {}, by_id[aid]["songs"]) == "album" else singles).append(card)
        mark = lambda p: songs.get(p)  # noqa: E731
        plays = {p: m.plays for p in pg.songs if (m := mark(p)) and m.plays}
        starred = [p for p in pg.songs if (m := mark(p)) and m.starred]
        # Top songs: the most played; with few plays, favourites (newest first) fill in.
        top = sorted(plays, key=lambda p: (-plays[p], -(mark(p).last_played or 0)))[:10]
        if len(top) < 10:
            top += sorted((p for p in starred if p not in top), key=lambda p: -(mark(p).starred or 0))[:10 - len(top)]
        album_of = {s.path: s.album_id for s in cat.songs.values()}
        r = random.Random(f"{artist}:{mixes_mod.day_key(time.time())}")  # the same order all day
        loved = {p for p in pg.songs if (m := mark(p)) and (m.starred or (m.rating or 0) >= 4)}
        ranked = sorted((p for p in pg.songs if not mixes_mod.unwanted(mark(p))), key=lambda p: -(plays.get(p, 0) + (8 if p in loved else 0) + r.random() * 3))
        mix = mixes_mod._spread(ranked, album_of, 60, 3)  # spread over their albums first,
        picked = set(mix)
        mix += [p for p in ranked if p not in picked][:60 - len(mix)]  # then the rest (one album: all of it)
        tracks = [song_out(cat.songs[make_id("s", p)]) for p in top if make_id("s", p) in cat.songs]
        return {"id": pg.id, "name": pg.name, "folder": top_folders(settings.music_dir).get(sfold(pg.name)),
                "identified": bool(pg.mbid), "own_picture": shared.artist_art.has_own(pg.name), "albums": own, "singles": singles,
                "appears": [by_id[a] for a in newest(pg.appears)],
                "tracks": tracks, "plays": {t["path"]: plays[t["path"]] for t in tracks if t["path"] in plays},
                "starred": [t["path"] for t in tracks if t["path"] in starred],
                "total_plays": sum(plays.values()), "songs": len(pg.songs),
                "mix": [song_out(cat.songs[i]) for p in mix if (i := make_id("s", p)) in cat.songs],
                # Shuffle plays every song of theirs (at most 500: a queue, not the whole discography of a giant)
                "all": [song_out(cat.songs[i]) for p in pg.songs[:500] if (i := make_id("s", p)) in cat.songs]}

    def albums_by_folder() -> dict[str, list[str]]:
        """Each tagged album's folder -> its album IDs (a folder can hold more than one album)."""
        lib = library_now()
        if memo.get("folders_of") is not lib:
            by: dict[str, list[str]] = {}
            for a in lib["albums"]:
                by.setdefault(a["folder"], []).append(a["id"])
            memo["folders_of"], memo["by_folder"] = lib, by
        return memo["by_folder"]

    def recently_played(songs: dict, n: int = PREVIEW) -> tuple[list[dict], list[dict]]:
        """The last songs played, and the albums they're on (an album once, by its latest play), newest first."""
        lib = library_now()
        if memo.get("paths_of") is not lib:
            memo["paths_of"], memo["by_path"] = lib, {s.path: s for s in lib["songs"]}
            memo["album_by_id"] = {a["id"]: a for a in lib["albums"]}
        by_path, by_id = memo["by_path"], memo["album_by_id"]
        latest = sorted(((m.last_played, p) for p, m in songs.items() if m.last_played and p in by_path), reverse=True)
        albums, seen = [], set()
        for _, path in latest:
            aid = by_path[path].album_id
            if aid in by_id and aid not in seen:
                seen.add(aid)
                albums.append(by_id[aid])
                if len(albums) >= n:
                    break
        return [song_out(by_path[p]) for _, p in latest[:n]], albums

    def quick_covers(songs: dict, played: list[dict]) -> dict[str, dict]:
        """A cover for each of Home's four buttons on a phone, each from another album where it can: the song
        you play most, your newest favourite, the newest album, and what you played last (or added)."""
        lib, by_path = library_now(), memo["by_path"]  # recently_played() has just filled it in

        def of(paths: Iterable[str]) -> Iterable[tuple[str, dict]]:
            for p in paths:
                s = by_path.get(p)
                if s is not None and s.track.get("art"):
                    yield s.album_id, {"path": p, "hash": s.track["art"].get("hash")}

        most = sorted((p for p, m in songs.items() if m.plays), key=lambda p: (-songs[p].plays, -(songs[p].last_played or 0)))
        hearts = sorted((p for p, m in songs.items() if m.starred), key=lambda p: -songs[p].starred)
        albums = [(a["id"], a["cover"]) for a in lib["recent_albums"] if a["cover"]]
        out, used = {}, set()
        for kind, found in (("most", of(most[:50])), ("starred", of(hearts[:50])), ("albums", albums),
                            ("songs", of([t["path"] for t in (*played, *lib["recent_songs"])]))):
            found = list(found)
            pick = next((f for f in found if f[0] not in used), found[0] if found else None)
            if pick:
                used.add(pick[0])
                out[kind] = pick[1]
        return out

    def starred_ids(kind: str) -> list[str]:
        """Favourite albums ("a") or artists ("r"), the newest first."""
        marks = listening.marks().get(kind, {})
        return [k for k, m in sorted(marks.items(), key=lambda kv: -(kv[1].starred or 0)) if m.starred]

    def favourite_albums() -> list[dict]:
        by_id = {a["id"]: a for a in library_now()["albums"]}
        return [by_id[i] for i in starred_ids("a") if i in by_id]

    def favourite_artists() -> list[dict]:
        """Favourite artists with their name as the library spells it, and their folder when they have one."""
        from codetta.core.artists import top_folders
        from codetta.core.subsonic import read_id

        try:
            known = shared.music_catalog.get().artists
        except Exception:  # noqa: BLE001 - names from folders (or the ID itself) still work
            known = {}
        folders = top_folders(settings.music_dir)
        pages = artist_pages()  # their page in Home, when they have one
        out = []
        for aid in starred_ids("r"):
            try:
                folded = read_id(aid)[1]  # an artist's ID holds their name's search form ("frank ocean")
            except Exception:  # noqa: BLE001 - not an ID this server made
                continue
            folder = folders.get(folded)
            name = known[aid].name if aid in known else (folder.rsplit("/", 1)[-1] if folder else folded)
            out.append({"id": aid, "name": name, "folder": folder, "page": aid if aid in pages else None})
        return out

    # ---- Playlist covers (core/playlistcovers.py): the albums inside, a picture of their own, or the
    # one beside its saved file (routes/playlists.py).

    def playlist_songs(pl) -> list:
        from codetta.core.subsonic import make_id
        try:
            songs = shared.music_catalog.get().songs
        except Exception:  # noqa: BLE001 - no catalogue yet
            return []
        return [s for p in pl.paths[:playlistcovers.LOOK_AT] if (s := songs.get(make_id("s", p)))]

    def mosaic_key(pl) -> str:
        return playlistcovers.key_of(playlistcovers.pick(playlist_songs(pl)))

    def playlist_cover_key(pl, own: dict[int, str] | None = None) -> str:
        """What the cover's address carries: it changes when the cover does. "" for none (an empty playlist)."""
        own = listening.playlist_cover_keys() if own is None else own
        return own.get(pl.id) or shared.playlist_file_cover(pl)[0] or mosaic_key(pl)

    def art_bytes(path: str) -> bytes | None:
        """A song's cover: the one inside it, else its folder's."""
        try:
            found = shared.engine.read_artwork(library.resolve(path))
        except Exception:  # noqa: BLE001 - a file that went away
            return None
        return found.data if found is not None else shared.folder_cover(path)[0]

    def playlist_cover(pl, size: int | None) -> bytes | None:
        """A playlist's cover as a JPEG (None: it has none), kept until it changes."""
        key = listening.playlist_cover_keys().get(pl.id)
        if not key:
            key, file = shared.playlist_file_cover(pl)
            if key:
                with contextlib.suppress(OSError, playlistcovers.CoverError):  # not a picture after all: the mosaic
                    return cover_store.get(key, size, lambda: playlistcovers.own(file.read_bytes()))
            key = mosaic_key(pl)
        if not key:
            return None

        def draw() -> bytes:
            mine = listening.playlist_cover(pl.id) if key.startswith("pw") else None
            return mine or playlistcovers.mosaic([d for p, _h in playlistcovers.pick(playlist_songs(pl)) if (d := art_bytes(p))])
        try:
            return cover_store.get(key, size, draw)
        except playlistcovers.CoverError:
            return None

    shared.share(art_bytes=art_bytes, playlist_cover=playlist_cover, playlist_cover_key=playlist_cover_key)

    def summary() -> dict:
        songs = listening.marks().get("s", {})
        own_covers = listening.playlist_cover_keys()
        lists = [{"id": pl.id, "name": pl.name, "tracks": len(pl.paths), "changed": pl.changed, "cover": playlist_cover_key(pl, own_covers)}
                 for pl in listening.playlists()]
        return {"lists": {"order": listening.pref("list_order", []) or [], "played": listening.pref("list_plays", {}) or {},
                          "folders": listening.pref("list_folders", []) or []},
                "starred": sum(1 for m in songs.values() if m.starred), "played": sum(1 for m in songs.values() if m.plays),
                "starred_albums": len(favourite_albums()), "starred_artists": len(starred_ids("r")), "playlists": lists}

    # ---- Household ratings: what the people here who share theirs give an album, on average ---------------
    # Ratings are private. Each person can choose to share theirs for albums (Settings → Listening), and
    # then only as part of an average: never whose is whose, and nothing at all until at least two other
    # people's are in it (from one, it would be plain whose it was).
    SHARE_RATINGS = "share_album_ratings"

    def household(album_id: str) -> dict | None:
        me = listening.hub.get()
        mine, others = [], []
        for store in listening.hub.all():
            m = store.marks().get("a", {}).get(album_id)
            if m and m.rating and store.pref(SHARE_RATINGS, False):
                (mine if store is me else others).append(m.rating)
        if len(others) < 2:
            return None
        everyone = mine + others
        return {"average": round(sum(everyone) / len(everyone), 1), "people": len(everyone)}

    @app.get("/api/yours/rating/sharing")
    def rating_sharing() -> dict:
        """Whether this person shares their album ratings, and whether there's anyone else here to share with."""
        return {"on": bool(listening.pref(SHARE_RATINGS, False)), "others": len(listening.hub.all()) > 1}

    @app.put("/api/yours/rating/sharing")
    def put_rating_sharing(on: bool = Query(...)) -> dict:
        """Share (or stop sharing) this person's album ratings, as part of an average only."""
        listening.set_pref(SHARE_RATINGS, on)
        return rating_sharing()

    def album_page(album_id: str, songs: dict) -> dict:
        """One album, the way a music app shows it: its details and badge, then its songs (disc and track order)."""
        try:
            cat = shared.music_catalog.get()
        except Exception:  # noqa: BLE001
            cat = None
        a = cat.albums.get(album_id) if cat else None
        listed = next((x for x in library_now()["albums"] if x["id"] == album_id), None)
        if a is None or listed is None:
            raise HTTPException(404, "That album isn't in your library any more")
        tracks = [{**song_out(cat.songs[sid]), "quality": quality(cat.songs[sid].track)} for sid in a.songs]
        mine = listening.marks().get("a", {}).get(album_id)
        return {"name": a.name, "tracks": tracks, "total": len(tracks), "rating": (mine.rating or 0) if mine else 0, "household": household(album_id),
                "album": {**listed, "duration": a.duration, "genres": a.genres[:6],
                          "quality": album_quality([t["quality"] for t in tracks]),
                          "facts": album_facts(a.name, [t.get("tags") or {} for t in tracks])},
                "plays": {t["path"]: songs[t["path"]].plays for t in tracks if t["path"] in songs},
                "starred": [t["path"] for t in tracks if t["path"] in songs and songs[t["path"]].starred]}

    # ---- Mixes: playlists that build themselves (core/mixes.py) ----------------------------------------

    def mix_settings() -> dict:
        d = listening.pref("mixes", {}) or {}
        off = list(d.get("off", []))
        if "time" in off:  # before 0.19.0 the four time-of-day mixes went together
            off = [*mixes_mod.TIME_KEYS, *off]
        # Mixes that start switched off, unless this person switched them on (those they've seen in
        # Settings are in "seen"; settings saved before these mixes existed knew only the first ones).
        seen = set(d.get("seen") or mixes_mod.FIRST_FAMILIES)
        off += [f for f in mixes_mod.DEFAULT_OFF if f not in seen]
        length = mixes_mod.Length.read(d.get("length"))
        return {"on": d.get("on", True), "apps": d.get("apps", True),
                "off": [f for f in dict.fromkeys(off) if f in mixes_mod.FAMILIES], "tz": int(d.get("tz", 0) or 0),
                "zone": str(d.get("zone") or ""), "length": {"minutes": length.minutes} if length.minutes else {"songs": length.songs}}

    def mix_tweaks(day: str) -> dict:
        """What Recreate changed for this person, by mix id, as still in force on ``day``: choices kept from
        now on, or just for today; fresh picks only on the day they were asked for."""
        out = {}
        for mid, d in (listening.pref("mix_tweaks", {}) or {}).items():
            if not isinstance(d, dict):
                continue
            kept = d.get("keep") != "today" or d.get("day") == day
            t = mixes_mod.Tweak(
                length=mixes_mod.Length.read(d["length"]) if kept and d.get("length") else None,
                spin=int(d.get("spin") or 0) if d.get("spin_day") == day else 0,
                favour=d.get("favour") if kept and d.get("favour") in mixes_mod.FAVOUR_BONUS else "standard",
                lean=d.get("lean") if kept and d.get("lean") in mixes_mod.LEANS else "recent")
            if t != mixes_mod.Tweak():
                out[mid] = t
        return out

    def recipes() -> list:
        """This person's custom mixes (Make a mix), by slot."""
        out = []
        for d in (listening.pref("custom_mixes", []) or [])[:mixes_mod.CUSTOM_SLOTS]:
            try:
                out.append(mixes_mod.Recipe.read(d))
            except (TypeError, ValueError):  # a broken one is skipped, not the whole list
                continue
        return sorted(out, key=lambda r: r.slot)

    def clock(cfg: dict):
        """The listener's clock: their time zone's name (daylight saving and all), else their page's offset."""
        return cfg["zone"] or cfg["tz"]

    def mix_songs(cat) -> list:
        if memo.get("mix_songs_cat") is not cat.key:
            out = []
            for s in cat.songs.values():
                a = cat.albums.get(s.album_id)
                tags = s.track.get("tags") or {}
                try:
                    bpm = float(((tags.get("bpm") or tags.get("tempo") or ["0"])[0] or "0").strip() or 0)
                except (ValueError, AttributeError):
                    bpm = 0.0
                out.append(mixes_mod.SongInfo(s.path, a.artist if a else "", s.artist_id, s.album_id,
                                              list(a.genres) if a else [], a.year if a else None, s.added,
                                              float(s.track.get("duration") or 0), bpm if 20 <= bpm <= 400 else 0.0,
                                              tuple(dict.fromkeys([s.artist_id, *(a.artist_ids if a else [])]))))
            memo["mix_songs_cat"], memo["mix_songs"] = cat.key, out
        return list(memo["mix_songs"])

    # ---- Smart playlists (.nsp rules, core/smartplaylists.py) -------------------------------------------
    # From two places: .nsp files in the library (everyone's, read as they are, like Navidrome does) and
    # each person's own (an .nsp added in Settings, or brought in from Navidrome's database). Worked out
    # for whoever is listening (their favourites, plays and ratings), at most once a minute, and shown
    # with the mixes: on Home and in every music app.
    nsp = {"at": 0.0, "files": [], "busy": False, "read": {}}

    def look_for_nsp(force: bool = False) -> None:
        """Look for .nsp files in the library, in the background (a big library takes a moment): now and
        then, and straight away when the library is refreshed."""
        if nsp["busy"] or (not force and time.time() - nsp["at"] < 600) or library.root is None:
            return
        nsp["busy"] = True

        def run() -> None:
            from codetta.core.playlistfiles import find_files
            try:
                nsp["files"] = find_files(library.root, ext=(".nsp",))
            except OSError:
                pass
            finally:
                nsp["at"], nsp["busy"] = time.time(), False
                smart_cache.clear()
        threading.Thread(target=run, name="smart-playlist-files", daemon=True).start()

    def read_nsp(rel: str):
        """A library .nsp file's rules (or why it can't be read), read again only when the file changes."""
        try:
            target = library.resolve(rel)
            st = target.stat()
        except (OSError, LibraryPathError):
            return None
        stamp = (st.st_mtime_ns, st.st_size)
        hit = nsp["read"].get(rel)
        if hit and hit[0] == stamp:
            return hit[1]
        try:
            if st.st_size > smart.MAX_BYTES:
                raise smart.SmartError("Too big to be a smart playlist.")
            got = smart.parse(target.read_bytes(), rel.rsplit("/", 1)[-1][:-4])
        except smart.SmartError as exc:
            got = exc
        except OSError:
            return None
        nsp["read"][rel] = (stamp, got)
        return got

    def own_smart() -> list[dict]:
        return [d for d in (listening.pref("smart_playlists", []) or []) if isinstance(d, dict) and d.get("key")]

    def smart_sources() -> list[dict]:
        """Every smart playlist this person has: {id, key, here, rules (or None), error, source, ...}."""
        look_for_nsp()
        out = []
        for rel in nsp["files"]:
            got = read_nsp(rel)
            if got is None:
                continue
            ok = isinstance(got, smart.Rules)
            out.append({"id": smart.smart_id("file:" + rel), "key": "", "here": rel, "source": "library", "path": rel,
                        "rules": got if ok else None, "error": "" if ok else str(got),
                        "name": got.name if ok else rel.rsplit("/", 1)[-1][:-4]})
        for d in own_smart():
            try:
                got, error = smart.parse(d.get("rules") or {}), ""
            except smart.SmartError as exc:
                got, error = None, str(exc)
            out.append({"id": smart.smart_id("own:" + str(d["key"])), "key": str(d["key"]), "here": str(d.get("file") or ""),
                        "source": "yours", "from": str(d.get("from") or "file"), "rules": got, "error": error,
                        "name": got.name if got else str(d.get("file") or "Smart playlist")})
        return out

    smart_cache: dict = {}  # who -> (signature, when, mixes, counts, catalogue, marks)

    def smart_mixes() -> tuple[list, dict]:
        """This person's smart playlists as mixes (the empty ones left out), and each one's song count."""
        try:
            cat = shared.music_catalog.get()
        except Exception:  # noqa: BLE001 - no catalogue yet
            return [], {}
        sources = [s for s in smart_sources() if s["rules"]]
        if not sources:
            return [], {}
        marks = listening.marks()
        now = time.time()
        day = mixes_mod.day_key(now, clock(mix_settings()))
        sig = (day, tuple((s["id"], repr(s["rules"].dump())) for s in sources))
        who = current_person.get() or ""
        hit = smart_cache.get(who)
        if hit and hit[0] == sig and hit[4] is cat.key and hit[5] is marks and now - hit[1] < 60:
            return list(hit[2]), hit[3]
        lists: dict = {}
        if any(s["rules"].uses_playlists() for s in sources):
            for pl in listening.playlists():
                lists[f"id:{pl.id}"] = set(pl.paths)
                lists.setdefault(f"name:{pl.name.casefold()}", set(pl.paths))
        done: dict[str, list[str]] = {}
        busy: set[str] = set()
        by_here = {s["here"].casefold(): s for s in sources if s["here"]}

        def work_out(s: dict) -> list[str]:
            if s["id"] in done:
                return done[s["id"]]
            if s["id"] in busy:  # two playlists that point at each other
                return []
            busy.add(s["id"])
            try:
                done[s["id"]] = smart.songs(s["rules"], lib, s["here"], seed=day)
            finally:
                busy.discard(s["id"])
            return done[s["id"]]

        def other(path: str, here: str) -> list[str] | None:
            """inPlaylist {"path": …}: another smart playlist, by its file's path (from this one's folder)."""
            import posixpath
            want = posixpath.normpath(posixpath.join(posixpath.dirname(here), path.replace("\\", "/"))).casefold()
            s = by_here.get(want) or next((x for x in sources if x["here"].casefold().rsplit("/", 1)[-1] == want.rsplit("/", 1)[-1]), None)
            return work_out(s) if s else None

        lib = smart.Library(cat, marks, lists, now, other)
        out, counts = [], {}
        for s in sources:
            paths = work_out(s)
            counts[s["id"]] = len(paths)
            r = s["rules"]
            note = r.comment or "A smart playlist: its rules pick the songs, and it keeps up as you listen."
            out.append(mixes_mod.Mix(s["id"], "smart", r.name, note, paths, note=note))
        smart_cache[who] = (sig, now, out, counts, cat.key, marks)
        return [m for m in out if m.paths], counts

    shared.share(rescan_smart=lambda: look_for_nsp(True), smart_mixes=lambda: smart_mixes()[0])

    def smart_out() -> dict:
        _mixes, counts = smart_mixes()
        return {"playlists": [{"id": s["id"], "key": s["key"], "name": s["name"], "comment": s["rules"].comment if s["rules"] else "",
                               "source": s["source"], "path": s.get("path", ""), "from": s.get("from", ""), "file": s["here"] if s["source"] == "yours" else "",
                               "error": s["error"], "count": counts.get(s["id"], 0)} for s in smart_sources()],
                "looking": nsp["busy"]}

    @app.get("/api/smart-playlists")
    def list_smart_playlists() -> dict:
        """Your smart playlists: the library's .nsp files and your own, with how many songs each has now."""
        shared.require_library()
        return smart_out()

    @app.post("/api/smart-playlists")
    def add_smart_playlist(body: SmartIn) -> dict:
        """Add a smart playlist from an .nsp file's text (the page reads the file you pick)."""
        shared.require_library()
        stem = body.file.rsplit("/", 1)[-1].rsplit(".", 1)[0] if body.file else "Smart playlist"
        rules = smart_rules(body, stem or "Smart playlist")
        own = own_smart()
        if len(own) >= 200:
            raise HTTPException(409, "That's 200 smart playlists already: remove one first.")
        import secrets
        own.append({"key": secrets.token_hex(6), "rules": rules.dump(), "from": "file" if body.file else "editor", "file": body.file[:200]})
        listening.set_pref("smart_playlists", own)
        smart_cache.clear()
        return smart_out()

    def smart_rules(body: SmartIn, fallback: str = "Smart playlist"):
        """The rules from the editor (or a file): its name field wins over a name in the text."""
        try:
            rules = smart.parse(body.text, fallback)
        except smart.SmartError as exc:
            raise HTTPException(422, f"Those rules can't be read: {exc}") from None
        name = " ".join(body.name.split())
        return dataclasses.replace(rules, name=name) if name else rules

    def smart_count(rules) -> int:
        """How many songs these rules pick right now (the editor shows it as you type)."""
        cat = shared.music_catalog.get()
        marks = listening.marks()
        now = time.time()
        lists: dict = {}
        if rules.uses_playlists():
            for pl in listening.playlists():
                lists[f"id:{pl.id}"] = set(pl.paths)
                lists.setdefault(f"name:{pl.name.casefold()}", set(pl.paths))
        made = {m.id: m.paths for m in smart_mixes()[0]}
        here = {s["here"].casefold(): s["id"] for s in smart_sources() if s["here"]}

        def other(path: str, _here: str) -> list[str] | None:  # another smart playlist, by its file's name
            sid = here.get(path.replace("\\", "/").casefold()) or next((i for h, i in here.items() if h.rsplit("/", 1)[-1] == path.rsplit("/", 1)[-1].casefold()), None)
            return made.get(sid, []) if sid else None
        return len(smart.songs(rules, smart.Library(cat, marks, lists, now, other), "", seed=mixes_mod.day_key(now, clock(mix_settings()))))

    @app.post("/api/smart-playlists/check")
    def check_smart_playlist(body: SmartIn) -> dict:
        """Can these rules be read, and how many songs would they pick now? Nothing is saved."""
        shared.require_library()
        try:
            rules = smart_rules(body)
        except HTTPException as exc:
            return {"ok": False, "error": exc.detail, "count": 0}
        try:
            count = smart_count(rules)
        except Exception:  # noqa: BLE001 - no catalogue yet: the rules are fine, the count waits
            count = None
        return {"ok": True, "error": "", "count": count, "name": rules.name}

    @app.get("/api/smart-playlists/{sid}/text")
    def smart_playlist_text(sid: str) -> dict:
        """A smart playlist's rules as the editor shows them (its name apart), and whether it can be edited
        (your own) or only copied (an .nsp file in the library, which another server may read)."""
        shared.require_library()
        s = next((x for x in smart_sources() if x["id"] == sid), None)
        if s is None:
            raise HTTPException(404, "No such smart playlist")
        if s["rules"] is not None:
            rules = {k: v for k, v in s["rules"].dump().items() if k != "name"}
            text = json.dumps(rules, indent=2, ensure_ascii=False)
        elif s["source"] == "library":
            try:
                text = library.resolve(s["path"]).read_text("utf-8", errors="replace")[:smart.MAX_BYTES]
            except (OSError, LibraryPathError):
                text = ""
        else:
            text = json.dumps(next((d.get("rules") for d in own_smart() if str(d["key"]) == s["key"]), {}) or {}, indent=2, ensure_ascii=False)
        return {"id": s["id"], "key": s["key"], "name": s["name"], "text": text, "editable": s["source"] == "yours", "error": s["error"]}

    @app.put("/api/smart-playlists/{key}")
    def edit_smart_playlist(key: str, body: SmartIn) -> dict:
        """Change one of your own smart playlists: its rules and its name."""
        shared.require_library()
        own = own_smart()
        d = next((x for x in own if str(x["key"]) == key), None)
        if d is None:
            raise HTTPException(404, "No such smart playlist (a library .nsp file can only be copied)")
        d["rules"] = smart_rules(body, str(d.get("file") or "Smart playlist")).dump()
        listening.set_pref("smart_playlists", own)
        smart_cache.clear()
        return smart_out()

    @app.delete("/api/smart-playlists/{key}")
    def remove_smart_playlist(key: str) -> dict:
        """Remove one of your own smart playlists (the library's .nsp files are the library's: they stay)."""
        own = own_smart()
        kept = [d for d in own if str(d["key"]) != key]
        if len(kept) == len(own):
            raise HTTPException(404, "No such smart playlist")
        listening.set_pref("smart_playlists", kept)
        smart_cache.clear()
        return smart_out()

    def current_mixes(build: bool = True) -> list:
        """This person's mixes today ([] when Mixes are off). Built once a day (and again if the
        settings change); New in Your Library follows the library as music arrives."""
        cfg = mix_settings()
        smart_now = smart_mixes()[0] if build else []  # smart playlists show whether mixes are on or not
        if not cfg["on"]:
            return smart_now
        try:
            cat = shared.music_catalog.get()
        except Exception:  # noqa: BLE001 - no catalogue yet: no mixes yet
            return []
        now = time.time()
        who = (current_person.get() or "", shared.hidden.active)  # a listener looking at a mix shared with them never changes the owner's own
        tz = clock(cfg)
        day = mixes_mod.day_key(now, tz)
        mine = recipes()
        length = mixes_mod.Length.read(cfg["length"])
        day_now = mixes_mod.day_key(now, tz)
        tweaks = mix_tweaks(day_now)
        # Someone new: the artists they picked stand in for plays, until there are some.
        likes = tuple(sorted(starred_ids("r")))
        if likes and sum(m.plays for m in listening.marks().get("s", {}).values()) >= TASTE_UNTIL:
            likes = ()
        sig = (tz, tuple(sorted(cfg["off"])), repr(cfg["length"]), repr([r.dump() for r in mine]), repr(sorted(tweaks.items())), likes)
        hit = mix_cache.get(who)
        # Made while the library was still being read (after an update, or on the first day): made again once
        # it's all there, or they'd stay as short as they were until tomorrow.
        early = hit is not None and not hit[5] and cat.whole
        if hit is None or hit[0] != day or hit[1] != sig or early:
            if not build:
                return []
            songs = mix_songs(cat)
            marks = mix_marks()
            history = [(p, at) for p, at, _c in listening.play_history(since=mixes_mod.history_since(now, tz))]
            built = mixes_mod.build(songs, marks, history, now, tz, off=set(cfg["off"]) | {"new"}, length=length, recipes=mine,
                                    tweaks=tweaks, taste=likes)
            hit = mix_cache[who] = (day, sig, None, built, None, cat.whole)
            prewarm_covers(built, cat)
        out = list(hit[3])
        if "new" not in cfg["off"]:
            if hit[2] is not cat.key and build:  # the library changed: the newest music again
                hit = mix_cache[who] = (hit[0], hit[1], cat.key, hit[3], mixes_mod.new_mix(mix_songs(cat), length), hit[5])
            at = 0 if not out else next((i for i, m in enumerate(out) if m.family not in ("custom", "time", "onrepeat", "rediscover", "essentials")), len(out))
            out[at:at] = hit[4] or []
        from codetta.core.subsonic import make_id
        cat_songs = cat.songs
        # Without a song deleted since this morning. Copies: one that's only on its way to another folder comes back.
        out = [dataclasses.replace(m, paths=[p for p in m.paths if make_id("s", p) in cat_songs]) for m in out]
        never = {p for p, m in listening.marks().get("s", {}).items() if mixes_mod.unwanted(m)}
        if never:  # given one star since this morning (a copy: take the star back and the song is back too)
            out = [dataclasses.replace(m, paths=[p for p in m.paths if p not in never]) for m in out]
        return [m for m in out if m.paths] + smart_now

    cover_store = mixcovers.CoverStore(settings.config_dir / "mix-covers")

    def mix_art(m, cat) -> list[tuple[str, str]]:
        """(path, cover hash) of the first few albums in a mix with a cover: its cover's mosaic."""
        from codetta.core.subsonic import make_id

        out, seen = [], set()
        for p in m.paths:
            song = cat.songs.get(make_id("s", p))
            if song and song.album_id not in seen and song.track.get("art"):
                seen.add(song.album_id)
                out.append((p, str(song.track["art"].get("hash") or "")))
                if len(out) == mixcovers.TILES:
                    break
        return out

    def mix_cover_key(m, cat, lang: str = "en") -> str:
        text = mixcovers.lines(m.id, m.name, m.subject, lang)
        return mixcovers.cover_key(m.id, m.family, m.subject, text, [h for _p, h in mix_art(m, cat)])

    def mix_cover(m, cat, size: int | None, lang: str = "en") -> bytes:
        """A mix's cover (core/mixcovers.py), drawn once and kept until the mix looks different."""
        text = mixcovers.lines(m.id, m.name, m.subject, lang)
        art = mix_art(m, cat)
        key = mixcovers.cover_key(m.id, m.family, m.subject, text, [h for _p, h in art])

        def draw() -> bytes:
            images = []
            for p, _h in art:
                try:
                    found = shared.engine.read_artwork(library.resolve(p))
                except Exception:  # noqa: BLE001 - a file that went away: one cover fewer
                    continue
                if found is not None:
                    images.append(found.data)
                else:  # a cover.jpg in the folder instead
                    data, _ = shared.folder_cover(p)
                    if data is not None:
                        images.append(data)
            return mixcovers.render(m.id, m.family, m.subject, text, images)

        return cover_store.get(key, size, draw)

    cover_langs = ["en", *sorted(p.stem for p in (Path(__file__).parent.parent / "static" / "i18n").glob("*.json"))]

    def prewarm_covers(mixes, cat) -> None:
        """Draw the new day's mix covers in the background, as soon as the mixes are made: Home asks for
        them all at once, and drawn on demand they queued behind each other (several seconds each on
        the first visit of the day)."""
        def run() -> None:
            # Home's cards first (in English, then the translations), the mixes' own pages after.
            for size in (300, 600):
                for lang in cover_langs:
                    for m in mixes:
                        try:
                            mix_cover(m, cat, size, lang)
                        except Exception:  # noqa: BLE001 - drawn on demand instead, as before
                            continue
        threading.Thread(target=run, name="mix-covers", daemon=True).start()

    def mix_summary(m, cat) -> dict:
        out = {"id": m.id, "family": m.family, "name": m.name, "subject": m.subject, "description": m.description,
               "note": m.note or m.description, "updated": mixes_mod.UPDATED.get(m.updated, ""), "count": len(m.paths),
               "cover": mix_cover_key(m, cat), "shared": list_shared(m.id)}
        # The iPhone app's Home draws the first one itself: its name in two parts, its colour, its covers.
        colour = mixcovers.palette(m.id, m.family, m.subject)[0]
        out |= {"lines": list(mixcovers.lines(m.id, m.name, m.subject)), "colour": "#%02x%02x%02x" % colour,
                "ink": "dark" if sum(c * w for c, w in zip(colour, (0.299, 0.587, 0.114))) > 140 else "light",
                "art": [{"path": p, "hash": v} for p, v in mix_art(m, cat)[:4]]}
        if m.family == "custom":  # what it's made of, so the page can say it in the listener's language
            out["recipe"] = next((r.dump() for r in recipes() if f"custom-{r.slot}" == m.id), None)
        else:  # Recreate: what this mix can change, and what's chosen now
            saved = (listening.pref("mix_tweaks", {}) or {}).get(m.id) or {}
            out["recreate"] = {"fresh": m.family in mixes_mod.CAN_FRESH, "favour": m.family in mixes_mod.CAN_FAVOUR,
                               "lean": m.family in mixes_mod.CAN_LEAN, "length": saved.get("length"),
                               "settings_length": mix_settings()["length"],  # what "As in Settings" means now
                               "chosen_favour": saved.get("favour", "standard"), "chosen_lean": saved.get("lean", "recent"),
                               "keep": saved.get("keep", "always"), "changed": bool(saved)}
        return out

    def mixes_for_page() -> list[dict]:
        try:
            cat = shared.music_catalog.get()
        except Exception:  # noqa: BLE001
            return []
        return [mix_summary(m, cat) for m in current_mixes()]

    def make_mix_room() -> bool:
        """Whether Home offers Make a mix: mixes are on, theirs aren't switched off, and a slot is free."""
        cfg = mix_settings()
        return cfg["on"] and "custom" not in cfg["off"] and len(recipes()) < mixes_mod.CUSTOM_SLOTS

    list_shared = shared.later("list_shared")
    shared_cards = shared.later("shared_cards")  # routes/sharing.py: playlists the others here share
    wrapped_teaser = shared.later("wrapped_teaser")  # routes/stats.py: Codetta Wrapped, while it's open

    def mix_by_id(mix_id: str):
        return next((m for m in current_mixes() if m.id == mix_id), None)

    shared.share(mixes=current_mixes, mix_by_id=mix_by_id, mix_settings=mix_settings, mix_cover=mix_cover, mix_cover_key=mix_cover_key)

    def today() -> str:
        return mixes_mod.day_key(time.time(), clock(mix_settings()))

    def own_mix(mix_id: str):
        m = mix_by_id(mix_id) if len(mix_id) <= 40 else None
        if m is None or m.family == "custom":
            raise HTTPException(404, "No such mix today")
        return m

    @app.post("/api/mixes/{mix_id}/fresh")
    def fresh_picks(mix_id: str) -> dict:
        """Draw this mix again today (its random part: which of your songs, in what order); tomorrow it
        goes back to the daily draw."""
        m = own_mix(mix_id)
        if m.family not in mixes_mod.CAN_FRESH:
            raise HTTPException(422, "This mix is a ranking, so a new draw would give the same songs.")
        all_ = dict(listening.pref("mix_tweaks", {}) or {})
        d, day = dict(all_.get(mix_id) or {}), today()
        d["spin"] = (int(d.get("spin") or 0) if d.get("spin_day") == day else 0) + 1
        d["spin_day"] = day
        all_[mix_id] = d
        listening.set_pref("mix_tweaks", all_)
        return mix_summary(own_mix(mix_id), shared.music_catalog.get())

    @app.put("/api/mixes/{mix_id}/recreate")
    def recreate_mix(mix_id: str, body: MixRecreateIn) -> dict:
        """This mix's own length and leanings, from now on or just for today."""
        own_mix(mix_id)
        all_ = dict(listening.pref("mix_tweaks", {}) or {})
        d = {k: v for k, v in (all_.get(mix_id) or {}).items() if k in ("spin", "spin_day")}  # fresh picks carry on
        if body.length:
            ln = mixes_mod.Length.read(body.length)
            d["length"] = {"minutes": ln.minutes} if ln.minutes else {"songs": ln.songs}
        if body.favour in mixes_mod.FAVOUR_BONUS and body.favour != "standard":
            d["favour"] = body.favour
        if body.lean in mixes_mod.LEANS and body.lean != "recent":
            d["lean"] = body.lean
        if body.keep == "today":
            d["keep"], d["day"] = "today", today()
        all_[mix_id] = d
        listening.set_pref("mix_tweaks", all_)
        return mix_summary(own_mix(mix_id), shared.music_catalog.get())

    @app.delete("/api/mixes/{mix_id}/recreate")
    def reset_mix(mix_id: str) -> dict:
        """Back to how Codetta makes it (the length in Settings, the daily draw)."""
        all_ = dict(listening.pref("mix_tweaks", {}) or {})
        all_.pop(mix_id, None)
        listening.set_pref("mix_tweaks", all_)
        return mix_summary(own_mix(mix_id), shared.music_catalog.get())

    @app.get("/api/mixes/{mix_id}/cover")
    def get_mix_cover(mix_id: str, size: int = Query(600, ge=16, le=2000), lang: str = Query("en", max_length=10),
                      v: str = Query("", max_length=40)) -> Response:
        """A mix's cover. ``v`` is the cover's key from the overview: it changes when the cover does, so
        the browser can keep each one."""
        m = mix_by_id(mix_id) if len(mix_id) <= 40 else None
        if m is None:
            raise HTTPException(404, "No such mix today")
        data = mix_cover(m, shared.music_catalog.get(), size, lang if lang.isalpha() else "en")
        return Response(data, media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=604800, immutable" if v else "private, no-cache"})

    # ---- Search as you type (core/suggest.py): the library only, never a service online -----------------

    suggest_cache = PerView({"cat": None, "s": None, "building": None, "hidden": 0})
    suggest_lock = threading.Lock()

    def suggester():
        """Built once per catalogue. After the library changes, the new one is built in the background
        (a few seconds on a very big library) while the previous one keeps answering."""
        from codetta.core.artists import top_folders
        from codetta.core.suggest import Suggester
        hides = shared.hidden.version
        cat = shared.music_catalog.get()
        with suggest_lock:
            if suggest_cache["hidden"] != hides:  # something was hidden from listeners, or shown again: never answer from before that
                suggest_cache.update(cat=None, s=None, building=None, hidden=hides)
            if suggest_cache["cat"] is cat.key or suggest_cache["building"] is cat.key:
                return suggest_cache["s"] or Suggester(cat, top_folders(settings.music_dir))
            if suggest_cache["s"] is not None:
                suggest_cache["building"] = cat.key
                mine = suggest_cache.own()  # the thread has nobody to answer

                def build() -> None:
                    built = Suggester(cat, top_folders(settings.music_dir))
                    with suggest_lock:
                        if mine["hidden"] == hides:
                            mine.update(s=built, cat=cat.key, building=None)
                threading.Thread(target=build, name="search-suggest", daemon=True).start()
                return suggest_cache["s"]
        built = Suggester(cat, top_folders(settings.music_dir))  # the first time: nothing to answer with yet
        with suggest_lock:
            if suggest_cache["hidden"] == hides:
                suggest_cache.update(s=built, cat=cat.key)
        return built

    @app.get("/api/search/suggest")
    def search_suggest(q: str = Query(..., max_length=200),
                       full: bool = Query(False, description="Every match of each kind, for the search page")) -> dict:
        """What the search box shows while you type: the best artist, album, song or genre match (``top``),
        a few of each, and your playlists and today's mixes whose names match. Ranked by how well the name
        fits, with a nudge for what this person plays most. ``full``: long lists of each kind and how many
        there are (``counts``), for the search page's categories."""
        from codetta.core.suggest import match, norm
        shared.require_library()
        try:
            s = suggester()
        except Exception:  # noqa: BLE001 - no catalogue yet (still reading the library)
            return {"top": None, "artists": [], "albums": [], "songs": [], "genres": [], "playlists": [], "mixes": [],
                    **({"counts": {}} if full else {})}
        plays = {p: m.plays for p, m in listening.marks().get("s", {}).items()}
        out = s.suggest(q, plays, {"artist": 100, "album": 100, "genre": 100} if full else None)
        if not full:
            out.pop("counts")
        some = 100 if full else 3
        cat = shared.music_catalog.get()
        from codetta.core.subsonic import make_id
        for song in [*out["songs"], *([out["top"]] if out["top"] and out["top"]["kind"] == "song" else [])]:
            found = cat.songs.get(make_id("s", song["path"]))  # what the page needs to play it
            song["track"] = found.track if found else None
        nq = norm(q)
        lists = [(match(nq, norm(pl.name)), pl) for pl in listening.playlists()]
        out["playlists"] = [{"id": pl.id, "name": pl.name, "count": len(pl.paths)}
                            for m, pl in sorted(lists, key=lambda x: -x[0]) if m >= 0.45][:some]
        mixes = [(max(match(nq, norm(m.name)), match(nq, norm(m.subject))), m) for m in current_mixes(build=False)]
        out["mixes"] = [{"id": m.id, "name": m.name, "subject": m.subject, "cover": mix_cover_key(m, cat)}
                        for sc, m in sorted(mixes, key=lambda x: -x[0]) if sc >= 0.45][:some]
        return out

    @app.get("/api/mixes/settings")
    def get_mix_settings() -> dict:
        return {**mix_settings(), "families": list(mixes_mod.FAMILIES)}

    @app.put("/api/mixes/settings")
    def put_mix_settings(body: MixesIn) -> dict:
        d = {**(listening.pref("mixes", {}) or {})}
        if body.on is not None:
            d["on"] = body.on
        if body.apps is not None:
            d["apps"] = body.apps
        if body.off is not None:
            d["off"] = [f for f in dict.fromkeys(body.off) if f in mixes_mod.FAMILIES]
            d["seen"] = list(mixes_mod.FAMILIES)  # every mix there is now was on the list they chose from
        if body.tz is not None:
            d["tz"] = body.tz
        if body.zone is not None:
            d["zone"] = body.zone if body.zone and str(mixes_mod.zone(body.zone)) == body.zone else ""
        if body.length is not None:
            ln = body.length
            d["length"] = {"minutes": ln.minutes} if ln.minutes else {"songs": ln.songs or mixes_mod.SIZE}
        listening.set_pref("mixes", d)
        return {**mix_settings(), "families": list(mixes_mod.FAMILIES)}

    # ---- Make a mix: up to three of each person's own -------------------------------------------------

    def recipe_of(body: CustomMixIn, slot: int):
        r = mixes_mod.Recipe.read({**body.model_dump(), "slot": slot})
        r.artist_names = r.artist_names[:len(r.artists)]
        return r

    @app.get("/api/mixes/custom")
    def get_custom_mixes() -> dict:
        return {"recipes": [r.dump() for r in recipes()], "slots": mixes_mod.CUSTOM_SLOTS}

    @app.get("/api/mixes/options")
    def mix_options(q: str = Query("", max_length=200)) -> dict:
        """What Make a mix can choose from in this library: decades, genres (one per spelling), how many
        songs have a tempo, and artists matching ``q``."""
        from codetta.core.genres import genre_key
        from codetta.core.subsonic import sfold
        shared.require_library()
        cat = shared.music_catalog.get()
        songs = mix_songs(cat)
        if q.strip():
            want = sfold(q)
            counts: Counter = Counter()
            for s in songs:
                counts.update(s.artist_keys or (s.artist_key,))
            hits = [(a.name, a.id) for a in cat.artists.values() if want in sfold(a.name) and counts.get(a.id)]
            hits.sort(key=lambda x: (not sfold(x[0]).startswith(want), -counts[x[1]], sfold(x[0])))
            return {"artists": [{"id": i, "name": n, "count": counts[i]} for n, i in hits[:12]]}
        decades = Counter(s.year // 10 * 10 for s in songs if s.year)
        spelled: dict[str, Counter] = {}
        for s in songs:
            for g in dict.fromkeys(s.genres):
                if (k := genre_key(g)):
                    spelled.setdefault(k, Counter())[g] += 1
        genres = sorted(({"name": c.most_common(1)[0][0], "count": sum(c.values())} for c in spelled.values()),
                        key=lambda g: (-g["count"], sfold(g["name"])))
        return {"total": len(songs), "decades": [[d, n] for d, n in sorted(decades.items())], "genres": genres[:500],
                "bpm": sum(1 for s in songs if s.bpm), "slots": mixes_mod.CUSTOM_SLOTS}

    def mix_marks() -> dict:
        """What the mixes know about each song: favourite or not, and its plays and last play from the
        whole history too, so plays brought in from Last.fm or ListenBrainz count (the songs' own
        counts, which music apps see, leave those out). The higher of the two, never both added up."""
        own = listening.marks().get("s", {})
        out = {p: mixes_mod.Mark(m.plays, m.starred, m.last_played, m.rating) for p, m in own.items()}
        for p, (n, last) in listening.play_totals().items():
            m = out.get(p)
            out[p] = mixes_mod.Mark(max(n, m.plays if m else 0), m.starred if m else None,
                                    max(last, (m.last_played or 0) if m else 0) or None, m.rating if m else None)
        return out

    @app.post("/api/mixes/preview")
    def preview_custom_mix(body: CustomMixIn) -> dict:
        """The mix these choices make today, before it's saved: how many songs match, and the first 100."""
        shared.require_library()
        from codetta.core.subsonic import make_id
        cat = shared.music_catalog.get()
        songs = mix_songs(cat)
        marks = mix_marks()
        recipe = recipe_of(body, body.slot or 1)
        m = mixes_mod.custom_mix(recipe, songs, marks, time.time(), clock(mix_settings()))
        secs = {s.path: s.secs for s in songs}
        tracks = [song_out(cat.songs[make_id("s", p)]) for p in m.paths[:100] if make_id("s", p) in cat.songs]
        return {"matches": len(mixes_mod.matches(recipe, songs)), "count": len(m.paths), "secs": round(sum(secs.get(p, 0) for p in m.paths)),
                "name": m.name, "tracks": tracks, "plays": {p: marks[p].plays for p in m.paths[:100] if p in marks},
                "starred": [p for p in m.paths[:100] if p in marks and marks[p].starred]}

    @app.put("/api/mixes/custom/{slot}")
    def put_custom_mix(slot: int, body: CustomMixIn) -> dict:
        if not 1 <= slot <= mixes_mod.CUSTOM_SLOTS:
            raise HTTPException(404, f"There are {mixes_mod.CUSTOM_SLOTS} places for mixes of your own")
        kept = [r for r in recipes() if r.slot != slot] + [recipe_of(body, slot)]
        listening.set_pref("custom_mixes", [r.dump() for r in sorted(kept, key=lambda r: r.slot)])
        return get_custom_mixes()

    @app.put("/api/mixes/custom/{slot}/on")
    def switch_custom_mix(slot: int, on: bool = Query(...)) -> dict:
        """Settings → Mixes: one of your own on or off, kept either way."""
        kept = recipes()
        for r in kept:
            if r.slot == slot:
                r.on = on
        listening.set_pref("custom_mixes", [r.dump() for r in kept])
        return get_custom_mixes()

    @app.delete("/api/mixes/custom/{slot}")
    def delete_custom_mix(slot: int) -> dict:
        listening.set_pref("custom_mixes", [r.dump() for r in recipes() if r.slot != slot])
        return get_custom_mixes()

    @app.get("/api/yours")
    def yours(view: str = Query("", max_length=20), id: int = Query(0, ge=0),
              genre: str = Query("", max_length=300), album: str = Query("", max_length=2000),
              sort: Literal["artist", "title", "added", "released", "played", "rated"] = "artist", turned: bool = False) -> dict:
        """Your music: the overview (counts and playlists), or one list as tracks: "starred",
        "most" (played), "recent" (played), "playlist" (``id``), "genres", one "genre" (``genre``),
        or one "album" (``album``, its ID): its songs in order, with audio quality badges.
        "albums" and "songs", and a genre's albums, come sorted by ``sort`` (``turned``: the other way round)."""
        shared.require_library()
        songs = listening.marks().get("s", {})

        def counts() -> dict[str, int]:
            return {p: m.plays for p, m in songs.items() if m.plays}

        def genres_with_plays(lib: dict, covers: int = 4) -> list[dict]:
            """Every genre with how often its songs were played (for sorting by Most played)."""
            return [{**g, "covers": g["covers"][:covers],
                     "plays": sum(songs[s.path].plays for s in lib["genre_songs"][g["key"]] if s.path in songs)}
                    for g in lib["genres"]]

        def families_with_plays(lib: dict, covers: int = 4) -> list[dict]:
            """The genre families (core/genretree.py), with their plays, the same way."""
            return [{**f, "covers": f["covers"][:covers],
                     "plays": sum(songs[s.path].plays for s in lib["family_songs"][f["key"]] if s.path in songs)}
                    for f in lib["families"]]

        def genre_albums(albums: list[dict]) -> list[dict]:
            """A genre's albums, in the order picked on its page (its songs stay as they are)."""
            rated = {k: m.rating for k, m in listening.marks().get("a", {}).items() if m.rating} if sort == "rated" else {}
            return sort_albums(albums, sort, turned, shared.music_catalog.get(), counts(), rated) if albums else []

        def family_tree(lib: dict, family: str, focus: str = "") -> dict | None:
            """The family as a tree (core/genretree.py), a few covers beside each genre: different ones where it can."""
            from codetta.core import genretree
            root = genretree.tree(family, [g for g in lib["genres"] if g["family"] == family], focus)
            used: set[str] = set()

            def slim(n: dict) -> dict:
                every = [c for c in (*(n.get("covers") or []), *(a["cover"] for a in lib["genre_albums"].get(n["key"], []))) if c]
                fresh = list({c["path"]: c for c in every if (c.get("hash") or c["path"]) not in used}.values())[:3] or every[:1]
                used.update(c.get("hash") or c["path"] for c in fresh)
                return {"name": n["name"], "songs": n.get("songs", 0), "covers": fresh,
                        **{k: True for k in ("via", "here", "root") if n.get(k)}, "kids": [slim(k) for k in n["kids"]]}
            return {**slim(root), "rest": root["rest"]} if root else None

        if view == "album":
            return album_page(album, songs)
        if view == "artist":
            return artist_page(album, songs)
        if view == "mix":
            m = mix_by_id(album)
            if m is None:
                raise HTTPException(404, "That mix isn't there today")
            cat = shared.music_catalog.get()
            from codetta.core.subsonic import make_id
            have = [i for p in m.paths if (i := make_id("s", p)) in cat.songs]
            # A smart playlist can hold tens of thousands: the page gets the first SONGS_MAX (music apps get them all).
            tracks = [song_out(cat.songs[i]) for i in have[:SONGS_MAX]]
            return {**mix_summary(m, cat), "tracks": tracks,
                    "total": len(have), "plays": {t["path"]: songs[t["path"]].plays for t in tracks if t["path"] in songs},
                    "starred": [t["path"] for t in tracks if t["path"] in songs and songs[t["path"]].starred]}
        if view == "family":  # a genre family (core/genretree.py): every song of its genres, its genres as chips
            from codetta.core.genres import genre_key
            lib = library_now()
            key = genre_key(genre)
            fam = next((f for f in lib["families"] if f["key"] == key), None)
            if fam is None:
                raise HTTPException(404, "No songs in that family of genres any more")
            found = lib["family_songs"][key]
            shown = found[:SONGS_MAX]
            return {"name": fam["name"], "members": fam["members"], "albums": genre_albums(lib["family_albums"][key]),
                    "tree": family_tree(lib, fam["name"]),
                    "tracks": [song_out(s) for s in shown], "total": len(found),
                    "plays": {s.path: songs[s.path].plays for s in shown if s.path in songs},
                    "starred": [s.path for s in shown if s.path in songs and songs[s.path].starred]}
        if view in ("", "albums", "artists", "songs", "genres", "genre"):
            lib = library_now()
            if view == "":
                # Recently added: when files arrived (a tag edit doesn't count). Recently updated: last changed.
                played_songs, played_albums = recently_played(songs)
                return {**summary(), "albums": len(lib["albums"]), "songs": len(lib["songs"]),
                        "played_songs": played_songs, "played_albums": played_albums,
                        "quick": quick_covers(songs, played_songs),
                        # the ones you play most (before you've played any: those with the most songs)
                        "artists": len(everyone := artist_list(counts())), "top_artists": sorted(everyone, key=lambda a: (-a["plays"], -a["songs"]))[:12],
                        "recent_albums": lib["recent_albums"],
                        "recent_songs": lib["recent_songs"],
                        "updated_albums": lib["updated_albums"],
                        "updated_songs": lib["updated_songs"],
                        # every genre (one cover each), so the page can sort them any way and show the first few
                        "genres": len(lib["genres"]), "top_genres": genres_with_plays(lib, covers=1),
                        "top_families": families_with_plays(lib, covers=1),
                        "mixes": mixes_for_page(), "make_mix": make_mix_room(), "shared": shared_cards(),
                        "wrapped": wrapped_teaser()}
            if view == "albums":
                rated = {k: m.rating for k, m in listening.marks().get("a", {}).items() if m.rating}
                albums = sort_albums(lib["albums"], sort, turned, shared.music_catalog.get(), counts(), rated) if lib["albums"] else []
                return {"name": "Albums", "albums": albums, "tracks": [], "ratings": {a["id"]: rated[a["id"]] for a in albums if a["id"] in rated}}
            if view == "artists":
                found = artist_list(counts())
                if sort in ("played", "added"):
                    found = _in_order(found, lambda a: a["plays" if sort == "played" else "added"] or None, not turned)
                elif turned:
                    found.reverse()
                return {"name": "Artists", "artists": found, "tracks": []}
            if view == "genres":
                return {"name": "Genres", "genres": genres_with_plays(lib), "families": families_with_plays(lib), "tracks": [],
                        "trees": {f["name"]: (family_tree(lib, f["name"]) or {"kids": []})["kids"] for f in lib["families"]}}
            if view == "genre":
                from codetta.core.genres import genre_key
                key = genre_key(genre)
                match = next((g for g in lib["genres"] if g["key"] == key), None)
                if match is None:
                    raise HTTPException(404, "No songs have that genre any more")
                found = lib["genre_songs"][key]
                shown = found[:SONGS_MAX]
                return {"name": match["name"], "spellings": match["spellings"], "part_of": match.get("family"),
                        "albums": genre_albums(lib["genre_albums"][key]),
                        "tree": family_tree(lib, match["family"], key) if match.get("family") else None, "tracks": [song_out(s) for s in shown],
                        "total": len(found), "plays": {s.path: songs[s.path].plays for s in shown if s.path in songs},
                        "starred": [s.path for s in shown if s.path in songs and songs[s.path].starred]}
            shown = sort_songs(lib["songs"], sort, turned, shared.music_catalog.get(), counts(), {p: m.rating for p, m in songs.items() if m.rating})[:SONGS_MAX] if lib["songs"] else []
            return {"name": "Songs", "tracks": [song_out(s) for s in shown], "total": len(lib["songs"]),
                    "plays": {s.path: songs[s.path].plays for s in shown if s.path in songs},
                    "starred": [s.path for s in shown if s.path in songs and songs[s.path].starred]}
        extra = {}
        if view == "starred":
            paths = [p for p, m in sorted(songs.items(), key=lambda kv: -(kv[1].starred or 0)) if m.starred]
            name = "Favourites"
            extra = {"albums": favourite_albums(), "artists": favourite_artists()}
        elif view == "most":
            paths = [p for p, m in sorted(songs.items(), key=lambda kv: (-kv[1].plays, -(kv[1].last_played or 0))) if m.plays][:LIST_SIZE]
            name = "Most played"
        elif view == "recent":
            paths = [p for p, m in sorted(songs.items(), key=lambda kv: -(kv[1].last_played or 0)) if m.last_played][:LIST_SIZE]
            name = "Recently played"
        elif view == "playlist":
            pl = listening.playlist(id)
            if pl is None:
                raise HTTPException(404, "That playlist is gone")
            paths, name = pl.paths, pl.name
            extra = {"comment": pl.comment, "changed": pl.changed, "cover": playlist_cover_key(pl), "own_cover": pl.id in listening.playlist_cover_keys(),
                     "shared": list_shared(str(pl.id))}
        else:
            raise HTTPException(404, "Nothing here")
        paths = existing(paths)
        plays = {p: songs[p].plays for p in paths if p in songs}
        starred = [p for p in paths if p in songs and songs[p].starred]
        return {"name": name, "tracks": [t.model_dump() for t in shared.tracks_out(paths)], "plays": plays, "starred": starred, **extra}

    def singers(tags: dict) -> list[str]:
        """A song's artists, one by one where the file lists them so."""
        return list(dict.fromkeys(n for n in tags.get("artists") or tags.get("artist") or [] if n))

    def credited() -> tuple[dict, dict]:
        """(Everyone the library credits, its songs by path), worked out once per catalogue."""
        from codetta.core import songcredits
        from codetta.core.subsonic import sfold

        try:
            cat = shared.music_catalog.get()
        except Exception:  # noqa: BLE001 - no catalogue yet: nobody to show
            return {}, {}
        if memo.get("credits_for") is not cat.key:
            memo["credits"] = (songcredits.build(library_now()["songs"]), {s.path: s for s in cat.songs.values()})
            memo["sung"] = Counter(k for s in cat.songs.values() for k in {sfold(n) for n in singers(s.track.get("tags") or {})})
            memo["credits_for"] = cat.key
        return memo["credits"]

    def artist_named(name: str) -> str | None:
        """The ID of this artist's page in Home, when they have one."""
        from codetta.core.subsonic import artist_id

        return aid if (aid := artist_id(name)) in artist_pages() else None

    @app.get("/api/yours/credits")
    def song_credits(path: str = Query(..., max_length=MAX_PATH_CHARS, description="A song, relative to the music folder")) -> dict:
        """The cards under the player: who made this song (with how many songs here each of them made), other
        songs by them, and the artist. From the files' own tags: nothing is asked online."""
        from codetta.core import songcredits
        from codetta.core.subsonic import sfold

        shared.require_library()
        index, by_path = credited()
        song = by_path.get(path)
        if song is None:
            return {"people": [], "more": [], "artist": None, "artists": [], "facts": {}}
        tags = song.track.get("tags") or {}
        people = [{"name": name, "roles": roles, "songs": len(index[key].songs) if key in index else 1, "page": artist_named(name)}
                  for key, (name, roles) in songcredits.people_of(tags).items()]
        artist = next(({"id": aid, "name": n} for n in [*(tags.get("artists") or []), *(tags.get("artist") or [])] if (aid := artist_named(n))), None)
        artists = [{"name": n, "songs": memo["sung"].get(sfold(n), 1), "page": artist_named(n)} for n in singers(tags)]
        return {"people": people, "artist": artist, "artists": artists, "facts": songcredits.facts(tags),
                "more": [{"name": m["name"], "role": m["role"], "track": song_out(by_path[m["path"]])} for m in songcredits.more_from(song, index, by_path)]}

    @app.get("/api/yours/sounds")
    def song_sounds(path: str = Query(..., max_length=MAX_PATH_CHARS, description="A song, relative to the music folder")) -> dict:
        """How a song sounds, and songs of yours that sound alike, from your own AudioMuse-AI ({} without it)."""
        shared.require_library()
        by_path = credited()[1]
        song = by_path.get(path)
        if song is None or not shared.audiomuse.ready:
            return {}
        tags = song.track.get("tags") or {}
        title, artist = ((tags.get(k) or [""])[0] for k in ("title", "artist"))
        try:
            return {**shared.audiomuse.sound(title, artist),
                    "similar": [song_out(by_path[p]) for p in shared.autoplay.sounds_like(title, artist) if p in by_path and p != path][:5]}
        except AudioMuseError:
            return {}  # it's down: the rest of the page doesn't need it

    @app.get("/api/yours/credits/person")
    def person_credits(name: str = Query(..., max_length=300)) -> dict:
        """Every song in the library that credits this person, with what they did on it (at most 500)."""
        from codetta.core.subsonic import sfold

        shared.require_library()
        index, by_path = credited()
        person = index.get(sfold(name))
        if person is None:
            raise HTTPException(404, "Nobody by that name in your songs' credits")
        return {"name": person.name, "page": artist_named(person.name), "total": len(person.songs),
                "songs": [{"track": song_out(by_path[p]), "roles": r} for p, r in list(person.songs.items())[:500]]}

    @app.get("/api/yours/artist-of")
    def artist_of_folder(path: str = Query(..., max_length=MAX_PATH_CHARS, description="An artist's folder, relative to the music folder")) -> dict:
        """The artist page in Home for an artist's folder in the Library: the one the folder is named after,
        or the album artist of most songs in it (``id`` is null when Home has no page for them)."""
        from codetta.core.subsonic import artist_id

        shared.require_library()
        here, pages = path.strip("/"), artist_pages()
        albums = shared.music_catalog.get().albums if pages else {}
        inside = Counter(a for s in library_now()["songs"] if here and s.path.startswith(here + "/") and s.album_id in albums
                         for a in albums[s.album_id].artist_ids)
        named = artist_id(here.rsplit("/", 1)[-1])
        ids = [named] if named in inside else [a for a, _n in inside.most_common(1)]
        return {"id": next((a for a in ids if a in pages), None)}

    @app.get("/api/yours/album-of")
    def album_of_folder(path: str = Query("", max_length=MAX_PATH_CHARS, description="A folder, relative to the music folder"),
                        song: str = Query("", max_length=MAX_PATH_CHARS, description="Or one song: the album it's on")) -> dict:
        """The album page in Your music for a folder in the Library: the album most of the folder's
        songs are on (``id`` is null for a folder that isn't a tagged album). Or for one ``song``."""
        shared.require_library()
        if song:
            return {"id": next((s.album_id for s in library_now()["songs"] if s.path == song), None)}
        here = path.strip("/")
        direct = albums_by_folder().get(here)
        if direct and len(direct) == 1:
            return {"id": direct[0]}
        lib = library_now()
        known = {a["id"] for a in lib["albums"]}
        counts = Counter(s.album_id for s in lib["songs"] if s.path.rsplit("/", 1)[0] == here and s.album_id in known)
        if not counts:  # an album in disc folders: its songs are one level down
            counts = Counter(s.album_id for s in lib["songs"] if s.path.startswith(here + "/") and s.album_id in known) if here else Counter()
        if counts:
            return {"id": counts.most_common(1)[0][0]}
        # Not in Home: say which tags keep it out, so the Library page can tell you what to add.
        missing: list[str] = []
        if here:
            try:
                cat = shared.music_catalog.get()
            except Exception:  # noqa: BLE001 - no catalogue yet
                cat = None
            mine = [s for s in (cat.songs.values() if cat else ()) if s.path.rsplit("/", 1)[0] == here]
            for key in ("title", "artist"):
                if any(not "".join((s.track.get("tags") or {}).get(key) or []).strip() for s in mine):
                    missing.append(key)
        return {"id": None, **({"missing": missing} if missing else {})}

    @app.get("/api/yours/starred")
    def starred_paths(paths: list[str] = Query(default=[], max_length=2000)) -> dict:
        """Which of these songs are favourites (for the heart on a folder's rows)."""
        songs = listening.marks().get("s", {})
        return {"starred": [p for p in paths if p in songs and songs[p].starred]}

    @app.post("/api/yours/star")
    def star(body: StarIn) -> dict:
        """Add songs to (or take them out of) your favourites: the same stars music apps show."""
        listening.star("s", checked(body.paths), body.on)
        return summary()

    @app.get("/api/yours/rating")
    def get_rating(path: str = Query(..., max_length=MAX_PATH_CHARS)) -> dict:
        """This person's own rating of a song: 1 to 5 stars, 0 for none."""
        m = listening.marks().get("s", {}).get(checked([path])[0])
        return {"rating": (m.rating or 0) if m else 0}

    @app.put("/api/yours/rating")
    def put_rating(body: RatingIn) -> dict:
        """Rate a song (``path``) or an album (``album``, its ID in Home) 1 to 5 stars, or 0 to take the
        rating away: the same ratings music apps show. Theirs alone, like everything here."""
        if bool(body.path) == bool(body.album):
            raise HTTPException(422, "Rate a song or an album.")
        if body.path:
            listening.rate("s", checked([body.path])[0], body.rating)
        else:
            shared.require_library()
            if not any(a["id"] == body.album for a in library_now()["albums"]):
                raise HTTPException(404, "That album isn't in your library any more")
            listening.rate("a", body.album, body.rating)
            return {"rating": body.rating, "household": household(body.album)}
        return {"rating": body.rating}

    @app.post("/api/yours/favourite")
    def favourite(body: FavouriteIn) -> dict:
        """Favourite an artist (by name) or an album (by its folder), or stop: the same stars music apps
        show for artists and albums."""
        from codetta.core.subsonic import artist_id

        if body.kind == "artist":
            name = body.name.strip()
            if not name:
                raise HTTPException(422, "Which artist?")
            listening.star("r", [artist_id(name)], body.on)
        else:
            ids = albums_by_folder().get(body.folder)
            if not ids:
                raise HTTPException(404, "This folder isn't an album Codetta knows yet: its songs need an album title and an album artist")
            listening.star("a", ids, body.on)
        return {"on": body.on, **summary()}

    @app.post("/api/yours/hearts")
    def hearts(body: HeartsIn) -> dict:
        """Which of these artists and songs are favourites, and for each folder that's an album, whether it is."""
        from codetta.core.subsonic import artist_id

        marks = listening.marks()
        artists, albums, songs = marks.get("r", {}), marks.get("a", {}), marks.get("s", {})
        on = lambda m: bool(m and m.starred)  # noqa: E731
        by_folder = albums_by_folder() if body.folders else {}
        return {"artists": [n for n in body.artists if n.strip() and on(artists.get(artist_id(n.strip())))],
                "albums": {f: any(on(albums.get(i)) for i in by_folder[f]) for f in body.folders if f in by_folder},
                "songs": [p for p in body.songs if on(songs.get(p))]}

    apply_per_file = shared.later("apply_per_file")  # routes/activity.py

    @app.post("/api/genres/rename")
    def rename_genre(body: GenreRenameIn) -> dict:
        """Rename a genre on every song in the library that has it, or merge it into a genre that
        already exists. Only that genre changes in each song's tag. ``dry_run`` (the default) counts
        the songs; otherwise it writes, as one undoable Activity entry."""
        from codetta.core.genres import check_name, genre_key, rename_in
        from codetta.core.subsonic import _split

        shared.require_library()
        try:
            new = check_name(body.new_name)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        old = body.name.strip()
        if not shared.lib_index.status().ready:
            raise HTTPException(409, "Codetta is still reading your library. Try again in a moment.")
        same = genre_key(old) == genre_key(new)  # the same genre, one spelling for all of it
        new_key = genre_key(new)
        plan, examples, others = {}, [], 0
        for path, track in shared.lib_index.iter_tracks(include_folder_art=False):
            values = (track.get("tags") or {}).get("genre") or []
            values = values if isinstance(values, list) else [values]
            renamed = rename_in(values, old, new)
            if renamed is not None and renamed != values:
                plan[path] = {"genre": renamed or None}
                if len(examples) < 5:
                    examples.append({"path": path, "old": "; ".join(values), "new": "; ".join(renamed)})
            if not same and new_key in {genre_key(g) for g in _split(values)}:
                others += 1
        if not plan and not same:
            raise HTTPException(404, "No songs have that genre any more.")
        out = {"name": new, "songs": len(plan), "merging": others, "examples": examples}
        if body.dry_run or not plan:
            return out
        # The index counted; the files themselves decide (one may have changed outside Codetta since).
        from codetta.core.engine import MetadataError
        from codetta.core.library import LibraryPathError as _PathError
        for path in list(plan):
            try:
                values = shared.engine.load_metadata(library.resolve(path)).tags.get("genre") or []
            except (MetadataError, _PathError, OSError):
                continue  # apply_per_file reports it
            renamed = rename_in(values, old, new)
            if renamed is None or renamed == values:
                del plan[path]
            else:
                plan[path] = {"genre": renamed or None}
        if not plan:
            return {**out, "songs": 0, "changed": 0, "failed": 0, "errors": []}
        what = (f"Genre “{new}” spelled one way" if same and old == new
                else f"Merged genre “{old}” into “{new}”" if others else f"Renamed genre “{old}” to “{new}”")
        done, failed = apply_per_file(plan, f"{what}: {len(plan)} song{'s' if len(plan) != 1 else ''}")
        return {**out, "changed": len(done), "failed": len(failed), "errors": failed[:20]}

    # The sidebar's mixes and playlists: this person's own order, and which ones they play. A list is
    # named as in routes/sharing.py: a playlist's number, or a mix's (or smart playlist's) ID.
    @app.put("/api/yours/lists")
    def order_lists(body: ListOrderIn) -> dict:
        """The order they dragged them into ([]: back to the usual one), and the folders they made. A folder has
        a place in the order by its ID; a list is in one folder at most."""
        if body.folders is not None:
            taken: set[str] = set()
            folders = []
            for f in {f.id: f for f in body.folders}.values():
                inside = [k for k in dict.fromkeys(f.lists) if k not in taken and not k.startswith("folder-")]
                taken.update(inside)
                folders.append({"id": f.id, "name": f.name.strip() or "New folder", "lists": inside})
            listening.set_pref("list_folders", folders)
        listening.set_pref("list_order", list(dict.fromkeys(body.order)))
        return {"order": listening.pref("list_order", []), "folders": listening.pref("list_folders", []) or []}

    def lists_to_export(keys: list[str]) -> list[tuple[str, str, list[str]]]:
        """(folder, name, songs) for these playlists, mixes and folders; for none, everything in its folders."""
        folders = listening.pref("list_folders", []) or []
        by_id = {f["id"]: f for f in folders}
        out, inside = [], {k: f["name"] for f in folders for k in f["lists"]}
        if not keys:
            every = [str(p.id) for p in listening.playlists()]
            place = {k: i for i, k in enumerate(listening.pref("list_order", []) or [])}
            keys = [f["id"] for f in folders] + sorted((k for k in every if k not in inside), key=lambda k: place.get(k, len(place)))
        for key in dict.fromkeys(keys):
            for k in by_id[key]["lists"] if key in by_id else [key]:
                pl = listening.playlist(int(k)) if k.isdigit() and len(k) < 10 else mix_by_id(k)
                if pl is not None:
                    out.append((inside.get(k, ""), pl.name, existing(pl.paths)))
        return out

    @app.get("/api/yours/lists/export")
    def export_lists(format: Literal["txt", "csv", "m3u"] = "txt",
                     keys: str = Query("", max_length=8000, pattern=r"^[A-Za-z0-9_,-]*$")) -> Response:
        """Playlists, mixes and whole folders as a list to read (txt), a spreadsheet (csv), or playlist files
        for other players (m3u: one file, or a .zip with a folder for each folder)."""
        lists = lists_to_export([k for k in keys.split(",") if k])
        if not lists:
            raise HTTPException(404, "There's nothing in it to export yet.")
        stored = shared.lib_index.stored(list(dict.fromkeys(p for *_, paths in lists for p in paths)))
        songs = {p: hit[2] for p, hit in stored.items() if hit}
        one = [k for k in keys.split(",") if k]
        stem = lists[0][1] if len(lists) == 1 else lists[0][0] if len(one) == 1 and lists[0][0] else "Playlists"
        data, ext, kind = listexport.export(format, lists, songs)
        return Response(data, media_type=kind, headers={"Content-Disposition": attachment(f"{safe_name(stem)}.{ext}"), "Cache-Control": "no-store"})

    @app.post("/api/yours/lists/{key}/played")
    def list_played(key: str) -> dict:
        """Codetta's player started this playlist or mix (for sorting by last and most played)."""
        there = listening.playlist(int(key)) if key.isascii() and key.isdigit() and len(key) < 10 else mix_by_id(key) if len(key) <= 40 else None
        if there is None:
            raise HTTPException(404, "That playlist is gone")
        plays = dict(listening.pref("list_plays", {}) or {})
        plays[key] = {"count": int((plays.get(key) or {}).get("count") or 0) + 1, "last": time.time()}
        listening.set_pref("list_plays", plays)
        return {"played": plays}

    @app.post("/api/playlists")
    def new_playlist(body: PlaylistIn) -> dict:
        pid = listening.create_playlist(body.name.strip() or "New playlist", checked(body.paths))
        return {"id": pid, **summary()}

    @app.put("/api/playlists/{pid}")
    def change_playlist(pid: int, body: PlaylistChangeIn) -> dict:
        """Rename, add songs to the end, or take songs out (every copy of them). ``added`` says where the new
        songs are (for Undo, as ``take``), ``already`` how many were left out because they're in it."""
        pl = listening.playlist(pid)
        if pl is None:
            raise HTTPException(404, "That playlist is gone")
        if body.order is not None:
            shown = existing(pl.paths)  # the page never sees songs whose file is gone: they keep their place at the end
            if Counter(body.order) != Counter(shown):
                raise HTTPException(409, "This playlist changed somewhere else (a music app?). Here it is as it is now: try again.")
            missing = Counter(pl.paths) - Counter(shown)
            listening.replace_playlist(pid, body.order + list(missing.elements()), name=body.name)
            return summary()
        if body.take or body.put_back:
            paths, there = list(pl.paths), set(existing(pl.paths))
            seen = [i for i, p in enumerate(paths) if p in there]  # where the songs the page shows really are
            if any(s.at >= len(seen) or paths[seen[s.at]] != s.path for s in body.take):
                raise HTTPException(409, "This playlist changed somewhere else (a music app?). Here it is as it is now: try again.")
            gone = {seen[s.at] for s in body.take}
            paths = [p for i, p in enumerate(paths) if i not in gone]
            checked([s.path for s in body.put_back])
            for s in sorted(body.put_back, key=lambda s: s.at):
                seen = [i for i, p in enumerate(paths) if p in there]
                paths.insert(seen[s.at] if s.at < len(seen) else len(paths), s.path)
                there.add(s.path)
            listening.replace_playlist(pid, paths, name=body.name)
            return summary()
        add, there = checked(body.add), set(pl.paths) - set(body.remove)
        if body.new_only:
            add = [p for p in dict.fromkeys(add) if p not in there]
        listening.update_playlist(pid, name=body.name, comment=body.comment, add=add, remove_paths=body.remove)
        if not body.add:
            return summary()
        start = len(existing([p for p in pl.paths if p in there]))
        return {**summary(), "added": [{"at": start + i, "path": p} for i, p in enumerate(add)], "already": len(set(body.add) & there) if body.new_only else 0}

    @app.get("/api/playlists/{pid}/cover")
    def get_playlist_cover(pid: int, size: int = Query(600, ge=16, le=2000), v: str = Query("", max_length=40)) -> Response:
        """A playlist's cover. ``v`` is its key from the overview: another when it changes, so the browser
        can keep each one."""
        pl = listening.playlist(pid)
        data = playlist_cover(pl, size) if pl else None
        if data is None:
            raise HTTPException(404, "That playlist has no cover")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800, immutable" if v else "private, no-cache"})

    @app.put("/api/playlists/{pid}/cover")
    async def put_playlist_cover(pid: int, request: Request, path: str = Query("", max_length=MAX_PATH_CHARS)) -> dict:
        """A cover of your own: the body is a picture (the page crops and shrinks it first), or ``path``
        names a song whose cover to use."""
        data = await request.body()  # its size is capped by GuardMiddleware

        def save() -> dict:
            if listening.playlist(pid) is None:
                raise HTTPException(404, "That playlist is gone")
            picture = art_bytes(checked([path])[0]) if path else data
            if not picture:
                raise HTTPException(422, "That song has no cover." if path else "Send a picture.")
            try:
                listening.set_playlist_cover(pid, playlistcovers.own(picture))
            except playlistcovers.CoverError as exc:
                raise HTTPException(422, str(exc)) from exc
            return summary()
        return await run_in_threadpool(save)

    @app.delete("/api/playlists/{pid}/cover")
    def delete_playlist_cover(pid: int) -> dict:
        """Without the picture you chose: the one beside its file, or the mosaic of the albums inside."""
        if not listening.set_playlist_cover(pid, None):
            raise HTTPException(404, "That playlist is gone")
        return summary()

    @app.delete("/api/playlists/{pid}")
    def delete_playlist(pid: int) -> dict:
        if not listening.delete_playlist(pid):
            raise HTTPException(404, "That playlist is gone")
        return summary()
