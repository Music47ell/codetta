"""Song recognition, beta (core/heard.py, routes/heard.py): a song recognised on a phone comes to Codetta.
The Shortcut's door (/hooks/heard) signs in with an app password only; the page's (/api/heard) as usual."""

import shutil
import time
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from codetta.core.engine import MetadataEngine
from codetta.core.heard import parse
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR
from tests.test_musicbrainz import PASSWORD
from tests.test_yours import wait_for_index


def test_reading_what_the_phone_sends():
    assert parse("I used Shazam to discover Come & See Me by PARTYNEXTDOOR. https://www.shazam.com/track/1/x") == ("Come & See Me", "PARTYNEXTDOOR")
    assert parse("Come & See Me by PARTYNEXTDOOR feat. Drake") == ("Come & See Me", "PARTYNEXTDOOR feat. Drake")
    assert parse("PARTYNEXTDOOR - Come & See Me") == ("Come & See Me", "PARTYNEXTDOOR")
    assert parse(title="  Come &  See Me ", artist="PARTYNEXTDOOR") == ("Come & See Me", "PARTYNEXTDOOR")
    assert parse("https://www.shazam.com/track/1") is None and parse("") is None


@pytest.fixture
def client(tmp_path):
    music = tmp_path / "music"
    d = music / "PARTYNEXTDOOR" / "P3"
    d.mkdir(parents=True)
    shutil.copy2(FIXTURES_DIR / "sample.flac", d / "01.flac")
    MetadataEngine().update_tags(d / "01.flac", {"title": "Come And See Me", "artist": "PARTYNEXTDOOR feat. Drake",
                                                 "albumartist": "PARTYNEXTDOOR", "album": "P3", "tracknumber": "1"})
    app = create_app(Settings(music_dir=music, config_dir=tmp_path / "config"))
    with TestClient(app) as c:
        c.post("/api/auth/setup", json={"username": "owner", "password": PASSWORD})
        wait_for_index(c, 1)
        yield c


def shazamed(c) -> list[str]:
    pls = c.get("/api/yours").json()["playlists"]
    pl = next((p for p in pls if p["name"] == "Shazamed"), None)
    return [t["path"] for t in c.get("/api/yours", params={"view": "playlist", "id": pl["id"]}).json()["tracks"]] if pl else []


def test_the_shortcuts_door_takes_only_an_app_password(client):
    c = client
    anon = TestClient(c.app)
    song = {"title": "Come & See Me", "artist": "PARTYNEXTDOOR"}
    # Music app access off: no app passwords, so nothing gets in.
    assert anon.post("/hooks/heard", json=song, headers={"Authorization": "Bearer anything"}).status_code == 401
    key = c.put("/api/subsonic", json={"enabled": True}).json()["password"]
    assert key
    # The password is checked before anything is read: a stranger's junk gets a 401, never a 422.
    assert anon.post("/hooks/heard", content=b"not json", headers={"Content-Type": "application/json"}).status_code == 401
    assert anon.post("/hooks/heard", json=song, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert anon.post("/hooks/heard", json=song).status_code == 401  # the browser's session is never used here
    r = anon.post("/hooks/heard", json=song, headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 200 and r.json()["status"] == "have" and "Shazamed" in r.json()["message"]
    assert shazamed(c) == ["PARTYNEXTDOOR/P3/01.flac"]
    # Another site's page can't post here through someone's browser (the cross-site check stays on).
    evil = {"Authorization": f"Bearer {key}", "Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
    assert anon.post("/hooks/heard", json=song, headers=evil).status_code == 403


def test_wrong_passwords_are_counted(client):
    c = client
    c.put("/api/subsonic", json={"enabled": True})
    anon = TestClient(c.app)
    codes = [anon.post("/hooks/heard", json={"title": "x"}, headers={"Authorization": "Bearer wrong"}).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


def test_a_listener_has_their_own_shazamed_and_fetches_nothing(client):
    c = client
    c.put("/api/subsonic", json={"enabled": True})
    pid = c.post("/api/people", json={"username": "sam", "password": "another long password"}).json()["id"]
    key = c.app.state.people.by_id(pid).app_password
    anon = TestClient(c.app)
    r = anon.post("/hooks/heard", json={"title": "Come & See Me", "artist": "PARTYNEXTDOOR"}, headers={"Authorization": f"Bearer {key}"}).json()
    assert r["status"] == "have"
    assert shazamed(c) == []  # it's Sam's Shazamed, not the owner's


def test_the_page_door_and_a_song_not_in_the_library(client):
    c = client
    r = c.post("/api/heard", json={"text": "I used Shazam to discover Come & See Me by PARTYNEXTDOOR. https://www.shazam.com/track/1"}).json()
    assert r["status"] == "have" and r["track"]["path"] == "PARTYNEXTDOOR/P3/01.flac"
    r = c.post("/api/heard", json={"title": "Nowhere", "artist": "Nobody"}).json()
    assert r["status"] == "unknown" and "MusicBrainz" in r["message"]  # MusicBrainz is off: nothing looked up
    assert c.post("/api/heard", json={"text": "https://www.shazam.com/track/1"}).status_code == 422


def test_an_address_typed_with_a_slash_at_the_end_still_works(client):
    """The Shortcut puts /hooks/heard after whatever address was typed: "https://codetta.example/" makes
    it //hooks/heard. The same door, with the same lock."""
    key = client.put("/api/subsonic", json={"enabled": True}).json()["password"]
    anon = TestClient(client.app)
    song = {"title": "Come And See Me", "artist": "PARTYNEXTDOOR"}
    url = f"{str(anon.base_url).rstrip('/')}//hooks/heard"
    assert anon.post(url, json=song).status_code == 401
    assert anon.post(url, json=song, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert anon.post(url, json=song, headers={"Authorization": f"Bearer {key}"}).json()["status"] == "have"
    for path in ("//api/yours", "//api/browse?path=", "//hooks/other"):  # nothing else opens with two slashes
        assert anon.get(f"{str(anon.base_url).rstrip('/')}{path}").status_code in (401, 404)
