"""Check quality: is a lossless song really lossless, or made from an MP3 or an AAC?

``core/spectrum.py`` measures a song (a program of its own, a few seconds each); this turns the numbers into a
careful verdict, remembers it, and checks the whole library in the background for those who switch that on.

Verdicts: ``clean`` (nothing suspicious), ``maybe`` and ``likely`` (from a lossy copy), ``unsure`` (too short or
too quiet to say). Never "fake": some records are released with an MP3 in them. You can say a song is fine,
and that stays until its sound changes.

Remembered by the sound, not the file: a FLAC carries a fingerprint of its audio, so editing its tags doesn't
mean checking it again. Other formats go by size and modification time.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess  # nosec B404: runs only Codetta's own helper, never a shell
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from importlib.util import find_spec
from pathlib import Path

from codetta.core import quality
from codetta.core.damage import DamageChecker, ffmpeg

DETECTOR = 1  # how songs are measured: a new one measures every song again
TIMEOUT = 300  # seconds for one song
SAMPLE = 4  # songs of a new album checked first (the Inbox); all of them once one looks odd
PICTURES = 24  # kept in memory, most recently looked at

# The cut-offs, from songs turned into MP3, AAC, Opus and Vorbis and back, against untouched ones.
CLIFF_MAYBE = 24.0  # dB the spectrum drops within half a kHz
CLIFF_LIKELY = 40.0
CLIFF_TOP = 20400  # Hz: above this, ordinary mastering cuts too
CLIFF_SURE_BELOW = 19800  # and near 20 kHz a master may be cut on purpose, so it's never more than "maybe"
GRID = 6.5  # how far AAC's block pattern stands out
GRID_SHARP = 2.0  # and how much more than its neighbours


def judge(m: dict) -> dict:
    """The verdict on a song's numbers: {"verdict", "why": "grid"|"cliff"|"short"|..., "at": kHz}."""
    if m.get("unsure"):
        return {"verdict": "unsure", "why": m["unsure"]}
    seen = [(drop >= CLIFF_LIKELY and at < CLIFF_SURE_BELOW, drop, at) for drop, at in m["cliffs"] if drop >= CLIFF_MAYBE and at <= CLIFF_TOP]
    sure, _, at = max(seen, default=(False, 0, 0))
    where = {"at": round(at / 1000, 1)} if seen else {}  # drawn on the picture
    if m["peak"] > GRID and m["peak"] > GRID_SHARP * m["crowd"]:
        return {"verdict": "likely", "why": "grid"} | where
    if seen:
        return {"verdict": "likely" if sure else "maybe", "why": "cliff"} | where
    return {"verdict": "clean"}


def odd(verdict: str | None) -> bool:
    return verdict in ("maybe", "likely")


def suspicious(verdicts: list[str]) -> bool:
    """Is this album worth listing? One "likely" song is; "maybe" ones only when they're most of the album."""
    said = [v for v in verdicts if v != "unsure"]
    maybe = said.count("maybe")
    return "likely" in said or (maybe >= 3 and maybe * 2 >= len(said))


def lossless(track: dict) -> bool:
    """Does this song claim to be lossless? (DSD isn't checked: its spectrum is all noise up there.)"""
    badge = quality.quality(track)
    return bool(badge) and badge["tier"] != "lossy" and (track.get("format") or "").lower() not in quality.DSD


def identity(track: dict, size: int, mtime: int) -> str:
    return f"md5:{track['audio_md5']}" if track.get("audio_md5") else f"file:{size}:{mtime}"


class Helper:
    """Runs core/spectrum.py. At most two at a time, however many pages ask."""

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary or ffmpeg()
        self.available = bool(self.binary) and find_spec("numpy") is not None
        self._room = threading.BoundedSemaphore(2)
        self._pictures: OrderedDict[tuple, bytes] = OrderedDict()
        self._lock = threading.Lock()

    def _run(self, what: str, path: Path, rate: int) -> bytes:
        env = os.environ | {"PYTHONPATH": os.pathsep.join(p for p in sys.path if p), "OPENBLAS_NUM_THREADS": "1"}
        # A packaged app has no "python -m": it starts itself in helper mode instead (cli/run.py).
        helper = [sys.executable, "--codetta-spectrum"] if getattr(sys, "frozen", False) else [sys.executable, "-P", "-m", "codetta.core.spectrum"]
        with self._room:
            p = subprocess.run([*helper, what, self.binary, str(rate or 44100), str(path)],
                               capture_output=True, timeout=TIMEOUT, env=env, check=False)
        if p.returncode or not p.stdout:
            raise OSError((p.stderr.decode(errors="replace").strip().splitlines() or ["no answer"])[-1][:200])
        return p.stdout

    def measure(self, path: Path, rate: int) -> dict:
        return json.loads(self._run("measure", path, rate))

    def picture(self, path: Path, rate: int, who: str) -> bytes:
        key = (str(path), who)
        with self._lock:
            if key in self._pictures:
                self._pictures.move_to_end(key)
                return self._pictures[key]
        data = self._run("picture", path, rate)
        with self._lock:
            self._pictures[key] = data
            while len(self._pictures) > PICTURES:
                self._pictures.popitem(last=False)
        return data


