"""A playlist from a link (Deezer, Spotify, Apple Music) or from a pasted list: its name and songs.

Only the song list is read: titles, artists, albums, lengths. Nothing is played, downloaded or kept
from the service, and no sign-in is used: these are the public pages anyone can open. The songs are
then matched with the library (core/playlistfiles.py ``SongMatcher``), the same way as Spotify's data
export, and the playlist is made from what's there.

- Deezer: its public API (``api.deezer.com/playlist/<id>``), every song.
- Spotify: the public embed page, which lists the first 100 songs (``capped``). The data export
  (Settings → Account → Privacy on Spotify) has them all.
- Apple Music: the public playlist page.
- Pasted: "Artist - Title" lines, or a CSV with title and artist columns (Exportify, TuneMyMusic,
  Soundiiz…).

``get(url) -> bytes | None`` is passed in (the app's https-only, size-limited fetcher), so tests
never touch the internet.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

MAX_SONGS = 5000
MAX_PAGES = 30  # Deezer pages of 400: a safety stop
SPOTIFY_EMBED_MAX = 100

Get = Callable[[str], bytes | None]


class LinkError(Exception):
    """Something to say to the person (not a crash): a link Codetta can't read, a private playlist…"""


@dataclass
class Song:
    title: str
    artist: str
    album: str = ""
    duration: int = 0  # seconds; 0 = unknown
    isrc: str = ""


@dataclass
class Found:
    name: str
    source: str  # "Deezer", "Spotify", "Apple Music", "your list"
    songs: list[Song] = field(default_factory=list)
    capped: bool = False  # the service only showed the first part of a longer playlist

    def out(self) -> dict:
        return {"name": self.name, "source": self.source, "capped": self.capped,
                "songs": [{"title": s.title, "artist": s.artist, "album": s.album, "duration": s.duration} for s in self.songs]}


_DEEZER = re.compile(r"(?:www\.)?deezer\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?playlist/(\d{1,20})", re.I)
_DEEZER_SHORT = re.compile(r"(?:link\.deezer\.com|deezer\.page\.link)/\S+", re.I)
_SPOTIFY = re.compile(r"(?:open\.spotify\.com/(?:intl-[a-z-]+/|embed/)?playlist/|spotify:playlist:)([A-Za-z0-9]{22})", re.I)
_SPOTIFY_SHORT = re.compile(r"spotify\.link/\S+", re.I)
_APPLE = re.compile(r"music\.apple\.com/([a-z]{2})/playlist/(?:[^/?#\s]+/)?(pl\.[A-Za-z0-9.\-]{8,80})", re.I)


def kind_of(text: str) -> str | None:
    """Which service a pasted link is from ("deezer", "spotify", "apple"), or None (then it's a list)."""
    t = text.strip()
    if "\n" in t:
        return None
    if _DEEZER.search(t) or _DEEZER_SHORT.search(t):
        return "deezer"
    if _SPOTIFY.search(t) or _SPOTIFY_SHORT.search(t):
        return "spotify"
    if _APPLE.search(t):
        return "apple"
    return None


def read(text: str, get: Get, resolve: Callable[[str], str] | None = None) -> Found:
    """The playlist a link points to, or the songs in a pasted list. ``resolve``: follows a short
    link (link.deezer.com, spotify.link) to the address it stands for."""
    text = (text or "").strip()
    if not text:
        raise LinkError("Paste a playlist link, or a list of songs.")
    kind = kind_of(text)
    if kind and resolve and (_DEEZER_SHORT.search(text) or _SPOTIFY_SHORT.search(text)):
        m = re.search(r"https?://\S+", text)
        text = resolve(m.group(0) if m else "https://" + text.split()[0])
    if kind == "deezer":
        m = _DEEZER.search(text)
        if not m:
            raise LinkError("That Deezer link doesn't lead to a playlist.")
        return deezer(m.group(1), get)
    if kind == "spotify":
        m = _SPOTIFY.search(text)
        if not m:
            raise LinkError("That Spotify link doesn't lead to a playlist.")
        return spotify(m.group(1), get)
    if kind == "apple":
        m = _APPLE.search(text)
        return apple(m.group(1).lower(), m.group(2), get)
    if re.match(r"^\s*https?://", text):
        raise LinkError("Codetta can read Deezer, Spotify and Apple Music playlist links, or a pasted list of songs.")
    return pasted(text)


# ---- The services --------------------------------------------------------------------------------

def _json(data: bytes | None, what: str):
    if data is None:
        raise LinkError(f"{what} says there's no such playlist. Is it public?")
    try:
        return json.loads(data)
    except ValueError as exc:
        raise LinkError(f"{what} sent something Codetta couldn't read.") from exc


def deezer(pid: str, get: Get) -> Found:
    d = _json(get(f"https://api.deezer.com/playlist/{pid}"), "Deezer")
    if not isinstance(d, dict) or "error" in d:
        raise LinkError("Deezer says there's no such playlist. Is it public?")
    found = Found(str(d.get("title") or "Deezer playlist"), "Deezer")
    page = d.get("tracks") or {}
    for _ in range(MAX_PAGES):
        for t in page.get("data") or []:
            if isinstance(t, dict) and t.get("title"):
                found.songs.append(Song(str(t.get("title") or ""), str((t.get("artist") or {}).get("name") or ""),
                                        str((t.get("album") or {}).get("title") or ""), int(t.get("duration") or 0),
                                        str(t.get("isrc") or "")))
        nxt = page.get("next")
        if not nxt or len(found.songs) >= MAX_SONGS or not str(nxt).startswith("https://api.deezer.com/"):
            break
        page = _json(get(str(nxt)), "Deezer")
    found.songs = found.songs[:MAX_SONGS]
    return found


