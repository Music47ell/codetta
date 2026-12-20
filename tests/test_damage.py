"""Damaged audio (Library health): songs played through once, found cut short or with a broken spot."""

import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from codetta.core.damage import DamageChecker, DamageStore, check
from codetta.core.engine import MetadataEngine
from codetta.web.app import Settings, create_app

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def tone(path, seconds=10):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-ac", "2", "-ar", "44100", str(path)], check=True)
    return path


def damaged_copies(tmp_path, ext):
    good = tone(tmp_path / f"good.{ext}")
    data = good.read_bytes()
    cut = tmp_path / f"cut.{ext}"
    cut.write_bytes(data[: len(data) // 2])  # a download that stopped half-way
    broken = tmp_path / f"broken.{ext}"
    mid = len(data) // 2
    broken.write_bytes(data[:mid] + bytes(range(256)) * 40 + data[mid + 10240:])  # garbage in the middle
    return good, cut, broken


def test_whole_cut_short_and_broken_are_told_apart(tmp_path):
    good, cut, broken = damaged_copies(tmp_path, "flac")
    length = MetadataEngine().load_metadata(good).duration
    assert check(good, length) is None
    kind, detail = check(cut, length)  # the file still says ten seconds; the sound stops at about five
    assert kind == "ends" and detail.endswith("of 0:10")
    assert check(broken, length)[0] in ("glitch", "ends")
    assert check(good, None) is None  # no length known: only the decoder's word counts


def test_each_song_is_checked_once_until_it_changes(tmp_path):
    good, cut, _ = damaged_copies(tmp_path, "flac")
    store = DamageStore(tmp_path / "damage.sqlite3")
    songs = [(p.name, p.stat().st_size, p.stat().st_mtime_ns, 10.0) for p in (good, cut)]
    checker = DamageChecker(store, lambda: songs, lambda rel: tmp_path / rel, lambda: True)
    assert checker.step() is not None and checker.step() is not None and checker.step() is None  # two songs, then nothing
    assert [(p, k) for p, k, _ in store.damaged()] == [("cut.flac", "ends")]
    songs[1] = ("cut.flac", songs[1][1] + 1, songs[1][2] + 1, 10.0)  # replaced: checked again
    assert [s[0] for s in checker.due()] == ["cut.flac"]
    songs.pop()  # gone from the library: forgotten
    checker.due()
    assert store.damaged() == []
    off = DamageChecker(store, lambda: songs, lambda rel: tmp_path / rel, lambda: False)
    assert off.step() is None  # Library health off (or this check): nothing runs


def test_library_health_lists_the_album(tmp_path):
    music = tmp_path / "music"
    album = music / "Band" / "Record"
    album.mkdir(parents=True)
    good, cut, _ = damaged_copies(tmp_path, "flac")
    engine = MetadataEngine()
    for n, src in ((1, good), (2, cut)):
        dest = album / f"0{n}.flac"
        shutil.copy2(src, dest)
        engine.update_tags(dest, {"title": f"Song {n}", "album": "Record", "albumartist": "Band", "tracknumber": str(n)})
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config", auth=False))) as c:
        for _ in range(200):
            if c.get("/api/library-health").json().get("indexing") is False:
                break
            time.sleep(0.05)
        checker = c.app.state.damage_checker
        while checker.step() is not None:
            pass
        issues = [i for i in c.get("/api/library-health").json()["issues"] if i["check"] == "damaged_audio"]
        assert len(issues) == 1 and issues[0]["album"] == "Record" and issues[0]["message"] == "1 song with damaged audio"
        assert issues[0]["detail"][0].startswith("Song 2: ends early, at 0:0") and "slskd" in issues[0]["actions"]


def test_a_padding_quirk_at_the_very_end_isnt_damage(tmp_path, monkeypatch):
    """Some FLAC encoders pad the last frame, and ffmpeg says "overread" there: the song plays to its end."""
    import codetta.core.damage as damage

    class Done:
        returncode = 0
        stderr = "[flac @ 0x1] overread: 1\n[aist#0:0/flac @ 0x2] [dec:flac @ 0x3] Decoding error: Invalid data found when processing input\nsize=N/A time=00:02:14.06 bitrate=N/A\n"
    monkeypatch.setattr(damage.subprocess, "run", lambda *a, **k: Done())
    assert check(tmp_path / "x.flac", 134.14) is None
    Done.stderr = Done.stderr.replace("time=00:02:14.06", "time=00:01:10.00")  # stopped half-way: that's damage
    assert check(tmp_path / "x.flac", 134.14)[0] == "ends"
    Done.stderr = "[flac @ 0x1] invalid sync code\n[flac @ 0x1] decode_frame() failed\nsize=N/A time=00:02:14.06 bitrate=N/A\n"
    assert check(tmp_path / "x.flac", 134.14) == ("glitch", "[flac] invalid sync code")


def test_a_better_judge_checks_every_song_again(tmp_path):
    import sqlite3

    import codetta.core.damage as damage
    store = DamageStore(tmp_path / "d.sqlite3")
    store.record("a.flac", 1, 1, ("glitch", "x"))
    db = sqlite3.connect(tmp_path / "d.sqlite3")
    db.execute(f"PRAGMA user_version={damage.DETECTOR - 1}")
    db.commit()
    db.close()
    assert DamageStore(tmp_path / "d.sqlite3").damaged() == []
