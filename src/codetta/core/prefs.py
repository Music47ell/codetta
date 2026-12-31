"""Each person's preferences, kept with their account so every browser they sign in on matches:
Safari, the same Codetta added to the Home Screen (which keeps its own storage on an iPhone), a
computer. The page keeps working from its own copy (localStorage) and sends each change here.

Only known preference names are kept (theme, language, album colours...), never where you left off
on a device (volume, the queue). A preference reset to its default is kept as None, so another
device doesn't bring its old value back.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from codetta.core.atomicwrite import atomic_write

# The page's names for them (localStorage keys).
SYNCED = frozenset({
    "codetta-theme", "codetta-black", "codetta-lang", "codetta-folder-view", "codetta-layout", "codetta-yours-menu", "codetta-az",
    "codetta-advanced", "codetta-console-look", "codetta-album-bg", "codetta-album-cover", "codetta-design", "codetta-player-bg", "codetta-mark-heart", "codetta-mark-star", "codetta-mark-badge", "codetta-lyrics-found", "codetta-lyrics-save", "codetta-motion", "codetta-autoplay", "codetta-autoplay-mode",
    "codetta-smart-shuffle", "codetta-next-up", "codetta-bit-perfect", "codetta-quality-badges", "codetta-show-surround", "codetta-show-ratings", "codetta-show-tags", "codetta-show-filenames", "codetta-show-formats",
    "codetta-home-off", "codetta-home-order", "codetta-side-off", "codetta-player-off", "codetta-album-off", "codetta-library-off", "codetta-columns", "codetta-album-tags", "codetta-tasks-home", "codetta-bring-back-play",
    "codetta-festive", "codetta-festive-snow", "codetta-festive-bank",
    "codetta-stats-period", "codetta-yours-played",
    "codetta-missing-off", "codetta-missing-show", "codetta-acoustid-notice", "codetta-heard-card", "codetta-side-sort", "codetta-quick-actions", "codetta-sort-albums", "codetta-sort-songs", "codetta-sort-genrealbums",
    "codetta-welcomed", "codetta-links", "codetta-link-musicbrainz", "codetta-link-listenbrainz", "codetta-link-rym", "codetta-link-aoty", "codetta-link-discogs",
})
MAX_VALUE = 64
LISTS = {"codetta-home-off", "codetta-home-order", "codetta-side-off", "codetta-player-off", "codetta-album-off", "codetta-library-off", "codetta-columns", "codetta-album-tags"}
MAX_LIST = 200  # several short words with commas between: which parts of the page are off, and Home's order
_VALUE = re.compile(r"^[\w .:,+-]*$")  # short words and numbers: these are choices, never text
# Your profiles on other sites (js/profilelinks.js): an https address on that site, or "" for none.
LINK_HOSTS = {"codetta-link-musicbrainz": "musicbrainz.org", "codetta-link-listenbrainz": "listenbrainz.org",
              "codetta-link-rym": "rateyourmusic.com", "codetta-link-aoty": "albumoftheyear.org", "codetta-link-discogs": "discogs.com"}
MAX_LINK = 300


def _fits(name: str, value: str) -> bool:
    host = LINK_HOSTS.get(name)
    if host is None:
        return len(value) <= (MAX_LIST if name in LISTS else MAX_VALUE) and bool(_VALUE.match(value))
    return value == "" or (len(value) <= MAX_LINK and re.fullmatch(
        rf"https://(?:[a-z0-9-]+\.)*{re.escape(host)}(?:[/?#][!-~]*)?", value) is not None)


class PrefStore:
    def __init__(self, file: Path) -> None:
        self.file = file
        self._lock = threading.Lock()
        try:
            data = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        self.people: dict[str, dict[str, str | None]] = {
            user: {k: v for k, v in prefs.items() if k in SYNCED and (v is None or isinstance(v, str))}
            for user, prefs in (data if isinstance(data, dict) else {}).items() if isinstance(prefs, dict)}

    def get(self, user: str) -> dict[str, str | None]:
        return dict(self.people.get(user, {}))

    def set(self, user: str, changes: dict[str, str | None]) -> dict[str, str | None]:
        """Take these changes (None: back to the default). Unknown names and odd values are refused."""
        for k, v in changes.items():
            if k not in SYNCED:
                raise ValueError(f"Not a preference Codetta keeps: {k}")
            if v is not None and not _fits(k, v):
                raise ValueError(f"That isn't a value for {k}")
        with self._lock:
            mine = self.people.setdefault(user, {})
            mine.update(changes)
            atomic_write(self.file, json.dumps(self.people, ensure_ascii=False))
            return dict(mine)

    def forget(self, user: str) -> None:
        with self._lock:
            if self.people.pop(user, None) is not None:
                atomic_write(self.file, json.dumps(self.people, ensure_ascii=False))
