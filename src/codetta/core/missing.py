"""Missing albums from an artist (beets' ``missing -a``): what MusicBrainz lists for them that the
library doesn't have.

An artist is found by the MusicBrainz ID their albums are tagged with, or else by their name, but
only when exactly one MusicBrainz artist has that name. A guess between namesakes would list a
stranger's albums. Their release groups (already without bootleg-only ones) are sorted into kinds:
studio albums, EPs, and "other" (live, compilations, mixtapes, soundtracks, remixes). An album
counts as had when any song carries its release-group ID, or one of the artist's albums has its
title (also without "(Deluxe Edition)"-style suffixes, and allowing a small spelling difference).
Collaborations count for everyone in them.

What MusicBrainz said is kept for a week per artist in ``missing-albums.json`` in the config folder,
with the albums someone said not to show again and the ones they have under another name.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher
from pathlib import Path

from codetta.core.artists import pieces
from codetta.core.atomicwrite import atomic_write
from codetta.core.health import EDITION_RE
from codetta.core.health import fold
from codetta.core.musicbrainz import MBID_RE

KEEP_FOR = 7 * 86400  # a week: discographies change slowly
MAX_CACHED = 600  # artists remembered
FILTERS = {"album": {"album"}, "ep": {"album", "ep"}, "all": {"album", "ep", "other"}}
# Secondary types that still make an album worth listing under "everything".
_OTHER = {"Live", "Compilation", "Mixtape/Street", "Soundtrack", "Remix", "DJ-mix"}


def kind_of(group: dict) -> str | None:
    """"album" (a studio album), "ep", "other" (live, compilation, mixtape…) or None (singles,
    interviews, audiobooks, demos: never listed)."""
    primary, secondary = group.get("type") or "", set(group.get("secondary") or [])
    if primary not in ("Album", "EP"):
        return None
    if not secondary:
        return "album" if primary == "Album" else "ep"
    return "other" if secondary <= _OTHER else None


_PARTS = re.compile(r"\s*(?::|\s[-–—]\s)\s*")


def _titles(title: str) -> set[str]:
    """Ways to compare a title: whole, without "(Deluxe Edition)", and each part of "Let's Get It:
    Thug Motivation 101" long enough not to be a word anything could have ("Live")."""
    base = EDITION_RE.sub("", title)
    out = {fold(title), fold(base)} | {fold(p) for p in _PARTS.split(base) if len(fold(p)) >= 8}
    return {t for t in out if t}


def _names(credit: str) -> set[str]:
    """Everyone a credit names, and the credit whole ("Jeezy & Metro Boomin", "Jeezy", "Metro Boomin")."""
    out = {fold(credit)} | {fold(credit[a:b]) for a, b in pieces(credit)}
    return {n for n in out if n}


class Owned:
    """What the library has, from the index: release-group IDs, album titles by artist, and the
    MusicBrainz artist IDs each album folder is tagged with."""

    def __init__(self, tracks: Iterable[tuple[str, dict]]) -> None:
        self.groups: set[str] = set()
        self.titles: dict[str, set[str]] = {}
        self.ids: dict[str, Counter] = {}  # album folder -> artist IDs (albumartist first)
        seen_folder: set[tuple[str, str]] = set()
        for path, track in tracks:
            tags = track.get("tags") or {}
            folder = path.rsplit("/", 1)[0] if "/" in path else ""
            for g in tags.get("musicbrainz_releasegroupid") or []:
                self.groups.add(g.strip().lower())
            album = next((v for v in tags.get("album") or [] if v.strip()), "")
            if album:
                for credit in [*(tags.get("albumartist") or []), *(tags.get("albumartists") or []), *(tags.get("artist") or [])][:6]:
                    for name in _names(credit):
                        self.titles.setdefault(name, set()).update(_titles(album))
            ids = tags.get("musicbrainz_albumartistid") or tags.get("musicbrainz_artistid") or []
            for i in ids:
                i = i.strip().lower()
                if MBID_RE.match(i) and (folder, i) not in seen_folder:  # once per album, not per song
                    seen_folder.add((folder, i))
                    self.ids.setdefault(folder, Counter())[i] += 1

    def artist_id(self, folder: str) -> str | None:
        """The MusicBrainz ID most of the albums in an artist's folder are tagged with."""
        votes: Counter = Counter()
        for album, ids in self.ids.items():
            if album == folder or album.startswith(folder + "/"):
                votes.update(ids)
        if not votes:
            return None
        (best, n), *rest = votes.most_common(2) + [(None, 0)]
        return best if n > (rest[0][1] if rest else 0) else None  # a tie: nobody's sure

    def has(self, group: dict, artist: str) -> bool:
        if (group.get("id") or "").lower() in self.groups:
            return True
        mine = set()
        for name in _names(artist):
            mine |= self.titles.get(name, set())
        want = _titles(group.get("title") or "")
        if want & mine:
            return True
        return any(SequenceMatcher(None, w, m).ratio() >= 0.9 for w in want for m in mine)


