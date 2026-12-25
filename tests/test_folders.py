"""Folders for playlists and mixes (with their export), and artist folders (#70)."""

import io
import shutil
import zipfile

import pytest
from fastapi.testclient import TestClient

from codetta.core import artistfolders
from codetta.core.artistfolders import ArtistFolders
from codetta.core.engine import MetadataEngine
from codetta.core.organize import Source, render
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR
from tests.test_yours import wait_for_index


def folders(*rows):
    return ArtistFolders([{"artist": a, "folder": f, "others": o} for a, f, o in rows])


def test_an_artist_is_matched_by_their_whole_name():
    af = folders(("Bob Seger", "Bob Seger", True), ("Queen", "Queen", True), ("Prince", "Prince", True), ("Kenny G", "Kenny G", True),
                 (".38 Special", "38 Special", False), ("Guns N' Roses", "GNR", False), ("Crosby", "David Crosby", True),
                 ("Crosby, Stills & Nash", "CSN", True))
    for name, folder in {"Bob Seger & The Silver Bullet Band": "Bob Seger", "BOB  SEGER": "Bob Seger", "Queen + Paul Rodgers": "Queen",
                         "Prince and the Revolution": "Prince", "Prince feat. Eve": "Prince", ".38 Special": "38 Special", "Guns N’ Roses": "GNR",
                         "Crosby, Stills & Nash": "CSN", "Crosby, Stills, Nash & Young": "David Crosby", "Crosby": "David Crosby"}.items():
        assert af.get(name) == folder, name
    for name in ("Queen Latifah", "Prince Paul", "Kenny Garrett", "The Prince Experience", ".38 Special & Friends", "", "Princess"):
        assert af.get(name) == "", name


def test_only_the_folders_of_a_path_change():
    af = folders(("AC/DC", "ACDC", True), ("Bob Seger", "Seger, Bob", True))
    song = Source("x/y.flac", {"albumartist": ["Bob Seger & The Silver Bullet Band"], "artist": ["Bob Seger"], "album": ["Live"], "title": ["Night"], "tracknumber": ["1"]})
    pattern = "{albumartist}/{album}/{track} {albumartist} - {title}"
    assert render(pattern, song, False, af) == "Seger, Bob/Live/01 Bob Seger & The Silver Bullet Band - Night.flac"
    assert render(pattern, song) == "Bob Seger & The Silver Bullet Band/Live/01 Bob Seger & The Silver Bullet Band - Night.flac"
    # In Picard's way of writing it, inside a function, by its sort name, and the artist standing in for a missing album artist.
    assert render("$upper($left(%albumartist%,1))/%albumartist%/%title%", song, False, af) == "S/Seger, Bob/Night.flac"
    assert render("{albumartistsort|albumartist}/{title}", song, False, af) == "Seger, Bob/Night.flac"
    loose = Source("x/y.flac", {"artist": ["AC/DC"], "title": ["TNT"]})
    assert render("{albumartist|artist}/{title}", loose, False, af) == "ACDC/TNT.flac"
    # An album artist without a folder of their own keeps their name, whoever sings the song.
    mix = Source("x/y.flac", {"albumartist": ["Various Artists"], "artist": ["AC/DC"], "title": ["TNT"]})
    assert render("{albumartist|artist}/{title}", mix, False, af) == "Various Artists/TNT.flac"
    # A folder's name can't lead out of the library.
    assert ".." not in render("{albumartist|artist}/{title}", loose, False, folders(("AC/DC", "../../etc", True))).split("/")


def test_the_list_is_checked(tmp_path):
    file = tmp_path / "artist-folders.json"
    artistfolders.save(file, [{"artist": " Queen ", "folder": "Queen"}, {"artist": "", "folder": ""}])
    assert artistfolders.load(file).items == [{"artist": "Queen", "folder": "Queen", "others": True}]
    for bad in ([{"artist": "A", "folder": ""}], [{"artist": "A", "folder": "x"}, {"artist": "a", "folder": "y"}]):
        with pytest.raises(ValueError):
            artistfolders.save(file, bad)
    file.write_text("[oops")
    assert not artistfolders.load(file) and not artistfolders.load(tmp_path / "none.json")


