"""Library health's "Find lyrics" (core/lyricsfind.py, routes/lyricsfind.py)."""

import shutil
import time
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from codetta.core.engine import MetadataEngine
from codetta.core.lyricsfind import lyrics_now, same_words
from codetta.core.providers import ProviderError
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR

LRC = "[00:00.10] Hello old friend\n[00:00.60] Goodbye again"
engine = MetadataEngine()


def wait(c, what):
    end = time.time() + 20
    while not what(d := c.get("/api/lyrics-fill").json()):
        assert time.time() < end, d
        time.sleep(0.03)
    return d


class Service:
    """LRCLIB, by title. ``get``: a sure match; ``search``: what a search finds."""

    def __init__(self, get=None, search=None, error=None):
        self.get, self.search, self.error, self.urls = get or {}, search or {}, error, []

    def __call__(self, url):
        self.urls.append(url)
        if self.error:
            raise self.error
        title = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("track_name", [""])[0]
        if "/api/get?" in url:
            if isinstance(found := self.get.get(title), Exception):
                raise found
            return found
        return self.search.get(title, [])

    def titles(self):
        return {urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)["track_name"][0] for u in self.urls}


def song(title, **more):
    return {"artistName": "Ann", "trackName": title, "albumName": "Album", "duration": 1, "syncedLyrics": LRC, "plainLyrics": "Hello old friend\nGoodbye again", **more}


