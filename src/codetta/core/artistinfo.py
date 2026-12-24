"""An artist's bio and similar artists, for the top of their folder (a little like Last.fm's artist page).

Bio: from Wikipedia, found through MusicBrainz so the right page is used ("Future" is a rapper here,
not the idea of the future): the artist's MusicBrainz ID (from the files' tags, or the MusicBrainz
artist of that name whose albums match the folder's), its Wikidata link, then that Wikidata item's
Wikipedia page in the reader's language (English when there's none). Needs both the MusicBrainz and
the Wikipedia connections; nothing is guessed from the name alone.

Similar artists: Deezer's related artists (Deezer connection).

Album descriptions: the same Wikipedia summaries, for an album MusicBrainz has identified: its
release group (from the files' tags, or the release's) and that release group's Wikidata link. Needs
the MusicBrainz and Wikipedia connections; never guessed from an album's name.

Genre bios: the same Wikipedia summaries, for a genre in Your music. A genre tag is matched against
Wikidata's music genres, the ones with a MusicBrainz genre ID (so "Rock" is rock music, not geology;
Picard and MusicBrainz write those genre names into tags). That list is one Wikidata query a month,
which sends nothing about your library. Needs only the Wikipedia connection. The family tree's one-line
descriptions (``genre_lines``) are the first sentences of the same articles, many asked for at once.

Everything found is kept for 30 days in ``artist-info.json`` (a miss for a day), so a folder opens
without waiting after the first time.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
from collections.abc import Callable, Iterable
from pathlib import Path

from codetta.core.artists import pieces
from codetta.core.atomicwrite import atomic_write
from codetta.core.catalogs import DEEZER_API, DeezerBusy, deezer_artist
from codetta.core.providers import ProviderError

KEEP = 30 * 86400
KEEP_MISS = 86400
WIKIDATA_RE = re.compile(r"^https?://(?:www\.)?wikidata\.org/wiki/(Q\d+)$")
LANG_RE = re.compile(r"^[a-z]{2,3}$")
MAX_BIO = 1200
# Every Wikidata item that has a MusicBrainz genre ID (P8052): its English name and other names.
GENRES_QUERY = (
    'SELECT ?item (SAMPLE(?l) AS ?label) (GROUP_CONCAT(DISTINCT ?a; separator="|") AS ?alts) WHERE { '
    '?item wdt:P8052 [] . OPTIONAL { ?item rdfs:label ?l FILTER(LANG(?l) = "en") } '
    'OPTIONAL { ?item skos:altLabel ?a FILTER(LANG(?a) = "en") } } GROUP BY ?item')
GENRES_URL = "https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(GENRES_QUERY, safe="")
QID_RE = re.compile(r"^https?://www\.wikidata\.org/entity/(Q\d+)$")
# "(pronunciación en islandés: /pjœr̥k/ ;, ...)": pronunciation guides read as noise in a short bio.
PRONOUNCE_RE = re.compile(r"\s*\([^()]*/[^()/]+/[^()]*\)")


def _norm(s: str) -> str:
    return re.sub(r"[^\w]+", " ", s.casefold()).strip()


def first_sentence(text: str, most: int = 600) -> str:
    """The first sentence of an article, without its brackets ("Trap (also known as...)")."""
    text = re.sub(r"[\u200b-\u200d\ufeff]", "", text).strip().split("\n")[0]  # invisible marks where footnotes were
    while (shorter := re.sub(r"\s*[(（][^()（）]*[)）]", "", text)) != text:
        text = shorter
    # Up to a full stop after a word, not after an initial ("U.S. state")
    if end := re.search(r"\w{2}[\"”»']?\.[\"”»']?(?=\s+[^\sa-z]|$)|。", text):
        text = text[:end.end()]
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def about(title: str, text: str) -> bool:
    """Whether an article opens with this title. Wikipedia sends a genre without an article of its own to
    another one ("Ratchet music" to a producer, "Terror plugg" to plugg), which would describe that instead."""
    name = _gnorm(re.sub(r"\s*\([^()]*\)|\s+music$", "", title))
    return bool(name) and name in _gnorm(text[:len(title) + 60])


def _gnorm(s: str) -> str:
    """A genre's name for matching: "Hip Hop", "hip-hop" and "hiphop" are one."""
    return re.sub(r"[\W_]+", "", s.casefold())


