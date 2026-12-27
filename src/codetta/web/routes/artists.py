"""Artists named in a credit (tapping an artist name), artist pictures and pages, and albums like
the one open (in the library, then ones it doesn't have)."""

from __future__ import annotations

import hashlib
import re
import time
from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher

from fastapi import HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from codetta.core.hidden import PerView
from codetta.core.artistart import ArtistArt, picture_folders
from codetta.core.artistinfo import ArtistInfo
from codetta.core.artists import pieces, resolve, top_folders
from codetta.core import playlistcovers
from codetta.core.covers import CoverCache
from codetta.core.engine import MetadataError
from codetta.core.genrenotes import GenreNotes
from codetta.core.health import EDITION_RE
from codetta.core.index import sfold
from codetta.core.library import LibraryPathError
from codetta.core import missing as missing_mod
from codetta.core.musicbrainz import group_summary
from codetta.core.providers import ProviderError
from codetta.core.subsonic import artist_id
from codetta.web.common import MAX_PATH_CHARS, GenreLinesIn, GenreNoteIn, MissingIn

# Best-ofs and the like aren't albums to look for (Deezer lists them as albums).
COMPILATION_RE = re.compile(r"\b(?:best of|greatest hits|the essential|anthology|collection|hits|live (?:at|in|from)|remixe[sd])\b",
                            re.IGNORECASE)
# An album MusicBrainz (or Deezer, iTunes, Discogs, which write a barcode) has identified. Albums
# nothing has identified get no suggestions, bio or similar artists: they'd be guesses from a name.
IDENTIFIED_KEYS = ("musicbrainz_albumid", "musicbrainz_releasegroupid", "barcode")


def identified(tags: dict) -> bool:
    return any(str(v).strip() for k in IDENTIFIED_KEYS for v in tags.get(k) or [])


DISC_RE = re.compile(r"^(?:cd|dis[ck]|side)\s*[\dA-Z]{1,2}\b", re.IGNORECASE)


