"""Genres as a family tree (core/genretree.py), the family pages and family mixes."""

import shutil

from fastapi.testclient import TestClient

from codetta.core.engine import MetadataEngine
from codetta.core.genretree import family_of
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR
from tests.test_yours import wait_for_index


def test_genres_find_their_family():
    for genre, family in [("Hip-Hop", "Hip-Hop"), ("Hip Hop", "Hip-Hop"), ("Southern Hip Hop", "Hip-Hop"), ("UK Drill", "Hip-Hop"),
                          ("Pop Rap", "Hip-Hop"), ("Contemporary R&B", "R&B & Soul"), ("Neo-Soul", "R&B & Soul"),
                          ("Synth-Pop", "Pop"), ("K-Pop", "Pop"), ("Indie Rock", "Rock"), ("Shoegaze", "Rock"),
                          ("Death Metal", "Metal"), ("Drum & Bass", "Dance & Electronic"), ("Deep House", "Dance & Electronic"),
                          ("Bossa Nova", "Latin"), ("Afrobeats", "African"), ("New Jack Swing", "R&B & Soul")]:
        assert family_of(genre) == family, genre
    # Names that would land in the wrong family by their last word
    for genre, family in [("Trip Hop", "Dance & Electronic"), ("Britpop", "Rock"), ("Latin Trap", "Latin"),
                          ("New Jazz", "Hip-Hop"), ("Trap Metal", "Hip-Hop"), ("Chipmunk Soul", "Hip-Hop")]:
        assert family_of(genre) == family, genre
    for genre in ("Experimental", "World", "Christmas Music", "", "Hop", "Step", "Nu", "Romantic"):
        assert family_of(genre) is None, genre