class ArtistInfo:
    def __init__(self, file: Path, mb, wiki: Callable[[str], object], deezer: Callable[[str], object],
                 enabled: Callable[[str], bool], clock: Callable[[], float] = time.time) -> None:
        self.file = file
        self.mb = mb
        self.wiki = wiki
        self.deezer = deezer
        self.enabled = enabled
        self.clock = clock
        self.lock = threading.Lock()
        try:
            self.cache: dict = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            self.cache = {}

    # --- Cache --------------------------------------------------------------------------------

    def _cached(self, key: str, make: Callable[[], object]) -> object:
        with self.lock:
            hit = self.cache.get(key)
        if hit and self.clock() - hit["at"] < (KEEP if hit["value"] else KEEP_MISS):
            return hit["value"]
        try:
            value = make()
        except (ProviderError, DeezerBusy):
            if hit and hit["value"]:
                return hit["value"]  # not reachable now: what it said last time is better than nothing
            raise
        with self.lock:
            self.cache[key] = {"at": self.clock(), "value": value}
            if len(self.cache) > 2000:  # oldest out
                for k in sorted(self.cache, key=lambda k: self.cache[k]["at"])[:200]:
                    del self.cache[k]
            self._save()
        return value

    def _save(self) -> None:
        try:
            atomic_write(self.file, json.dumps(self.cache))
        except OSError:
            pass

    # --- Bio ----------------------------------------------------------------------------------

    def bio_ready(self) -> bool:
        return self.enabled("wikipedia") and self.enabled("musicbrainz")

    def bio(self, name: str, mbid: str = "", albums: Iterable[str] = (), lang: str = "en") -> dict | None:
        """{text, url, title, lang} from Wikipedia, or None (connections off, or no sure match)."""
        if not self.bio_ready() or not name.strip():
            return None
        lang = lang if LANG_RE.match(lang or "") else "en"
        albums = sorted({_norm(a) for a in albums if a.strip()})
        try:
            mbid = mbid or self._cached(f"mbid:{_norm(name)}:{'|'.join(albums[:20])}", lambda: self._find_mbid(name, albums))
            if not mbid:
                return None
            return self._cached(f"bio:{mbid}:{lang}", lambda: self._wikipedia(mbid, lang))
        except ProviderError:
            return None  # not now: shown without a bio, asked again next time

    def _find_mbid(self, name: str, albums: list[str]) -> str:
        """The MusicBrainz artist with exactly this name; when there are several, the one whose
        albums are the folder's. "" when unsure."""
        same = [a for a in self.mb.search_artists(name, limit=10)
                if _norm(a.get("name") or "") == _norm(name)
                or any(_norm(x.get("name") or "") == _norm(name) for x in a.get("aliases") or [])]
        if len(same) <= 1 or not albums:
            return same[0]["id"] if len(same) == 1 else ""
        best, best_hits = "", 0
        for a in same[:3]:
            titles = {_norm(g.get("title") or "") for g in self.mb.artist_release_groups(a["id"])}
            hits = sum(1 for t in albums if t in titles)
            if hits > best_hits:
                best, best_hits = a["id"], hits
        return best

    def _wikipedia(self, mbid: str, lang: str) -> dict | None:
        artist = self.mb.artist(mbid)
        qid = next((m.group(1) for r in artist.get("relations") or [] if r.get("type") == "wikidata"
                    for m in [WIKIDATA_RE.match(((r.get("url") or {}).get("resource") or "").strip())] if m), None)
        return self._summary(qid, lang) if qid else None

    # --- Album descriptions -------------------------------------------------------------------

    def album_bio(self, group: str = "", release: str = "", lang: str = "en") -> dict | None:
        """{text, url, title, lang} for an album from Wikipedia, or None (connections off, not
        identified by MusicBrainz, or no page). ``group``: its release group ID; else ``release``'s."""
        if not self.bio_ready() or not (group or release):
            return None
        lang = lang if LANG_RE.match(lang or "") else "en"
        try:
            group = group or str(self._cached(f"rg:{release}", lambda: self.mb.release_group_of(release)))
            if not group:
                return None
            return self._cached(f"album:{group}:{lang}", lambda: self._album_wikipedia(group, lang))
        except ProviderError:
            return None  # not now: shown without a description, asked again next time

    def _album_wikipedia(self, group: str, lang: str) -> dict | None:
        rg = self.mb.release_group_links(group)
        qid = next((m.group(1) for r in rg.get("relations") or [] if r.get("type") == "wikidata"
                    for m in [WIKIDATA_RE.match(((r.get("url") or {}).get("resource") or "").strip())] if m), None)
        return self._summary(qid, lang) if qid else None

    # --- Genre bios ---------------------------------------------------------------------------

    def genre_ready(self) -> bool:
        return self.enabled("wikipedia")

    def genre_bio(self, name: str, lang: str = "en") -> dict | None:
        """{text, url, title, lang} for a genre from Wikipedia, or None (connection off, or not a genre Wikidata knows)."""
        if not self.genre_ready() or not name.strip():
            return None
        lang = lang if LANG_RE.match(lang or "") else "en"
        try:
            index = self._cached("genres", self._genre_index)
            qid = index.get(_gnorm(name)) or index.get(_gnorm(name + " music"))
            return self._cached(f"genrebio:{qid}:{lang}", lambda: self._summary(qid, lang, own_page=True)) if qid else None
        except ProviderError:
            return None  # not now: shown without a bio, asked again next time

    def _genre_index(self) -> dict[str, str]:
        """Matching name -> Wikidata ID for every music genre. A genre's own name wins over another's alias."""
        rows = ((self.wiki(GENRES_URL) or {}).get("results") or {}).get("bindings") or []
        index: dict[str, str] = {}
        aliases: dict[str, str] = {}
        for row in rows:
            m = QID_RE.match(str((row.get("item") or {}).get("value") or ""))
            if not m:
                continue
            label = str((row.get("label") or {}).get("value") or "")
            if label and _gnorm(label):
                index.setdefault(_gnorm(label), m.group(1))
            for alt in str((row.get("alts") or {}).get("value") or "").split("|"):
                if _gnorm(alt):
                    aliases.setdefault(_gnorm(alt), m.group(1))
        if not index:
            raise ProviderError("Wikidata sent no genres")  # not kept: asked again next time
        return {**aliases, **index}

    def genre_lines(self, names: Iterable[str], lang: str = "en") -> dict[str, dict]:
        """{name: {"text", "url"}}: the first sentence of each genre's own Wikipedia article, for the family tree.
        Genres without one are left out. Asked for together (one Wikidata question per 50 genres, one of
        Wikipedia per 20) and kept, the ones without an article too."""
        from codetta.core.genretree import genre_id

        ids = {n: q for n in names if (q := genre_id(n))}
        if not self.genre_ready() or not ids:
            return {}
        lang = lang if LANG_RE.match(lang or "") else "en"
        key = "genreline:{}:" + lang
        now = self.clock()
        with self.lock:
            known = {q: hit for q in ids.values() if (hit := self.cache.get(key.format(q)))}
        kept = {q: hit["value"] for q, hit in known.items() if now - hit["at"] < KEEP}
        todo = sorted(set(ids.values()) - set(kept))
        try:
            for i in range(0, len(todo), 50):
                found = self._first_lines(todo[i:i + 50], lang)
                kept.update(found)
                with self.lock:
                    self.cache.update((key.format(q), {"at": now, "value": v}) for q, v in found.items())
                    self._save()
        except ProviderError:
            kept = {**{q: hit["value"] for q, hit in known.items()}, **kept}  # not now: the old ones stay, asked again next time
        return {n: kept[q] for n, q in ids.items() if kept.get(q, {}).get("text")}

    def _first_lines(self, qids: list[str], lang: str) -> dict[str, dict]:
        """{id: {"text", "url"}} for each of these, {"text": ""} when it has no article of its own."""
        wikis = list(dict.fromkeys((lang, "en")))
        query = urllib.parse.urlencode({"action": "wbgetentities", "format": "json", "ids": "|".join(qids), "props": "sitelinks",
                                        "sitefilter": "|".join(f"{w}wiki" for w in wikis)})
        entities = (self.wiki(f"https://www.wikidata.org/w/api.php?{query}") or {}).get("entities")
        if not isinstance(entities, dict):
            raise ProviderError("Wikidata sent no genres")
        out = {q: {"text": ""} for q in qids}
        for w in wikis:  # the reader's language first, English for the ones it doesn't have
            titles = {t: q for q in qids if not out[q]["text"]
                      if (t := (((entities.get(q) or {}).get("sitelinks") or {}).get(f"{w}wiki") or {}).get("title"))}
            for i in range(0, len(titles), 20):
                query = urllib.parse.urlencode({"action": "query", "format": "json", "prop": "extracts", "exintro": 1, "explaintext": 1,
                                                "exlimit": 20, "redirects": 1, "titles": "|".join(list(titles)[i:i + 20])})
                answer = (self.wiki(f"https://{w}.wikipedia.org/w/api.php?{query}") or {}).get("query") or {}
                pages = {p.get("title"): str(p.get("extract") or "") for p in (answer.get("pages") or {}).values()}
                moved = {r["from"]: r["to"] for r in answer.get("redirects") or []}
                for t in list(titles)[i:i + 20]:
                    text = first_sentence(pages.get(moved.get(t, t)) or "")
                    if text and (t not in moved or about(t, text)):
                        out[titles[t]] = {"text": text, "url": f"https://{w}.wikipedia.org/wiki/{urllib.parse.quote(t.replace(' ', '_'))}"}
        return out

    def _summary(self, qid: str, lang: str, own_page: bool = False) -> dict | None:
        """A Wikidata item's Wikipedia summary in ``lang`` (English when there's no page in it).
        ``own_page``: not when its link leads on to an article about something else."""
        entity = self.wiki(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")
        links = ((entity or {}).get("entities") or {}).get(qid, {}).get("sitelinks") or {}
        for code in dict.fromkeys((lang, "en")):
            title = (links.get(f"{code}wiki") or {}).get("title")
            if not title:
                continue
            page = self.wiki(f"https://{code}.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(title.replace(' ', '_'), safe='')}")
            text = PRONOUNCE_RE.sub("", str((page or {}).get("extract") or ""))
            text = re.sub(r"\s+([;,.:])", r"\1", text).strip()  # "Thom Yorke ;" (left where Wikipedia cut a bracket)
            landed = str((page or {}).get("title") or title)
            if own_page and _gnorm(landed) != _gnorm(title) and not about(title, text):
                continue
            if text:
                if len(text) > MAX_BIO:
                    text = text[:MAX_BIO].rsplit(". ", 1)[0] + "."
                url = (((page or {}).get("content_urls") or {}).get("desktop") or {}).get("page") \
                    or f"https://{code}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
                return {"text": text, "url": url, "title": title, "lang": code}
        return None

    def mb_name(self, mbid: str) -> str:
        """The name MusicBrainz has for this artist ID, or "" (MusicBrainz off, or no answer)."""
        if not self.enabled("musicbrainz") or not mbid:
            return ""
        try:
            return str(self._cached(f"mbname:{mbid}", lambda: str(self.mb.artist(mbid).get("name") or "")))
        except ProviderError:
            return ""

    # --- Albums on Deezer ----------------------------------------------------------------------

    def albums(self, name: str, limit: int = 4) -> list[dict]:
        """An artist's best-known albums on Deezer (most fans first, singles and EPs left out):
        [{"id": "deezer:123", "title", "artist", "year"}], or [] when Deezer is off."""
        if not self.enabled("deezer") or not name.strip():
            return []

        def ask() -> list[dict]:
            # A collaboration ("Ali Sethi & Nicolas Jaar") must be found under that exact name: Deezer's
            # top hit would be one of them alone, and their own albums aren't the pair's.
            found = deezer_artist(self.deezer, name, lenient=not pieces(name)[1:])
            if not found:
                return []
            got = self.deezer(f"{DEEZER_API}/artist/{found['id']}/albums?limit=100")
            out = []
            for a in (got or {}).get("data") or []:
                if not isinstance(a, dict) or not str(a.get("id") or "").isdigit() or a.get("record_type") != "album":
                    continue
                out.append({"id": f"deezer:{a['id']}", "title": str(a.get("title") or ""), "artist": str(found.get("name") or name),
                            "year": str(a.get("release_date") or "")[:4], "fans": int(a.get("fans") or 0)})
            out.sort(key=lambda a: -a["fans"])
            return [{k: v for k, v in a.items() if k != "fans"} for a in out[:20]]

        try:
            return list(self._cached(f"albums:{_norm(name)}", ask))[:limit]
        except (DeezerBusy, ProviderError):
            return []

    # --- Similar artists ----------------------------------------------------------------------

    def similar(self, name: str, limit: int = 12) -> list[str]:
        """Names of artists like this one (Deezer's related artists), or [] when Deezer is off."""
        if not self.enabled("deezer") or not name.strip():
            return []

        def ask() -> list[str]:
            found = deezer_artist(self.deezer, name)
            if not found:
                return []
            related = self.deezer(f"{DEEZER_API}/artist/{found['id']}/related?limit=25")
            return [str(a["name"]) for a in (related or {}).get("data") or [] if isinstance(a, dict) and a.get("name")][:25]

        try:
            return list(self._cached(f"similar:{_norm(name)}", ask))[:limit]
        except (DeezerBusy, ProviderError):
            return []
