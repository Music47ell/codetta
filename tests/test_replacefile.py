"""Replace a song's file with a better copy (core/replacefile.py, routes/replace.py)."""

import os
import shutil

import pytest
from fastapi.testclient import TestClient

from codetta.core import replacefile as rf
from codetta.core.engine import MetadataEngine
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR
from tests.test_heard import wait_for_index
from tests.test_musicbrainz import PASSWORD, png

A = "Band/Album"
OLD, OTHER = f"{A}/01 Song.mp3", f"{A}/02 Other.flac"
TAGS = {"title": "Song", "artist": ["Band", "Guest"], "albumartist": "Band", "album": "Album", "tracknumber": "1/2", "genre": ["Rock", "Jazz"],
        "comment": "mine", "replaygain_track_gain": "-3.00 dB"}


@pytest.fixture
def client(tmp_path):
    engine = MetadataEngine()
    d = tmp_path / "music" / A
    d.mkdir(parents=True)
    shutil.copy2(FIXTURES_DIR / "sample.mp3", tmp_path / "music" / OLD)
    shutil.copy2(FIXTURES_DIR / "sample.flac", tmp_path / "music" / OTHER)
    engine.update_tags(tmp_path / "music" / OLD, TAGS)
    engine.update_artwork(tmp_path / "music" / OLD, png())
    engine.update_tags(tmp_path / "music" / OTHER, {"title": "Other", "artist": "Band", "albumartist": "Band", "album": "Album", "tracknumber": "2"})
    (d / "01 Song.lrc").write_text("[00:01.00]la")
    app = create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config"))
    with TestClient(app) as c:
        c.post("/api/auth/setup", json={"username": "owner", "password": PASSWORD})
        wait_for_index(c, 2)
        c.music, c.config, c.engine = tmp_path / "music", tmp_path / "config", engine
        yield c


def new_file(c, tags=None, name="sample.flac"):
    f = c.config / f"new-{name}"
    shutil.copy2(FIXTURES_DIR / name, f)
    c.engine.update_tags(f, {"title": "Song (Remastered)", "artist": "Someone", "mood": "Loud", "replaygain_track_gain": "-9.00 dB"} if tags is None else tags)
    return f.read_bytes()


def upload(c, path=OLD, data=None, name="better.flac"):
    return c.put("/api/files/replacement", params={"path": path, "name": name}, content=new_file(c) if data is None else data)


def listing(c):
    return sorted(p.name for p in (c.music / A).iterdir())


def undo_last(c):
    return c.post(f"/api/activity/{c.get('/api/activity', params={'limit': 1}).json()[0]['id']}/undo").json()


def test_a_new_file_that_isnt_really_lossless_says_so(client, monkeypatch):
    from codetta.core.sourcecheck import Helper
    said = {"cliffs": [[55.0, 16000], [55.0, 16000]], "level": 10.0, "peak": 1.0, "crowd": 1.0}
    monkeypatch.setattr(Helper, "measure", lambda self, path, rate: said)
    assert "lossy" in upload(client).json()["warnings"]
    said["cliffs"] = [[8.0, 21000], [8.0, 21000]]
    assert "lossy" not in upload(client).json()["warnings"]


