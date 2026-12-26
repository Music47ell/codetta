"""Surround sound: is a song Dolby Atmos, or 5.1, 7.1 and so on?

Atmos music comes as Dolby Digital Plus inside an .m4a ("ec-3"), and says so itself, in two places:

- the file's header (the ``dec3`` box): a flag after the list of streams;
- the sound: every frame starts with the same flag (``addbsi``).

Both are read (ETSI TS 102 366 annexes E and F, TS 103 420 section 8), because programs that copy the
sound into a new file often leave the first one out. Nothing is decoded, and nothing is guessed from
names: a file that doesn't say it's Atmos isn't called that.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

ATMOS = "Dolby Atmos"
DOLBY = {"ac-3": "Dolby Digital", "ec-3": "Dolby Digital Plus", "ac-4": "Dolby AC-4"}  # what's inside an .m4a
LAYOUTS = {3: "3.0", 4: "4.0", 5: "5.0", 6: "5.1", 7: "6.1", 8: "7.1"}  # channels, the way music files count them
_FRONT = (2, 1, 2, 3, 3, 4, 4, 5)  # acmod: channels without the subwoofer's
_BLOCKS = (1, 2, 3, 6)
_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl"}
_HEADER_MAX = 4096  # a stsd box is well under this; a broken file mustn't make us read more
_FRAMES = 6  # looked at in the sound itself: Atmos marks every one


def dolby(codec: str | None) -> str:
    """"Dolby Digital Plus" for a codec that's Dolby's, else ""."""
    return DOLBY.get((codec or "").lower(), "")


def layout(track: dict) -> str:
    """"Dolby Atmos", "5.1", "7.1"…; "" for stereo, mono and what isn't known."""
    if track.get("atmos"):
        return ATMOS
    n = track.get("channels") or 0
    return LAYOUTS.get(n) or (f"{n} ch" if n > 8 else "")


def search_words(track: dict) -> list[str]:
    """What a surround song is found by in Search ("sound: atmos"); [] for stereo."""
    name = layout(track)
    bed = LAYOUTS.get(track.get("channels") or 0, "")
    return list(dict.fromkeys(x for x in (name, bed, "surround") if x)) if name else []


class _Bits:
    """Reads a few bits at a time. Past the end is an error, never a zero."""

    def __init__(self, data: bytes) -> None:
        self.data, self.at = data, 0

    def left(self) -> int:
        return len(self.data) * 8 - self.at

    def get(self, n: int) -> int:
        if n > self.left():
            raise EOFError
        first, end = self.at // 8, (self.at + n + 7) // 8
        value = int.from_bytes(self.data[first:end]) >> (end * 8 - self.at - n)
        self.at += n
        return value & ((1 << n) - 1)

    def maybe(self, n: int) -> None:
        """A field that's only there when the bit before it says so."""
        if self.get(1):
            self.get(n)


@dataclass
class Sound:
    channels: int = 0
    atmos: bool = False
    kbps: int = 0


def read_dec3(data: bytes) -> Sound:
    """What a ``dec3`` box says."""
    b = _Bits(data)
    kbps = b.get(13)
    channels = 0
    for i in range(b.get(3) + 1):
        b.get(2 + 5 + 1 + 1 + 3)  # rate, version, reserved, asvc, kind of service
        acmod, lfe = b.get(3), b.get(1)
        b.get(3)
        n = _FRONT[acmod] + lfe
        if b.get(4):  # more channels in dependent streams: which ones
            places = b.get(9)
            # Pairs (Lc/Rc, Lrs/Rrs, Lsd/Rsd, Lw/Rw, Lvh/Rvh) count twice; Cs, Ts, Cvh and a second subwoofer once.
            n += sum(2 if bit in (0, 1, 4, 5, 6) else 1 for bit in range(9) if places >> bit & 1)
        else:
            b.get(1)
        if i == 0:
            channels = n
    atmos = False
    if b.left() >= 16:
        b.get(7)
        atmos = bool(b.get(1)) and b.get(8) > 0
    return Sound(channels, atmos, kbps)