def register(app, shared) -> None:
    settings = shared.settings
    lib_index = shared.lib_index
    connections = shared.connections
    around: dict = {}  # the catalogue, and picture_folders() worked out from it

    def folders_of(name: str) -> list[str]:
        cat = shared.music_catalog.get()
        hit = around.get("now")
        if hit is None or hit[0] is not cat.key:
            hit = around["now"] = (cat.key, picture_folders(cat))
        return hit[1].get(sfold(name), [])

    art = ArtistArt(settings.music_dir, settings.config_dir / "artist-art", lambda: connections.enabled("deezer"),
                    shared.fetch_catalog or shared.catalog_fetch, shared.download_art, folders_of,
                    own_dir=settings.config_dir / "artist-pictures")
    shared.share(artist_art=art)
    sized = CoverCache(settings.config_dir / "cover-cache")  # shared on disk with every other cover
    info = ArtistInfo(settings.config_dir / "artist-info.json", shared.mb, shared.wiki_fetch,
                      shared.fetch_catalog or shared.catalog_fetch, connections.enabled)
    library, engine = shared.library, shared.engine
    require_library = shared.require_library

    def known(name: str) -> int:
        """In how many folders ``name`` is a whole artist or album-artist value."""
        paths = lib_index.paths_where("artist", name, limit=400) | lib_index.paths_where("albumartist", name, limit=400)
        return len({p.rsplit("/", 1)[0] if "/" in p else "" for p in paths})

    def split_credit(name: str, listed: list[str], ids: list[str], own: Iterable[str] = ()) -> list[dict]:
        """The artists a credit or folder named after several of them holds ("Ali Sethi & Nicolas
        Jaar"), or [] for one artist. The tags say it best: an "album artists (all)" tag naming each
        of them, or several MusicBrainz album-artist IDs; one value there is one artist, a duo
        ("Simon & Garfunkel"), and so is one ID that MusicBrainz names the same (one that names only
        "Ali Sethi" is one of them). Without either, the name is split at the usual separators the
        way an artist credit is, except a folder named after the whole credit (``own``: the folder
        itself) doesn't count as an artist of its own."""
        if not pieces(name)[1:]:
            return []
        folders = top_folders(settings.music_dir)
        if listed:
            return resolve(listed, known, folders) if len(listed) > 1 else []
        if len(ids) == 1:
            called = info.mb_name(ids[0])
            if not called or sfold(called) in {sfold(name), *map(sfold, own)}:
                return []  # the duo's own ID (or nothing to tell it by: leave it whole)
        skip = {sfold(name), *map(sfold, own)}
        found = resolve([name], known, {k: v for k, v in folders.items() if k not in skip})
        return found if len(found) > 1 else []

    def several(name: str, folder: str, credits: list[tuple[list[str], list[str]]]) -> list[dict]:
        """An artist folder's artists when it's named after several (see ``split_credit``).
        ``credits`` come only from files whose album artist is the folder's name (not a stray album)."""
        listed = next((names for names, _ in credits if names), [])
        ids = next((i for _, i in credits if i), [])
        return split_credit(name, listed, ids, own=[folder])

    # ---- Albums like this one: from the library first, then ones it doesn't have --------------------

    def album_tags(folder: str) -> tuple[str, dict]:
        """The album folder (checked) and the tags of its first file the index knows."""
        require_library()
        try:
            rel = library.relative(library.resolve(folder))
            files = library.list_folder(rel).files[:3]
        except (LibraryPathError, OSError, ValueError) as exc:
            raise HTTPException(404, "Not an album folder") from exc
        known_files = lib_index.stored(files)
        for f in files:
            if f in known_files:
                return rel, known_files[f][2].get("tags") or {}
        for f in files:  # just added: the index hasn't read it yet
            try:
                return rel, engine.load_metadata(library.resolve(f)).tags
            except (MetadataError, LibraryPathError, OSError):
                continue
        raise HTTPException(404, "Not an album folder")

    def first(tags: dict, *keys: str) -> str:
        return next((v for k in keys for v in tags.get(k) or [] if v.strip()), "")

    def year_of(tags: dict) -> int | None:
        y = first(tags, "originaldate", "date", "year")[:4]
        return int(y) if y.isdigit() else None

    def album_of(folder: str) -> str:
        """The album a folder is: its parent when it's one of the album's discs ("Album/CD1")."""
        parent, _, name = folder.rpartition("/")
        return parent if parent and DISC_RE.match(name) else folder

    def folders_where(key: str, value: str, limit: int = 3000) -> dict[str, str]:
        """Album folders with a file whose ``key`` is ``value``: folder -> one of its files."""
        out: dict[str, str] = {}
        for p in sorted(lib_index.paths_where(key, value, limit=limit)):
            out.setdefault(album_of(p.rsplit("/", 1)[0] if "/" in p else ""), p)
        out.pop("", None)
        return out

    @app.get("/api/albums/like")
    def albums_like(folder: str = Query(..., max_length=1000)) -> dict:
        """Albums in the library like this one: more by the same artist, then albums by similar
        artists (Deezer connection), then the same genre from about the same time."""
        rel, tags = album_tags(folder)
        rel = album_of(rel)
        artist = first(tags, "albumartist", "artist")
        if not identified(tags):
            return {"artist": artist, "more": [], "like": [], "identified": False, "can": {"similar": connections.enabled("deezer")}}
        genres = [g for g in tags.get("genre") or [] if g.strip()][:3]
        year = year_of(tags)
        picked: dict[str, str] = {rel: ""}  # folder -> why

        def take(found: dict[str, str], why: str, cap: int) -> list[tuple[str, str]]:
            out = []
            for f, p in found.items():
                if f not in picked and len(out) < cap:
                    picked[f] = why
                    out.append((f, p))
            return out

        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        same = {}
        if artist:
            same.update(folders_where("albumartist", artist))
        if parent:
            try:
                for sub in library.list_folder(parent).folders:
                    if not DISC_RE.match(sub.rsplit("/", 1)[-1]):  # CD1/CD2 are this album, not another
                        same.setdefault(sub, "")
            except (LibraryPathError, OSError):
                pass
        more = take(same, "artist", 24)
        similar = []
        # A collaboration is asked about as itself: albums by the pair together, or none (never each one's own).
        for name in info.similar(artist, limit=25) if artist else []:
            similar += take(folders_where("albumartist", name) or folders_where("artist", name, limit=400), "similar", 3)
            if len(similar) >= 12:
                break
        by_genre: dict[str, str] = {}
        for g in genres:
            for f, p in folders_where("genre", g).items():
                by_genre.setdefault(f, p)
        rows = lib_index.stored([p for p in by_genre.values() if p])
        def distance(f: str) -> int:
            y = year_of((rows.get(by_genre[f]) or (0, 0, {}))[2].get("tags") or {})
            return abs(y - year) if y and year else 50
        genre = take({f: by_genre[f] for f in sorted(by_genre, key=distance)}, "genre", max(0, 18 - len(similar)))

        def describe(items: list[tuple[str, str]]) -> list[dict]:
            files = {f: p for f, p in items if p}
            stored = lib_index.stored(list(files.values()))
            covers = lib_index.cover_tracks([f for f, _ in items])
            out = []
            for f, _ in items:
                t = (stored.get(files.get(f, "")) or (0, 0, {}))[2].get("tags") or {}
                c = covers.get(f)
                out.append({"folder": f, "title": first(t, "album") or f.rsplit("/", 1)[-1],
                            "artist": first(t, "albumartist", "artist"), "year": str(year_of(t) or ""),
                            "cover": {"path": c[0], "hash": c[1]} if c else None})
            return out

        this = sfold(EDITION_RE.sub("", first(tags, "album")))
        others = [a for a in describe(more) if sfold(EDITION_RE.sub("", a["title"])) != this or not this]  # not a second copy of it
        return {"artist": artist, "more": others, "like": describe(similar + genre),
                "can": {"similar": connections.enabled("deezer")}}

    @app.get("/api/albums/info")
    def album_info(folder: str = Query(..., max_length=1000), lang: str = Query("en", max_length=5)) -> dict:
        """An album's description from Wikipedia, for the top of its folder (like an artist's bio).
        Only for an album MusicBrainz identified (its release group, or release, ID in the tags) and
        with the MusicBrainz and Wikipedia connections on."""
        _, tags = album_tags(folder)
        ids = [first(tags, k) for k in ("musicbrainz_releasegroupid", "musicbrainz_albumid")]
        group, release = (i if len(i) == 36 else "" for i in ids)
        return {"bio": info.album_bio(group, release, lang.split("-")[0].lower()),
                "identified": bool(group or release), "can": info.bio_ready()}

    @app.get("/api/albums/elsewhere")
    def albums_elsewhere(folder: str = Query(..., max_length=1000)) -> dict:
        """Albums the library doesn't have: this artist's best-known ones, then similar artists'
        (from Deezer, so only with that connection on). Each can be looked for on Soulseek."""
        if not connections.enabled("deezer"):
            return {"albums": [], "can": False}
        rel, tags = album_tags(folder)
        artist = first(tags, "albumartist", "artist")
        if not artist or not identified(tags):
            return {"albums": [], "can": True, "identified": bool(artist) and identified(tags)}
        owned = shared.owned_like
        out, seen = [], set()

        def add(albums: list[dict], why: str, cap: int) -> None:
            n = 0
            for a in albums:
                who, title = sfold(a["artist"]), sfold(EDITION_RE.sub("", a["title"]))
                if n >= cap or not title or COMPILATION_RE.search(a["title"]) or owned(a["artist"], a["title"]):
                    continue
                # One edition of each album: "Grace (Legacy Edition)", "OK Computer OKNOTOK 1997 2017"
                if any(w == who and (t.startswith(title) or title.startswith(t)
                                     or SequenceMatcher(None, t, title).ratio() >= 0.88) for w, t in seen):
                    continue
                seen.add((who, title))
                out.append({**a, "why": why})
                n += 1

        add(info.albums(artist, limit=12), "artist", 6)  # a collaboration: only albums by the pair together
        for name in info.similar(artist, limit=8):
            add(info.albums(name, limit=6), "similar", 2)
            if len(out) >= 18:
                break
        return {"albums": out, "can": True}

    @app.get("/api/artists")
    def artists_in(credit: list[str] = Query(default=[], max_length=10)) -> dict:
        """Every artist these credits name, and which of them the library has under their own name."""
        from codetta.core.subsonic import artist_id

        found = resolve([c[:500] for c in credit], known, top_folders(settings.music_dir))
        try:
            pages = shared.artist_pages()
        except Exception:  # noqa: BLE001 - no catalogue yet: folders and searches still work
            pages = {}
        for a in found:  # their page in Home, when they have one (Home and the player open it)
            a["page"] = artist_id(a["name"]) if artist_id(a["name"]) in pages else None
        return {"artists": found}

    @app.get("/api/artists/picture")
    def artist_picture(name: str = Query(..., max_length=300), folder: str = Query("", max_length=300),
                       size: int = Query(0, ge=0, le=1500)) -> Response:
        """The artist's picture: artist.jpg in their folder or around their albums, else Deezer's (when connected). 404: draw initials.
        ``size``: scaled down to it for a list (0: as it is)."""
        if folder and folder not in top_folders(settings.music_dir).values():
            folder = ""  # only a real top-level folder of the library
        try:
            found = art.picture(name, folder or None)
        except Exception:  # noqa: BLE001 - no picture is fine; the page draws initials
            found = None
        if not found:
            raise HTTPException(404, "No picture for this artist")
        data, kind = found
        small, resized = sized.get(data, f"artist\x1f{hashlib.sha1(data, usedforsecurity=False).hexdigest()}", size)
        return Response(small, media_type="image/jpeg" if resized else kind, headers={"Cache-Control": "private, max-age=86400"})

    def need_artist(name: str) -> None:
        if artist_id(name) not in shared.artist_pages():
            raise HTTPException(404, "No songs by that artist in your library")

    @app.put("/api/artists/picture")
    async def put_artist_picture(request: Request, name: str = Query(..., max_length=300),
                                 path: str = Query("", max_length=MAX_PATH_CHARS)) -> dict:
        """The picture to show for an artist, here and in music apps: the body (the page crops and shrinks it
        first), or the cover of the song ``path``. Kept in the config folder: no music file changes."""
        data = await request.body()  # its size is capped by GuardMiddleware

        def save() -> dict:
            need_artist(name)
            picture = shared.art_bytes(path) if path else data
            if not picture:
                raise HTTPException(422, "That song has no cover." if path else "Send a picture.")
            try:
                art.set_own(name, playlistcovers.own(picture))
            except playlistcovers.CoverError as exc:
                raise HTTPException(422, str(exc)) from exc
            except OSError as exc:
                raise HTTPException(500, f"Could not save the picture: {exc}") from exc
            return {"stamp": art.stamp(), "own": True}
        return await run_in_threadpool(save)

    @app.delete("/api/artists/picture")
    def delete_artist_picture(name: str = Query(..., max_length=300)) -> dict:
        """Back to the picture Codetta finds by itself."""
        need_artist(name)
        art.set_own(name, None)
        return {"stamp": art.stamp(), "own": False}

    notes = GenreNotes(settings.config_dir / "genre-notes.json")

    @app.get("/api/genres/info")
    def genre_info(name: str = Query(..., max_length=300), lang: str = Query("en", max_length=5)) -> dict:
        """A genre's bio in Your music: your own text (kept on this server) and Wikipedia's (only with the
        Wikipedia connection on). ``wiki``: you switched back to Wikipedia's for now (yours is kept)."""
        note = notes.get(name)
        bio = info.genre_bio(name, lang.split("-")[0].lower())
        out = {"bio": bio, "own": note["text"], "wiki": note["wiki"], "can": info.genre_ready()}
        # Both texts as the page shows them: links to the genres they name, and your own one's Markdown.
        if bio or note["text"]:
            from codetta.core.genres import genre_key
            from codetta.core.genretext import pieces
            pages, families = shared.genre_pages()

            def parts(text: str, markdown: bool) -> list[dict]:
                return [{**p, "family": True} if p.get("genre") and genre_key(p["genre"]) in families else p
                        for p in pieces(text, pages, name, markdown)]
            if bio:
                out["bio"] = {**bio, "parts": parts(bio["text"], False)}
            if note["text"]:
                out["own_parts"] = parts(note["text"], True)
        return out

    @app.post("/api/genres/lines")
    def genre_lines(body: GenreLinesIn) -> dict:
        """A few words about each genre, for the family tree: your own text, else Wikipedia's first sentence."""
        from codetta.core.genretext import plain
        own = {n: note["text"] for n in body.names if (note := notes.get(n))["text"] and not note["wiki"]}
        found = info.genre_lines([n for n in body.names if n not in own], body.lang.split("-")[0].lower())
        return {"lines": {**found, **{n: {"text": plain(t), "own": True} for n, t in own.items()}}}

    @app.put("/api/genres/info")
    def put_genre_info(body: GenreNoteIn) -> dict:
        """Write, change or remove your own text for a genre (``text``), or switch between it and Wikipedia's (``wiki``)."""
        try:
            note = notes.set(body.name, body.text, body.wiki)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"Could not save to the config folder: {exc}") from exc
        return {"own": note["text"], "wiki": note["wiki"]}

    # --- Missing albums: what MusicBrainz lists for an artist that the library doesn't have ---

    missing_store = missing_mod.MissingStore(settings.config_dir / "missing-albums.json")
    owned_cache = PerView({"version": None, "owned": None})

    def owned() -> missing_mod.Owned:
        if owned_cache["version"] != (lib_index.version, shared.hidden.version):
            owned_cache.update(version=(lib_index.version, shared.hidden.version), owned=missing_mod.Owned(lib_index.iter_tracks()))
        return owned_cache["owned"]

    def artist_mbid(folder: str, name: str, now: float) -> str | None:
        found = owned().artist_id(folder)
        if found:
            return found
        known, mbid = missing_store.cached_name(name, now)
        if known:
            return mbid
        mbid = missing_mod.pick_artist(name, shared.mb.search_artists(name, limit=10))
        missing_store.keep_name(name, mbid, now)
        return mbid

    @app.get("/api/artists/missing")
    def artist_missing(folder: str = Query(..., max_length=300),
                       show: str = Query("album", pattern="^(album|ep|all)$")) -> dict:
        """Albums MusicBrainz lists for the artist of this folder that the library doesn't have.
        ``available`` false: MusicBrainz is off, or it isn't sure who the artist is (then nothing shows)."""
        if folder not in top_folders(settings.music_dir).values():
            raise HTTPException(404, "Not an artist folder")
        if not connections.enabled("musicbrainz") or not lib_index.status().ready:
            return {"available": False, "albums": []}
        name = folder.rsplit("/", 1)[-1]
        now = time.time()
        try:
            mbid = artist_mbid(folder, name, now)
            if not mbid:
                return {"available": False, "albums": []}
            groups = missing_store.cached_groups(mbid, now)
            if groups is None:
                groups = [group_summary(g) for g in shared.mb.artist_release_groups(mbid)]
                missing_store.keep_groups(mbid, groups, now)
        except ProviderError:
            return {"available": False, "albums": []}  # busy or offline: just nothing, no error
        albums = missing_mod.missing(groups, owned(), name, show, missing_mod.today(),
                                     missing_store.dismissed, missing_store.have)
        return {"available": True, "artist": {"name": name, "id": mbid}, "show": show, "albums": albums,
                "hidden": len(missing_store.dismissed) + len(missing_store.have)}

    @app.post("/api/artists/missing/dismiss")
    def artist_missing_dismiss(body: MissingIn) -> dict:
        missing_store.dismiss(body.id)
        return {"ok": True}

    @app.post("/api/artists/missing/have")
    def artist_missing_have(body: MissingIn) -> dict:
        folder = (body.folder or "").strip("/")
        try:
            if not folder or not library.resolve(folder).is_dir():
                raise HTTPException(422, "Choose the folder that has this album.")
        except LibraryPathError as exc:
            raise HTTPException(400, str(exc)) from exc
        missing_store.mark_have(body.id, folder)
        return {"ok": True}

    @app.post("/api/artists/missing/restore")
    def artist_missing_restore() -> dict:
        return {"restored": missing_store.restore()}

    @app.get("/api/artists/about")
    def artist_about(id: str = Query(..., max_length=80), lang: str = Query("en", max_length=5)) -> dict:
        """About an artist on their Home page: a bio and similar artists. With a folder, the folder's
        (``/api/artists/info``); without one, by the MusicBrainz ID their songs carry (no ID: nothing
        guessed from a name). Similar artists you have come with their page's ``id``."""
        from codetta.core.subsonic import artist_id

        pages = shared.artist_pages()
        pg = pages.get(id)
        if pg is None:
            raise HTTPException(404, "No songs by that artist in your library")
        folder = top_folders(settings.music_dir).get(sfold(pg.name))
        can = {"bio": info.bio_ready(), "similar": connections.enabled("deezer")}
        if folder:
            out = artist_info(folder, lang)
        elif not pg.mbid:
            out = {"name": pg.name, "bio": None, "similar": [], "identified": False, "can": can}
        else:
            cat = shared.music_catalog.get()
            names = [cat.albums[a].name for a in pg.albums[:12] if a in cat.albums]
            folders = top_folders(settings.music_dir)
            similar = [{"name": n, "folder": folders.get(sfold(n))} for n in info.similar(pg.name) if sfold(n) != sfold(pg.name)]
            out = {"name": pg.name, "bio": info.bio(pg.name, pg.mbid, names, lang.split("-")[0].lower()), "similar": similar, "can": can}
        for a in out.get("similar") or []:
            a["id"] = artist_id(a["name"]) if artist_id(a["name"]) in pages else None
        out["similar"] = sorted(out.get("similar") or [], key=lambda a: a["id"] is None)  # the ones you have first
        return out

    @app.get("/api/artists/info")
    def artist_info(folder: str = Query(..., max_length=300), lang: str = Query("en", max_length=5)) -> dict:
        """The top of an artist's folder: their name (from the tags), a bio and similar artists (each
        only with its connections on), and which similar artists have a folder here."""
        folders = top_folders(settings.music_dir)
        if folder not in folders.values():
            raise HTTPException(404, "Not an artist folder")
        folder_name = folder.rsplit("/", 1)[-1]
        # A look at the albums: one file from each of the first few subfolders.
        names, ids, albums = Counter(), Counter(), []
        credits = []  # per file: (album artists named one by one, its MusicBrainz album-artist IDs)
        matched = False  # any album here identified
        try:
            for sub in library.list_folder(folder).folders[:12]:
                listing = library.list_folder(sub)
                files = listing.files[:1] or (library.list_folder(listing.folders[0]).files[:1] if listing.folders else [])  # CD1/
                for rel in files:
                    try:
                        tags = engine.load_metadata(library.resolve(rel)).tags
                    except (MetadataError, LibraryPathError, OSError):
                        continue
                    for n in (tags.get("albumartist") or tags.get("artist") or [])[:1]:
                        names[n] += 1
                    for i in (tags.get("musicbrainz_albumartistid") or [])[:1]:
                        ids[i] += 1
                    albums += (tags.get("album") or [])[:1]
                    matched = matched or identified(tags)
                    if sfold((tags.get("albumartist") or tags.get("artist") or [""])[0]) == sfold(folder_name):
                        credits.append(([v for v in tags.get("albumartists") or [] if v.strip()],
                                        [i for i in tags.get("musicbrainz_albumartistid") or [] if len(i) == 36]))
        except (LibraryPathError, OSError):
            pass
        top = names.most_common(1)[0][0] if names else ""
        same = bool(top) and sfold(top) == sfold(folder_name)
        name = top if same else folder_name  # the tags' spelling ("Beyoncé") when it's this artist
        mbid = ids.most_common(1)[0][0] if ids and same else ""
        mbid = mbid if len(mbid) == 36 else ""
        together = several(name, folder_name, credits)
        if together:  # "Ali Sethi & Nicolas Jaar": their pictures together, no bio or similar artists of one
            return {"name": name, "albums": len(albums), "bio": None, "similar": [], "artists": together,
                    "can": {"bio": info.bio_ready(), "similar": connections.enabled("deezer")}}
        if not matched:  # nothing here identified: no bio or similar artists guessed from a name
            return {"name": name, "albums": len(albums), "bio": None, "similar": [], "identified": False,
                    "can": {"bio": info.bio_ready(), "similar": connections.enabled("deezer")}}
        seen = {sfold(name), sfold(folder_name)}
        similar = []
        for n in info.similar(name):
            if sfold(n) not in seen:  # never the artist themselves, nor the same name twice ("che" / "Che")
                seen.add(sfold(n))
                similar.append({"name": n, "folder": folders.get(sfold(n))})
        similar.sort(key=lambda a: a["folder"] is None)  # the ones you have first
        return {"name": name, "albums": len(albums), "bio": info.bio(name, mbid, albums, lang.split("-")[0].lower()),
                "similar": similar,
                "can": {"bio": info.bio_ready(), "similar": connections.enabled("deezer")}}
