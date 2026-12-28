"""Lyrics lookup (LRCLIB), with a fake service: tests never touch the internet."""

import shutil
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from codetta.core.providers import LRCLib, ProviderError, TrackQuery, http_get_json
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR

SONG = {"artistName": "Coda Tester", "trackName": "Test Track", "albumName": "Fixture Album", "duration": 1.0,
        "syncedLyrics": "[00:00.10] la la", "plainLyrics": "la la", "instrumental": False}


class FakeService:
    def __init__(self, get=None, search=None, error=None):
        self.get, self.search, self.error, self.urls = get, search, error, []

    def __call__(self, url):
        self.urls.append(url)
        if self.error:
            raise self.error
        return self.get if "/get?" in url else self.search


def test_exact_match():
    svc = FakeService(get=SONG)
    r = LRCLib(svc).lyrics(TrackQuery("Coda Tester", "Test Track", "Fixture Album", 1.0))
    assert r.synced == "[00:00.10] la la" and r.provider == "LRCLIB"
    params = urllib.parse.parse_qs(urllib.parse.urlparse(svc.urls[0]).query)
    assert params == {"artist_name": ["Coda Tester"], "track_name": ["Test Track"], "album_name": ["Fixture Album"], "duration": ["1"]}


def test_falls_back_to_search_and_picks_the_closest_length():
    far = {**SONG, "duration": 300, "syncedLyrics": "[00:00.00] wrong version"}
    near = {**SONG, "duration": 182, "syncedLyrics": "", "plainLyrics": "right version"}
    r = LRCLib(FakeService(get=None, search=[far, near])).lyrics(TrackQuery("A", "B", duration=181))
    assert r.plain == "right version"


def test_only_a_certain_match_is_exact():
    """Saved without asking only when it's surely this recording: LRCLIB's own exact match by length,
    or a search hit with the same artist and title (accents and case aside) within 2 seconds."""
    assert LRCLib(FakeService(get=SONG)).lyrics(TrackQuery("Coda Tester", "Test Track", "Fixture Album", 1.0)).exact
    assert not LRCLib(FakeService(get=SONG)).lyrics(TrackQuery("Coda Tester", "Test Track")).exact  # no length to check
    same = {**SONG, "artistName": "Ramón Ayala", "trackName": "Gerardo González", "duration": 182}
    assert LRCLib(FakeService(get=None, search=[same])).lyrics(TrackQuery("Ramon Ayala", "Gerardo Gonzalez", duration=181)).exact
    close = {**same, "duration": 185}  # near enough to show, not to save unasked
    assert not LRCLib(FakeService(get=None, search=[close])).lyrics(TrackQuery("Ramon Ayala", "Gerardo Gonzalez", duration=181)).exact
    other = {**same, "trackName": "Gerardo González (Live)"}
    assert not LRCLib(FakeService(get=None, search=[other])).lyrics(TrackQuery("Ramon Ayala", "Gerardo Gonzalez", duration=181)).exact


def test_lyrics_are_saved_in_the_file_beside_it_or_both(tmp_path):
    music = tmp_path / "music"; music.mkdir()
    for n in ("a.flac", "b.flac", "c.flac"):
        shutil.copy2(FIXTURES_DIR / "sample.flac", music / n)
    lrc = "[00:01.00] <00:01.00>Word <00:01.50>by <00:02.00>word\n[00:04.00] Second"
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "cfg", auth=False))) as c:
        r = c.post("/api/lyrics/save", json={"path": "a.flac", "lyrics": lrc, "where": "both"}).json()
        assert r["ok"] and r["source"] == "tag"
        assert (music / "a.lrc").read_text("utf-8").strip() == lrc  # enhanced LRC kept as it is
        got = c.get("/api/lyrics", params={"path": "a.flac"}).json()
        assert got["synced"] and got["words"]
        c.post("/api/lyrics/save", json={"path": "b.flac", "lyrics": "Plain words\nNo times", "where": "txt"})
        assert (music / "b.txt").is_file() and not (music / "b.lrc").exists()
        b = c.get("/api/lyrics", params={"path": "b.flac"}).json()
        assert b["source"] == "file" and "Plain words" in b["lyrics"]  # read back from the .txt
        assert c.post("/api/lyrics/save", json={"path": "c.flac", "lyrics": "x", "where": "zip"}).status_code == 422
        assert c.post("/api/lyrics/save", json={"path": "../c.flac", "lyrics": "x"}).status_code == 400
        entry = next(e for e in c.get("/api/activity").json() if "lyrics" in e["message"])
        assert entry["can_undo"]