def frame_says(frame: bytes) -> bool:
    """Does this Dolby Digital Plus frame (from its sync word on) carry Atmos?"""
    b = _Bits(frame)
    if b.get(16) != 0x0B77:
        raise ValueError("not a frame")
    kind = b.get(2)
    b.get(3 + 11)
    rate = b.get(2)
    if rate == 3:
        b.get(2)
        blocks = 3
    else:
        blocks = b.get(2)
    acmod, lfe, version = b.get(3), b.get(1), b.get(5)
    if not 11 <= version <= 16:
        raise ValueError("plain Dolby Digital")
    dual = acmod == 0
    for _ in range(2 if dual else 1):
        b.get(5)
        b.maybe(8)
    if kind == 1:
        b.maybe(16)
    if b.get(1):  # how to mix it down
        if acmod > 2:
            b.get(2)
            if acmod & 1:
                b.get(6)
        if acmod & 4:
            b.get(6)
        if lfe:
            b.maybe(5)
        if kind == 0:
            b.maybe(6)
            if dual:
                b.maybe(6)
            b.maybe(6)
            mix = b.get(2)
            if mix == 1:
                b.get(5)
            elif mix == 2:
                b.get(12)
            elif mix == 3:
                b.get(8 * (b.get(5) + 2))
            if acmod < 2:
                b.maybe(14)
                if dual:
                    b.maybe(14)
            if b.get(1):
                if blocks == 0:
                    b.get(5)
                else:
                    for _ in range(_BLOCKS[blocks]):
                        b.maybe(5)
    if b.get(1):  # about the programme
        b.get(5)
        if acmod == 2:
            b.get(4)
        if acmod >= 6:
            b.get(2)
        b.maybe(8)
        if dual:
            b.maybe(8)
        if rate < 3:
            b.get(1)
    if kind == 0 and blocks != 3:
        b.get(1)
    if kind == 2 and (blocks == 3 or b.get(1)):
        b.get(6)
    if not b.get(1):
        return False
    more = _Bits(b.get(8 * (n := b.get(6) + 1)).to_bytes(n))
    if more.left() < 16:
        return False
    more.get(7)
    return bool(more.get(1)) and more.get(8) > 0


def _boxes(f: BinaryIO, start: int, end: int):
    """(name, where its contents start, where they end) of each box between two places in the file."""
    at = start
    while at + 8 <= end:
        f.seek(at)
        head = f.read(16)
        if len(head) < 8:
            return
        size, name, skip = int.from_bytes(head[:4]), head[4:8], 8
        if size == 1 and len(head) == 16:
            size, skip = int.from_bytes(head[8:]), 16
        elif size == 0:
            size = end - at
        if size < skip:
            return
        yield name, at + skip, min(at + size, end)
        at += size


def _sound_track(f: BinaryIO, start: int, end: int) -> dict[bytes, tuple[int, int]] | None:
    """The boxes of the first track that holds Dolby Digital Plus: its ``stsd``, ``stco``…"""
    for name, a, b in _boxes(f, start, end):
        if name == b"stbl":
            table = {n: (x, y) for n, x, y in _boxes(f, a, b)}
            if b"stsd" in table:
                x, y = table[b"stsd"]
                f.seek(x)
                if b"ec-3" in f.read(min(y - x, _HEADER_MAX)):
                    return table
        elif name in _CONTAINERS and (found := _sound_track(f, a, b)):
            return found
    return None


def _in_the_sound(f: BinaryIO, at: int) -> bool:
    for _ in range(_FRAMES):
        f.seek(at)
        head = f.read(768)
        if len(head) < 8:
            return False
        if frame_says(head):
            return True
        at += ((head[2] & 7) << 8 | head[3]) * 2 + 2  # this frame's length
    return False


def look(path: str | Path) -> Sound:
    """The sound of an .m4a with Dolby Digital Plus in it, as far as it can be told. Reads a few KB of the file."""
    sound = Sound()
    try:
        with open(path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            table = _sound_track(f, 0, size)
            if not table:
                return sound
            a, b = table[b"stsd"]
            f.seek(a)
            stsd = f.read(min(b - a, _HEADER_MAX))
            if (i := stsd.find(b"dec3")) >= 4:
                sound = read_dec3(stsd[i + 4:i - 4 + int.from_bytes(stsd[i - 4:i])])
            if sound.atmos:
                return sound
            start = None
            for name, width in ((b"stco", 4), (b"co64", 8)):
                if name in table:
                    f.seek(table[name][0] + 4)
                    head = f.read(4 + width)
                    if int.from_bytes(head[:4]) and len(head) == 4 + width:
                        start = int.from_bytes(head[4:])
            if start is None:  # in pieces (made for streaming): the sound starts with the first mdat
                start = next((x for n, x, _ in _boxes(f, 0, size) if n == b"mdat"), None)
            if start is not None:
                sound.atmos = _in_the_sound(f, start)
    except (OSError, EOFError, ValueError, OverflowError, RecursionError):
        pass  # broken or unusual: what was read before that still stands
    return sound
