"""Rip logs (core/riplog.py): the CD's Disc ID, and how each track was read."""

import shutil

from codetta.core import riplog
from codetta.core.health import Album, check_album, folder_rip_logs
from tests.conftest import FIXTURES_DIR

LOGS = FIXTURES_DIR / "riplogs"
# libdiscid's own test disc: 10 tracks, lead-out 206535 (its test_put.c)
KNOWN_ID = "Wn8eRBtfLDfM0qjYPdxrz.Zjs_U-"


def test_the_disc_id_is_musicbrainz_own():
    offs = [150, 18901, 39738, 59557, 79152, 100126, 124833, 147278, 166336, 182560]
    toc = [(i + 1, o - 150, (offs[i + 1] if i + 1 < len(offs) else 206535) - 151) for i, o in enumerate(offs)]
    assert riplog.disc_id(toc) == KNOWN_ID


def test_every_ripper_is_read():
    for name, ripper, verdict in [("eac_good.log", "EAC 1.6", "accurate"), ("eac_range.log", "EAC 1.6", "accurate"),
                                  ("eac_errors.log", "EAC 1.6", "errors"), ("xld_errors.log", "XLD 20230627", "errors"),
                                  ("whipper_good.log", "whipper 0.10.0", "accurate")]:
        log = riplog.read(LOGS / name)
        assert log is not None, name
        assert (log.ripper, log.verdict, log.disc_id) == (ripper, verdict, KNOWN_ID), name
        assert len(log.audio_toc) == 10


def test_eac_writes_utf16():
    assert (LOGS / "eac_good.log").read_bytes()[:2] == b"\xff\xfe"
    assert riplog.read(LOGS / "eac_good.log").summary()["accurate"] == 10


def test_what_went_wrong_names_the_track():
    eac = riplog.read(LOGS / "eac_errors.log").summary()
    assert eac["bad_tracks"] == [3] and "Suspicious position 0:02:20" in eac["problems"]["3"]
    assert eac["accurate"] == 8  # track 7 isn't in AccurateRip: unverified, not bad
    xld = riplog.read(LOGS / "xld_errors.log").summary()
    assert xld["bad_tracks"] == [5] and xld["problems"]["5"] == ["Read error: 2"]


def test_an_enhanced_cds_data_track_is_left_out():
    log = riplog.read(LOGS / "eac_enhanced.log")
    assert len(log.toc) == 11 and len(log.audio_toc) == 10 and log.disc_id == KNOWN_ID


def test_other_log_files_are_left_alone(tmp_path):
    assert riplog.read(LOGS / "not_a_rip.log") is None
    big = tmp_path / "huge.log"
    big.write_bytes(b"Exact Audio Copy V1.6\n" + b"x" * (riplog.MAX_LOG_BYTES + 1))
    assert riplog.read(big) is None


def test_health_lists_a_rip_with_errors_and_its_disc_folders(tmp_path):
    album = tmp_path / "Northern Lights" / "Quiet Harbour"
    (album / "CD1").mkdir(parents=True)
    (album / "CD2").mkdir()
    shutil.copy(LOGS / "eac_good.log", album / "CD1" / "rip.log")
    shutil.copy(LOGS / "xld_errors.log", album / "CD2" / "rip.log")
    rel = "Northern Lights/Quiet Harbour"
    tracks = [(f"{rel}/CD{d}/{n:02d}.flac", {"tags": {"album": "Quiet Harbour", "albumartist": "Northern Lights",
                                                       "tracknumber": str(n), "discnumber": str(d), "title": f"Song {n}"},
                                              "duration": 200}) for d in (1, 2) for n in range(1, 11)]
    issues = check_album(Album(rel, tracks), lambda f: True, rip_logs=folder_rip_logs(lambda f: tmp_path / f))
    rip = [i for i in issues if i["check"] == "rip_errors"]
    assert len(rip) == 1 and rip[0]["message"] == "The rip log reports problems with 1 track"
    assert rip[0]["detail"] == ["Track 5: Read error: 2"]
    # A clean rip says nothing.
    (album / "CD2" / "rip.log").unlink()
    assert not [i for i in check_album(Album(rel, tracks), lambda f: True, rip_logs=folder_rip_logs(lambda f: tmp_path / f))
                if i["check"] == "rip_errors"]


def test_the_same_log_twice_counts_once(tmp_path):
    shutil.copy(LOGS / "xld_errors.log", tmp_path / "Disc 1.log")
    shutil.copy(LOGS / "xld_errors.log", tmp_path / "Disc 1_6391928.log")
    shutil.copy(LOGS / "eac_good.log", tmp_path / "other.log")
    assert [lg.name for lg in riplog.in_folder(tmp_path)] == ["Disc 1.log", "other.log"]
