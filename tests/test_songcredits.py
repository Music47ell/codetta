"""The cards under the player: who made a song, and what else they made (core/songcredits.py, /api/yours/credits)."""

import json
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from codetta.core import musicbrainz, songcredits
from codetta.core.audiomuse import AudioMuseError, in_words
from codetta.core.engine import MetadataEngine
from codetta.core.subsonic import Catalog
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR
from tests.test_artistpages import song


def catalogue():
    return Catalog([
        song("Radiohead/In Rainbows/03.flac", "Nude", "Radiohead", "In Rainbows", "Radiohead", 3, writer=["Thom Yorke", "Jonny Greenwood"], producer="Nigel Godrich"),
        song("Radiohead/In Rainbows/04.flac", "Weird Fishes", "Radiohead", "In Rainbows", "Radiohead", 4, producer="Nigel Godrich"),
        song("Radiohead/Best/01.flac", "Nude", "Radiohead", "The Best Of", "Radiohead", 1, writer="Thom Yorke; Jonny Greenwood"),
        song("Radiohead/OK/01.flac", "Airbag", "Radiohead", "OK Computer", "Radiohead", 1, producer=["nigel godrich"], engineer="Nigel Godrich"),
        song("Frank Ocean/Blond/16.flac", "Seigfried", "Frank Ocean", "Blond", "Frank Ocean", 16, arranger="Jonny Greenwood"),
    ])


def test_who_made_it_and_what_else():
    cat = catalogue()
    index = songcredits.build(cat.songs.values())
    by_path = {s.path: s for s in cat.songs.values()}
    nude = by_path["Radiohead/In Rainbows/03.flac"]
    assert [(n, r) for n, r in songcredits.people_of(nude.track["tags"]).values()] == [
        ("Thom Yorke", ["writer"]), ("Jonny Greenwood", ["writer"]), ("Nigel Godrich", ["producer"])]
    more = songcredits.more_from(nude, index, by_path)
    # Another artist's song first, then another album, then this one; never the same song on a compilation.
    assert [(m["path"].split("/")[1], m["name"], m["role"]) for m in more] == [
        ("Blond", "Jonny Greenwood", "arranger"), ("OK", "Nigel Godrich", "producer"), ("In Rainbows", "Nigel Godrich", "producer")]
    # One person however their name is written, with every role; two in one value are two.
    assert len(index["nigel godrich"].songs) == 3 and index["nigel godrich"].songs["Radiohead/OK/01.flac"] == ["producer", "engineer"]
    assert "Radiohead/Best/01.flac" in index["thom yorke"].songs


def test_a_match_keeps_writers():
    """MusicBrainz's plain "writer" (most modern songs) was left out; composers and lyricists weren't."""
    got = musicbrainz._credits([{"target-type": "artist", "type": "writer", "artist": {"name": "Wri Ter"}}])
    assert got == {"writer": ["Wri Ter"]}


def test_people_are_named_the_way_you_chose():
    """A sleeve's "Johnny Greenwood" is Jonny Greenwood with "by their own name", so his songs find each other."""
    rel = lambda kind: {"target-type": "artist", "type": kind, "target-credit": "Johnny G", "artist": {"name": "Jonny G"}}  # noqa: E731
    release = {"relations": [rel("producer")], "media": [{"tracks": [{"recording": {"relations": [
        rel("arranger"), {"target-type": "work", "type": "performance", "work": {"relations": [rel("writer")]}}]}}]}]}
    for how, want in (("standard", "Jonny G"), ("credited", "Johnny G")):
        out = musicbrainz.name_artists(release, how)
        rec = out["media"][0]["tracks"][0]["recording"]["relations"]
        assert musicbrainz._credits(out["relations"]) == {"producer": [want]}
        assert musicbrainz._credits(rec) == {"arranger": [want]} and musicbrainz._credits(rec[1]["work"]["relations"]) == {"writer": [want]}


@pytest.mark.parametrize("name", ["sample.flac", "sample.mp3", "sample.m4a", "sample.ogg", "sample.opus"])
def test_writer_is_kept_in_every_format(tmp_path, name):
    path = tmp_path / name
    shutil.copy2(FIXTURES_DIR / name, path)
    engine = MetadataEngine()
    engine.update_tags(path, {"writer": ["One Person", "Two Person"], "lyricist": "Lee"})
    tags = engine.load_metadata(path).tags
    assert tags["writer"] == ["One Person", "Two Person"] and tags["lyricist"] == ["Lee"]