@pytest.fixture
def lib(tmp_path):
    d = tmp_path / "music" / "Ann" / "Album"
    d.mkdir(parents=True)

    def add(name, **tags):
        shutil.copy2(FIXTURES_DIR / "sample.flac", d / f"{name}.flac")
        engine.update_tags(d / f"{name}.flac", {"title": name, "artist": "Ann", "album": "Album", "lyrics": None, **tags})
        return d / f"{name}.flac"

    opened = []

    def start(service, on=True):
        c = TestClient(create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config", auth=False, care_pause_seconds=0.01), fetch_json=service))
        c.__enter__()
        opened.append(c)
        if on:
            c.put("/api/connections", json={"enabled": {"lyrics": True}})
        end = time.time() + 20
        while not c.app.state.index.status().ready or len(c.get("/api/search", params={"q": "ann"}).json()["tracks"]) < len(list(d.glob("*.flac"))):
            assert time.time() < end
            time.sleep(0.03)
        return c
    yield add, start
    for c in opened:
        c.__exit__(None, None, None)


def test_sure_matches_are_saved_and_close_ones_wait(lib):
    add, start = lib
    sure, words, other, timed = add("Sure"), add("Words", lyrics="Hello, old friend\ngoodbye again"), add("Other", lyrics="My own text entirely"), add("Timed", lyrics=LRC)
    add("Band"); add("Nothing"); close = add("Close"); add("Untitled", title=None)
    before = {p: p.read_bytes() for p in (sure, words, other, timed)}
    svc = Service(get={t: song(t) for t in ("Sure", "Words", "Other")} | {"Band": song("Band", syncedLyrics=None, plainLyrics=None, instrumental=True)},
                  search={"Close": [song("Close (Live)", duration=4)]})
    c = start(svc)
    d = wait(c, lambda x: True)
    assert d["left"] == {"none": 4, "words": 2} and d["available"] and not d["can_undo"]  # no title: nothing to ask with
    c.post("/api/lyrics-fill", json={"where": "tag"})
    d = wait(c, lambda x: x["finished"] and not x["running"])
    assert (d["saved"], d["close"], d["waiting"], d["failed"], d["error"]) == (2, 2, 2, 0, None) and d["left"] == {"none": 0, "words": 0}
    assert lyrics_now(engine, sure) == LRC == lyrics_now(engine, words)  # the same words, now in time
    assert other.read_bytes() == before[other] and timed.read_bytes() == before[timed]  # other words are never replaced unasked
    assert "Timed" not in svc.titles()

    # Asked once: a second go has nobody left to ask about
    n = len(svc.urls)
    c.post("/api/lyrics-fill", json={})
    wait(c, lambda x: x["finished"] and not x["running"])
    assert len(svc.urls) == n

    # The close ones: no to one, yes to the other
    items = {i["title"]: i for i in c.get("/api/lyrics-fill/waiting").json()["items"]}
    assert set(items) == {"Close", "Other"} and items["Close"]["found"]["title"] == "Close (Live)" and items["Close"]["synced"]
    assert c.post("/api/lyrics-fill/waiting", json={"ids": [items["Other"]["id"]], "keep": False}).json() == {"saved": 0, "waiting": 1}
    assert c.post("/api/lyrics-fill/waiting", json={"ids": [items["Close"]["id"]], "keep": True, "where": "lrc"}).json() == {"saved": 1, "waiting": 0}
    assert close.with_suffix(".lrc").read_text("utf-8").strip() == LRC and other.read_bytes() == before[other]


def test_one_undo_takes_a_whole_run_back(lib):
    add, start = lib
    songs = [add(f"Song {n:02}") for n in range(60)]  # more than go into one Activity entry
    before = [p.read_bytes() for p in songs]
    c = start(Service(get={p.stem: song(p.stem) for p in songs}))
    c.post("/api/lyrics-fill", json={"where": "both"})
    d = wait(c, lambda x: x["finished"] and not x["running"])
    assert d["saved"] == 60 and d["can_undo"] and all(p.with_suffix(".lrc").is_file() for p in songs)
    entries = [e for e in c.get("/api/activity").json() if e["message"].startswith("Found lyrics")]
    assert len(entries) == 2
    # One of them already undone in Activity: the rest still goes
    assert c.post(f"/api/activity/{entries[0]['id']}/undo").status_code == 200
    d = c.post("/api/lyrics-fill/undo").json()
    assert not d["can_undo"] and not d["skipped"]
    assert not any(p.with_suffix(".lrc").exists() for p in songs) and [engine.load_metadata(p).tags.get("lyrics") for p in songs] == [None] * 60
    assert [len(p.read_bytes()) for p in songs] == [len(b) for b in before]
    assert wait(c, lambda x: True)["left"]["none"] == 60  # the index knows they're gone, .lrc files too
    assert c.post("/api/lyrics-fill/undo").status_code == 409


def test_a_folder_a_stop_and_a_busy_service(lib, tmp_path):
    add, start = lib
    for n in range(8):
        add(f"Song {n}")
    svc = Service(error=ProviderError("The lyrics service is busy.", transient=False))
    c = start(svc)
    c.post("/api/lyrics-fill", json={})
    d = wait(c, lambda x: x["finished"] and not x["running"])
    assert "busy" in d["error"] and d["left"]["none"] == 8 and len(svc.urls) == 5  # it gave up, and nobody is crossed off
    svc.error = ProviderError("The lyrics service is busy.", transient=True, retry_after=30)
    c.post("/api/lyrics-fill", json={})
    start_at = time.time()
    assert c.delete("/api/lyrics-fill").json()["running"] is False and time.time() - start_at < 5  # not after the 30 seconds
    svc.error = None
    # A folder: also the songs it had nothing for before
    c.post("/api/lyrics-fill", json={})
    assert wait(c, lambda x: x["finished"] and not x["running"])["left"]["none"] == 0
    svc.get = {"Song 3": song("Song 3")}
    c.post("/api/lyrics-fill", json={"folder": "Ann/Album"})
    d = wait(c, lambda x: x["finished"] and not x["running"])
    assert (d["total"], d["saved"], d["folder"]) == (8, 1, "Ann/Album")
    assert c.post("/api/lyrics-fill", json={"folder": "../.."}).status_code == 400
    assert c.post("/api/lyrics-fill", json={"where": "zip"}).status_code == 422


def test_undo_covers_a_run_that_was_stopped_and_carried_on(lib):
    add, start = lib
    songs = [add(f"Song {n}") for n in range(12)]
    svc = Service(get={p.stem: song(p.stem) for p in songs[:4]})
    svc.get.update({p.stem: ProviderError("The lyrics service is busy.", transient=False) for p in songs[4:]})
    c = start(svc)
    c.post("/api/lyrics-fill", json={"where": "lrc"})
    d = wait(c, lambda x: x["finished"] and not x["running"])
    assert d["error"] and d["saved"] == 4
    svc.get.update({p.stem: song(p.stem) for p in songs[4:10]})
    svc.get.update({p.stem: None for p in songs[10:]})
    # Two songs on their own in between: not part of it, and it's still there to undo
    c.post("/api/lyrics-fill", json={"where": "lrc", "paths": [f"Ann/Album/{p.name}" for p in songs[4:6]]})
    d = wait(c, lambda x: x["finished"] and not x["running"])
    assert (d["total"], d["saved"], d["can_undo"]) == (2, 2, True)
    c.post("/api/lyrics-fill", json={"where": "lrc"})
    d = wait(c, lambda x: x["finished"] and not x["running"])
    assert not d["error"]
    c.post("/api/lyrics-fill/undo")
    left = [p.stem for p in songs if p.with_suffix(".lrc").exists()]
    assert left == ["Song 4", "Song 5"], left


def test_off_until_you_turn_it_on(lib):
    add, start = lib
    add("Song")
    svc = Service(get={"Song": song("Song")})
    c = start(svc, on=False)
    assert c.get("/api/lyrics-fill").json()["available"] is False
    assert c.post("/api/lyrics-fill", json={}).status_code == 403 and svc.urls == []


def test_both_places_or_neither(lib, monkeypatch):
    """The tag can't be written: the .lrc beside the song goes back to what it was."""
    add, start = lib
    p = add("Song")
    p.with_suffix(".lrc").write_text("mine", "utf-8")
    c = start(Service())
    from codetta.core.engine import MetadataError

    def no(*a, **k):
        raise MetadataError("The file is damaged.")
    monkeypatch.setattr(MetadataEngine, "update_tags", no)
    assert c.post("/api/lyrics/save", json={"path": "Ann/Album/Song.flac", "lyrics": LRC, "where": "both"}).status_code == 500
    assert p.with_suffix(".lrc").read_text("utf-8") == "mine"


def test_same_words():
    assert same_words(LRC, "hello OLD friend,\n\ngoodbye... again")
    assert not same_words(LRC, "Something else entirely") and not same_words("", LRC)