def test_no_close_match_means_not_found():
    r = LRCLib(FakeService(get=None, search=[{**SONG, "duration": 300}])).lyrics(TrackQuery("A", "B", duration=181))
    assert r is None


def test_results_are_cached():
    svc = FakeService(get=SONG)
    lib = LRCLib(svc)
    q = TrackQuery("Coda Tester", "Test Track", duration=1.0)
    lib.lyrics(q)
    lib.lyrics(q)
    assert len(svc.urls) == 1


def test_only_https_is_allowed():
    with pytest.raises(ProviderError):
        http_get_json("http://lrclib.net/api/get", "test")


@pytest.fixture
def client_for(tmp_path):
    opened = []

    def make(fake, **settings):
        music = tmp_path / "music"
        music.mkdir(exist_ok=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", music / "a.flac")
        shutil.copy2(FIXTURES_DIR / "untagged.flac", music / "untagged.flac")
        app = create_app(Settings(music_dir=music, config_dir=tmp_path / "config", **settings), fetch_json=fake)
        c = TestClient(app)
        c.__enter__()
        opened.append(c)
        c.post("/api/auth/setup", json={"username": "owner", "password": "correct horse 1"})
        c.put("/api/connections", json={"enabled": {"lyrics": True}})  # opt in, as the first-run card does
        return c
    yield make
    for c in opened:
        c.__exit__(None, None, None)


def test_lookup_api(client_for):
    c = client_for(FakeService(get=SONG))
    data = c.get("/api/lyrics/lookup", params={"path": "a.flac"}).json()
    assert data["found"] and data["result"]["synced"] == "[00:00.10] la la"
    assert "lyrics" not in c.get("/api/track", params={"path": "a.flac"}).json()["tags"]  # nothing written


def test_lookup_needs_artist_and_title(client_for):
    c = client_for(FakeService(get=SONG))
    assert c.get("/api/lyrics/lookup", params={"path": "untagged.flac"}).status_code == 422


def test_service_errors_are_reported_kindly(client_for):
    c = client_for(FakeService(error=ProviderError("Couldn't reach the lyrics service.")))
    res = c.get("/api/lyrics/lookup", params={"path": "a.flac"})
    assert res.status_code == 502 and "Couldn't reach" in res.json()["detail"]


def test_lookup_is_off_until_opted_in(tmp_path):
    svc = FakeService(get=SONG)
    music = tmp_path / "music"
    music.mkdir()
    shutil.copy2(FIXTURES_DIR / "sample.flac", music / "a.flac")
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config"), fetch_json=svc)) as c:
        c.post("/api/auth/setup", json={"username": "owner", "password": "correct horse 1"})
        assert c.get("/api/status").json()["lyrics_lookup"] is False
        res = c.get("/api/lyrics/lookup", params={"path": "a.flac"})
        assert res.status_code == 403 and "Connections" in res.json()["detail"]
    assert svc.urls == []


def test_lookup_can_be_turned_off(client_for):
    svc = FakeService(get=SONG)
    c = client_for(svc, lyrics_lookup=False)
    assert c.get("/api/lyrics/lookup", params={"path": "a.flac"}).status_code == 403
    assert c.get("/api/status").json()["lyrics_lookup"] is False
    assert svc.urls == []  # nothing was sent anywhere


def test_busy_and_unreachable_answers_are_marked_worth_retrying(monkeypatch):
    import email.message
    import urllib.error

    from codetta.core import providers

    def busy(req, timeout):
        assert timeout == 20  # the caller's timeout is used
        headers = email.message.Message()
        headers["Retry-After"] = "3"
        raise urllib.error.HTTPError(req.full_url, 503, "busy", headers, None)

    monkeypatch.setattr(providers._opener, "open", busy)
    with pytest.raises(ProviderError) as err:
        providers.http_get("https://musicbrainz.org/ws/2/x", "UA", service="MusicBrainz", timeout=20)
    assert err.value.transient and err.value.retry_after == 3.0

    def bad_request(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 400, "bad", email.message.Message(), None)

    monkeypatch.setattr(providers._opener, "open", bad_request)
    with pytest.raises(ProviderError) as err:
        providers.http_get("https://musicbrainz.org/ws/2/x", "UA", service="MusicBrainz")
    assert not err.value.transient

    def hiccup(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 500, "oops", email.message.Message(), None)

    monkeypatch.setattr(providers._opener, "open", hiccup)
    with pytest.raises(ProviderError, match=r"^MusicBrainz answered with an error \(500\)") as err:
        providers.http_get("https://musicbrainz.org/ws/2/x", "UA", service="MusicBrainz")
    assert err.value.transient  # usually gone a few seconds later (#58)

    def down(req, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr(providers._opener, "open", down)
    with pytest.raises(ProviderError) as err:
        providers.http_get("https://musicbrainz.org/ws/2/x", "UA", service="MusicBrainz")
    assert err.value.transient and err.value.retry_after is None


def test_search_finds_words_in_lyrics_with_the_line_theyre_in(tmp_path):
    """Lyrics in the tag, or the .lrc / .txt beside a song (times taken out), are searched apart from the
    tags: accents and case aside, each song with its line as written."""
    import time

    from codetta.core.engine import MetadataEngine

    music = tmp_path / "music"; music.mkdir()
    for n in ("a.flac", "b.flac", "c.flac", "d.flac"):
        shutil.copy2(FIXTURES_DIR / "sample.flac", music / n)
    engine = MetadataEngine()
    engine.update_tags(music / "a.flac", {"title": "Gerardo Gonzalez", "lyrics": "[ar:Ramón Ayala]\n[00:01.00] Allá en su pueblo querido\n[00:04.00] tiempo prisionero"})
    (music / "b.lrc").write_text("[00:02.00] <00:02.00>Nothing <00:02.50>here", "utf-8")
    (music / "c.txt").write_text("Down by the river\nPUEBLO QUERIDO again", "utf-8")
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "cfg", auth=False))) as c:
        for _ in range(200):
            if c.get("/api/status").json().get("index", {}).get("ready", True) and c.get("/api/search", params={"q": "a"}).json()["tracks"]:
                break
            time.sleep(0.05)
        got = c.get("/api/search/lyrics", params={"q": "Pueblo Querido"}).json()["results"]
        assert {r["track"]["path"]: r["line"] for r in got} == {"a.flac": "Allá en su pueblo querido", "c.flac": "PUEBLO QUERIDO again"}
        assert c.get("/api/search/lyrics", params={"q": "nothing here"}).json()["results"][0]["line"] == "Nothing here"  # word times out
        assert c.get("/api/search/lyrics", params={"q": "ramon"}).json()["results"] == []  # the [ar:] header isn't a lyric
        assert c.get("/api/search/lyrics", params={"q": "ab"}).json()["results"] == []  # too short to mean anything
        # Two letters: that word itself ("su pueblo"), not every word with them in it. And words count from their start.
        assert [r["track"]["path"] for r in c.get("/api/search/lyrics", params={"q": "su"}).json()["results"]] == ["a.flac"]
        assert c.get("/api/search/lyrics", params={"q": "iver"}).json()["results"] == []
        # Saved by Codetta: searchable at once, beside the song or in it.
        c.post("/api/lyrics/save", json={"path": "d.flac", "lyrics": "[00:01.00] Brand new words", "where": "lrc"})
        assert [r["track"]["path"] for r in c.get("/api/search/lyrics", params={"q": "brand new"}).json()["results"]] == ["d.flac"]
