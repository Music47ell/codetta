"""The bell: what's under way (core/livejobs.py), what came of it, and the buttons on a notification."""

import hashlib
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from codetta.core.engine import MetadataEngine
from codetta.core.livejobs import LiveJobs
from codetta.core.notifications import Notifications
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR


def wait_for(cond, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.03)
    return bool(cond())


@pytest.fixture
def env(tmp_path):
    """Three albums whose numbers are only in the file names (a one-tap fix), and one with no album name."""
    engine = MetadataEngine()
    for a in ("One", "Two", "Three", "Odd"):
        folder = tmp_path / "music" / "Artist" / a
        folder.mkdir(parents=True)
        for n in (1, 2):
            f = folder / f"0{n} Song {n}.flac"
            shutil.copy(FIXTURES_DIR / "sample.flac", f)
            tags = {"title": f"Song {n}", "artist": "Artist", "albumartist": "Artist", "album": a, "tracknumber": ""}
            engine.update_tags(f, tags if a != "Odd" else {**tags, "title": "", "tracknumber": str(n)})
    app = create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config", auth=False))
    with TestClient(app) as c:
        assert wait_for(lambda: app.state.index.status().ready)
        c.app, c.music, c.engine = app, tmp_path / "music", engine
        yield c


def found(c):
    return next((n for n in c.get("/api/notifications").json()["items"] if n["kind"] == "health"), None)


def settled(c, before):
    assert wait_for(lambda: c.app.state.index.version != before)


def test_library_health_says_what_it_found_once(env):
    env.app.state.health_tell()
    n = found(env)
    total = env.get("/api/library-health").json()["count"]
    assert n["title"] == f"Library health found {total} things"
    assert sum(k["n"] for k in n["counts"]) == total
    assert len(n["items"]) == 3 and all(i["buttons"][0]["do"] == "health-fix" for i in n["items"])  # what it can fix comes first
    assert len(n["fixable"]) >= 3 and "about" not in n and "undo" not in n
    env.app.state.health_tell()
    assert found(env)["id"] == n["id"]
    env.delete(f"/api/notifications/{n['id']}")
    env.app.state.health_tell()  # told already: closing it is the end of it
    assert found(env) is None


def test_an_unread_one_is_brought_up_to_date_without_popping_again(env):
    env.app.state.health_tell()
    n, popped = found(env), []
    env.app.state.notices.listeners.append(popped.append)
    before = env.app.state.index.version
    env.app.state.index.mark_dirty([])
    f = env.music / "Artist" / "Four"
    f.mkdir()
    shutil.copy(FIXTURES_DIR / "sample.flac", f / "01 A.flac")
    env.engine.update_tags(f / "01 A.flac", {"title": "", "artist": "Artist", "albumartist": "Artist", "album": "Four", "tracknumber": "1"})
    env.app.state.index.mark_dirty(["Artist/Four/01 A.flac"])
    settled(env, before)
    env.get("/api/library-health")
    assert wait_for(lambda: "Four" in str(env.get("/api/library-health").json()["issues"]))
    env.app.state.health_tell()
    after = found(env)
    assert after["id"] == n["id"] and sum(k["n"] for k in after["counts"]) > sum(k["n"] for k in n["counts"])
    assert not popped


def test_fixing_or_ignoring_one_takes_it_off_the_notification(env):
    env.app.state.health_tell()
    n = found(env)
    first, second = n["items"][0]["id"], n["items"][1]["id"]
    before = env.app.state.index.version
    assert env.post("/api/library-health/fix", json={"id": first}).json()["fixed"] == 2
    settled(env, before)
    assert env.post("/api/library-health/ignore", json={"id": second}).status_code == 200
    left = found(env)
    assert left["left"] == n["left"] - 2 == sum(k["n"] for k in left["counts"])
    assert not {first, second} & {i["id"] for i in left["items"]} and not {first, second} & set(left["fixable"])


