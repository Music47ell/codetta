"""Lyrics for the songs that have none, or only words with no timing: what's left to look up, what LRCLIB said
about each, and keeping lyrics with a song (inside it, in a file beside it, or both).

Only a sure match (the same artist, title and length) is saved without asking. Anything else waits to be looked at.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

from codetta.core.atomicwrite import atomic_write
from codetta.core.engine import MetadataError
from codetta.core.index import lyric_lines, sfold, timed_lyrics
from codetta.core.library import read_lrc
from codetta.core.providers import LyricsResult, TrackQuery

ASK_AGAIN = 30 * 86400  # people add lyrics to LRCLIB every day: a song it had nothing for is worth another go after this
MAX_WAITING = 2000  # close matches kept to look at


def _first(tags: dict, *keys: str) -> str:
    return next((v for k in keys if (v := str((tags.get(k) or [""])[0]).strip())), "")


def query(track: dict) -> TrackQuery | None:
    """What to ask about a song; None when its tags don't say what it is."""
    tags = track.get("tags") or {}
    artist, title = _first(tags, "artist", "albumartist"), _first(tags, "title")
    if not artist or not title:
        return None
    return TrackQuery(artist=artist, title=title, album=_first(tags, "album"), duration=track.get("duration"))


def key_of(q: TrackQuery) -> str:
    """A song by what it is, not where it is: moved, it isn't asked about again; its title fixed, it is."""
    return hashlib.sha256("\x1f".join([sfold(q.artist), sfold(q.title), sfold(q.album), str(round(q.duration or 0))]).encode()).hexdigest()[:20]


def same_words(a: str, b: str) -> bool:
    """Whether two lyrics are the same song's: most of the words of each are in the other."""
    x, y = ({w for line in lyric_lines(t) for w in sfold(line).split()} for t in (a, b))
    return bool(x and y) and len(x & y) >= 0.75 * max(len(x), len(y))


class Remembered:
    """What LRCLIB said, song by song, kept between runs: ``asked`` (nothing there: ask again in a month; an
    instrumental or a match you turned down: never again), ``waiting`` (close matches to look at) and ``run``
    (the last run's Activity entries, for its Undo)."""

    def __init__(self, file: Path) -> None:
        self.file, self.lock = file, threading.RLock()
        self.asked: dict[str, list] = {}
        self.waiting: dict[str, dict] = {}
        self.run: list[int] = []
        try:
            data = json.loads(file.read_text("utf-8"))
            self.asked = {str(k): [str(v[0]), float(v[1])] for k, v in data["asked"].items()}
            self.waiting = {str(k): v for k, v in data["waiting"].items() if isinstance(v, dict) and isinstance(v.get("path"), str) and isinstance(v.get("text"), str)}
            self.run = [int(i) for i in data["run"]]
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
            pass  # a first run, or a damaged file: only means asking again

    def save(self) -> None:
        with self.lock:
            atomic_write(self.file, json.dumps({"asked": self.asked, "waiting": self.waiting, "run": self.run}, ensure_ascii=False))

    def done_with(self, key: str) -> bool:
        with self.lock:
            if key in self.waiting:
                return True
            what, when = self.asked.get(key, ("", 0.0))
            return what in ("instrumental", "no") or time.time() - when < ASK_AGAIN

    def note(self, key: str, what: str) -> None:
        with self.lock:
            self.asked[key] = [what, time.time()]

    def wait(self, key: str, path: str, found: LyricsResult, text: str, words: bool) -> None:
        with self.lock:
            if len(self.waiting) < MAX_WAITING:
                self.waiting[key] = {"path": path, "text": text, "artist": found.artist, "title": found.title,
                                     "album": found.album, "duration": found.duration, "words": words}


def lyrics_now(engine, song: Path) -> str:
    """The lyrics a song has at this moment: its tag, else the .lrc or .txt beside it."""
    tags = engine.load_metadata(song).tags
    text = "\n".join(tags.get("lyrics") or tags.get("unsyncedlyrics") or []).strip()
    beside = read_lrc(song)
    if beside and (not text or (timed_lyrics(beside) and not timed_lyrics(text))):
        return beside
    return text or read_lrc(song, suffix=".txt")


def keep(engine, library, art_store, rel: str, text: str, where: str, batch=None) -> dict:
    """Keep ``text`` with a song: ``where`` "tag" (inside it), "lrc" or "txt" (a file beside it, named like it) or
    "both" (the tag and a .lrc). Returns {"tags": undo record or None, "files": undo record or None, "beside": path or None}."""
    target = library.resolve(rel)
    out: dict = {"tags": None, "files": None, "beside": None}
    side = target.with_suffix(".txt" if where == "txt" else ".lrc") if where != "tag" else None
    was_beside = None
    if side is not None:
        data = (text + "\n").encode("utf-8")
        was_beside = side.read_bytes() if side.is_file() else None
        atomic_write(side, data)
        os.chmod(side, 0o644)  # readable by your music server, like the song
        out["beside"] = library.relative(side)
        out["files"] = {out["beside"]: {"before": art_store.save(was_beside), "after": art_store.save(data)}}
    if where in ("tag", "both"):
        was: dict = {}
        try:
            meta = engine.update_tags(target, {"lyrics": [text]}, before=was, batch=batch)  # safe write: copy, check, swap
        except (MetadataError, OSError):
            if side is not None:  # both or neither: the file beside it goes back to what it was
                if was_beside is None:
                    side.unlink(missing_ok=True)
                else:
                    atomic_write(side, was_beside)
                    os.chmod(side, 0o644)
            raise
        old, new = was.get("tags", {}).get("lyrics", []), meta.tags.get("lyrics", [])
        if old != new:
            out["tags"] = {rel: {"before": {"lyrics": old}, "after": {"lyrics": new}}}
    return out


def undo_of(kept: list[dict]) -> dict | None:
    """One undo record for everything ``keep`` did."""
    parts = []
    for kind in ("tags", "files"):
        files = {k: v for one in kept for k, v in (one[kind] or {}).items()}
        if files:
            parts.append({"type": kind, "files": files})
    return (parts[0] if len(parts) == 1 else {"type": "multi", "parts": parts}) if parts else None
