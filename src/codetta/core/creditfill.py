"""Who made it, for songs that don't say: the credits MusicBrainz has, put into files matched before.

Only songs without a single credit are looked at, only the credit tags are written, and only where the file's own
MusicBrainz ID says exactly which song of the release it is: nothing is guessed, and nothing else in the file changes.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from codetta.core.atomicwrite import atomic_write
from codetta.core.musicbrainz import MBID_RE, release_tracks, track_tags
from codetta.core.songcredits import ROLES
from codetta.core.tagmap import is_tag_supported

KEPT = ("album", "musicbrainz_releasetrackid", "musicbrainz_trackid")  # all that's needed of a song: there can be thousands
ASK_AGAIN = 30 * 86400  # an album MusicBrainz had nothing for is asked about again after this long


def _first(tags: dict, key: str) -> str:
    return str((tags.get(key) or [""])[0]).strip()


def missing(tracks) -> dict[str, list[tuple[str, dict]]]:
    """Matched songs with no credits: release ID -> [(path, details)] (``tracks``: the index's (path, details))."""
    out: dict[str, list[tuple[str, dict]]] = {}
    for path, track in tracks:
        tags = track.get("tags") or {}
        release = _first(tags, "musicbrainz_albumid").lower()
        if MBID_RE.match(release) and not any(v.strip() for role in ROLES for v in tags.get(role) or []):
            out.setdefault(release, []).append((path, {"format": track.get("format"), "tags": {k: tags[k] for k in KEPT if k in tags}}))
    return out


def credits_for(release: dict, songs: list[tuple[str, dict]]) -> dict[str, dict[str, list[str]]]:
    """path -> the credits to write, for the songs this release has some for."""
    by_id: dict[str, object] = {}
    for t in release_tracks(release):
        by_id[t.id] = t
        by_id.setdefault((t.track.get("recording") or {}).get("id") or "", t)
    out = {}
    for path, track in songs:
        tags = track.get("tags") or {}
        t = next((by_id[i] for k in ("musicbrainz_releasetrackid", "musicbrainz_trackid") if (i := _first(tags, k).lower()) in by_id and i), None)
        if t is None:
            continue
        found = track_tags(release, t)
        new = {role: found[role] for role in ROLES if found.get(role) and is_tag_supported(track.get("format") or "", role)}
        if new:
            out[path] = new
    return out


class Asked:
    """Which releases were asked about, and when, so a second go doesn't ask for all of them again."""

    def __init__(self, file: Path) -> None:
        self.file, self.lock = file, threading.Lock()
        try:
            data = json.loads(file.read_text("utf-8"))
            self.at = {str(k): float(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except (OSError, ValueError, TypeError):
            self.at = {}

    def lately(self, release: str) -> bool:
        return time.time() - self.at.get(release, 0) < ASK_AGAIN

    def add(self, release: str) -> None:
        with self.lock:
            self.at[release] = time.time()
            atomic_write(self.file, json.dumps(self.at))
