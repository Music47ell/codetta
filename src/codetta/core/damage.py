"""Damaged audio (Library health): songs whose sound is broken, found by playing them through.

A file can open and show its tags while the audio inside is damaged: a download cut short, a bad
copy, a dying disk. Codetta decodes each song once with ffmpeg (as fast as the processor allows,
about a thousand times real time, so a whole album in a few seconds) and notes what went wrong:

- **Ends early**: the sound stops well before the length the file says it has (cut short).
- **A damaged spot**: the decoder hit frames it couldn't read; you'd hear a click, a skip or silence.

Complaints about the cover picture or other metadata don't count: the music is what's checked.

It runs in the background one song at a time, resting between songs so it never hogs the machine,
and only while Library health is on. Each answer is kept with the file's size and modification time,
so a song is decoded again only when it changes (replacing a damaged one clears it).
"""

from __future__ import annotations

import logging
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

log = logging.getLogger("codetta")

DETECTOR = 2  # how songs are judged: a new one checks every song again (2: FLAC's end-of-file padding quirk isn't damage)
TIMEOUT = 600  # seconds for one song: a very long mix on a slow machine
SHORT_BY = 2.0  # seconds: the sound stopping this much before the stated length is "ends early"
REST = 1.0  # rest as long as the last song took (at least this long): never more than half the processor
IDLE = 3600  # nothing left to check: look again in an hour (new or changed songs)
START = 120  # seconds after startup before the first song, so starting up stays quick
_TIME = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")
_NOT_AUDIO = re.compile(r"picture|mimetype|cover|image|mjpeg|png|jpeg|metadata|tag|id3|Last message repeated", re.I)
_ADDR = re.compile(r"\s*@ 0x[0-9a-f]+")
_WRAPPER = re.compile(r"Decoding error:|Error submitting packet|Error while decoding stream|Invalid data found when processing input$", re.I)


def ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def check(path: Path, duration: float | None, binary: str = "ffmpeg") -> tuple[str, str] | None:
    """("ends", "2:37 of 4:47") or ("glitch", what the decoder said), or None when the sound is whole."""
    try:
        p = subprocess.run([binary, "-hide_banner", "-nostdin", "-v", "error", "-stats", "-i", str(path),
                            "-map", "0:a:0", "-f", "null", "-"], capture_output=True, text=True, errors="replace",
                           timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return None  # too long to judge here: not called damaged on a guess
    out = p.stderr.replace("\r", "\n")
    errors = [_ADDR.sub("", ln).strip() for ln in out.splitlines()
              if ln.strip() and not ln.startswith("size=") and not _NOT_AUDIO.search(ln)]
    times = _TIME.findall(out)
    decoded = int(times[-1][0]) * 3600 + int(times[-1][1]) * 60 + float(times[-1][2]) if times else 0.0
    if duration and decoded and decoded < duration - SHORT_BY:
        return "ends", f"{_clock(decoded)} of {_clock(duration)}"
    # ffmpeg's own wrapper line ("Decoding error: Invalid data…") comes with every problem and says nothing
    # of its own. "overread" on the last frame, with the song played to its end, is a padding quirk of some
    # FLAC encoders (whole releases have it), not damage: the sound is all there.
    whole = not duration or decoded >= duration - 0.5
    specific = [e for e in errors if not _WRAPPER.search(e) and not (whole and "overread" in e.lower())]
    if specific or (p.returncode and not decoded):
        return "glitch", (specific[0] if specific else "the sound couldn't be read")[:200]
    return None


def _clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60}:{s % 60:02d}"


