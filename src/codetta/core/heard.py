"""Song recognition (beta): a song you heard, recognised on your phone, comes to Codetta.

On an iPhone, a Shortcut uses iOS's own Recognize Music action (Shazam's, built into the system) and
sends the title and artist; on Android, sharing a song from the Shazam app sends its share text. Codetta
never listens or recognises anything itself, and uses no Shazam service: it only reads what the phone
sends. Then (web/routes/heard.py): in your library, the song goes in a playlist called "Shazamed"; if
not, MusicBrainz says which album it's from, and with Soulseek on, the whole album is fetched, filed by
the Inbox, and the song joins "Shazamed" once it's there.
"""

from __future__ import annotations

import re

PLAYLIST = "Shazamed"
MAX_TEXT = 2000

_URL = re.compile(r"https?://\S+")
# Shazam's own share text: "I used Shazam to discover Come & See Me by PARTYNEXTDOOR. https://www.shazam.com/…"
_SHAZAM = re.compile(r"discover(?:ed)?\s+(?P<title>.+?)\s+by\s+(?P<artist>.+?)\.?\s*(?:https?://|$)", re.I | re.S)
_BY = re.compile(r"^(?P<title>.+?)\s+by\s+(?P<artist>.+)$", re.I | re.S)
_DASH = re.compile(r"\s+[-–—]\s+")


def parse(text: str = "", title: str = "", artist: str = "") -> tuple[str, str] | None:
    """(title, artist) of the song a phone sent: given as such (the Shortcut), or read from a share's
    text (the Shazam app's, "Title by Artist", or "Artist - Title"). None: nothing to go on."""
    title, artist = " ".join((title or "").split())[:300], " ".join((artist or "").split())[:300]
    if title:
        return title, artist
    # Single spaces first: a text of nothing but spaces kept the patterns below busy for 14 seconds.
    text = " ".join((text or "")[:MAX_TEXT].split())
    if m := _SHAZAM.search(text):
        return " ".join(m["title"].split())[:300], " ".join(m["artist"].split()).rstrip(".")[:300]
    text = " ".join(_URL.sub(" ", text).split()).strip(" .")
    if not text:
        return None
    if m := _BY.match(text):
        return m["title"].strip()[:300], m["artist"].strip()[:300]
    parts = _DASH.split(text, maxsplit=1)
    if len(parts) == 2 and all(parts):
        return parts[1].strip()[:300], parts[0].strip()[:300]
    return text[:300], ""