def library(tmp_path):
    music = tmp_path / "music"
    engine = MetadataEngine()
    songs = {"A/One/01.flac": "Hip-Hop", "A/One/02.flac": "Trap", "B/Two/01.flac": "Hip Hop; Trap", "B/Two/02.flac": "UK Drill",
             "C/Three/01.flac": "Experimental", "D/Four/01.flac": "Indie Rock"}
    for i, (rel, genre) in enumerate(songs.items()):
        artist, album = rel.split("/")[:2]
        (music / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", music / rel)
        engine.update_tags(music / rel, {"title": f"Song {i}", "artist": artist, "albumartist": artist, "album": album, "genre": genre})
    return music


def test_family_pages_beside_genre_pages(tmp_path):
    with TestClient(create_app(Settings(music_dir=library(tmp_path), config_dir=tmp_path / "config", auth=False))) as c:
        wait_for_index(c, 6)
        d = c.get("/api/yours", params={"view": "genres"}).json()
        fams = {f["name"]: f for f in d["families"]}
        assert list(fams) == ["Hip-Hop"]  # Indie Rock alone isn't a family yet: it stays a genre
        assert fams["Hip-Hop"]["songs"] == 4 and {m["name"] for m in fams["Hip-Hop"]["members"]} == {"Hip-Hop", "Trap", "UK Drill"}
        by_name = {g["name"]: g for g in d["genres"]}
        assert by_name["Trap"]["family"] == "Hip-Hop" and by_name["Indie Rock"]["family"] is None and by_name["Experimental"]["family"] is None
        fam = c.get("/api/yours", params={"view": "family", "genre": "Hip-Hop"}).json()
        assert fam["total"] == 4 and len(fam["albums"]) == 2  # a song tagged Hip Hop and Trap counted once
        genre = c.get("/api/yours", params={"view": "genre", "genre": "Hip-Hop"}).json()
        assert genre["total"] == 2 and genre["part_of"] == "Hip-Hop"  # the genre itself, as before
        assert c.get("/api/yours", params={"view": "family", "genre": "Polka"}).status_code == 404


def test_a_family_mix_takes_in_its_genres():
    from codetta.core.mixes import Mark, SongInfo, build
    from tests.test_mixes import NOW
    songs = [SongInfo(f"p{i}", f"Artist {i % 7}", f"ar{i % 7}", f"al{i % 12}", genres=[g], secs=200)
             for i, g in enumerate(["Trap"] * 15 + ["Hip-Hop"] * 15 + ["UK Drill"] * 15 + ["Polka"] * 15)]
    mixes = [m for m in build(songs, {s.path: Mark(plays=3) for s in songs}, [], NOW) if m.family == "genre"]
    subjects = {m.subject for m in mixes}
    assert "Hip-Hop" in subjects and "Trap" not in subjects and "Polka" in subjects
    hip = next(m for m in mixes if m.subject == "Hip-Hop")
    assert set(hip.paths) & {s.path for s in songs if s.genres == ["Trap"]}  # Trap is in the Hip-Hop mix


def _genres(**songs):
    from codetta.core.genres import genre_key
    return [{"name": n, "key": genre_key(n), "songs": c} for n, c in songs.items()]


def _names(node):
    return {node["name"]: [_names(k) for k in node["kids"]]} if node["kids"] else node["name"]


def test_a_family_is_a_real_tree():
    """Which genre belongs under which, from the graph shipped with Codetta (nothing is asked online)."""
    from codetta.core.genretree import tree
    ms = _genres(**{"Hip-Hop": 50, "Rap": 40, "Rap/Hip Hop": 3, "Trap": 20, "Plugg": 5, "Dark Plugg": 4, "Chicago Drill": 3, "UK Drill": 2, "Supertrap": 1})
    t = tree("Hip-Hop", ms)
    # "Rap" is Hip-Hop itself; Drill joins in to hold its two; one Wikidata doesn't know sits under the family
    assert _names(t) == {"Hip-Hop": [{"Trap": [{"Plugg": ["Dark Plugg"]}]}, {"Drill": ["Chicago Drill", "UK Drill"]}, "Supertrap"]}
    assert t["here"] and t["kids"][1]["via"] and "Boom Bap" in t["rest"] and "Trap" not in t["rest"] and "Drill" not in t["rest"]
    only = tree("Hip-Hop", [m for m in ms if m["name"] != "UK Drill"])
    assert "Chicago Drill" in [k["name"] for k in only["kids"]]  # nothing to hold together: no Drill in between
    # A genre's own page: the way down to it and what's under it
    trap = tree("Hip-Hop", ms, "trap")
    assert _names(trap) == {"Hip-Hop": [{"Trap": [{"Plugg": ["Dark Plugg"]}]}]} and trap["kids"][0]["here"] and "here" not in trap
    assert "Rage" in trap["rest"] and "Boom Bap" not in trap["rest"]
    assert _names(tree("Hip-Hop", ms, "darkplugg")) == {"Hip-Hop": [{"Trap": [{"Plugg": ["Dark Plugg"]}]}]}
    assert tree("Hip-Hop", ms, "supertrap") is None  # no more than "Part of Hip-Hop" says already
    assert _names(tree("Hip-Hop", ms, "rap")) == _names(t)
    assert tree("Hip-Hop", _genres(**{"Hip-Hop": 2, "Rap": 1})) is None


def test_every_genre_finds_one_place_in_its_tree():
    """All 2,000 genres of the graph at once: each in the tree exactly once, however Wikidata's links loop."""
    from codetta.core.genres import genre_key
    from codetta.core.genretree import FAMILIES, genre_id, graph, tree
    assert len(graph()["names"]) > 1500 and genre_id("Hip Hop") == genre_id("Rap") == genre_id("Hip-Hop/Rap")
    for fam in FAMILIES:
        ms = [{"name": n, "key": genre_key(n), "songs": 1} for n in dict.fromkeys(graph()["names"].values()) if family_of(n) == fam]
        out, todo = [], list(tree(fam, ms)["kids"])
        while todo:
            n = todo.pop()
            out.append(n["name"])
            todo += n["kids"]
        inside = {m["name"] for m in ms if m["key"] != genre_key(fam) and genre_id(m["name"]) != genre_id(fam)}
        assert len(out) == len(set(out)) and inside <= set(out), fam


def test_a_genres_page_has_its_tree_and_sorted_albums(tmp_path):
    music = library(tmp_path)
    MetadataEngine().update_tags(music / "A/One/01.flac", {"date": "2001"})
    MetadataEngine().update_tags(music / "B/Two/01.flac", {"date": "2020"})
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config", auth=False))) as c:
        wait_for_index(c, 6)
        get = lambda **q: c.get("/api/yours", params=q).json()  # noqa: E731
        fam = get(view="family", genre="Hip-Hop")
        assert [(k["name"], k["songs"]) for k in fam["tree"]["kids"]] == [("Trap", 2), ("UK Drill", 1)]
        assert [a["name"] for a in fam["albums"]] == ["One", "Two"]
        assert [a["name"] for a in get(view="family", genre="Hip-Hop", sort="released")["albums"]] == ["Two", "One"]
        assert [a["name"] for a in get(view="genre", genre="Trap", sort="artist", turned=True)["albums"]] == ["Two", "One"]
        assert get(view="genre", genre="Trap")["tree"] is None and get(view="genre", genre="Experimental")["tree"] is None
        # Genres itself: every family's tree in one answer, and the genres in no family beside them
        every = get(view="genres")
        assert list(every["trees"]) == [f["name"] for f in every["families"]]
        assert every["trees"]["Hip-Hop"] == fam["tree"]["kids"]
        assert "Experimental" in [g["name"] for g in every["genres"] if not g.get("family")]
