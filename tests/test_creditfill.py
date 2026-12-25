"""Library health's "Fill in credits" (core/creditfill.py, routes/creditfill.py)."""

import shutil
import time

from fastapi.testclient import TestClient

from codetta.core.engine import MetadataEngine
from codetta.core.mbrefresh import hand_edits
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR

REL = "11111111-1111-4111-8111-111111111111"
REC = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa%d"


def by(kind, name):
    return {"target-type": "artist", "type": kind, "artist": {"id": REC % 9, "name": name}}


def release(mbid):
    return {"id": mbid, "title": "Changed on MusicBrainz", "media": [{"position": 1, "tracks": [
        {"id": f"track-{n}", "position": n, "title": f"New title {n}", "recording": {
            "id": REC % n, "title": f"New title {n}",
            "relations": [by("producer", f"Pat {n}"), by("mix", "Mo")] if n != 3 else []}} for n in (1, 2, 3)]}]}


def wait(c, what):
    end = time.time() + 20
    while not what(d := c.get("/api/credits-fill").json()):
        assert time.time() < end, d
        time.sleep(0.05)
    return d


def library(tmp_path):
    engine = MetadataEngine()
    d = tmp_path / "music" / "Ann" / "Album"
    d.mkdir(parents=True)
    songs = {1: {}, 2: {"producer": "Mine"}, 3: {}, 4: {"musicbrainz_trackid": REC % 7}}
    for n, more in songs.items():
        shutil.copy2(FIXTURES_DIR / "sample.flac", d / f"0{n}.flac")
        engine.update_tags(d / f"0{n}.flac", {"title": f"My title {n}", "artist": "Ann", "album": "Album", "composer": None, "producer": None,
                                              "musicbrainz_albumid": REL, "musicbrainz_trackid": REC % n, **more})
    return engine, d


def test_fills_only_credits_and_only_where_there_are_none(tmp_path):
    engine, d = library(tmp_path)
    before = {n: engine.load_metadata(d / f"0{n}.flac").tags for n in (1, 2, 3, 4)}
    asked = []

    def mb(url):
        asked.append(url)
        return release(REL)

    with TestClient(create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config", auth=False, care_pause_seconds=0.01), fetch_mb=mb)) as c:
        c.put("/api/connections", json={"enabled": {"musicbrainz": True}})
        got = wait(c, lambda x: x["left"]["songs"] == 3)
        assert got["left"] == {"albums": 1, "songs": 3} and not got["running"]
        c.post("/api/credits-fill")
        got = wait(c, lambda x: x["finished"] and not x["running"])
        assert (got["songs"], got["done"], got["failed"], got["error"]) == (1, 1, 0, None) and got["left"]["songs"] == 0
        now = {n: engine.load_metadata(d / f"0{n}.flac").tags for n in (1, 2, 3, 4)}
        assert now[1] == {**before[1], "producer": ["Pat 1"], "mixer": ["Mo"]}  # the title and the rest stay yours
        assert all(now[n] == before[n] for n in (2, 3, 4))  # yours kept; nothing known; not on this release
        c.post("/api/credits-fill")
        wait(c, lambda x: not x["running"])
        assert len(asked) == 1  # not asked about again
        entry = c.get("/api/activity").json()[0]
        assert "Filled in credits" in entry["message"]
        assert c.post(f"/api/activity/{entry['id']}/undo").status_code == 200
        assert engine.load_metadata(d / "01.flac").tags == before[1]


def test_musicbrainzs_own_values_arent_edits_by_hand():
    entry = {"id": 1, "kind": "edit", "undo": {"type": "tags", "files": {"a": {"before": {}, "after": {"producer": ["P"]}}}}}
    assert hand_edits([entry], set(), ["a"]) == {"a": {"producer"}}
    assert hand_edits([{**entry, "source": "musicbrainz"}], set(), ["a"]) == {}


def test_needs_musicbrainz_and_says_when_its_down(tmp_path):
    library(tmp_path)
    from codetta.core.providers import ProviderError

    def mb(url):
        raise ProviderError("MusicBrainz is busy.")

    with TestClient(create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config", auth=False, care_pause_seconds=0.01), fetch_mb=mb)) as c:
        c.put("/api/connections", json={"enabled": {"musicbrainz": True}})
        wait(c, lambda x: x["left"]["songs"] == 3)
        c.post("/api/credits-fill")
        got = wait(c, lambda x: x["finished"] and not x["running"])
        assert got["songs"] == 0 and got["left"]["songs"] == 3  # still to do: nothing was learnt
        assert c.delete("/api/credits-fill").json()["running"] is False
        c.put("/api/connections", json={"enabled": {"musicbrainz": False}})
        assert c.post("/api/credits-fill").status_code in (403, 409)
