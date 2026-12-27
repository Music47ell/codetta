"""The small facts an album page shows beside the title: its record label, what kind of release it
is, the edition, whether it's explicit, how many discs. All read from the tags already in the files."""

from __future__ import annotations

import re

# MusicBrainz's release types, as Picard writes them to the "releasetype" tag. "album" itself says
# nothing on an album's page, so it's left out.
TYPES = ("single", "ep", "soundtrack", "compilation", "live", "remix", "dj-mix", "mixtape/street", "demo",
         "spokenword", "audiobook", "audio drama", "interview", "broadcast", "field recording")
_EDITION = re.compile(
    r"[(\[]([^()\[\]]*\b(?:edition|deluxe|remaster(?:ed)?|anniversary|expanded|bonus|version|reissue|mono|stereo|"
    r"collector'?s|special|limited|complete|super)\b[^()\[\]]*)[)\]]\s*$", re.I)
_SEP = re.compile(r"[;,|]")
# Tags an album's page can show as they are, for those who switch them on (js/shown.js ALBUM_TAGS).
MORE = {"catalog": "catalognumber", "barcode": "barcode", "status": "releasestatus", "language": "language", "mood": "mood",
        "grouping": "grouping", "bpm": "bpm", "key": "initialkey", "composer": "composer", "producer": "producer",
        "conductor": "conductor", "copyright": "copyright", "comment": "comment"}
_WHOLE = {"copyright", "comment"}  # sentences: a comma in one doesn't make two of them
MAX_TEXT = 80


def _values(tags: dict, key: str, split: bool = True) -> list[str]:
    v = tags.get(key)
    vals = v if isinstance(v, list) else ([v] if v else [])
    out, seen = [], set()
    for raw in vals:
        for part in (_SEP.split(str(raw)) if split else [str(raw)]):
            part = part.strip()
            if part and part.casefold() not in seen:
                seen.add(part.casefold())
                out.append(part)
    return out


def _first(tags: dict, key: str) -> str:
    v = _values(tags, key, split=False)
    return v[0] if v else ""


def _agreed(songs: list[dict], key: str, split: bool = True) -> list[str]:
    """What the album's songs say for ``key``: those that have it, when they all say the same."""
    said = [v for t in songs if (v := _values(t, key, split))]
    alike = {tuple(sorted(x.casefold() for x in v)) for v in said}
    return said[0] if len(alike) == 1 else []


def edition(name: str) -> str:
    """ "Deluxe edition" from "Rumours (deluxe edition)": the bracket at the end of an album's name,
    when it names an edition."""
    m = _EDITION.search(name or "")
    if not m:
        return ""
    text = m.group(1).strip()
    return text[:1].upper() + text[1:]


def album_facts(name: str, songs: list[dict]) -> dict:
    """``songs``: each song's tags, in album order. The first song speaks for the album's own details; what it
    doesn't say, the others can, as long as they agree."""
    first = songs[0] if songs else {}
    types = [t.lower() for t in _values(first, "releasetype") or _agreed(songs, "releasetype")]
    kinds = [t for t in TYPES if t in types]
    if _first(first, "compilation") == "1" and "compilation" not in kinds:
        kinds.append("compilation")
    advisories = [_first(t, "itunesadvisory") for t in songs]
    explicit = "explicit" if any(a in ("1", "4") for a in advisories) else "clean" if advisories and all(a == "2" for a in advisories) else ""
    discs = {_first(t, "discnumber").split("/")[0] for t in songs} - {""}
    date = _first(first, "date")
    original = _first(first, "originaldate")[:4]
    named = edition(name)
    version = " ".join(_agreed(songs, "musicbrainz_albumcomment", split=False)[:1])[:MAX_TEXT]
    more = {what: [v[:MAX_TEXT] for v in _agreed(songs, key, what not in _WHOLE)[:3]] for what, key in MORE.items()}
    return {
        "labels": _values(first, "label", split=False)[:3],
        "types": kinds,
        "edition": named,
        "version": version[:1].upper() + version[1:] if version.casefold() != named.casefold() else "",
        "country": [c.upper() for c in _values(first, "releasecountry") or _agreed(songs, "releasecountry") if re.fullmatch(r"[A-Za-z]{2}", c)][:3],
        "explicit": explicit,
        "discs": len(discs) if len(discs) > 1 else 0,
        "media": _first(first, "media") or ", ".join(_agreed(songs, "media", split=False)[:1]),
        "date": date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) else "",
        "original": original if original.isdigit() and date[:4].isdigit() and original < date[:4] else "",
        "more": {what: v for what, v in more.items() if v},
    }
