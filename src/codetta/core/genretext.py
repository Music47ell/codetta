"""A genre's description as the page shows it: links to other genres, and a little Markdown.

Your own text and Wikipedia's go through the same step. The first time a text names a genre you have,
that word becomes a link to its page: once per genre, the longest name wins ("Dark Plugg" isn't also
"Plugg"), and never to the page it's on. A genre you don't have still keeps its words together, so
"trap metal" doesn't link its "trap". Everyday words that are genres too ("house", "rage") only count
where the text is clearly about music.

Your own text can also hold ``[[Plugg]]``, ``[[Plugg|other words]]``, ``**bold**``, ``*italic*`` and
``[words](https://…)``. Nothing here is HTML: the page gets a list of pieces and builds the links itself.
"""

from __future__ import annotations

from collections.abc import Mapping
import re

from codetta.core.genres import genre_key

MOST_WORDS = 5  # no genre name is longer
_WORD = re.compile(r"[^\W_]+")
_JOIN = re.compile(r"(?:[ \u00a0]|[-‐‑/&+'’]){1,3}")  # what may stand between the words of one name

# Genres that are ordinary words too.
EVERYDAY = frozenset("""house rage drill trap soul rock pop country metal punk folk blues dance garage bounce ambient electronic
experimental alternative classical industrial world gospel latin opera vocal score soundtrack holiday christmas instrumental
acoustic club hardcore chill lounge progressive noise swing jungle breaks wave ratchet jerk comedy children oldies speech
crossover minimal fusion glitch bass beat step traditional contemporary regional bop grime dub musical other rap plug""".split())
_AFTER = frozenset("""music genre genres subgenre subgenres scene scenes beat beats producer producers rapper rappers artist artists
style styles song songs sound sounds track tracks band bands dj djs singer singers record records rhythms drums""".split())
_BEFORE = frozenset("""genre genres subgenre subgenres microgenre style styles form fusion blend mix influence influences influenced
derived elements offshoot rooted roots music género géneros subgénero estilo estilos música musique musik musica stil genere
sottogenere fusión mezcla""".split())
_ARTICLES = frozenset("a an the my your his her our their this that".split())


def _find(text: str, genres: Mapping[str, str], here: str, taken: set[str]) -> list[tuple[int, int, str]]:
    """(start, end, genre key) for each genre named in ``text``, its first mention only."""
    from codetta.core.genretree import genre_id, graph

    known = graph()["ids"]
    by_id: dict[str, str] = {}
    for key, name in genres.items():
        if q := genre_id(name):
            by_id.setdefault(q, key)
    words = list(_WORD.finditer(text))
    low = [w.group().lower() for w in words]
    seen, out = {here, *taken}, []
    last = -2  # the last word of the genre named just before
    i = 0
    while i < len(words):
        key, size = None, 0
        if low[i] not in ("and", "n"):
            for j in range(i, min(len(words), i + MOST_WORDS)):
                if j > i and not _JOIN.fullmatch(text[words[j - 1].end():words[j].start()]):
                    break
                if low[j] in ("and", "n"):
                    continue
                k = genre_key(text[words[i].start():words[j].end()])
                if k in genres or k == here:
                    key, size = k, j - i + 1
                elif k in known:  # another name of one you have ("hip hop music"), or one you don't
                    key, size = by_id.get(known[k], ""), j - i + 1
        if not size:
            i += 1
            continue
        end = i + size - 1
        if size == 1 and low[i] in EVERYDAY and not _about_music(text, words, low, i, last):
            i += 1
            continue
        if key and key not in seen:
            out.append((words[i].start(), words[end].end(), key))
            seen.add(key)
        last = end
        i = end + 1
    return out


