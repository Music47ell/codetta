"""Artist folders: which folder an artist's albums go in, whatever the album artist tag says (#70).

"Bob Seger" for everything by Bob Seger & The Silver Bullet Band, "SOD" for S.O.D. Only the folders of the
naming pattern change: the tags stay as they are, and so does a file name with the artist in it.
A name is matched whole, never a piece of one: Queen's folder leaves Queen Latifah alone. With
``others`` it also takes the artist together with someone ("Queen + Paul Rodgers").
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from codetta.core.atomicwrite import atomic_write

MAX_ARTISTS = 1000
MAX_NAME = 200
# What comes after a name when it's credited together with someone else.
_TOGETHER = re.compile(r"\s*[,;/&+]|\s+(?:and|with|feat\.?|ft\.?|featuring|vs\.?|x|y|et|und)\s")
_QUOTES = str.maketrans({"’": "'", "‘": "'", "`": "'", "“": '"', "”": '"', "‐": "-", "‑": "-", "–": "-"})


def _key(name: str) -> str:
    """How two spellings of one name are compared: capitals, accents' storage, curly quotes and spaces don't count."""
    return " ".join(unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).translate(_QUOTES).casefold()).split())


class ArtistFolders:
    def __init__(self, items: Iterable[dict] = ()) -> None:
        self.items = [{"artist": i["artist"], "folder": i["folder"], "others": i.get("others") is not False} for i in items]
        self.whole = {_key(i["artist"]): i["folder"] for i in self.items}
        # The longest name first: "Crosby, Stills & Nash" before "Crosby".
        self.together = sorted(((_key(i["artist"]), i["folder"]) for i in self.items if i["others"]), key=lambda x: -len(x[0]))

    def __bool__(self) -> bool:
        return bool(self.items)

    def get(self, name: str) -> str:
        """The folder chosen for this artist, or ""."""
        key = _key(name)
        if not key:
            return ""
        if key in self.whole:
            return self.whole[key]
        return next((folder for artist, folder in self.together if key.startswith(artist) and _TOGETHER.match(key, len(artist))), "")


def check(items: list[dict]) -> list[dict]:
    """The list as it's kept: names trimmed, empty rows left out. ValueError when an artist is in it twice."""
    out, seen = [], set()
    for i in items:
        artist, folder = (" ".join(str(i.get(k) or "").split())[:MAX_NAME] for k in ("artist", "folder"))
        if not artist and not folder:
            continue
        if not artist or not folder:
            raise ValueError(f"“{artist or folder}” needs both an artist and a folder.")
        if _key(artist) in seen:
            raise ValueError(f"“{artist}” is in the list twice.")
        seen.add(_key(artist))
        out.append({"artist": artist, "folder": folder, "others": i.get("others") is not False})
    if len(out) > MAX_ARTISTS:
        raise ValueError(f"At most {MAX_ARTISTS} artists.")
    return out


def load(file: Path) -> ArtistFolders:
    try:
        items = json.loads(file.read_text("utf-8")).get("artists") or []
        return ArtistFolders(check([i for i in items if isinstance(i, dict)]))
    except (OSError, ValueError, AttributeError, TypeError):
        return ArtistFolders()


def save(file: Path, items: list[dict]) -> ArtistFolders:
    items = check(items)
    atomic_write(file, json.dumps({"artists": items}, indent=2, ensure_ascii=False))
    return ArtistFolders(items)
