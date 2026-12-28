"""Songs a browser can't play, as FLAC copies (core/playable.py)."""

import os
import shutil
import threading
import time

import pytest
from fastapi.testclient import TestClient
from mutagen.flac import FLAC

from codetta.core.playable import ConvertError, PlayableCopies
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg isn't installed")


def write_copy(cmd):
    with open(cmd[-1], "wb") as f:
        f.write(b"fLaC" + b"x" * 96)
    return True


def songs(folder, n):
    out = []
    for i in range(n):
        out.append(folder / f"{i}.dsf")
        out[-1].write_bytes(b"song")
    return out


@pytest.fixture
def client(tmp_path):
    (tmp_path / "music").mkdir()
    for f in FIXTURES_DIR.glob("sample.*"):
        shutil.copy2(f, tmp_path / "music")
    with TestClient(create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config", auth=False))) as c:
        c.music, c.copies = tmp_path / "music", tmp_path / "config" / "converted"
        yield c


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["dsf", "dff", "wma", "wv", "tta", "ape", "mpc", "mp2", "aiff", "ogg", "opus", "oga", "m4a"])
def test_a_song_comes_as_flac_and_the_file_stays_as_it_was(client, kind):
    song = client.music / f"sample.{kind}"
    before = song.read_bytes(), song.stat().st_mtime_ns
    ask = {"path": song.name, "as": "flac"}
    res = client.get("/api/stream", params=ask)
    assert res.status_code == 200 and res.headers["content-type"] == "audio/flac" and res.headers["accept-ranges"] == "bytes"
    (copy,) = client.copies.iterdir()
    info = FLAC(copy).info
    assert info.total_samples > 0  # its length is known, so it can be skipped through
    if kind in ("dsf", "dff"):
        assert (info.sample_rate, info.bits_per_sample) == (88200, 24)
    part = client.get("/api/stream", params=ask, headers={"Range": "bytes=4-19"})
    assert part.status_code == 206 and part.content == res.content[4:20]
    assert (song.read_bytes(), song.stat().st_mtime_ns) == before
    assert client.get("/api/stream", params={"path": song.name}).content[:4] != b"fLaC" or kind == "oga"


def test_what_cant_be_converted_says_so(client):
    (client.music / "broken.dsf").write_bytes(b"not a song")
    assert client.get("/api/stream", params={"path": "broken.dsf", "as": "flac"}).status_code == 415
    assert not client.copies.exists() or not list(client.copies.iterdir())
    assert client.get("/api/stream", params={"path": "sample.dsf", "as": "exe"}).status_code == 422
    assert client.get("/api/stream", params={"path": "../sample.dsf", "as": "flac"}).status_code in (400, 404)
    with pytest.raises(ConvertError):
        PlayableCopies(None, client.copies).get(client.music / "sample.dsf")


def test_a_song_is_converted_once_and_again_when_it_changes(tmp_path):
    made = []

    def slow(cmd):
        made.append(cmd)
        time.sleep(0.2)
        return write_copy(cmd)
    copies = PlayableCopies("ffmpeg", tmp_path / "c", run=slow)
    song, = songs(tmp_path, 1)
    got = []
    threads = [threading.Thread(target=lambda: got.append(copies.get(song))) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(made) == 1 and len(set(got)) == 1 and len(got) == 5
    assert "file" in made[0][made[0].index("-protocol_whitelist") + 1]
    song.write_bytes(b"another song")
    assert copies.get(song) != got[0] and len(made) == 2


def test_the_copies_not_played_for_longest_go_first(tmp_path):
    copies = PlayableCopies("ffmpeg", tmp_path / "c", max_bytes=250, run=write_copy)
    one, two, three = songs(tmp_path, 3)
    a, b = copies.get(one), copies.get(two)
    os.utime(a, (1, 1))
    os.utime(b, (2, 2))
    copies.get(one)  # played again
    c = copies.get(three)
    assert a.exists() and c.exists() and not b.exists()


def test_a_copy_left_half_made_is_cleared(tmp_path):
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "x.part").write_bytes(b"half")
    PlayableCopies("ffmpeg", tmp_path / "c")
    assert not list((tmp_path / "c").iterdir())
