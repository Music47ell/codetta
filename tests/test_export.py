"""Export the library's tags as CSV or JSON (beets' ``export``), read from the search index."""

import csv
import io
import json
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from codetta.core import export
from codetta.core.engine import MetadataEngine
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR


@pytest.fixture
def client(tmp_path):
    music = tmp_path / "music"
    e = MetadataEngine()
    for folder, name, src, tags in [
        ("Björk/Post", "01.flac", "sample.flac", {"title": "Army of Me", "artist": "Björk", "genre": ["Pop", "Electronic"],
                                                 "lyrics": "a\nlong\ntext"}),
        ("Björk/Post", "02.mp3", "sample.mp3", {"title": "=HYPERLINK(\"http://x\")", "artist": "Björk"}),
        ("Other/Album", "01.m4a", "sample.m4a", {"title": "Elsewhere", "artist": "Someone"}),
    ]:
        (music / folder).mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURES_DIR / src, music / folder / name)
        e.update_tags(music / folder / name, tags)
    (music / ".codetta-inbox").mkdir()
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config", auth=False))) as c:
        for _ in range(200):
            if c.app.state.index.status().ready:
                break
            time.sleep(0.05)
        yield c


def rows(res):
    assert res.text.startswith("﻿")
    return list(csv.DictReader(io.StringIO(res.text[1:])))


def test_csv_has_every_song_and_tag(client):
    res = client.get("/api/export", params={"format": "csv"})
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/csv")
    assert "attachment" in res.headers["content-disposition"] and ".csv" in res.headers["content-disposition"]
    got = rows(res)
    assert [r["path"] for r in got] == ["Björk/Post/01.flac", "Björk/Post/02.mp3", "Other/Album/01.m4a"]
    army = got[0]
    assert army["title"] == "Army of Me" and army["genre"] == "Pop; Electronic" and army["format"] == "flac"
    assert float(army["duration"]) > 0
    assert "lyrics" not in army  # not kept in the search index
    header = list(got[0])
    assert header[:2] == ["path", "format"] and header.index("title") < header.index("artist") < header.index("genre")


def test_csv_never_hands_a_spreadsheet_a_formula(client):
    got = rows(client.get("/api/export", params={"format": "csv"}))
    assert got[1]["title"] == "'=HYPERLINK(\"http://x\")"
    for bad in ("=1+1", "+1", "-1", "@SUM(A1)", "\tx"):
        assert export._cell(bad) == "'" + bad
    assert export._cell("Fine - really") == "Fine - really"


def test_json_has_every_value(client):
    res = client.get("/api/export", params={"format": "json"})
    songs = json.loads(res.text)
    assert len(songs) == 3
    army = songs[0]
    assert army["path"] == "Björk/Post/01.flac" and army["tags"]["genre"] == ["Pop", "Electronic"]
    assert songs[1]["tags"]["title"] == ["=HYPERLINK(\"http://x\")"]  # JSON isn't a spreadsheet: as it is


def test_one_folder_and_bad_folders(client):
    got = rows(client.get("/api/export", params={"folder": "Björk"}))
    assert [r["path"] for r in got] == ["Björk/Post/01.flac", "Björk/Post/02.mp3"]
    assert "Bj" in client.get("/api/export", params={"folder": "Björk"}).headers["content-disposition"]
    assert client.get("/api/export", params={"folder": "Nope"}).status_code == 404
    assert client.get("/api/export", params={"folder": "../etc"}).status_code == 400
    assert client.get("/api/export", params={"format": "xml"}).status_code == 422


def test_export_is_private(tmp_path):
    music = tmp_path / "music"
    music.mkdir()
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config"))) as c:
        assert c.get("/api/export").status_code == 401