def _script(html: str, attrs: str) -> str | None:
    m = re.search(rf"<script[^>]*{attrs}[^>]*>(.*?)</script>", html, re.S)
    return m.group(1) if m else None


def spotify(pid: str, get: Get) -> Found:
    data = get(f"https://open.spotify.com/embed/playlist/{pid}")
    if data is None:
        raise LinkError("Spotify says there's no such playlist. Is it public?")
    raw = _script(data.decode("utf-8", "replace"), r'id="__NEXT_DATA__"')
    try:
        entity = json.loads(raw or "")["props"]["pageProps"]["state"]["data"]["entity"]
    except (ValueError, KeyError, TypeError) as exc:
        raise LinkError("Spotify's page has changed, so Codetta can't read this playlist. "
                        "Spotify's data export works instead (Import → From Spotify…).") from exc
    found = Found(str(entity.get("name") or entity.get("title") or "Spotify playlist"), "Spotify")
    for t in entity.get("trackList") or []:
        if isinstance(t, dict) and t.get("title"):
            found.songs.append(Song(str(t["title"]), str(t.get("subtitle") or "").replace(" ", " "), "",
                                    round(int(t.get("duration") or 0) / 1000)))
    found.capped = len(found.songs) >= SPOTIFY_EMBED_MAX
    return found


_ALBUM_SUFFIX = re.compile(r"\s+-\s+(Single|EP)$")


def apple(country: str, pid: str, get: Get) -> Found:
    data = get(f"https://music.apple.com/{country}/playlist/{pid}")
    if data is None:
        raise LinkError("Apple Music says there's no such playlist. Is it public?")
    html = data.decode("utf-8", "replace")
    name = "Apple Music playlist"
    try:
        ld = json.loads(_script(html, r'type="application/ld\+json"') or "")
        name = str(ld.get("name") or name)
    except (ValueError, AttributeError):
        pass
    try:
        server = json.loads(_script(html, r'id="serialized-server-data"') or "")
    except ValueError as exc:
        raise LinkError("Apple Music's page has changed, so Codetta can't read this playlist.") from exc
    found = Found(name, "Apple Music")
    seen: set[str] = set()

    def walk(o) -> None:
        if isinstance(o, dict):
            kind = (o.get("contentDescriptor") or {}).get("kind")
            if o.get("artistName") and o.get("title") and kind == "song":
                key = str((o.get("contentDescriptor") or {}).get("identifiers", {}).get("storeAdamID") or o.get("id") or "")
                if key not in seen:
                    seen.add(key)
                    album = ((o.get("tertiaryLinks") or [{}])[0] or {}).get("title") or ""
                    found.songs.append(Song(str(o["title"]), str(o["artistName"]), _ALBUM_SUFFIX.sub("", str(album)),
                                            round(int(o.get("duration") or 0) / 1000)))
                return
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(server)
    if not found.songs:
        raise LinkError("Codetta couldn't find the songs on that Apple Music page. Is the playlist public?")
    found.songs = found.songs[:MAX_SONGS]
    return found


# ---- A pasted list -------------------------------------------------------------------------------

_DASH = re.compile(r"\s+[-–—]\s+")
TITLE_COLS = ("track name", "title", "track", "song", "name", "song name")
ARTIST_COLS = ("artist name(s)", "artist name", "artist", "artists", "artist(s)")
ALBUM_COLS = ("album name", "album", "album title")


def pasted(text: str) -> Found:
    """Songs from a pasted list: a CSV with a header row (title and artist columns), or one song a
    line as "Artist - Title" (a numbered list's "1." is ignored)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    found = Found("Imported playlist", "your list")
    head = [c.strip().lower() for c in next(csv.reader([lines[0]]), [])] if lines else []
    col = lambda names: next((head.index(n) for n in names if n in head), None)  # noqa: E731
    ti, ar, al = col(TITLE_COLS), col(ARTIST_COLS), col(ALBUM_COLS)
    if ti is not None and ar is not None:
        for row in csv.reader(io.StringIO("\n".join(lines[1:]))):
            if len(row) > max(ti, ar) and row[ti].strip():
                found.songs.append(Song(row[ti].strip(), row[ar].strip().replace(";", ", "),
                                        row[al].strip() if al is not None and len(row) > al else ""))
    else:
        for ln in lines:
            ln = re.sub(r"^\s*\d{1,4}[.)]\s*", "", ln).strip()
            parts = _DASH.split(ln, maxsplit=1)
            if len(parts) == 2 and parts[0] and parts[1]:
                found.songs.append(Song(parts[1].strip(), parts[0].strip()))
    if not found.songs:
        raise LinkError('Codetta couldn\'t read songs from that. Paste one a line, like "Artist - Title", or a CSV export.')
    found.songs = found.songs[:MAX_SONGS]
    return found
