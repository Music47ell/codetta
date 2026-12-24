"""Makes src/codetta/core/genregraph.json: which music genre belongs under which, from Wikidata (CC0).

Only genres with a MusicBrainz genre ID, the names Picard and MusicBrainz write into tags. It ships with
Codetta, so the family tree works without internet. Run it now and then: python tools/genregraph.py
"""

import json
import re
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from codetta.core.genres import genre_key  # noqa: E402

OUT = ROOT / "src" / "codetta" / "core" / "genregraph.json"


def ask(query: str) -> list[dict]:
    req = urllib.request.Request("https://query.wikidata.org/sparql", urllib.parse.urlencode({"query": query}).encode(),
                                 {"User-Agent": "Codetta-genregraph/1.0 (https://github.com/gavndev/codetta)", "Accept": "application/sparql-results+json"})
    with urllib.request.urlopen(req, timeout=50) as res:
        return [{k: v["value"].rsplit("/entity/", 1)[-1] for k, v in row.items()} for row in json.load(res)["results"]["bindings"]]


def shown(label: str) -> str:
    """"trap music" -> "Trap", "hip-hop" -> "Hip-Hop"."""
    name = re.sub(r"(?<=\S) music$", "", label)
    return re.sub(r"(^|[\s\-/(])([^\W\d_])", lambda m: m[1] + m[2].upper(), name)


def main() -> None:
    labels = {r["g"]: r["l"] for r in ask('SELECT ?g ?l WHERE { ?g wdt:P8052 [] ; rdfs:label ?l FILTER(LANG(?l) = "en") }')}
    others = ask('SELECT ?g ?a WHERE { ?g wdt:P8052 [] ; skos:altLabel ?a FILTER(LANG(?a) = "en") }')
    links = ask("SELECT ?g ?p WHERE { ?g wdt:P8052 [] ; wdt:P279 ?p . ?p wdt:P8052 [] }")
    if len(labels) < 1500 or len(links) < 1000:
        raise SystemExit("Wikidata sent too little: keeping the file as it is")
    order = sorted(labels, key=lambda q: int(q[1:]))
    ids: dict[str, str] = {}
    for q in order:  # a genre's own name wins over another's other name
        ids.setdefault(genre_key(labels[q]), q)
    for q in order:
        ids.setdefault(genre_key(shown(labels[q])), q)
    for r in sorted(others, key=lambda r: (int(r["g"][1:]), r["a"])):
        if r["g"] in labels and genre_key(r["a"]):
            ids.setdefault(genre_key(r["a"]), r["g"])
    ids.pop("", None)
    up = defaultdict(set)
    for r in links:
        if r["g"] != r["p"] and r["g"] in labels and r["p"] in labels:
            up[r["g"]].add(r["p"])
    data = {"names": {q: shown(labels[q]) for q in order}, "ids": dict(sorted(ids.items())),
            "up": {q: sorted(up[q], key=lambda p: int(p[1:])) for q in order if q in up}}
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", "utf-8")
    print(f"{len(order)} genres, {len(ids)} names, {len(data['up'])} with a parent: {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
