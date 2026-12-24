"""Genres as a family tree: Trap, Drill and Boom Bap under Hip-Hop; Shoegaze and Post-Punk under Rock.

Worked out from the genre names your files already have, never written to them. A genre joins a
family by its own name first (``EXACT``: the ones whose name alone wouldn't say, like Trip Hop or
Britpop), then by how its name ends ("Experimental Hip Hop", "Southern Rap", "Indie Rock", "Synth-Pop":
the last word usually says the family). A genre no rule knows stays on its own, as before.

Families, like genres, are found by ``genre_key`` (core/genres.py), so "Hip-Hop", "Hip Hop" and
"hiphop" are the same here too. A family's key is its name's key: "Hip-Hop" -> "hiphop", which is
also the key of the genre "Hip-Hop" itself, so songs tagged just "Hip-Hop" are in the family.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from codetta.core.genres import genre_key

# The families, in the order they're thought of (the page sorts them by your songs).
FAMILIES = ("Hip-Hop", "R&B & Soul", "Pop", "Rock", "Metal", "Dance & Electronic", "Jazz", "Blues", "Country", "Folk",
            "Latin", "Reggae", "African", "Classical", "Soundtrack", "Gospel & Christian")

# A name's ending -> its family (checked longest first, on the genre's key: no spaces or punctuation).
ENDINGS = {
    "Hip-Hop": ("hiphop", "rap", "trap", "drill", "grime", "boombap", "crunk", "phonk", "horrorcore", "hyphy", "plugg", "rage",
                "jerk", "bounce", "chillhop", "gfunk"),
    "R&B & Soul": ("rb", "soul", "funk", "motown", "quietstorm", "newjackswing"),
    "Pop": ("pop",),
    "Rock": ("rock", "indie", "alternative", "grunge", "shoegaze", "postpunk", "punk", "emo", "newwave", "psychedelia",
             "psychedelic", "britpop", "prog", "noise"),
    "Metal": ("metal", "metalcore", "deathcore", "grindcore", "mathcore", "djent", "doom", "sludge", "thrash", "nu"),
    "Dance & Electronic": ("electronic", "electronica", "edm", "house", "techno", "trance", "step", "drumbass", "jungle",
                           "garage", "ambient", "idm", "breakbeat", "breaks", "electro", "synthwave", "vaporwave",
                           "downtempo", "triphop", "disco", "dance", "hardstyle", "footwork", "chillwave", "glitch"),
    "Jazz": ("jazz", "bebop", "hardbop", "bop", "swing", "bigband", "fusion"),
    "Blues": ("blues",),
    "Country": ("country", "bluegrass", "americana", "honkytonk", "outlaw"),
    "Folk": ("folk", "singersongwriter", "celtic"),
    "Latin": ("latin", "reggaeton", "salsa", "bachata", "cumbia", "merengue", "samba", "bossanova", "tango", "corridos",
              "regionalmexican", "banda", "norteno", "mariachi", "dembow", "urbanolatino", "latinurbano"),
    "Reggae": ("reggae", "dancehall", "dub", "ska", "rocksteady"),
    "African": ("afrobeats", "afrobeat", "afropop", "amapiano", "highlife", "gqom", "afroswing"),
    "Classical": ("classical", "baroque", "opera", "orchestral", "chambermusic", "symphony", "choral", "minimalism", "romantic"),
    "Soundtrack": ("soundtrack", "score", "filmscore", "videogamemusic", "musicals", "showtunes", "musical"),
    "Gospel & Christian": ("gospel", "christian", "worship", "ccm"),
}

# Names whose ending would put them in the wrong family (or that don't end in one at all).
EXACT = {
    "Trip Hop": "Dance & Electronic", "Britpop": "Rock", "Latin Trap": "Latin", "Latin Pop": "Latin", "Latin Rock": "Latin",
    "Country Pop": "Country", "Country Rock": "Country", "K-Pop": "Pop", "J-Pop": "Pop", "City Pop": "Pop",
    "Jazz Rap": "Hip-Hop", "Lo-Fi": "Hip-Hop", "Lo-Fi Hip Hop": "Hip-Hop", "Nu Metal": "Metal", "Post-Rock": "Rock",
    "Hardcore Punk": "Rock", "Hardcore Hip Hop": "Hip-Hop", "Hardcore": "Rock", "Soul Jazz": "Jazz", "Acid Jazz": "Jazz",
    "Jazz Funk": "Jazz", "Smooth Jazz": "Jazz", "Synthwave": "Dance & Electronic", "Disco": "Dance & Electronic",
    "Afro House": "Dance & Electronic", "Christian Rap": "Gospel & Christian", "Christian Rock": "Gospel & Christian",
    "New Age": "Dance & Electronic", "Neo-Psychedelia": "Rock", "Indie Pop": "Pop", "Dream Pop": "Pop",
    "Bedroom Pop": "Pop", "Art Pop": "Pop", "Musical Theatre": "Soundtrack", "Video Game": "Soundtrack",
    # Rap's own names that sound like other families'
    "New Jazz": "Hip-Hop", "Trap Metal": "Hip-Hop", "Chipmunk Soul": "Hip-Hop", "Ratchet": "Hip-Hop", "Jerk": "Hip-Hop",
    "2 Step": "Dance & Electronic", "Two Step": "Dance & Electronic", "Glitch Hop": "Dance & Electronic",
    "Regional Mexicano": "Latin", "Regional Mexican": "Latin", "NWOBHM": "Metal", "Industrial": "Rock",
}

_EXACT_KEYS = {genre_key(name): family for name, family in EXACT.items()}
_ENDINGS = sorted(((genre_key(end) or end, fam) for fam, ends in ENDINGS.items() for end in ends), key=lambda e: -len(e[0]))
FAMILY_KEYS = {genre_key(f): f for f in FAMILIES}
# Endings too vague to be a genre on their own ("Step" alone isn't dubstep, "Nu" isn't nu metal).
NOT_ALONE = {"step", "nu", "romantic", "noise", "bounce", "bop", "breaks", "score", "musical", "glitch"}


@lru_cache(maxsize=4096)
def family_of(name: str) -> str | None:
    """The family a genre belongs to ("Hip-Hop" for "Southern Trap"), or None: a genre of its own."""
    key = genre_key(name)
    if not key:
        return None
    if key in _EXACT_KEYS:
        return _EXACT_KEYS[key]
    if key in FAMILY_KEYS:
        return FAMILY_KEYS[key]
    for end, family in _ENDINGS:
        if (key == end and end not in NOT_ALONE) or (key.endswith(end) and len(key) - len(end) >= 2):
            return family
    return None


def family_key(family: str) -> str:
    return genre_key(family)


# ---- The tree itself: Hip-Hop > Trap > Plugg > Dark Plugg ------------------------------------------------
# Which genre belongs under which comes from Wikidata (genregraph.json, made by tools/genregraph.py and shipped
# with Codetta: nothing is asked online). The families above stay the frame: a genre Wikidata doesn't know, or
# files somewhere else, sits right under its family.


@lru_cache(maxsize=1)
def graph() -> dict:
    """{"names": id -> name, "ids": key -> id, "up": id -> parents, "down": id -> children}"""
    data = json.loads(Path(__file__).with_name("genregraph.json").read_text("utf-8"))
    down: dict[str, list[str]] = {}
    for child, parents in data["up"].items():
        for p in parents:
            down.setdefault(p, []).append(child)
    return {**data, "down": down}


def genre_id(name: str) -> str | None:
    """The genre's Wikidata ID, or None. "Hip-Hop/Rap" is found too: both halves are the same genre."""
    ids = graph()["ids"]
    if found := ids.get(genre_key(name)):
        return found
    halves = {ids.get(genre_key(p)) for p in name.split("/")} if "/" in name else set()
    return halves.pop() if len(halves) == 1 else None


