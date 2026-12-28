"""Copies a browser can play, of songs it can't: DSF, WMA, WavPack and the like, converted to FLAC.

Made with ffmpeg the first time a song is played, and kept in ``converted/`` in the config folder (a
size-capped cache: the ones not played for longest go first), so a copy can be sent in parts, like any
file: an iPhone won't play a sound that can't be, and nor could anyone skip through it. The song itself
is only ever read. The page asks for a copy when its browser can't play the file (js/player.js).
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import subprocess  # nosec B404: runs only ffmpeg, never a shell
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from codetta.core.loudness import INPUT_LIMITS

MAX_BYTES = 2 * 1024 ** 3  # about 40 DSD songs, or 80 others
MAX_JOBS = 2
TIMEOUT_SECONDS = 600
DSD = {".dsf", ".dff"}
LOSSY = {".wma", ".mpc", ".mp+", ".mp2", ".mp3", ".ogg", ".oga", ".opus"}
MAX_RATE = 192_000  # browsers play FLAC up to here


class ConvertError(Exception):
    """The song couldn't be converted; the message is for people."""


def _run(cmd: list[str]) -> bool:
    try:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,  # noqa: S603
                              timeout=TIMEOUT_SECONDS, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class PlayableCopies:
    def __init__(self, ffmpeg: str | None, folder: Path, max_bytes: int = MAX_BYTES,
                 run: Callable[[list[str]], bool] = _run) -> None:
        self.ffmpeg, self.folder, self.max_bytes, self._run = ffmpeg, Path(folder), max_bytes, run
        self._slots = threading.BoundedSemaphore(MAX_JOBS)
        self._lock = threading.Lock()
        self._making: dict[str, threading.Lock] = {}  # one at a time per song: whoever asks meanwhile gets the same copy
        with contextlib.suppress(OSError):  # left by a restart in the middle of one
            for f in self.folder.glob("*.part"):
                f.unlink()

    @property
    def available(self) -> bool:
        return bool(self.ffmpeg)

    def get(self, song: Path, sample_rate: int | None = None) -> Path:
        """The song as FLAC, made now if there's no copy of it as it is today."""
        if not self.ffmpeg:
            raise ConvertError("This server can't convert songs: ffmpeg isn't installed.")
        st = song.stat()
        name = hashlib.sha256(f"{song}\0{st.st_size}\0{st.st_mtime_ns}".encode("utf-8", "surrogateescape")).hexdigest()[:40]
        copy = self.folder / f"{name}.flac"
        with self._lock:
            making = self._making.setdefault(name, threading.Lock())
        try:
            with making:
                if copy.is_file():
                    with contextlib.suppress(OSError):
                        os.utime(copy)  # played again: among the last to go
                    return copy
                with self._slots:
                    self._make(song, copy, sample_rate)
        finally:
            with self._lock:
                self._making.pop(name, None)
        self._prune(copy)
        return copy

    def _make(self, song: Path, copy: Path, sample_rate: int | None) -> None:
        kind = song.suffix.lower()
        how: list[str] = []
        if kind in DSD:
            # One bit, millions of times a second, becomes 24 bits at 88.2 kHz: all there is to hear, without
            # most of the noise DSD has above that.
            how = ["-ar", "88200", "-sample_fmt", "s32"]
        elif kind in LOSSY:
            how = ["-sample_fmt", "s16"]
        elif sample_rate and sample_rate > MAX_RATE:
            how = ["-ar", "96000"]
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            fd, part = tempfile.mkstemp(suffix=".part", dir=self.folder)
            os.close(fd)
        except OSError as exc:
            raise ConvertError("There's no room to convert this song.") from exc
        try:
            ok = self._run([self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *INPUT_LIMITS, "-i", f"file:{song}",
                            "-map", "0:a:0", "-vn", "-map_metadata", "-1", *how, "-c:a", "flac", "-compression_level", "3", "-f", "flac", part])
            if not ok or not os.path.getsize(part):
                raise ConvertError("This song couldn't be converted.")
            os.replace(part, copy)
        except OSError as exc:
            raise ConvertError("This song couldn't be converted.") from exc
        finally:
            with contextlib.suppress(OSError):
                os.unlink(part)

    def _prune(self, keep: Path) -> None:
        """Remove the copies not played for longest until the rest fit."""
        files = []
        with contextlib.suppress(OSError):
            for f in self.folder.glob("*.flac"):
                with contextlib.suppress(OSError):
                    st = f.stat()
                    files.append((st.st_mtime, st.st_size, f))
        total = sum(size for _, size, _ in files)
        for _, size, f in sorted(files):
            if total <= self.max_bytes:
                break
            if f != keep:
                with contextlib.suppress(OSError):
                    f.unlink()
                    total -= size