def _about_music(text: str, words: list[re.Match], low: list[str], i: int, last: int) -> bool:
    """Is this everyday word the genre here? Written like a name, or with music words around it."""
    before = text[:words[i].start()].rstrip(" \u00a0\"“'‘([*_")
    starts = not before or before[-1] in ".!?:\n"
    if words[i].group()[0].isupper() and not starts:
        return True
    if i + 1 < len(words) and low[i + 1] in _AFTER and text[words[i].end():words[i + 1].start()] in (" ", "\u00a0", "-"):
        return True
    if starts or low[i - 1] in _ARTICLES:
        return False
    between = text[words[last].end():words[i].start()] if 0 <= last < i else ""
    if re.fullmatch(r",? (?:(?:and|or|y|e|et|und|with) )?|/", between):  # "jazz, soul and house"
        return True
    for j in range(i - 1, max(-1, i - 5), -1):
        if re.search(r"[.!?;\n]", text[words[j].end():words[i].start()]):
            return False
        if low[j] in _BEFORE:
            return True
    return False


_MARKS = re.compile(r"""\\(?P<plain>[\\*_\[\]()])
    |\[\[(?P<genre>[^\[\]|\n]{1,200})(?:\|(?P<label>[^\[\]\n]{1,300}))?\]\]
    |\[(?P<words>[^\[\]\n]{1,300})\]\((?P<url>https?://[^\s()<>"]{1,1500}(?:\([^\s()<>"]{0,300}\)[^\s()<>"]{0,300})?)\)
    |\*\*(?=\S)(?P<bold>[^\n]{1,2000}?)(?<=\S)\*\*
    |(?<![\w*])\*(?=[^\s*])(?P<star>[^*\n]{1,2000}?)(?<=\S)\*(?![\w*])
    |(?<!\w)_(?=[^\s_])(?P<under>[^_\n]{1,2000}?)(?<=\S)_(?!\w)""", re.X)


def _marks(text: str, genres: Mapping[str, str], style: dict, deep: int = 0) -> list[dict]:
    out, at = [], 0
    for m in _MARKS.finditer(text):
        if m.start() > at:
            out.append({"t": text[at:m.start()], **style})
        at = m.end()
        if m["plain"]:
            out.append({"t": m["plain"], **style})
        elif m["genre"]:
            key = genre_key(m["genre"].strip())
            out.append({"t": (m["label"] or m["genre"]).strip(), **style, **({"key": key} if key in genres else {})})
        elif m["words"]:
            out.append({"t": m["words"], **style, "url": m["url"]})
        else:
            inside, how = (m["bold"], "b") if m["bold"] else (m["star"] or m["under"], "i")
            more = {**style, how: True}
            out += _marks(inside, genres, more, deep + 1) if deep < 3 else [{"t": inside, **more}]
    if at < len(text):
        out.append({"t": text[at:], **style})
    return out


def pieces(text: str, genres: Mapping[str, str], here: str = "", markdown: bool = False) -> list[dict]:
    """``text`` in pieces: {"t": words} with "genre" (the page it links to), "url", "b" or "i" where they apply.

    ``genres``: key -> name of the genres with a page. ``here``: the genre whose text this is."""
    parts = _marks(text, genres, {}) if markdown else [{"t": text}]
    here = genre_key(here) if here else ""
    found = _find("".join(p["t"] for p in parts), genres, here, {p["key"] for p in parts if "key" in p})
    out, at = [], 0
    for p in parts:
        start, end = at, at + len(p["t"])
        at = end
        if "key" in p:
            key = p.pop("key")
            out.append({**p, "genre": genres[key]} if key != here else p)
            continue
        if "url" in p:
            out.append(p)
            continue
        cut = start
        for a, b, key in found:
            if start <= a and b <= end:
                if a > cut:
                    out.append({**p, "t": p["t"][cut - start:a - start]})
                out.append({**p, "t": p["t"][a - start:b - start], "genre": genres[key]})
                cut = b
        if cut < end:
            out.append({**p, "t": p["t"][cut - start:]})
    return out


def plain(text: str) -> str:
    """Your own text without its marks, for the few words under a genre in the tree."""
    return "".join(p["t"] for p in _marks(text, {}, {}))
