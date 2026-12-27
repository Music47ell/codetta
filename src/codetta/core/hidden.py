"""Music the owner keeps out of the listeners' view: "Hide from listeners" on an album or a folder.

Kept as places in the library (a folder, or single songs when a folder holds more than one album), in
``hidden.json``. It works at the three doors all music goes through, never by leaving out a button:
``Library.resolve`` (every file: covers, streams, downloads, lyrics), the search index, and the
catalogue Home and the music apps read. All three ask ``hides()``, which is only ever True while a
listener is being answered (``music_only``). The owner and library managers always see everything.
"""

from __future__ import annotations

import json
import logging
import threading
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from codetta.core.atomicwrite import atomic_write
from codetta.core.library import is_skipped, music_only

log = logging.getLogger("codetta")
MAX_HIDDEN = 20000


def _tidy(path: str) -> str:
    return "/".join(p for p in path.split("/") if p not in ("", "."))


def _fold(path: str) -> str:
    """Folders on a Mac, Windows or many a network share open under any capitals, and "é" can be written in
    two ways: another spelling of a hidden place is the same place."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())


class HiddenMusic:
    def __init__(self, path: Path, root: Path) -> None:
        self.path, self.root = path, root
        self.version = 0  # goes up with every change (for caches)
        self.damaged = False
        self._lock = threading.Lock()
        self._paths: dict[str, str] = {}  # folded -> as it's written
        try:
            saved = json.loads(path.read_text("utf-8")).get("paths", [])
            self._paths = {_fold(t): t for p in saved if isinstance(p, str) and (t := _tidy(p))}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            self.damaged = True
            log.error("hidden.json in the config folder can't be read: listeners see no music until it's repaired or removed")

    def paths(self) -> list[str]:
        with self._lock:
            return sorted(self._paths.values())

    def covers(self, path: str) -> bool:
        """Whether this file or folder is hidden: itself, or a folder it's in."""
        if self.damaged:
            return True
        known = self._paths
        if not known:
            return False
        at = _fold(_tidy(path))
        while at:
            if at in known:
                return True
            at = at.rpartition("/")[0]
        return False

    def hides(self, path: str) -> bool:
        """Whether the person being answered may not know about this path."""
        return music_only.get() and self.covers(path)

    @property
    def active(self) -> bool:
        """Is there anything to leave out for the person being answered?"""
        return music_only.get() and (self.damaged or bool(self._paths))

    def _save(self, paths: dict[str, str]) -> None:
        atomic_write(self.path, json.dumps({"paths": sorted(paths.values())}, ensure_ascii=False, indent=1), private=True)
        self._paths, self.damaged = paths, False
        self.version += 1

    def hide(self, paths: Iterable[str]) -> None:
        with self._lock:
            new = {**self._paths, **{_fold(t): t for p in paths if (t := _tidy(p))}}
            if len(new) > MAX_HIDDEN:
                raise ValueError("That's more hidden music than Codetta can keep track of. Hide the folder it's in instead.")
            self._save(new)

    def show(self, paths: Iterable[str]) -> None:
        """Listeners see these again. (What's inside another hidden folder stays hidden with it.)"""
        gone = {_fold(_tidy(p)) for p in paths}
        with self._lock:
            self._save({k: v for k, v in self._paths.items() if k not in gone})

    def move(self, pairs: Iterable[tuple[str, str]]) -> None:
        """Files were moved or renamed: what was hidden stays hidden. A folder whose songs are now all
        hidden ones is hidden as a folder, so what's added to it later is too."""
        if not self._paths:
            return
        came = [new for old, new in pairs if self.covers(old) and not self.covers(new)]
        if not came:
            return
        places: list[str] = []
        have = {_fold(p) for p in came}
        for folder in {p.rpartition("/")[0] for p in came}:
            inside = [p for p in came if p.rpartition("/")[0] == folder]
            try:
                there = [e for e in (self.root / folder).iterdir() if not is_skipped(e.name)] if folder else []
            except OSError:
                there = []
            from codetta.core.engine import SUPPORTED_EXTENSIONS
            others = any(e.is_dir() or (e.suffix.lower() in SUPPORTED_EXTENSIONS and _fold(f"{folder}/{e.name}") not in have) for e in there)
            places += inside if others or not there else [folder]
        try:
            self.hide(places)
        except (OSError, ValueError):
            log.exception("Couldn't keep hidden music hidden after it moved")


class PerView(dict):
    """A small cache with a copy for each view of the library: the whole one, and the listeners' (without
    what's hidden). What was worked out for the owner can then never be handed to a listener. ``own()``
    is the copy for the person being answered: take it before starting a thread, which has no person."""

    def __init__(self, start: dict | None = None) -> None:
        super().__init__()
        self._views = (dict(start or {}), dict(start or {}))

    def own(self) -> dict:
        return self._views[music_only.get()]

    def __getitem__(self, k):
        return self.own()[k]

    def __setitem__(self, k, v) -> None:
        self.own()[k] = v

    def __contains__(self, k) -> bool:
        return k in self.own()

    def get(self, k, default=None):
        return self.own().get(k, default)

    def setdefault(self, k, default=None):
        return self.own().setdefault(k, default)

    def pop(self, k, *default):
        return self.own().pop(k, *default)

    def update(self, *args, **kw) -> None:
        self.own().update(*args, **kw)

    def clear(self) -> None:
        for v in self._views:
            v.clear()