class SourceStore:
    """What each song's check measured (``sourcecheck.sqlite3``), and the ones you said are fine."""

    def __init__(self, file: Path | None) -> None:
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(file) if file else ":memory:", check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS songs (path TEXT PRIMARY KEY, who TEXT, detector INTEGER, "
                        "measured TEXT, fine INTEGER DEFAULT 0, checked REAL)")
        self.db.commit()

    def all(self) -> dict[str, tuple[str, dict, bool]]:
        """path -> (whose sound, its numbers, said to be fine), for songs measured the way it's done now."""
        with self.lock:
            rows = self.db.execute("SELECT path, who, measured, fine FROM songs WHERE detector=?", (DETECTOR,)).fetchall()
        return {p: (w, json.loads(m), bool(f)) for p, w, m, f in rows}

    def known(self) -> dict[str, str]:
        with self.lock:
            return dict(self.db.execute("SELECT path, who FROM songs WHERE detector=?", (DETECTOR,)))

    def get(self, path: str, who: str) -> tuple[dict, bool] | None:
        with self.lock:
            row = self.db.execute("SELECT measured, fine FROM songs WHERE path=? AND who=? AND detector=?", (path, who, DETECTOR)).fetchone()
            if row is None and who.startswith("md5:"):  # moved or renamed: the same sound, already measured
                row = self.db.execute("SELECT measured, fine FROM songs WHERE who=? AND detector=?", (who, DETECTOR)).fetchone()
        return (json.loads(row[0]), bool(row[1])) if row else None

    def record(self, path: str, who: str, measured: dict) -> None:
        with self.lock:  # "fine" holds for the same sound only
            old = self.db.execute("SELECT fine FROM songs WHERE path=? AND who=?", (path, who)).fetchone()
            self.db.execute("INSERT OR REPLACE INTO songs VALUES (?,?,?,?,?,?)",
                            (path, who, DETECTOR, json.dumps(measured), old[0] if old else 0, time.time()))
            self.db.commit()

    def set_fine(self, songs: Iterable[tuple[str, str]], fine: bool) -> None:
        with self.lock:
            self.db.executemany("UPDATE songs SET fine=? WHERE path=? AND who=?", [(int(fine), p, w) for p, w in songs])
            self.db.commit()

    def forget(self, paths: Iterable[str]) -> None:
        with self.lock:
            self.db.executemany("DELETE FROM songs WHERE path=?", [(p,) for p in paths])
            self.db.commit()


class SourceChecker(DamageChecker):
    """The whole library, one song at a time, resting as long as each took. ``songs()`` lists
    (path, identity, sample rate) of every lossless song."""

    def __init__(self, store: SourceStore, songs: Callable[[], list[tuple[str, str, int]]], resolve: Callable[[str], Path],
                 enabled: Callable[[], bool], helper: Helper) -> None:
        super().__init__(store, songs, resolve, enabled, helper.binary if helper.available else None)
        self.helper = helper
        if not helper.available:
            self.binary = None

    def due(self) -> list[tuple[str, str, int]]:
        songs = self.songs()
        known = self.store.known()
        here = {p for p, *_ in songs}
        by_sound = {w for w in known.values() if w.startswith("md5:")}
        out = []
        for path, who, rate in songs:
            if known.get(path) == who:
                continue
            if who in by_sound and (found := self.store.get(path, who)):  # moved, or another copy
                self.store.record(path, who, found[0])
                if found[1]:
                    self.store.set_fine([(path, who)], True)
                continue
            out.append((path, who, rate))
        if gone := [p for p in known if p not in here]:
            self.store.forget(gone)
        return out

    def step(self) -> float | None:
        if not self.binary or not self.enabled():
            return None
        due = self.due()
        self.left, self.total = len(due), len(self.songs())
        if not due:
            return None
        path, who, rate = due[0]
        began = time.monotonic()
        try:
            found = self.helper.measure(self.resolve(path), rate)
        except (OSError, ValueError, subprocess.SubprocessError):  # gone, or not to be read: other checks say so
            found = {"unsure": "unreadable"}
        self.store.record(path, who, found)
        self.left = len(due) - 1
        return time.monotonic() - began
