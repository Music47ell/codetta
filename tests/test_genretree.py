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
