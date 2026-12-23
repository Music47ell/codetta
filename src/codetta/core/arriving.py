"""Imports on their way: what someone's phone or computer is sending, and how far it has got.

The Inbox shows an import while it arrives (the album, each song, a percentage). The page says what it's
about to send (names and sizes), and the bytes are counted as they come in. Nothing is written down:
after a restart the browser's upload is over anyway, and the Inbox goes by the files that arrived.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from codetta.core.importer import ImportError_, clean_parts, is_audio

QUIET = 20.0  # no bytes for this long: paused (phones stop sending when the page isn't open)
GIVEN_UP = 600.0  # and for this long: not coming back, so the Inbox takes what's there
MAX_IMPORTS = 50

WAITING, SENDING, DONE, FAILED = "waiting", "now", "done", "failed"


@dataclass
class Song:
    path: str  # its cleaned path inside the import, "Album/CD1/01 Song.flac"
    size: int
    got: int = 0
    state: str = WAITING


@dataclass
class Import:
    root: str  # the folder it lands in
    songs: dict[str, Song] = field(default_factory=dict)  # the path the browser gives -> the song
    started: float = 0.0
    heard: float = 0.0  # when the last bytes came


class Arriving:
    def __init__(self, album_of: Callable[[str], str], clock: Callable[[], float] = time.monotonic) -> None:
        """``album_of``: a file's folder -> the Inbox album it belongs to (disc folders join their parent)."""
        self.album_of, self.clock = album_of, clock
        self.lock = threading.Lock()
        self.imports: dict[str, Import] = {}

    def start(self, batch: str, root: str, files: list[tuple[str, int]]) -> None:
        now = self.clock()
        songs = {}
        for path, size in files:
            try:
                clean = "/".join(clean_parts(path))
            except ImportError_:
                continue  # refused when it's sent, with the reason
            if is_audio(clean):
                songs[path] = Song(clean, max(0, size))
        with self.lock:
            self._forget(now)
            if songs and len(self.imports) < MAX_IMPORTS:
                self.imports[batch] = Import(root, songs, now, now)

    def _forget(self, now: float) -> None:
        for batch in [b for b, i in self.imports.items() if now - i.heard > GIVEN_UP]:
            del self.imports[batch]

    def got(self, batch: str, path: str, size: int = 0, state: str = SENDING) -> None:
        """``size`` bytes more of a song came in, or it's done, or it failed."""
        with self.lock:
            i = self.imports.get(batch)
            song = i.songs.get(path) if i else None
            if song is None:
                return
            i.heard = self.clock()
            song.state = state
            song.got = song.size if state == DONE else 0 if state == FAILED else min(song.size, song.got + size)

    def end(self, batch: str) -> None:
        with self.lock:
            self.imports.pop(batch, None)

    def albums(self) -> dict[str, dict]:
        """Every album on its way, by its Inbox key: shaped like a Soulseek download's progress
        (core/slskd.py ``transfer_progress``), with each song."""
        now = self.clock()
        out = {}
        with self.lock:
            self._forget(now)
            for i in self.imports.values():
                by_album: dict[str, list[Song]] = {}
                for s in i.songs.values():
                    folder = f"{i.root}/{s.path}".rsplit("/", 1)[0]
                    by_album.setdefault(self.album_of(folder), []).append(s)
                total = sum(s.size for s in i.songs.values() if s.state != FAILED)
                got = sum(s.got for s in i.songs.values())
                speed = got / max(1.0, i.heard - i.started)
                paused = now - i.heard > QUIET
                for key, songs in by_album.items():
                    size, have = sum(s.size for s in songs if s.state != FAILED), sum(s.got for s in songs)
                    out[key] = {
                        "kind": "import", "paused": paused, "files": len(songs), "finished": sum(s.state == DONE for s in songs),
                        "progress": round(have / size, 3) if size else 0.0,
                        # The whole import's time left: its albums come in side by side.
                        "eta": round((total - got) / speed) if speed > 0 and got < total and not paused else None,
                        "complete": all(s.state in (DONE, FAILED) for s in songs),
                        "songs": [{"name": s.path.rsplit("/", 1)[-1], "state": s.state,
                                   "progress": round(s.got / s.size, 3) if s.size else 0.0}
                                  for s in sorted(songs, key=lambda s: s.path)],
                    }
        return out

    def waiting_for(self, key: str) -> bool:
        """Are songs of this album still to come?"""
        album = self.albums().get(key)
        return bool(album and not album["complete"])
