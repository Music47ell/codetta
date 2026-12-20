"""``codetta tag``: tag editing, presets and Organize in the terminal, on the app's own core."""

import json
import shutil

import pytest

from codetta.cli.run import main as codetta
from codetta.core.engine import MetadataEngine
from tests.conftest import FIXTURES_DIR


@pytest.fixture
def lib(tmp_path, monkeypatch):
    music = tmp_path / "music"
    album = music / "Downloads" / "some album"
    album.mkdir(parents=True)
    engine = MetadataEngine()
    for n in (1, 2, 10):  # "10" after "2": natural name order
        f = album / f"{n:02d} song.flac" if n < 10 else album / "10 song.flac"
        shutil.copy2(FIXTURES_DIR / "sample.flac", f)
        engine.update_tags(f, {"title": f"Song {n}", "artist": "Band", "albumartist": "Band", "album": "Record",
                               "tracknumber": str(n), "date": "2024", "genre": "Rock"})
    monkeypatch.setenv("CODETTA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CODETTA_MUSIC_DIR", str(music))
    monkeypatch.chdir(music)
    return music, album, engine


def test_show_as_json(lib, capsys):
    music, album, _ = lib
    assert codetta(["tag", "show", "Downloads", "--json", "--keys", "title,genre"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [t["tags"]["title"] for t in out] == [["Song 1"], ["Song 2"], ["Song 10"]]  # folders: every song inside
    assert all(set(t["tags"]) == {"title", "genre"} for t in out)


def test_set_remove_and_undo(lib, capsys):
    music, album, engine = lib
    first = album / "01 song.flac"
    assert codetta(["tag", "set", "Downloads/some album", "-s", "genre=Art Rock; Alternative", "-r", "date", "--dry-run"]) == 0
    assert engine.load_metadata(first).tags["genre"] == ["Rock"]  # a dry run changes nothing
    assert codetta(["tag", "set", "Downloads/some album", "-s", "genre=Art Rock; Alternative", "-r", "date"]) == 0
    tags = engine.load_metadata(first).tags
    assert tags["genre"] == ["Art Rock", "Alternative"] and "date" not in tags  # ";" separates values, like the editor
    assert codetta(["tag", "undo"]) == 0
    tags = engine.load_metadata(first).tags
    assert tags["genre"] == ["Rock"] and tags["date"] == ["2024"]
    assert "Nothing to undo" in (capsys.readouterr(), codetta(["tag", "undo"]), capsys.readouterr().out)[2]


def test_presets_from_the_config_folder(lib, capsys):
    music, album, engine = lib
    assert codetta(["tag", "preset", "list"]) == 0
    assert "Explicit" in capsys.readouterr().out  # the app's own presets, installed the first time
    assert codetta(["tag", "preset", "apply", "Explicit", "Downloads"]) == 0
    assert engine.load_metadata(album / "02 song.flac").tags["itunesadvisory"] == ["1"]
    assert codetta(["tag", "undo"]) == 0
    assert "itunesadvisory" not in engine.load_metadata(album / "02 song.flac").tags


def test_organize_shows_then_moves_and_undo_brings_them_back(lib, capsys):
    music, album, _ = lib
    picard = "$if2(%albumartist%,%artist%)/%album% \\(%date%\\)/$num(%tracknumber%,2) %title%"
    assert codetta(["tag", "organize", "Downloads", "--pattern", picard]) == 0
    assert "Band/Record (2024)/10 Song 10.flac" in capsys.readouterr().out
    assert (album / "10 song.flac").is_file()  # without --apply nothing moves
    assert codetta(["tag", "organize", "Downloads", "--pattern", picard, "--apply"]) == 0
    assert (music / "Band" / "Record (2024)" / "01 Song 1.flac").is_file() and not (album / "01 song.flac").exists()
    assert codetta(["tag", "undo"]) == 0
    assert (album / "01 song.flac").is_file()


def test_mistakes_say_what_to_do(lib, tmp_path):
    with pytest.raises(SystemExit, match="nothing at"):
        codetta(["tag", "show", "nope.flac"])
    with pytest.raises(SystemExit, match="KEY=VALUE"):
        codetta(["tag", "set", "Downloads", "-s", "genre"])
    outside = tmp_path / "elsewhere.flac"
    shutil.copy2(FIXTURES_DIR / "sample.flac", outside)
    with pytest.raises(SystemExit, match="isn't in your music folder"):
        codetta(["tag", "organize", str(outside)])
