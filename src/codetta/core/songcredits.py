"""Who made a song, and what else they made: the cards under the player.

Everything comes from the tags the files already have (a match on MusicBrainz or Discogs writes them), through the
music apps' catalogue: nothing is looked up online while you listen.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from codetta.core.subsonic import sfold

# Tag -> role, in the order a song's credits are listed. The page turns the roles into words.
ROLES = ("composer", "writer", "lyricist", "producer", "arranger", "conductor", "remixer", "mixer", "djmixer", "engineer")
MAX_MORE = 12  # songs on the "More from these people" shelf
PER_PERSON = 2  # ... of one person, from one album


@dataclass(slots=True)
class Person:
    name: str
    songs: dict[str, list[str]] = field(default_factory=dict)  # path -> their roles on it


def people_of(tags: dict) -> dict[str, tuple[str, list[str]]]:
    """Everyone a song credits: folded name -> (name, roles). Some taggers put several in one value, with ";"."""
    out: dict[str, tuple[str, list[str]]] = {}
    for role in ROLES:
        for value in tags.get(role) or []:
            for name in (n.strip() for n in str(value).split(";")):
                if not name:
                    continue
                roles = out.setdefault(sfold(name), (name, []))[1]
                if role not in roles:
                    roles.append(role)
    return out


def build(songs) -> dict[str, Person]:
    """Every credited person and their songs, in the songs' order (``songs``: the catalogue's)."""
    index: dict[str, Person] = {}
    for s in songs:
        for key, (name, roles) in people_of(s.track.get("tags") or {}).items():
            index.setdefault(key, Person(name)).songs[s.path] = roles
    return index


def facts(tags: dict) -> dict:
    """What the file says about the song and its release, empty things left out. A BPM of 0 is a tagger's "don't know"."""
    def first(key: str) -> str:
        return str((tags.get(key) or [""])[0]).strip()

    try:
        bpm = round(float(first("bpm").replace(",", ".")))
    except (ValueError, OverflowError):
        bpm = 0
    out = {"album": first("album"), "released": first("date") or first("originaldate"), "label": ", ".join(dict.fromkeys(tags.get("label") or [])),
           "genres": [g for g in tags.get("genre") or [] if g][:6], "bpm": bpm if 20 <= bpm <= 400 else 0, "key": first("initialkey")}
    return {k: v for k, v in out.items() if v}


def _same(tags: dict) -> tuple[str, str]:
    return tuple(sfold((tags.get(k) or [""])[0]) for k in ("title", "artist"))


def more_from(song, index: dict[str, Person], by_path: dict) -> list[dict]:
    """Other songs by the people who made ``song``: [{"path", "name", "role"}]. Another artist's come first (that's
    the surprise), then the same artist's other albums, then this album's, taking turns between the people."""
    tags = song.track.get("tags") or {}
    here, mine = sfold((tags.get("artist") or [""])[0]), _same(tags)
    ranked: list[tuple[int, int, int, dict]] = []
    seen_songs = {mine}
    for order, key in enumerate(people_of(tags)):
        person = index.get(key)
        if not person:
            continue
        per_album: dict[str, int] = {}
        turn = 0
        for path, roles in person.songs.items():
            other = by_path.get(path)
            if other is None or path == song.path:
                continue
            theirs = other.track.get("tags") or {}
            if _same(theirs) in seen_songs or per_album.get(other.album_id, 0) >= PER_PERSON:
                continue  # the same song on another release, or enough of this album
            seen_songs.add(_same(theirs))
            per_album[other.album_id] = per_album.get(other.album_id, 0) + 1
            near = 2 if other.album_id == song.album_id else int(sfold((theirs.get("artist") or [""])[0]) == here)
            ranked.append((near, turn, order, {"path": path, "name": person.name, "role": roles[0]}))
            turn += 1
            if turn >= MAX_MORE:
                break
    ranked.sort(key=lambda x: x[:3])
    return [x[3] for x in ranked[:MAX_MORE]]