def test_a_better_copy_takes_its_place_with_everything_attached(client):
    c = client
    before, had = (c.music / OLD).read_bytes(), c.engine.load_metadata(c.music / OLD).tags
    pid = c.post("/api/playlists", json={"name": "Mix", "paths": [OTHER, OLD]}).json()["id"]
    c.post("/api/yours/star", json={"paths": [OLD]})
    c.put("/api/yours/rating", json={"path": OLD, "rating": 5})
    c.post("/api/played", json={"path": OLD})
    c.post("/api/people", json={"username": "sam", "password": "correct horse 2"})
    sam = TestClient(c.app)
    sam.post("/api/auth/login", json={"username": "sam", "password": "correct horse 2"})
    theirs = sam.post("/api/playlists", json={"name": "Sam's", "paths": [OLD]}).json()["id"]

    d = upload(c).json()
    assert d["was"]["quality"].startswith("MP3") and d["now"]["tier"] in ("lossless", "hires") and "lower" not in d["warnings"] and "title" not in d["warnings"]
    assert (c.music / OLD).read_bytes() == before and listing(c) == ["01 Song.lrc", "01 Song.mp3", "02 Other.flac"]  # nothing yet
    r = c.post("/api/files/replace", json={"path": OLD, "token": d["token"]}).json()
    new = f"{A}/01 Song.flac"
    assert r == {"path": new, "left": []} and listing(c) == ["01 Song.flac", "01 Song.lrc", "02 Other.flac"]
    meta = c.engine.load_metadata(c.music / new)
    want = {k: v if isinstance(v, list) else [v] for k, v in TAGS.items()}
    own = lambda tags: {k: v for k, v in tags.items() if not k.startswith(rf.OF_THE_SOUND)}  # noqa: E731
    assert meta.format == "flac" and own(meta.tags) == own(had) and own(want).items() <= meta.tags.items() and "mood" not in meta.tags
    assert meta.tags["replaygain_track_gain"] == ["-9.00 dB"]  # measured from the new sound: its own stays
    assert c.engine.read_artwork(c.music / new).data == png()
    # Playlists, the heart, the rating and the plays are still the song's, for everyone.
    wait_for_index(c, 2)
    assert [t["path"] for t in c.get("/api/yours", params={"view": "playlist", "id": pid}).json()["tracks"]] == [OTHER, new]
    assert [t["path"] for t in sam.get("/api/yours", params={"view": "playlist", "id": theirs}).json()["tracks"]] == [new]
    assert c.get("/api/yours/rating", params={"path": new}).json() == {"rating": 5} and c.get("/api/yours/starred", params={"paths": [new]}).json() == {"starred": [new]}
    assert [t["path"] for t in c.get("/api/yours", params={"view": "most"}).json()["tracks"]] == [new]
    # The old one waits in Recently deleted, byte for byte, and one Undo brings it back; Redo, the new one.
    assert c.get("/api/deleted").json()["files"] == 1 and not list((c.config / "replacing").glob("*"))
    good = (c.music / new).read_bytes()
    assert undo_last(c)["undone"] == 1 and (c.music / OLD).read_bytes() == before and listing(c) == ["01 Song.lrc", "01 Song.mp3", "02 Other.flac"]
    assert [t["path"] for t in c.get("/api/yours", params={"view": "playlist", "id": pid}).json()["tracks"]] == [OTHER, OLD]
    assert undo_last(c)["undone"] == 1 and (c.music / new).read_bytes() == good and not (c.music / OLD).exists()
    assert c.get("/api/yours/rating", params={"path": new}).json() == {"rating": 5}


def test_the_same_kind_of_file_keeps_its_name(client):
    c = client
    before = (c.music / OTHER).read_bytes()
    c.put("/api/yours/rating", json={"path": OTHER, "rating": 3})
    d = upload(c, OTHER, new_file(c, {"title": "Other", "label": "X"})).json()
    assert "same" in d["warnings"]  # the very same sound: worth saying
    assert c.post("/api/files/replace", json={"path": OTHER, "token": d["token"], "tags": "file"}).json()["path"] == OTHER
    assert c.engine.load_metadata(c.music / OTHER).tags == c.engine.load_metadata(c.config / "new-sample.flac").tags  # the new file's own, as asked
    assert c.get("/api/yours/rating", params={"path": OTHER}).json() == {"rating": 3}
    assert undo_last(c)["undone"] == 1 and (c.music / OTHER).read_bytes() == before
    assert c.get("/api/yours/rating", params={"path": OTHER}).json() == {"rating": 3}


def test_a_failure_halfway_leaves_the_old_file_where_it_was(client, monkeypatch):
    c = client
    from codetta.core import organize
    before, names = (c.music / OLD).read_bytes(), listing(c)
    real = organize._rename_no_replace

    def full(a, b):
        if ".codetta-replace-" in str(a):
            raise OSError(28, "No space left on device")
        return real(a, b)
    monkeypatch.setattr(organize, "_rename_no_replace", full)
    r = c.post("/api/files/replace", json={"path": OLD, "token": upload(c).json()["token"]})
    assert r.status_code == 500 and "Nothing was changed" in r.json()["detail"]
    assert (c.music / OLD).read_bytes() == before and listing(c) == names and c.get("/api/deleted").json()["files"] == 0
    monkeypatch.undo()
    # A file already has the name it would get: neither is touched.
    shutil.copy2(FIXTURES_DIR / "sample.flac", c.music / A / "01 Song.flac")
    taken = (c.music / A / "01 Song.flac").read_bytes()
    assert c.post("/api/files/replace", json={"path": OLD, "token": upload(c).json()["token"]}).status_code == 409
    assert (c.music / OLD).read_bytes() == before and (c.music / A / "01 Song.flac").read_bytes() == taken
    assert not [n for n in os.listdir(c.music / A) if n.startswith(".codetta")]