def test_the_api(tmp_path):
    engine = MetadataEngine()
    for n, (artist, tags) in enumerate([("Ann", {"writer": "Kim", "producer": "Pat"}), ("Bob", {"producer": "Kim"}), ("Cat", {})], 1):
        d = tmp_path / "music" / artist / "Album"
        d.mkdir(parents=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", d / "01.flac")
        engine.update_tags(d / "01.flac", {"title": f"Song {n}", "artist": artist, "albumartist": artist, "album": f"Album {n}", "composer": None, "producer": None, **tags})
    with TestClient(create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config", auth=False))) as c:
        end = time.time() + 15
        while not (d := c.get("/api/yours/credits", params={"path": "Ann/Album/01.flac"}).json())["people"]:
            assert time.time() < end
            time.sleep(0.1)
        assert d["people"] == [{"name": "Kim", "roles": ["writer"], "songs": 2, "page": None}, {"name": "Pat", "roles": ["producer"], "songs": 1, "page": None}]
        assert d["artist"]["name"] == "Ann" and [(m["name"], m["role"], m["track"]["path"]) for m in d["more"]] == [("Kim", "producer", "Bob/Album/01.flac")]
        kim = c.get("/api/yours/credits/person", params={"name": "kim"}).json()
        assert kim["name"] == "Kim" and [s["roles"] for s in kim["songs"]] == [["writer"], ["producer"]]
        assert c.get("/api/yours/credits/person", params={"name": "Nobody"}).status_code == 404
        assert d["artists"] == [{"name": "Ann", "songs": 1, "page": d["artist"]["id"]}] and d["facts"]["album"] == "Album 1"
        assert c.get("/api/yours/sounds", params={"path": "Ann/Album/01.flac"}).json() == {}  # no AudioMuse-AI here
        bare = c.get("/api/yours/credits", params={"path": "Cat/Album/01.flac"}).json()
        assert bare["people"] == [] and bare["more"] == [] and bare["artist"]["name"] == "Cat"
        assert c.get("/api/yours/credits", params={"path": "../secret"}).json() == {"people": [], "more": [], "artist": None, "artists": [], "facts": {}}


def test_facts_leave_out_what_the_file_doesnt_say():
    assert songcredits.facts({"bpm": ["0"], "label": ["A", "A", "B"], "date": ["2005-04-04"]}) == {"label": "A, B", "released": "2005-04-04"}
    assert songcredits.facts({"bpm": ["93,6"], "initialkey": ["Am"], "genre": ["Pop", ""]}) == {"bpm": 94, "key": "Am", "genres": ["Pop"]}
    assert songcredits.facts({"bpm": ["inf"]}) == {} and songcredits.facts({"bpm": ["nan"]}) == {}


def test_how_it_sounds_in_words():
    even = "danceable:0.67,aggressive:0.65,happy:0.66,party:0.66,relaxed:0.64,sad:0.63"
    assert in_words({"energy": 0.77, "other_features": even}) == {"energy": "medium"}  # nothing stands out: it says nothing
    sad = "danceable:0.6,aggressive:0.6,happy:0.62,party:0.59,relaxed:0.70,sad:0.69"
    assert in_words({"energy": 0.6, "other_features": sad + ",odd:9,late:x"}) == {"energy": "low", "moods": ["sad", "relaxed"]}
    assert in_words({"energy": 0.6, "other_features": "sad:0.9"}) == {"energy": "low"}  # nothing to compare it with
    # Every mood a little high, as AudioMuse-AI scores a loud trap song: that isn't "sad". Nor is a mood that contradicts the energy.
    loud = "danceable:0.68,aggressive:0.69,happy:0.68,party:0.67,relaxed:0.66,sad:0.68"
    assert in_words({"energy": 0.824, "other_features": loud}) == {"energy": "high"}
    assert in_words({"energy": 0.83, "other_features": sad}) == {"energy": "high"}
    assert in_words({}) == {} and in_words({"energy": 0, "other_features": None}) == {}


def test_sounds_like_this(tmp_path):
    engine = MetadataEngine()
    for n, (title, artist) in enumerate([("One", "Ann"), ("Two", "Bob"), ("Three", "Cat")], 1):
        d = tmp_path / "music" / artist / "Album"
        d.mkdir(parents=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", d / "01.flac")
        engine.update_tags(d / "01.flac", {"title": title, "artist": artist, "albumartist": artist, "album": f"Album {n}"})
    down = []

    def muse(method, url, headers, body):
        if down:
            raise AudioMuseError("off")
        if "/search_tracks" in url:
            return 200, json.dumps([{"title": "One", "author": "Someone else", "item_id": "x"}, {"title": "One", "author": "Ann", "item_id": "a1"}]).encode()
        if "/get_score" in url:
            assert "id=a1" in url
            return 200, json.dumps({"energy": 0.83, "tempo": 188, "other_features": "danceable:0.66,aggressive:0.63,happy:0.65,party:0.7,relaxed:0.6,sad:0.6"}).encode()
        return 200, json.dumps([{"title": t, "author": a} for t, a in (("One", "Ann"), ("Two", "Bob"), ("Gone", "Bob"), ("Two", "Bob"), ("Three", "Cat"))]).encode()

    s = Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config", auth=False, audiomuse_url="http://muse:8000")
    with TestClient(create_app(s, audiomuse_request=muse)) as c:
        c.put("/api/connections", json={"enabled": {"audiomuse": True}})
        ask = lambda: c.get("/api/yours/sounds", params={"path": "Ann/Album/01.flac"}).json()  # noqa: E731
        end = time.time() + 15
        while not (d := ask()).get("similar"):
            assert time.time() < end, d
            time.sleep(0.1)
        assert d["energy"] == "high" and d["moods"] == ["party"] and "tempo" not in d  # its BPM is too often double or half
        assert [t["path"] for t in d["similar"]] == ["Bob/Album/01.flac", "Cat/Album/01.flac"]
        down.append(1)
        assert ask() == {}
        assert c.get("/api/yours/sounds", params={"path": "../x"}).json() == {}
