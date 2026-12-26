"""Replace a song's file with another one: a better copy of the same song takes its place.

The new file arrives beside the library first (``Staged``), is compared with the one it would replace, and
is given that one's tags and cover unless its own are wanted. Then ``swap``: the old file goes to Recently
deleted and the new one gets its name (with its own extension) and folder, so its lyrics file, and the
plays, hearts, ratings and playlists that go by the path, are still its own. The old file is only ever
moved, never written to, and any step that fails puts it straight back.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from codetta.core.engine import MetadataEngine, MetadataError
from codetta.core.library import DELETED
from codetta.core.quality import RANK, quality
from codetta.core.surround import ATMOS

KEEP_STAGED = 2 * 3600  # seconds an upload nobody confirmed is kept
# Measured from the sound itself, or about how the file was made: another file's would be wrong on this one.
OF_THE_SOUND = ("replaygain_", "r128_", "encod")  # encoder, encodedby, encodersettings
SAME_LENGTH = 3.0  # seconds two copies of one song may differ by (silence at the end, an encoder's padding)


@dataclass
class Staged:
    path: str  # the song it's for
    file: Path
    ext: str
    at: float = field(default_factory=time.time)


def _track(meta) -> dict:
    return {"format": meta.format, "codec": meta.codec, "bits": meta.bits_per_sample, "sample_rate": meta.sample_rate, "bitrate": meta.bitrate,
            "channels": meta.channels, "atmos": meta.atmos}


def describe(engine: MetadataEngine, file: Path) -> dict:
    """What the page shows of a file: its quality, length, size and what it says it is."""
    meta = engine.load_metadata(file)
    first = lambda k: (meta.tags.get(k) or [""])[0]  # noqa: E731
    q = quality(_track(meta)) or {}
    return {"quality": ATMOS if q.get("sound") == ATMOS else " · ".join(x for x in (q.get("label", ""), q.get("sound", "")) if x), "detail": q.get("detail", ""), "tier": q.get("tier", ""), "kbps": q.get("kbps", 0),
            "duration": meta.duration or 0, "size": file.stat().st_size, "title": first("title"), "artist": first("artist"),
            "track": _track(meta), "md5": meta.audio_md5, "cover": engine.read_artwork(file) is not None}


def warnings(was: dict, now: dict) -> list[str]:
    """What's worth a second look before replacing: "same" (the very same sound), "length" (likely another
    version), "title" (says it's another song), "lower" (not as good as what's there)."""
    from codetta.core.popularity import fold

    out = []
    if was["md5"] and was["md5"] == now["md5"]:
        out.append("same")
    if was["duration"] and now["duration"] and abs(was["duration"] - now["duration"]) > SAME_LENGTH:
        out.append("length")
    if was["title"] and now["title"] and fold(was["title"]) != fold(now["title"]):
        out.append("title")
    if was["tier"] and now["tier"] and (RANK[now["tier"]], now["kbps"] if now["tier"] == "lossy" else 0) < (RANK[was["tier"]], was["kbps"] if was["tier"] == "lossy" else 0):
        out.append("lower")
    return out


def carry_tags(engine: MetadataEngine, old: Path, new: Path) -> list[str]:
    """Give ``new`` the tags and cover of ``old``. What a format can't hold is left out: the names of those tags."""
    had, art = engine.load_with_artwork(old)
    has = engine.load_metadata(new).tags
    sound = lambda k: k.startswith(OF_THE_SOUND)  # noqa: E731
    changes: dict[str, list[str] | None] = {k: None for k in has if k not in had.tags and not sound(k)}
    changes |= {k: v for k, v in had.tags.items() if not sound(k)}
    try:
        if art is not None:
            engine.update_tags_and_artwork(new, changes, art.data)
        else:
            engine.update_tags(new, changes)
        return []
    except MetadataError:
        pass
    if art is not None:
        with contextlib.suppress(MetadataError):
            engine.update_artwork(new, art.data)

    def some(keys: list[str]) -> list[str]:  # halves, down to the ones that don't fit
        if not keys:
            return []
        try:
            engine.update_tags(new, {k: changes[k] for k in keys})
            return []
        except MetadataError:
            return keys if len(keys) == 1 else some(keys[:len(keys) // 2]) + some(keys[len(keys) // 2:])
    return [k for k in some(sorted(changes)) if changes[k]]


def _set_aside(resolve: Callable[[str], Path], rel: str) -> str:
    """Move a library file to Recently deleted; where it is there."""
    from codetta.core.organize import _move_one

    when = time.time()
    while True:  # a second deletion in the same second gets the next one: one folder is one deletion
        kept = f"{DELETED}/{time.strftime('%Y%m%d-%H%M%S', time.localtime(when))}/{rel}"
        if not os.path.lexists(resolve(kept)):
            break
        when += 1
    _move_one(resolve, rel, kept)
    return kept


def swap(resolve: Callable[[str], Path], was: str, now: str, incoming: Path) -> dict:
    """``incoming`` takes the place of ``was``, named ``now``. The undo record; OSError with the old file
    where it was when it can't be done."""
    from codetta.core.organize import _move_lock, _move_one, _rename_no_replace, file_lock

    old, target = resolve(was), resolve(now)
    if now != was and os.path.lexists(target):
        raise FileExistsError(f"There's already a file called “{target.name}” here.")
    # Copied in whole beside the old one first (another disk, usually), so the swap itself is two renames.
    tmp = old.with_name(f".codetta-replace-{secrets.token_hex(6)}{target.suffix[:16]}")
    try:
        shutil.copyfile(incoming, tmp)
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        if tmp.stat().st_size != incoming.stat().st_size:
            raise OSError("The copy came out the wrong size")
        with contextlib.suppress(OSError):
            shutil.copymode(old, tmp)
        with _move_lock, file_lock(old):
            kept = _set_aside(resolve, was)
            try:
                _rename_no_replace(tmp, target)
            except OSError:
                _move_one(resolve, kept, was)
                raise
    finally:
        tmp.unlink(missing_ok=True)
    return {"type": "replace", "was": was, "now": now, "kept": kept}


def unswap(resolve: Callable[[str], Path], record: dict) -> dict:
    """The earlier file back in its place, the newer one to Recently deleted. The record that redoes it."""
    from codetta.core.organize import _move_lock, _move_one, file_lock

    was, now, kept = (str(record.get(k) or "") for k in ("was", "now", "kept"))
    if not os.path.lexists(resolve(kept)):
        raise FileNotFoundError("The file it replaced isn't in Recently deleted any more")
    if not os.path.lexists(resolve(now)):
        raise FileNotFoundError("Moved or deleted since, so it was left alone")
    if was != now and os.path.lexists(resolve(was)):
        raise FileExistsError("Something else now has the old name, so it was left alone")
    with _move_lock, file_lock(resolve(now)):
        aside = _set_aside(resolve, now)
        try:
            _move_one(resolve, kept, was)
        except OSError:
            _move_one(resolve, aside, now)
            raise
    return {"type": "replace", "was": now, "now": was, "kept": aside}