def test_what_it_turns_down(client):
    c = client
    before = (c.music / OLD).read_bytes()
    assert upload(c, data=b"this is not music at all" * 50).status_code == 422 and upload(c, name="notes.txt").status_code == 422
    assert upload(c, path=f"{A}/nope.mp3").status_code == 404 and upload(c, path=f"{A}/01 Song.lrc").status_code == 404
    assert upload(c, path="../../etc/passwd").status_code in (400, 404) and upload(c, path="@deleted/x.mp3").status_code == 422
    assert not list((c.config / "replacing").glob("*"))
    token = upload(c).json()["token"]
    go = lambda **kw: c.post("/api/files/replace", json={"path": OLD, "token": token, **kw}).status_code  # noqa: E731
    assert go(path=OTHER) == 410 and go(token="0" * 24) == 410 and go(token="../x") == 422  # for that song, and nothing else
    assert c.delete(f"/api/files/replacement/{token}").status_code == 200 and go() == 410 and not list((c.config / "replacing").glob("*"))
    assert (c.music / OLD).read_bytes() == before
    c.post("/api/people", json={"username": "sam", "password": "correct horse 2"})
    sam = TestClient(c.app)
    sam.post("/api/auth/login", json={"username": "sam", "password": "correct horse 2"})
    assert upload(sam_like(sam, c)).status_code == 403


def sam_like(sam, c):
    """A listener, with what ``upload`` needs from the fixture."""
    sam.config, sam.engine = c.config, c.engine
    return sam


def test_undo_when_the_old_file_is_gone_leaves_the_new_one(client):
    c = client
    c.post("/api/files/replace", json={"path": OLD, "token": upload(c).json()["token"]})
    assert c.get("/api/deleted").json()["files"] == 1
    shutil.rmtree(c.config / "deleted")
    assert undo_last(c)["undone"] == 0 and (c.music / A / "01 Song.flac").is_file()


def test_warnings():
    song = {"md5": None, "duration": 200.0, "title": "Song", "tier": "lossless", "kbps": 900}
    assert rf.warnings(song, {**song, "duration": 201.5, "title": "Song (2011 Remaster)", "tier": "hires"}) == []
    assert rf.warnings(song, {**song, "duration": 260.0, "title": "Another", "tier": "lossy", "kbps": 320}) == ["length", "title", "lower"]
    assert rf.warnings({**song, "tier": "lossy", "kbps": 320}, {**song, "tier": "lossy", "kbps": 192}) == ["lower"]
    assert rf.warnings({**song, "md5": "a"}, {**song, "md5": "a"}) == ["same"]


@pytest.mark.parametrize("ext", ["mp3", "m4a", "ogg", "opus", "wv", "flac"])
def test_tags_carry_over_to_every_format(tmp_path, ext):
    engine = MetadataEngine()
    old, new = tmp_path / "old.flac", tmp_path / f"new.{ext}"
    shutil.copy2(FIXTURES_DIR / "sample.flac", old)
    shutil.copy2(FIXTURES_DIR / f"sample.{ext}", new)
    engine.update_tags(old, {"title": "Song", "artist": ["A", "B"], "genre": ["Rock"], "musicbrainz_trackid": "11111111-1111-1111-1111-111111111111", "my_own_tag": "x"})
    engine.update_artwork(old, png())
    left = rf.carry_tags(engine, old, new)
    tags = engine.load_metadata(new).tags
    assert tags["title"] == ["Song"] and tags["artist"] == ["A", "B"] and tags["musicbrainz_trackid"] and engine.read_artwork(new).data == png()
    assert set(left) <= {"my_own_tag"} and ("my_own_tag" in left) == ("my_own_tag" not in tags)
