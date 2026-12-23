"""Check quality: lossless songs made from a lossy copy, told apart from real ones (core/spectrum.py, core/sourcecheck.py)."""

import shutil
import subprocess
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from codetta.core import spectrum
from codetta.core.engine import MetadataEngine
from codetta.core.health import HealthStore
from codetta.core.sourcecheck import Helper, SourceStore, judge, suspicious
from codetta.web.app import Settings, create_app

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def music(path, seconds=24):
    """Something like music: chords that change, a beat, and hiss all the way up."""
    rng, rate = np.random.default_rng(7), 44100
    t = np.arange(rate * seconds) / rate
    beat = np.exp(-((t * 2) % 1) * 9)
    out = np.empty((len(t), 2))
    for ch in (0, 1):
        tone = sum(np.sin(2 * np.pi * f * (1 + ch * 0.002) * t + ch) / (i + 2) for i, f in enumerate((110, 277, 660, 1510, 3300, 6100)))
        out[:, ch] = 0.12 * tone * (1.2 + np.sin(t * (1.1 + ch))) + 0.10 * beat * rng.standard_normal(len(t)) + 0.012 * rng.standard_normal(len(t))
    raw = (np.clip(out, -1, 1) * 32000).astype("<i2").tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", "44100", "-ac", "2", "-i", "-", str(path)], input=raw, check=True)
    return path


def remade(src, dest, ext, *options):
    lossy = dest.with_suffix(ext)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), *options, str(lossy)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(lossy), "-sample_fmt", "s16", str(dest)], check=True)
    lossy.unlink()
    return dest


def test_the_transform_is_aacs_own():
    x = np.random.default_rng(1).standard_normal((3, 2048)).astype("f4")
    n, k = np.arange(2048), np.arange(1024)
    slow = x @ np.cos(np.pi / 1024 * (n[:, None] + 0.5 + 512) * (k[None] + 0.5))
    assert np.allclose(spectrum.mdct(x), slow, atol=1e-2)


@needs_ffmpeg
def test_a_real_one_and_copies_of_lossy_ones_are_told_apart(tmp_path):
    real = music(tmp_path / "real.flac")
    helper = Helper()
    says = lambda f: judge(helper.measure(f, 44100))  # noqa: E731
    assert says(real) == {"verdict": "clean"}
    mp3 = says(remade(real, tmp_path / "mp3.flac", ".mp3", "-b:a", "128k"))
    assert mp3["verdict"] == "likely" and mp3["why"] == "cliff" and 15.5 < mp3["at"] < 17.5
    assert says(remade(real, tmp_path / "aac.flac", ".m4a", "-c:a", "aac", "-b:a", "192k"))["verdict"] == "likely"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(real), "-t", "4", str(tmp_path / "short.flac")], check=True)
    assert says(tmp_path / "short.flac") == {"verdict": "unsure", "why": "short"}
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc", "-t", "20", str(tmp_path / "silent.flac")], check=True)
    assert says(tmp_path / "silent.flac") == {"verdict": "unsure", "why": "quiet"}
    assert helper.picture(real, 44100, "x")[8:12] == b"WEBP"


def test_one_likely_song_counts_but_maybes_only_together():
    assert suspicious(["clean", "likely", "clean"])
    assert not suspicious(["maybe", "maybe", "clean"]) and not suspicious(["unsure"]) and not suspicious([])
    assert suspicious(["maybe", "maybe", "maybe", "clean", "unsure"])


def test_what_you_said_is_fine_holds_for_that_sound_only():
    store = SourceStore(None)
    odd = {"cliffs": [[50, 16000], [50, 16000]], "level": 10, "peak": 1, "crowd": 1}
    store.record("a.flac", "md5:1", odd)
    store.set_fine([("a.flac", "md5:1")], True)
    store.record("a.flac", "md5:1", odd)
    assert store.get("a.flac", "md5:1") == (odd, True)
    assert store.get("moved/a.flac", "md5:1") == (odd, True)  # the same sound under another name
    store.record("a.flac", "md5:2", odd)  # another file took its place
    assert store.get("a.flac", "md5:2") == (odd, False)


def test_the_whole_library_check_waits_to_be_asked(tmp_path):
    file = tmp_path / "health.json"
    file.write_text('{"enabled": true, "disabled": ["small_cover"], "ignored": []}')  # from before there was one
    store = HealthStore(file)
    assert store.disabled == {"small_cover", "lossy_source"} == HealthStore(tmp_path / "none.json").disabled | {"small_cover"}
    store.disabled.discard("lossy_source")
    store.save()
    assert HealthStore(file).disabled == {"small_cover"}


@needs_ffmpeg
def test_through_the_api_and_library_health(tmp_path):
    album = tmp_path / "music" / "Band" / "Record"
    album.mkdir(parents=True)
    real = music(album / "01.flac")
    remade(real, album / "02.flac", ".mp3", "-b:a", "128k")
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(real), "-b:a", "192k", str(album / "03.mp3")], check=True)
    engine = MetadataEngine()
    for n, name in ((1, "01.flac"), (2, "02.flac"), (3, "03.mp3")):
        engine.update_tags(album / name, {"title": f"Song {n}", "album": "Record", "albumartist": "Band", "tracknumber": str(n)})
    with TestClient(create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config", auth=False))) as c:
        for _ in range(200):
            if c.get("/api/library-health").json().get("indexing") is False:
                break
            time.sleep(0.05)
        checker = c.app.state.source_checker
        assert checker.step() is None  # off until switched on
        songs = c.post("/api/quality/songs", json={"folder": "Band"}).json()["songs"]
        assert [(s["title"], s["lossless"], s["result"]) for s in songs] == [("Song 1", True, None), ("Song 2", True, None), ("Song 3", False, None)]
        odd = "Band/Record/02.flac"
        assert c.post("/api/quality/check", json={"path": odd}).json()["result"]["verdict"] == "likely"
        assert c.post("/api/quality/check", json={"path": "Band/Record/03.mp3"}).json()["result"] is None
        pic = c.get("/api/quality/picture", params={"path": odd})
        assert pic.status_code == 200 and pic.headers["content-type"] == "image/webp"
        assert c.post("/api/quality/check", json={"path": "../config/health.json"}).status_code in (400, 404, 422)
        assert c.post("/api/quality/fine", json={"path": "Band/Record/01.flac"}).status_code == 409  # not checked yet

        # Its tags change, its sound doesn't: still known.
        engine.update_tags(tmp_path / "music" / odd, {"title": "Song Two"})
        assert c.post("/api/quality/songs", json={"paths": [odd]}).json()["songs"][0]["result"]["verdict"] == "likely"

        found = lambda: [i for i in c.get("/api/library-health").json()["issues"] if i["check"] == "lossy_source"]  # noqa: E731
        assert found() == []
        c.put("/api/library-health/settings", json={"disabled": []})
        while checker.step() is not None:
            pass
        assert [(i["album"], i["message"]) for i in found()] == [("Record", "1 song looks made from a lossy copy")]
        assert c.post("/api/quality/fine", json={"path": odd}).json()["fine"] is True
        assert found() == []
