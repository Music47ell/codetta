"""Damaged audio (Library health): songs whose sound is broken, found by playing them through.

A file can open and show its tags while the audio inside is damaged: a download cut short, a bad
copy, a dying disk. Codetta decodes each song once with ffmpeg (as fast as the processor allows,
about a thousand times real time, so a whole album in a few seconds) and notes what went wrong:

- **Ends early**: the sound stops well before the length the file says it has (cut short).
- **A damaged spot**: the decoder hit frames it couldn't read; you'd hear a click, a skip or silence,
  and the detail says roughly where it starts.

FLAC files also carry a checksum of their decoded sound in their own header. Codetta checks it too
when ffmpeg can: a matching checksum means the sound is whole (even if a stray tag at the end makes
the decoder complain), and a mismatch catches quiet corruption that decodes without an error.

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


def _flac_md5(path: Path) -> tuple[int, str] | None:
    """A FLAC file's sample size and its stored MD5 (STREAMINFO), or None (not FLAC, no checksum, unreadable)."""
    try:
        with path.open("rb") as f:
            if f.read(4) != b"fLaC":
                return None
            hdr = f.read(4)
            if len(hdr) < 4:
                return None
            kind, length = hdr[0] & 0x7f, int.from_bytes(hdr[1:4], "big")
            if kind != 0 or length < 34:
                return None
            info = f.read(34)
    except OSError:
        return None
    if len(info) < 34:
        return None
    x = int.from_bytes(info[10:18], "big")
    bits = ((x >> 36) & 0x1F) + 1
    md5 = info[18:34].hex()
    return (bits, md5) if bits and md5 != "0" * 32 else None


def _run(binary: str, path: Path, out_args: list[str]):
    return subprocess.run([binary, "-hide_banner", "-nostdin", "-v", "error", "-stats", "-i", str(path),
                           "-map", "0:a:0", *out_args], capture_output=True, text=True, errors="replace",
                          timeout=TIMEOUT)


def _parse(out: str) -> tuple[float, list[tuple[float | None, str]]]:
    """Decoded seconds, and the decoder's complaints (with the last progress time seen before each)."""
    decoded, last_time = 0.0, None
    errors: list[tuple[float | None, str]] = []
    for raw in out.replace("\r", "\n").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _TIME.search(line)
        if m:
            t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            decoded = t
            if line.startswith("size=") or line.startswith("frame="):
                last_time = t
                continue
        if line.startswith("size=") or line.startswith("frame="):
            continue
        if not _NOT_AUDIO.search(line):
            errors.append((last_time, _ADDR.sub("", line).strip()))
    return decoded, errors


def check(path: Path, duration: float | None, binary: str = "ffmpeg") -> tuple[str, str] | None:
    """("ends", "2:37 of 4:47"), ("glitch", "at 1:12: …"), ("checksum", …), or None when the sound is whole."""
    # A FLAC's own checksum: when it matches, the decoded sound is exactly what was encoded.
    flac = _flac_md5(path)
    if flac:
        bits, expected = flac
        codec = "pcm_s16le" if bits <= 16 else "pcm_s24le" if bits <= 24 else "pcm_s32le"
        try:
            p = _run(binary, path, ["-c:a", codec, "-f", "md5", "-"])
        except subprocess.TimeoutExpired:
            return None
        found = re.search(r"MD5=([0-9a-fA-F]{32})", getattr(p, "stdout", "") or "")
        if found:
            if found.group(1).lower() == expected:
                return None  # the audio is whole; stray tag/decoder chatter at the end doesn't matter
            decoded, _errors = _parse(p.stderr)
            if duration and decoded and decoded < duration - SHORT_BY:
                return "ends", f"{_clock(decoded)} of {_clock(duration)}"
            return "checksum", "the sound doesn't match the file's checksum"
        # ffmpeg without the md5 muxer or PCM encoder: fall back to listening for errors below.
    try:
        p = _run(binary, path, ["-f", "null", "-"])
    except subprocess.TimeoutExpired:
        return None  # too long to judge here: not called damaged on a guess
    decoded, errors = _parse(p.stderr)
    if duration and decoded and decoded < duration - SHORT_BY:
        return "ends", f"{_clock(decoded)} of {_clock(duration)}"
    # ffmpeg's own wrapper line ("Decoding error: Invalid data…") comes with every problem and says nothing
    # of its own. "overread" on the last frame, with the song played to its end, is a padding quirk of some
    # FLAC encoders (whole releases have it), not damage: the sound is all there.
    whole = not duration or decoded >= duration - 0.5
    specific = [(t, e) for t, e in errors if not _WRAPPER.search(e) and not (whole and "overread" in e.lower())]
    if specific:
        t, e = specific[0]
        return "glitch", (f"at {_clock(t)}: {e}" if t is not None else e)[:200]
    if p.returncode and not decoded:
        return "glitch", "the sound couldn't be read"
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

    def clear(self, paths: Iterable[str] | None = None) -> None:
        """Forget the answers for these songs (or every song) so they are checked again."""
        with self.lock:
            if paths is None:
                self.db.execute("DELETE FROM songs")
            else:
                self.db.executemany("DELETE FROM songs WHERE path=?", [(p,) for p in paths])
            self.db.commit()

    def damaged(self) -> list[tuple[str, str, str]]:
        """(path, "ends" / "glitch" / "checksum", detail) for every song found damaged."""
        with self.lock:
            return list(self.db.execute("SELECT path, problem, detail FROM songs WHERE problem IS NOT NULL ORDER BY path"))

    def damaged_paths(self) -> frozenset[str]:
        with self.lock:
            return frozenset(p for (p,) in self.db.execute("SELECT path FROM songs WHERE problem IS NOT NULL"))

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

    def check_now(self, rels: Iterable[str], durations: dict[str, float] | None = None) -> list[dict]:
        """Check these songs right now (Test audio), remembering the answers. Skips unreadable paths."""
        if not self.binary:
            return []
        if durations is None:
            durations = {p: d for p, _, _, d in self.songs()}
        out = []
        for rel in rels:
            try:
                target = self.resolve(rel)
                st = target.stat()
                found = check(target, durations.get(rel), self.binary)
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
            self.store.record(rel, st.st_size, st.st_mtime_ns, found)
            out.append({"path": rel, "kind": found[0] if found else None, "detail": found[1] if found else ""})
        return out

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