def _below(top: str) -> set[str]:
    down, seen, todo = graph()["down"], set(), [top]
    while todo:
        for k in down.get(todo.pop(), ()):
            if k not in seen and k != top:
                seen.add(k)
                todo.append(k)
    return seen


def tree(family: str, members: list[dict], focus: str = "") -> dict | None:
    """A family as a tree: {"name", "root": True, "kids": [...], "rest": names not in the library}.

    ``members``: the library's genres in it ({"name", "key", "songs", ...}); each becomes a node with ``kids``.
    A genre you don't have joins in ("via": True) only where it holds two or more of yours together (Drill over
    Chicago Drill and UK Drill). ``focus``, a genre's key: only the way down to it and what's under it, or
    None when that says no more than "part of Hip-Hop"."""
    g = graph()
    names, up = g["names"], g["up"]
    top, top_key = genre_id(family), family_key(family)
    mine: dict[str, dict] = {}  # id -> its node
    nodes, own = [], set()  # own: names of the family itself ("Rap" for Hip-Hop)
    for m in sorted(members, key=lambda m: -m["songs"]):
        q = genre_id(m["name"])
        if m["key"] == top_key or (q and q == top):
            own.add(m["key"])
            continue
        node = {**m, "kids": []}
        nodes.append((q, node))
        if q:
            mine.setdefault(q, node)

    def parents(q: str) -> list[str]:
        return [p for p in up.get(q, ()) if p != top and (p in mine or family_of(names[p]) == family)]

    # Everything above your genres, inside the family; then how far down each one is.
    known, todo = set(mine), list(mine)
    while todo:
        for p in parents(todo.pop()):
            if p not in known:
                known.add(p)
                todo.append(p)
    level = [q for q in known if top in up.get(q, ()) or not parents(q)]
    depth = dict.fromkeys(level, 1)
    while level:
        level = list({k for q in level for k in g["down"].get(q, ()) if k in known and k not in depth})
        depth.update((k, max(depth.values()) + 1) for k in level)
    for q in known - set(mine):
        mine[q] = {"name": names[q], "key": genre_key(names[q]), "songs": 0, "via": True, "kids": []}

    root = {"name": family, "key": top_key, "root": True, "kids": []}
    placed = [(q, node) for q, node in nodes] + [(q, n) for q, n in mine.items() if n.get("via")]
    for q, node in placed:
        above = [p for p in parents(q) if depth.get(p, 0) < depth.get(q, 0)] if q else []
        if above:  # the highest one, one of yours before one you don't have, then the one with more songs
            mine[min(above, key=lambda p: (depth[p], bool(mine[p].get("via")), -mine[p]["songs"], names[p]))]["kids"].append(node)
        else:
            root["kids"].append(node)

    def tidy(node: dict) -> int:
        kids, total = [], node.get("songs", 0)
        for k in node["kids"]:
            total += tidy(k)
            kids += k["kids"] if k.get("via") and len(k["kids"]) < 2 else [k]
        node["kids"] = sorted(kids, key=lambda k: (-k["all"], k["name"].casefold()))
        node["all"] = total
        return total
    tidy(root)

    def way(node: dict) -> list[dict] | None:
        if node["key"] == focus and not node.get("via"):
            return [node]
        return next(([node, *w] for k in node["kids"] if (w := way(k))), None)
    start = top
    if focus and focus not in own:
        path = way(root)
        if not path or (len(path) == 2 and not path[-1]["kids"]):
            return None
        path[-1]["here"] = True
        for a, b in zip(path, path[1:], strict=False):
            a["kids"] = [b]
        start = next((q for q, n in nodes if n is path[-1]), None)
    else:
        root["here"] = True
    if not root["kids"]:
        return None
    have = {q for q, _ in nodes if q} | {q for q, n in mine.items() if n.get("via")}
    under = _below(start) if start else set()
    if focus and focus not in own:
        more = {q for q in under if family_of(names[q]) in (None, family)}
    else:
        more = {q for q in under if family_of(names[q]) is None} | {q for q in names if family_of(names[q]) == family}
    root["rest"] = sorted({names[q] for q in more - have - {top}}, key=str.casefold)
    return root