@pytest.fixture
def client(tmp_path):
    music, engine = tmp_path / "music", MetadataEngine()
    for rel, tags in {
        "Bob Seger & The Silver Bullet Band/Live/01.flac": {"title": "Night", "artist": "Bob Seger", "album": "Live", "albumartist": "Bob Seger & The Silver Bullet Band", "tracknumber": "1"},
        "Queen Latifah/Hail/01.flac": {"title": "=Unity", "artist": "Queen Latifah", "album": "Hail", "albumartist": "Queen Latifah", "tracknumber": "1"},
    }.items():
        (music / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", music / rel)
        engine.update_tags(music / rel, tags)
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config", auth=False))) as c:
        wait_for_index(c, 2)
        yield c


def test_organize_uses_the_artist_folders(client):
    d = client.put("/api/artist-folders", json={"artists": [{"artist": "Bob Seger", "folder": "Bob Seger"}, {"artist": "Queen", "folder": "Queen"}]}).json()
    assert d["takes"] == [{"folder": "Bob Seger", "from": [{"name": "Bob Seger & The Silver Bullet Band", "albums": 1}]}]
    assert client.get("/api/artist-folders").json() == d and "Queen Latifah" in d["names"]
    got = client.post("/api/organize/preview", json={"folder": "", "recursive": True, "pattern": "{albumartist}/{album}/{track} {title}"}).json()
    assert "Bob Seger/Live/01 Night.flac" in str(got) and "Queen Latifah/Hail" in str(got)
    assert client.put("/api/artist-folders", json={"artists": [{"artist": "A", "folder": ""}]}).status_code == 422


NIGHT, UNITY = "Bob Seger & The Silver Bullet Band/Live/01.flac", "Queen Latifah/Hail/01.flac"


def test_folders_of_playlists_are_kept_and_exported(client):
    a, b, c = (str(client.post("/api/playlists", json={"name": n, "paths": p}).json()["id"])
               for n, p in (("Drive", [NIGHT, UNITY]), ("Rest", [UNITY]), ("Alone", [NIGHT])))
    trips = {"id": "folder-abc123", "name": "Road trips", "lists": [a, b, a, "folder-zzzz"]}
    twice = {"id": "folder-def456", "name": " ", "lists": [b, "morning"]}
    d = client.put("/api/yours/lists", json={"order": [c, "folder-abc123"], "folders": [trips, twice]}).json()
    assert d["folders"] == [{**trips, "lists": [a, b]}, {"id": "folder-def456", "name": "New folder", "lists": ["morning"]}]
    client.put("/api/yours/lists", json={"order": ["folder-abc123", c]})  # only the order: the folders stay
    assert client.get("/api/yours").json()["lists"]["folders"] == d["folders"]
    for bad in ({"id": "x", "name": "a", "lists": []}, {"id": "folder-abc123", "name": "", "lists": []}, {"id": "folder-abc123", "name": "a", "lists": ["<b>"]}):
        assert client.put("/api/yours/lists", json={"order": [], "folders": [bad]}).status_code == 422

    text = client.get("/api/yours/lists/export", params={"keys": "folder-abc123"})
    assert "Road trips.txt" in text.headers["content-disposition"]
    assert text.text == "ROAD TRIPS\n==========\n\nDrive (2 songs)\n-----\nBob Seger - Night\nQueen Latifah - =Unity\n\nRest (1 song)\n----\nQueen Latifah - =Unity\n"
    rows = client.get("/api/yours/lists/export", params={"format": "csv"}).text.splitlines()
    assert len(rows) == 5 and rows[1].startswith("Road trips,Drive,1,Night,") and ",'=Unity," in rows[2] and rows[4].startswith(",Alone,1,")
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/yours/lists/export", params={"format": "m3u"}).content))
    assert z.namelist() == ["Road trips/Drive.m3u8", "Road trips/Rest.m3u8", "Alone.m3u8"] and NIGHT in z.read("Alone.m3u8").decode()
    assert NIGHT in client.get("/api/yours/lists/export", params={"format": "m3u", "keys": c}).text
    assert client.get("/api/yours/lists/export", params={"keys": "999"}).status_code == 404

    client.delete(f"/api/playlists/{a}")  # a new playlist can get its number: it mustn't land in the folder
    assert client.get("/api/yours").json()["lists"]["folders"][0]["lists"] == [b]