class DamageStore:
    """What each song's check found, kept with its size and modification time (``damage.sqlite3``)."""

    def __init__(self, file: Path | None) -> None:
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(file) if file else ":memory:", check_same_thread=False)
        if self.db.execute("PRAGMA user_version").fetchone()[0] != DETECTOR:  # judged another way since: again
            self.db.execute("DROP TABLE IF EXISTS songs")
            self.db.execute(f"PRAGMA user_version={DETECTOR}")
        self.db.execute("CREATE TABLE IF NOT EXISTS songs (path TEXT PRIMARY KEY, size INTEGER, mtime INTEGER, "
                        "problem TEXT, detail TEXT, checked REAL)")
        self.db.commit()

    def known(self) -> dict[str, tuple[int, int]]:
        with self.lock:
            return {p: (s, m) for p, s, m in self.db.execute("SELECT path, size, mtime FROM songs")}

    def record(self, path: str, size: int, mtime: int, found: tuple[str, str] | None) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO songs VALUES (?,?,?,?,?,?)",
                            (path, size, mtime, found[0] if found else None, found[1] if found else None, time.time()))
            self.db.commit()

    def forget(self, paths: Iterable[str]) -> None:
        with self.lock:
            self.db.executemany("DELETE FROM songs WHERE path=?", [(p,) for p in paths])
            self.db.commit()

    def damaged(self) -> list[tuple[str, str, str]]:
        """(path, "ends" or "glitch", detail) for every song found damaged."""
        with self.lock:
            return list(self.db.execute("SELECT path, problem, detail FROM songs WHERE problem IS NOT NULL ORDER BY path"))

    def counts(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM songs").fetchone()[0]


class DamageChecker:
    """Decodes the library's songs in the background, one at a time, those never checked or changed since.

    ``songs()`` lists (path, size, mtime, duration) for every song; ``resolve(path)`` gives its file;
    ``enabled()`` says whether to run now (Library health on, this check on, not mid-way through a scan)."""

    def __init__(self, store: DamageStore, songs: Callable[[], list[tuple[str, int, int, float]]],
                 resolve: Callable[[str], Path], enabled: Callable[[], bool], binary: str | None = None,
                 start: float = START, idle: float = IDLE) -> None:
        self.store, self.songs, self.resolve, self.enabled = store, songs, resolve, enabled
        self.binary = binary or ffmpeg()
        self.start_after, self.idle = start, idle
        self.active = False
        self.total = 0  # songs it covers, for the same
        self.left = 0  # songs still to check, for the page
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def due(self) -> list[tuple[str, int, int, float]]:
        songs = self.songs()
        known = self.store.known()
        here = {p for p, *_ in songs}
        gone = [p for p in known if p not in here]
        if gone:
            self.store.forget(gone)
        return [s for s in songs if known.get(s[0]) != (s[1], s[2])]

    def step(self) -> float | None:
        """Check the next song that's due; how long it took, or None when there's nothing to do."""
        if not self.binary or not self.enabled():
            return None
        due = self.due()
        self.left, self.total = len(due), len(self.songs())
        if not due:
            return None
        path, size, mtime, duration = due[0]
        began = time.monotonic()
        try:
            found = check(self.resolve(path), duration, self.binary)
        except (OSError, ValueError) as exc:  # gone or unreadable meanwhile: the other checks say so
            log.info("Couldn't check %s for damage: %s", path, exc)
            found = None
        self.store.record(path, size, mtime, found)
        self.left = len(due) - 1
        return time.monotonic() - began

    def live(self) -> dict | None:
        """How far it is, for the bell; None when everything has been checked."""
        return {"done": self.total - self.left, "total": self.total} if self.active and self.binary and self.left > 0 else None

    def start(self) -> None:
        if not self.binary or (self._thread and self._thread.is_alive()):
            return
        self.active = True
        self._thread = threading.Thread(target=self._run, name="codetta-damage", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.active = False
        self._wake.set()

    def nudge(self) -> None:
        self._wake.set()

    def _run(self) -> None:
        self._wake.wait(self.start_after)
        self._wake.clear()
        while self.active:
            try:
                took = self.step()
            except Exception:  # noqa: BLE001 - a bad song never stops the rest
                log.exception("Damaged-audio check failed")
                took = None
            self._wake.wait(max(REST, took) if took is not None else self.idle)
            self._wake.clear()