def test_fix_all_and_one_undo_for_everything(env):
    tags = lambda: {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(env.music.rglob("*.flac"))}  # noqa: E731 - as they were to the byte
    was = tags()
    env.app.state.health_tell()
    ids = found(env)["fixable"]
    before = env.app.state.index.version
    assert env.post("/api/library-health/fix-all", json={"ids": ids + ["nonsense"]}).json()["fixing"] == len(ids)
    done = lambda: next((n for n in env.get("/api/notifications").json()["items"] if n["kind"] == "done"), None)  # noqa: E731
    assert wait_for(done)
    assert done()["title"] == f"Library health fixed {len(ids)} things" and done()["can_undo"]
    assert tags() != was
    settled(env, before)
    assert env.post(f"/api/notifications/{done()['id']}/undo").json()["skipped"] == 0
    assert tags() == was and done() is None
    assert env.post("/api/library-health/fix-all", json={"ids": ["nonsense"]}).status_code == 409


def test_whats_under_way_can_be_steered(env):
    jobs, did = env.app.state.live_jobs, []
    jobs.add("a", "Looking for lyrics", lambda: {"done": 3, "total": 4, "now": "Song"}, stop=lambda: did.append("stop"))
    jobs.add("b", "Broken", lambda: 1 / 0)
    live = {j["id"]: j for j in env.get("/api/notifications").json()["live"]}
    assert live["a"]["percent"] == 75 and live["a"]["can"] == "stop" and "b" not in live
    assert env.post("/api/notifications/live/a", json={"do": "stop"}).status_code == 200 and did == ["stop"]
    assert env.post("/api/notifications/live/a", json={"do": "pause"}).status_code == 404
    assert env.post("/api/notifications/live/nope", json={"do": "stop"}).status_code == 404
    assert env.post("/api/notifications/live/a", json={"do": "read"}).status_code == 422


def test_a_paused_check_stays_paused(tmp_path):
    nudged = []
    for paused in (False, True):
        jobs = LiveJobs(tmp_path / "paused.json")
        jobs.add_check("damage", "Listening", lambda: {"done": 1, "total": 2}, lambda: nudged.append(1))
        assert jobs.live()[0]["paused"] is paused and jobs.live()[0]["can"] == ("resume" if paused else "pause")
        jobs.do("damage", "pause")
    jobs.do("damage", "resume")
    assert not LiveJobs(tmp_path / "paused.json").paused("damage") and len(nudged) == 3


def test_auto_match_says_what_needs_you_once(env):
    from codetta.core import librarycare
    care = next(r for r in env.app.routes if getattr(r, "path", "") == "/api/library-care").endpoint.__closure__
    care = next(c.cell_contents for f in care for c in (f.cell_contents.__closure__ or ()) if isinstance(c.cell_contents, librarycare.LibraryCareStore))
    care.begin()
    care.record("Artist/One", librarycare.TAGGED)
    env.app.state.care_tell()
    tidy = lambda: next((n for n in env.get("/api/notifications").json()["items"] if n["kind"] == "tidy"), None)  # noqa: E731
    assert tidy() is None  # one album that sorted itself out is no news
    care.told = 0
    care.record("Artist/Two", librarycare.REVIEW, "Not sure")
    care.record("Artist/Odd", librarycare.REVIEW, "Not sure")
    env.app.state.care_tell()
    assert tidy()["title"] == "Auto-match: 2 albums need you"
    env.post("/api/library-care/ignore", json={"folder": "Artist/Two"})
    assert [i["id"] for i in tidy()["items"]] == ["Artist/Odd"]
    env.post("/api/library-care/ignore", json={"folder": "Artist/Odd"})
    assert tidy() is None
    env.app.state.care_tell()
    assert tidy() is None


def test_one_notification_for_each_subject(tmp_path):
    n = Notifications(tmp_path / "n.json")
    n.put("done", "done:lyrics", "First")
    second = n.put("done", "done:lyrics", "Second", undo=[1, 2])
    items = n.recent()["items"]
    assert [i["title"] for i in items] == ["Second"] and items[0]["can_undo"] and "undo" not in items[0]
    n.choose({"done": False})
    assert n.put("done", "done:lyrics", "Third") is None
    assert n.remove(second["id"]) and not n.remove(second["id"])