def pick_artist(name: str, found: list[dict]) -> str | None:
    """The one MusicBrainz artist with exactly this name (search results), or None for none or namesakes."""
    same = [a for a in found if fold(a.get("name") or "") == fold(name) and (a.get("score") or 0) >= 90]
    return same[0]["id"] if len(same) == 1 else None


def missing(groups: list[dict], owned: Owned, artist: str, show: str, today: str,
            dismissed: set[str], have: dict[str, str]) -> list[dict]:
    """The release groups (``group_summary`` dicts) this library doesn't have, newest first."""
    kinds = FILTERS.get(show, FILTERS["album"])
    out = []
    for g in groups:
        kind = kind_of(g)
        gid = (g.get("id") or "").lower()
        date = g.get("date") or ""
        if kind not in kinds or gid in dismissed or gid in have or (date and date > today) or owned.has(g, artist):
            continue
        out.append({"id": gid, "title": g.get("title") or "", "year": g.get("year") or "", "date": date,
                    "kind": kind, "artist": g.get("artist") or artist})
    return sorted(out, key=lambda g: g["date"] or "0000", reverse=True)


class MissingStore:
    def __init__(self, file: Path) -> None:
        self.file = file
        self._lock = threading.Lock()
        try:
            data = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        self.groups: dict[str, dict] = {k: v for k, v in (data.get("groups") or {}).items()
                                        if isinstance(v, dict) and isinstance(v.get("groups"), list)}
        self.names: dict[str, dict] = {k: v for k, v in (data.get("names") or {}).items() if isinstance(v, dict)}
        self.dismissed: set[str] = {str(x) for x in data.get("dismissed") or [] if MBID_RE.match(str(x))}
        self.have: dict[str, str] = {k: str(v) for k, v in (data.get("have") or {}).items() if MBID_RE.match(k)}

    def _save(self) -> None:
        for cache in (self.groups, self.names):
            while len(cache) > MAX_CACHED:
                cache.pop(min(cache, key=lambda k: cache[k].get("t", 0)))
        atomic_write(self.file, json.dumps({"groups": self.groups, "names": self.names,
                                            "dismissed": sorted(self.dismissed), "have": self.have}, ensure_ascii=False))

    def cached_groups(self, mbid: str, now: float) -> list[dict] | None:
        e = self.groups.get(mbid)
        return e["groups"] if e and now - e.get("t", 0) < KEEP_FOR else None

    def keep_groups(self, mbid: str, groups: list[dict], now: float) -> None:
        with self._lock:
            self.groups[mbid] = {"t": now, "groups": groups}
            self._save()

    def cached_name(self, name: str, now: float) -> tuple[bool, str | None]:
        e = self.names.get(fold(name))
        return (True, e.get("id")) if e and now - e.get("t", 0) < KEEP_FOR else (False, None)

    def keep_name(self, name: str, mbid: str | None, now: float) -> None:
        with self._lock:
            self.names[fold(name)] = {"t": now, "id": mbid}
            self._save()

    def dismiss(self, gid: str) -> None:
        with self._lock:
            self.dismissed.add(gid)
            self._save()

    def mark_have(self, gid: str, folder: str) -> None:
        with self._lock:
            self.have[gid] = folder
            self._save()

    def restore(self) -> int:
        """Show every hidden album again; how many there were."""
        with self._lock:
            n = len(self.dismissed) + len(self.have)
            self.dismissed.clear()
            self.have.clear()
            self._save()
            return n


def today() -> str:
    return time.strftime("%Y-%m-%d")
