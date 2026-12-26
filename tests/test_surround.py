"""Dolby Atmos and surround: read from the file itself, told on the badge, found in Search, and never called a
copy of the stereo mix."""

import shutil
import time

import pytest
from fastapi.testclient import TestClient

from codetta.core import surround
from codetta.core.engine import MetadataEngine
from codetta.core.health import _same_song_twice, duplicate_albums
from codetta.core.quality import album_quality, quality
from codetta.core.replacing import compare
from codetta.core.surround import Sound, look, read_dec3
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR

PLAIN = FIXTURES_DIR / "surround.m4a"  # Dolby Digital Plus 5.1, no Atmos


def as_atmos(src, dst):
    """A copy whose header says Atmos: the flag goes at the end of ``dec3``, and every box around it grows by two."""
    data = bytearray(src.read_bytes())
    at = data.find(b"dec3") - 4
    end = at + int.from_bytes(data[at:at + 4])
    assert data.find(b"moov") > data.find(b"mdat")  # the sound comes first, so its place doesn't move
    for name in (b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stsd", b"ec-3", b"dec3"):
        i = data.find(name, data.find(b"moov")) - 4
        data[i:i + 4] = (int.from_bytes(data[i:i + 4]) + 2).to_bytes(4)
    data[end:end] = b"\x01\x10"
    dst.write_bytes(data)
    return dst


class Writer:
    def __init__(self):
        self.bits = ""

    def put(self, *fields):
        for value, n in fields:
            self.bits += f"{value:0{n}b}"
        return self

    def bytes(self, size=96):
        return int(self.bits.ljust(size * 8, "0"), 2).to_bytes(size)


def frame(atmos=True, acmod=7, extras=False, kind=0):
    """The start of a Dolby Digital Plus frame, with every optional part there (``extras``) or none."""
    w = Writer().put((0x0B77, 16), (kind, 2), (0, 3), (47, 11), (0, 2), (3, 2), (acmod, 3), (1, 1), (16, 5), (27, 5))
    w.put((1, 1), (9, 8)) if extras else w.put((0, 1))
    if kind == 1:
        w.put((1, 1), (0xFFFF, 16)) if extras else w.put((0, 1))
    if extras:
        w.put((1, 1))
        if acmod > 2:
            w.put((3, 2), *([(63, 6)] if acmod & 1 else []))
        if acmod & 4:
            w.put((63, 6))
        w.put((1, 1), (31, 5))
        if kind == 0:
            w.put((1, 1), (63, 6), (1, 1), (63, 6), (3, 2), (1, 5), (0xFFFFFF, 24))
            if acmod < 2:
                w.put((1, 1), (0x3FFF, 14))
            w.put((1, 1), *[(1, 1), (31, 5)] * 6)
        w.put((1, 1), (31, 5), *([(15, 4)] if acmod == 2 else []), *([(3, 2)] if acmod >= 6 else []), (1, 1), (255, 8), (1, 1))
    else:
        w.put((0, 1), (0, 1))
    if atmos is None:
        return w.put((0, 1)).bytes()
    return w.put((1, 1), (1, 6), (1 if atmos else 0, 8), (16 if atmos else 0, 8)).bytes()


def test_the_header_says_channels_and_atmos():
    assert read_dec3(bytes.fromhex("1800200f000110")) == Sound(6, True, 768)  # as real Atmos music has it
    assert read_dec3(bytes.fromhex("1800200f00")) == Sound(6, False, 768)
    assert read_dec3(bytes.fromhex("1800200f000000")).atmos is False
    # 5.1 and one more pair at the back (Lrs/Rrs) in a second stream: 7.1
    assert read_dec3(int("1100000000000" "000" "00" "10000" "0" "0" "000" "111" "1" "000" "0001" "000000010" "00000000", 2).to_bytes(7)).channels == 8


@pytest.mark.parametrize("acmod", [1, 2, 7])
@pytest.mark.parametrize("extras", [False, True])
@pytest.mark.parametrize("kind", [0, 1])
def test_the_sound_itself_says_atmos(acmod, extras, kind):
    assert surround.frame_says(frame(True, acmod, extras, kind)) is True
    assert surround.frame_says(frame(False, acmod, extras, kind)) is False
    assert surround.frame_says(frame(None, acmod, extras, kind)) is False


def test_a_file_is_atmos_only_when_it_says_so(tmp_path):
    assert look(PLAIN) == Sound(6, False, 192)
    assert look(as_atmos(PLAIN, tmp_path / "a.m4a")) == Sound(6, True, 192)
    # The header lost the flag (a program copied the sound over), but the sound still has it.
    data = bytearray(PLAIN.read_bytes())
    start = data.find(b"\x0b\x77", data.find(b"mdat"))
    head = frame(True)
    data[start:start + len(head)] = head
    (tmp_path / "b.m4a").write_bytes(data)
    assert look(tmp_path / "b.m4a").atmos is True


def test_broken_files_never_raise(tmp_path):
    whole = as_atmos(PLAIN, tmp_path / "a.m4a").read_bytes()
    bad = tmp_path / "bad.m4a"
    for n in range(0, len(whole), 97):
        bad.write_bytes(whole[:n])
        look(bad)
    moov = whole.find(b"moov")
    for i in range(moov, len(whole), 5):  # one wrong byte at a time through the header
        bad.write_bytes(whole[:i] + b"\xff" + whole[i + 1:])
        look(bad)
    assert look(tmp_path / "gone.m4a") == Sound()
    assert look(FIXTURES_DIR / "sample.flac") == Sound()


def test_writing_tags_keeps_the_sound(tmp_path):
    song = as_atmos(PLAIN, tmp_path / "a.m4a")
    engine = MetadataEngine()
    meta = engine.load_metadata(song)
    assert (meta.codec, meta.channels, meta.atmos, meta.bitrate, meta.tags["title"]) == ("ec-3", 6, True, 192_000, ["Test Track"])
    engine.update_tags(song, {"title": "Another"})
    after = engine.load_metadata(song)
    assert after.atmos and after.tags["title"] == ["Another"]
    assert engine.load_metadata(FIXTURES_DIR / "sample.m4a").atmos is False


ATMOS = {"format": "m4a", "codec": "ec-3", "channels": 6, "atmos": True, "bitrate": 768_000, "sample_rate": 48000}
DD = {**ATMOS, "atmos": None, "bitrate": 640_000}
FLAC = {"format": "flac", "bits": 16, "sample_rate": 44100, "channels": 2}
FLAC51 = {**FLAC, "bits": 24, "channels": 6}


def test_badges():
    assert quality(ATMOS)["sound"] == "Dolby Atmos" and quality(ATMOS)["detail"] == "Dolby Digital Plus · 768 kbps · 48 kHz · Dolby Atmos"
    assert quality(DD)["sound"] == "5.1" and quality(DD)["label"] == "Dolby Digital Plus 640"  # it used to say AAC
    assert (quality(FLAC51)["label"], quality(FLAC51)["sound"]) == ("Hi-Res", "5.1")
    assert quality(FLAC)["sound"] == "" and "·  " not in quality(FLAC)["detail"]
    assert album_quality([quality(ATMOS)] * 2)["sound"] == "Dolby Atmos"
    some = album_quality([quality(ATMOS), quality(FLAC)])
    assert some["sound"] == "" and some["mixed"] and "Atmos" not in some["detail"]


def test_another_mix_is_neither_better_nor_a_copy():
    assert compare([ATMOS], [FLAC]) == {"old": "Dolby Atmos", "new": "FLAC", "verdict": "other"}
    assert compare([FLAC], [FLAC51]) == {"old": "FLAC", "new": "Hi-Res FLAC 5.1", "verdict": "other"}
    assert compare([{**ATMOS, "bitrate": 448_000}], [ATMOS])["verdict"] == "better"

    class One:
        disc_of = staticmethod(lambda p, t: 1)

    song = lambda t: {**t, "tags": {"title": ["Same"], "artist": ["A"]}, "duration": 100}  # noqa: E731
    assert _same_song_twice(One, [("a.flac", song(FLAC)), ("b.m4a", song(ATMOS))]) == ([], [])
    assert _same_song_twice(One, [("a.flac", song(FLAC)), ("b.mp3", song({"format": "mp3", "channels": 2}))])[0] == [["a.flac", "b.mp3"]]


def test_through_the_app(tmp_path):
    music = tmp_path / "music"
    engine = MetadataEngine()
    for folder, make in (("Album (Atmos)", lambda p: as_atmos(PLAIN, p)), ("Album", lambda p: shutil.copy2(PLAIN, p)), ("Other", None)):
        (music / "Artist" / folder).mkdir(parents=True)
        for n in (1, 2):
            p = music / "Artist" / folder / (f"0{n}.m4a" if make else f"0{n}.flac")
            make(p) if make else shutil.copy2(FIXTURES_DIR / "sample.flac", p)
            engine.update_tags(p, {"title": f"Song {n}", "artist": "Artist", "albumartist": "Artist", "tracknumber": str(n),
                                   "album": folder})
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config", auth=False))) as c:
        for _ in range(200):
            albums = {a["name"]: a for a in c.get("/api/yours", params={"view": "albums"}).json()["albums"]}
            if len(albums) == 3:
                break
            time.sleep(0.05)
        found = lambda q: sorted(t["path"] for t in c.get("/api/search", params={"q": q}).json()["tracks"])  # noqa: E731
        atmos = ["Artist/Album (Atmos)/01.m4a", "Artist/Album (Atmos)/02.m4a"]
        both = sorted([*atmos, "Artist/Album/01.m4a", "Artist/Album/02.m4a"])
        assert found("sound: atmos") == found("sound: dolby atmos") == atmos
        assert found("sound: 5.1") == found("sound: surround") == both
        page = c.get("/api/yours", params={"view": "album", "album": albums["Album (Atmos)"]["id"]}).json()
        assert page["album"]["quality"]["sound"] == "Dolby Atmos" and page["tracks"][0]["atmos"] is True
        info = c.get("/api/files/info", params={"path": atmos[0]}).json()
        assert (info["codec"], info["channels"], info["atmos"]) == ("Dolby Digital Plus", 6, True)
    from codetta.core import smartplaylists as smart
    song = type("S", (), {"track": ATMOS, "path": "a.m4a", "size": 1})()
    assert smart.value(song, "atmos", None) is True and smart.value(song, "channels", None) == 6


def test_an_atmos_album_isnt_a_duplicate_of_the_stereo_one():
    from codetta.core.health import Album

    def album(folder, track):
        a = Album(folder)
        a.tracks = [(f"{folder}/{n}", {**track, "tags": {"album": ["X"], "albumartist": ["A"], "title": [f"{n}"]}, "duration": 100 + n}) for n in range(4)]
        return a
    assert duplicate_albums({"a": album("a", FLAC), "b": album("b", ATMOS)}) == []
    assert len(duplicate_albums({"a": album("a", FLAC), "b": album("b", FLAC)})) == 1
