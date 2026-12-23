"""Settings folders written by real older releases, opened with this one.

``fixtures/old-settings/<version>.zip`` is the config folder that release left behind after being used:
an account, connections, presets, edits in Activity, and (once they existed) a listener, favourites,
plays, playlists, mixes and an app password. The people and music in them are made up. Never remake
one with newer code: what they're worth is that the old release wrote them.
"""

import json
import sqlite3
import zipfile

import pytest
from fastapi.testclient import TestClient

from codetta.core import configversion
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR

OLD = FIXTURES_DIR / "old-settings"
OWNER = {"username": "gav", "password": "correct horse battery 42"}
LISTENER = {"username": "sam", "password": "another long pass 77"}


def _listening(folder):
    db = sqlite3.connect(folder / "listening.sqlite3")
    try:
        return (db.execute("SELECT kind, key, starred, rating, plays FROM marks ORDER BY kind, key").fetchall(),
                db.execute("SELECT id, name FROM playlists ORDER BY id").fetchall(),
                db.execute("SELECT playlist, pos, path FROM playlist_entries ORDER BY playlist, pos").fetchall())
    finally:
        db.close()


@pytest.fixture
def old(tmp_path):
    def _open(version):
        music, config = tmp_path / "music", tmp_path / "config"
        music.mkdir()
        config.mkdir()
        with zipfile.ZipFile(OLD / f"{version}.zip") as z:
            z.extractall(config)
        return config, Settings(music_dir=music, config_dir=config)
    return _open


@pytest.mark.parametrize("version", sorted(p.stem for p in OLD.glob("*.zip")))
def test_an_older_releases_settings_open_with_nothing_lost(old, version):
    config, settings = old(version)
    logged = {json.loads(line)["id"] for line in (config / "activity.jsonl").read_text().splitlines()}
    assert logged
    homes = [f for f in (config, *(config / "people").glob("*")) if (f / "listening.sqlite3").exists()]
    before = {home: _listening(home) for home in homes}
    assert all(marks and playlists and entries for marks, playlists, entries in before.values())

    with TestClient(create_app(settings)) as c:
        assert c.post("/api/auth/login", json=OWNER).status_code == 200
        assert configversion.read_version(config) == configversion.CURRENT
        assert "My Vinyl" in {p["name"] for p in c.get("/api/presets").json()}
        assert c.get("/api/organize/settings").json()["pattern"] == "{albumartist}/{album}/{track} - {title}"
        assert next(x for x in c.get("/api/connections").json()["connections"] if x["id"] == "musicbrainz")["enabled"]
        assert logged <= {json.loads(line)["id"] for line in (config / "activity.jsonl").read_text().splitlines()}
        assert c.get("/api/activity/page").json()["all"] == len(logged)
        assert c.get("/api/yours").status_code == 200
    if (config / "people.json").exists():
        with TestClient(create_app(settings)) as c:
            assert c.post("/api/auth/login", json=LISTENER).status_code == 200
            assert c.get("/api/yours").status_code == 200
    assert {home: _listening(home) for home in homes} == before
