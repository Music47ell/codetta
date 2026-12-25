"""Artist pages in Home: each artist, with their albums, the albums they're on and their songs.

Worked out once per catalogue (core/subsonic.py ``Catalog``), from the same properly tagged albums and
songs as the rest of Home. A credit naming several artists is split the way an artist tap splits it
(core/artists.py ``resolve``): "Jeezy & Metro Boomin" puts the album on Jeezy's page and Metro Boomin's,
each marked "with" the other, while "Simon & Garfunkel" and "Tyler, The Creator" stay whole. A folder
filed for several artists together doesn't get a page of its own: its artists do.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from codetta.core.artists import resolve
from codetta.core.subsonic import artist_id, sfold

VARIOUS = {"various artists", "various", "va", "verschiedene interpreten", "artistes divers", "varios artistas"}
SINGLE_MAX = 3  # songs: an album this short with no release type tag is a single or EP


@dataclass
class ArtistPage:
    id: str
    name: str
    mbid: str = ""
    albums: list[str] = field(default_factory=list)  # album IDs where they're an album artist
    with_: dict[str, list[str]] = field(default_factory=dict)  # album ID -> the other album artists
    appears: list[str] = field(default_factory=list)  # albums they're only on as a song's artist
    songs: list[str] = field(default_factory=list)  # song paths they're credited on


_ARTICLE = re.compile(r"^(the|el|la|los|las|le|les) (?=.)")


def letters(name: str) -> str:
    """What an artist files under in a list: "The Beatles" under B, as music apps do."""
    folded = sfold(name)
    return _ARTICLE.sub("", folded) or folded


def _tag_list(tags: dict, key: str) -> list[str]:
    v = tags.get(key)
    vals = v if isinstance(v, list) else [v] if v else []
    return [str(x).strip() for x in vals if str(x or "").strip()]


def kind_of(album_tags: dict, songs: int) -> str:
    """ "album", "single" or "ep": MusicBrainz's release type when the tags have it, else by length."""
    rtype = " ".join(_tag_list(album_tags, "releasetype")).lower()
    if "single" in rtype:
        return "single"
    if rtype.split()[:1] == ["ep"] or " ep" in f" {rtype}":
        return "ep"
    if "album" in rtype or "compilation" in rtype:
        return "album"
    return "single" if songs <= SINGLE_MAX else "album"


def build(cat, albums: Iterable[dict], songs: Iterable, folders: dict[str, str]) -> dict[str, ArtistPage]:
    """Every artist with a page, by ID. ``albums``: Home's album list (dicts with "id"); ``songs``: Home's
    songs (catalogue ``Song``s); ``folders``: the library's artist folders (core/artists.py ``top_folders``)."""
    def known(name: str) -> int:
        a = cat.artists.get(artist_id(name))
        return len(a.albums) + len(a.appears) if a else 0

    split: dict[tuple[str, ...], list[dict]] = {}

    def people(credits: list[str]) -> list[dict]:
        key = tuple(credits)
        if key not in split:
            split[key] = [p for p in resolve(credits, known, folders)
                          if not p.get("together") and sfold(p["name"]) not in VARIOUS and sfold(p["name"])]
        return split[key]

    pages: dict[str, ArtistPage] = {}

    def page(name: str) -> ArtistPage:
        aid = artist_id(name)
        p = pages.get(aid)
        if p is None:
            known_artist = cat.artists.get(aid)
            p = pages[aid] = ArtistPage(aid, known_artist.name if known_artist else name, known_artist.mbid if known_artist else "")
        return p

    home = {a["id"] for a in albums}
    for aid in home:
        album = cat.albums[aid]
        tags = album.tags or {}
        credits = _tag_list(tags, "albumartists") or [cat.artists[x].name for x in album.artist_ids if x in cat.artists]
        who = people(credits)
        for person in who:
            p = page(person["name"])
            if aid not in p.with_:
                p.albums.append(aid)
                p.with_[aid] = [o["name"] for o in who if o is not person]
    for s in songs:
        tags = s.track.get("tags") or {}
        credits = _tag_list(tags, "artists") or _tag_list(tags, "artist")
        for person in people(credits):
            p = page(person["name"])
            p.songs.append(s.path)
            if s.album_id in home and s.album_id not in p.with_ and s.album_id not in p.appears:
                p.appears.append(s.album_id)
    return pages
