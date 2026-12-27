"""Playlist covers: the mosaic, a picture of your own, and where they show (core/playlistcovers.py)."""

import io
import os
import shutil
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from codetta.core import playlistcovers as pc
from codetta.core.engine import MetadataEngine
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR
from tests.test_musicbrainz import PASSWORD

RED, GREEN, TEAL, PLUM = (200, 20, 20), (20, 200, 20), (10, 120, 130), (120, 20, 120)
COLOURS = [(200, 20, 20), (20, 200, 20), (20, 20, 200), (200, 200, 20), (200, 20, 200)]


def picture(rgb, size=(400, 300), fmt="JPEG", **kw):
    buf = io.BytesIO()
    Image.new("RGB", size, rgb).save(buf, fmt, **kw)
    return buf.getvalue()


def corners(data):
    with Image.open(io.BytesIO(data)) as im:
        assert im.format == "JPEG" and im.width == im.height
        w = im.width
        return [im.convert("RGB").getpixel(at) for at in ((w // 4, w // 4), (3 * w // 4, w // 4), (w // 4, 3 * w // 4), (3 * w // 4, 3 * w // 4))]


def near(a, b):
    return all(abs(x - y) < 24 for x, y in zip(a, b, strict=True))


@pytest.fixture
def client(tmp_path):
    engine = MetadataEngine()
    for i, rgb in enumerate(COLOURS):
        d = tmp_path / "music" / "Artist" / f"Album {i}"
        d.mkdir(parents=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", d / "01.flac")
        engine.update_tags(d / "01.flac", {"title": f"Song {i}", "artist": "Artist", "albumartist": "Artist", "album": f"Album {i}", "tracknumber": "1"})
        engine.update_artwork(d / "01.flac", picture(rgb))
    with TestClient(create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config"))) as c:
        c.post("/api/auth/setup", json={"username": "owner", "password": PASSWORD})
        for _ in range(200):
            if len(c.get("/api/yours", params={"view": "albums"}).json()["albums"]) == len(COLOURS):
                break
            time.sleep(0.05)
        c.music = tmp_path / "music"
        yield c


def song(i):
    return f"Artist/Album {i}/01.flac"


def listed(c, pid):
    return next(p for p in c.get("/api/yours").json()["playlists"] if p["id"] == pid)


def test_a_mosaic_of_the_first_four_albums_or_the_first_whole(client):
    c = client
    pid = c.post("/api/playlists", json={"name": "Mine", "paths": []}).json()["id"]
    assert listed(c, pid)["cover"] == "" and c.get(f"/api/playlists/{pid}/cover").status_code == 404  # nothing in it yet
    c.put(f"/api/playlists/{pid}", json={"add": [song(0), song(1), song(2)]})
    three = listed(c, pid)["cover"]
    assert all(near(p, COLOURS[0]) for p in corners(c.get(f"/api/playlists/{pid}/cover").content))  # fewer than four: the first
    c.put(f"/api/playlists/{pid}", json={"add": [song(3), song(4)]})
    assert listed(c, pid)["cover"] != three  # another address, so browsers and apps fetch it
    got = corners(c.get(f"/api/playlists/{pid}/cover", params={"size": 600}).content)
    assert all(near(p, want) for p, want in zip(got, COLOURS, strict=False))
    page = c.get("/api/yours", params={"view": "playlist", "id": pid}).json()
    assert page["cover"] == listed(c, pid)["cover"] and page["own_cover"] is False


def test_a_picture_of_your_own_or_a_songs(client):
    c = client
    pid = c.post("/api/playlists", json={"name": "Mine", "paths": [song(i) for i in range(4)]}).json()["id"]
    mosaic = listed(c, pid)["cover"]
    url = f"/api/playlists/{pid}/cover"
    where = Image.Exif()
    where[0x010E] = "my home address"
    assert c.put(url, content=picture((10, 120, 130), fmt="PNG", exif=where)).status_code == 200
    data = c.get(url).content
    assert all(near(p, (10, 120, 130)) for p in corners(data)) and b"my home address" not in data
    assert listed(c, pid)["cover"] != mosaic and c.get("/api/yours", params={"view": "playlist", "id": pid}).json()["own_cover"] is True
    assert c.put(url, params={"path": song(2)}).status_code == 200 and all(near(p, COLOURS[2]) for p in corners(c.get(url).content))
    # Music apps get it, under an ID that changes with it.
    pw = c.put("/api/subsonic", json={"enabled": True}).json()["password"]
    ask = {"u": "owner", "p": pw, "f": "json"}
    art = c.get("/rest/getPlaylist", params={**ask, "id": pid}).json()["subsonic-response"]["playlist"]["coverArt"]
    assert art == f"pl-{pid}~{listed(c, pid)['cover']}"
    assert all(near(p, COLOURS[2]) for p in corners(c.get("/rest/getCoverArt", params={**ask, "id": art, "size": 300}).content))
    # Not pictures, nor songs without one.
    assert c.put(url, content=b"<svg onload=alert(1)>").status_code == 422 and c.put(url, content=b"").status_code == 422
    assert c.put(url, params={"path": "../../etc/passwd"}).status_code == 400
    assert c.put(url, content=b"x" * (2 * 1024 * 1024)).status_code == 413
    assert all(near(p, COLOURS[2]) for p in corners(c.get(url).content))  # the one there stays
    assert c.delete(url).status_code == 200 and listed(c, pid)["cover"] == mosaic
    # Gone with its playlist: the next one never inherits it.
    c.put(url, content=picture((1, 2, 3)))
    c.delete(f"/api/playlists/{pid}")
    again = c.post("/api/playlists", json={"name": "Next", "paths": []}).json()["id"]
    assert listed(c, again)["cover"] == "" and c.put("/api/playlists/9999/cover", content=picture((1, 2, 3))).status_code == 404


def test_a_description_and_each_persons_own(client):
    c = client
    pid = c.post("/api/playlists", json={"name": "Mine", "paths": [song(0)]}).json()["id"]
    assert c.put(f"/api/playlists/{pid}", json={"comment": "For the road"}).status_code == 200
    d = c.get("/api/yours", params={"view": "playlist", "id": pid}).json()
    assert d["comment"] == "For the road" and d["name"] == "Mine" and len(d["tracks"]) == 1
    c.post("/api/people", json={"username": "sam", "password": "correct horse 2"})
    sam = TestClient(c.app)
    sam.post("/api/auth/login", json={"username": "sam", "password": "correct horse 2"})
    url = f"/api/playlists/{pid}/cover"
    assert sam.get(url).status_code == 404 and sam.put(url, content=picture((1, 2, 3))).status_code == 404 and sam.delete(url).status_code == 404


def test_pictures_too_large_to_open_are_refused(monkeypatch):
    monkeypatch.setattr(pc, "MAX_PIXELS", 1000)
    with pytest.raises(pc.CoverError):
        pc.own(picture((1, 2, 3)))


def test_songs_come_out_of_a_playlist_by_place_and_go_back(client, tmp_path):
    """Only the copy that was held, and Undo puts it back where it was, whatever is missing from the disk."""
    c = client
    paths = [song(0), song(1), song(2), song(0), song(3)]
    pid = c.post("/api/playlists", json={"name": "Trip", "paths": paths}).json()["id"]
    seen = lambda: [t["path"] for t in c.get("/api/yours", params={"view": "playlist", "id": pid}).json()["tracks"]]  # noqa: E731
    out = [{"at": 3, "path": song(0)}]
    assert c.put(f"/api/playlists/{pid}", json={"take": out}).status_code == 200
    assert seen() == [song(0), song(1), song(2), song(3)]
    assert c.put(f"/api/playlists/{pid}", json={"take": out}).status_code == 409  # another song is there now
    assert c.put(f"/api/playlists/{pid}", json={"take": [{"at": 40, "path": song(0)}]}).status_code == 409
    assert c.put(f"/api/playlists/{pid}", json={"put_back": out}).status_code == 200
    assert seen() == paths
    # A song whose file is gone isn't on the page: places are counted without it, and it keeps its own.
    gone = tmp_path / "music" / song(1)
    gone.rename(tmp_path / "away.flac")
    two = [{"at": 0, "path": song(0)}, {"at": 2, "path": song(0)}]
    assert c.put(f"/api/playlists/{pid}", json={"take": two}).status_code == 200
    assert seen() == [song(2), song(3)]
    assert c.put(f"/api/playlists/{pid}", json={"put_back": two}).status_code == 200
    (tmp_path / "away.flac").rename(gone)
    assert sorted(seen()) == sorted(paths) and [p for p in seen() if p != song(1)] == [p for p in paths if p != song(1)]
    assert c.put(f"/api/playlists/{pid}", json={"put_back": [{"at": 0, "path": "../../etc/passwd"}]}).status_code >= 400


def test_songs_already_in_a_playlist_arent_added_twice_unless_asked(client):
    c = client
    pid = c.post("/api/playlists", json={"name": "Trip", "paths": [song(0), song(1)]}).json()["id"]
    seen = lambda: [t["path"] for t in c.get("/api/yours", params={"view": "playlist", "id": pid}).json()["tracks"]]  # noqa: E731
    d = c.put(f"/api/playlists/{pid}", json={"add": [song(1), song(2), song(2)], "new_only": True}).json()
    assert d["added"] == [{"at": 2, "path": song(2)}] and d["already"] == 1 and seen() == [song(0), song(1), song(2)]
    d = c.put(f"/api/playlists/{pid}", json={"add": [song(0)], "new_only": True}).json()
    assert d["added"] == [] and d["already"] == 1
    d = c.put(f"/api/playlists/{pid}", json={"add": [song(0)]}).json()  # as music apps do: a second copy is fine
    assert d["added"] == [{"at": 3, "path": song(0)}] and seen() == [song(0), song(1), song(2), song(0)]
    assert c.put(f"/api/playlists/{pid}", json={"take": d["added"]}).status_code == 200  # Undo: only the new copy
    assert seen() == [song(0), song(1), song(2)]


def app(c):
    """Ask as a music app does."""
    pw = c.put("/api/subsonic", json={"enabled": True}).json()["password"]
    ask = {"u": "owner", "p": pw, "f": "json"}
    return lambda what, **kw: c.get(f"/rest/{what}", params={**ask, **kw})


def shows(res, rgb):
    assert res.status_code == 200
    with Image.open(io.BytesIO(res.content)) as im:
        return all(abs(a - b) < 24 for a, b in zip(im.convert("RGB").getpixel((im.width // 2, im.height // 2)), rgb, strict=True))


def test_a_picture_beside_its_saved_file(client):
    """Navidrome's way (issue #72): Playlists/Rock.jpeg is the cover of Playlists/Rock.m3u8."""
    c, folder = client, client.music / "Playlists"
    pid = c.post("/api/playlists", json={"name": "Rock", "paths": [song(0)]}).json()["id"]
    c.put("/api/playlist-files/settings", json={"folder": "Playlists"})
    mosaic = listed(c, pid)["cover"]
    assert (folder / "Rock.m3u8").is_file() and mosaic.startswith("pl")
    (folder / "rock.JPEG").write_bytes(picture(TEAL))
    beside, url = listed(c, pid)["cover"], f"/api/playlists/{pid}/cover"
    assert beside != mosaic and shows(c.get(url), TEAL) and c.get("/api/yours", params={"view": "playlist", "id": pid}).json()["own_cover"] is False
    (folder / "rock.JPEG").write_bytes(picture(PLUM, size=(500, 500)))  # another picture, same name
    assert listed(c, pid)["cover"] != beside and shows(c.get(url), PLUM)
    c.put(url, content=picture(GREEN))  # one chosen in Codetta wins, and the file stays as it is
    assert shows(c.get(url), GREEN) and (folder / "rock.JPEG").read_bytes() == picture(PLUM, size=(500, 500))
    c.delete(url)
    assert shows(c.get(url), PLUM)
    (folder / "rock.JPEG").write_bytes(b"not a picture")
    assert shows(c.get(url), RED) and shows(app(c)("getCoverArt", id=f"pl-{pid}~x", size=300), RED)
    (folder / "rock.JPEG").unlink()
    assert listed(c, pid)["cover"] == mosaic


def test_the_picture_of_a_file_another_player_wrote(client):
    c, folder = client, client.music / "Playlists"
    folder.mkdir()
    (folder / "Rock.m3u8").write_text("#EXTM3U\n../Artist/Album 0/01.flac\n")
    (folder / "Rock.png").write_bytes(picture(TEAL, fmt="PNG"))
    # Imported: the picture comes along, and one chosen since stays when it's imported again.
    pid = c.post("/api/playlist-files/import", json={"paths": ["Playlists/Rock.m3u8"]}).json()["playlists"][0]["id"]
    url = f"/api/playlists/{pid}/cover"
    assert shows(c.get(url), TEAL)
    c.put(url, content=picture(GREEN))
    c.post("/api/playlist-files/import", json={"paths": ["Playlists/Rock.m3u8"]})
    assert shows(c.get(url), GREEN)
    c.delete(url)
    # Saved to the same folder as "Rock (2).m3u8", it still finds the picture by its own name.
    c.put("/api/playlist-files/settings", json={"folder": "Playlists"})
    assert (folder / "Rock (2).m3u8").is_file() and shows(c.get(url), TEAL)


def test_a_picture_that_leads_outside_the_library_isnt_read(client, tmp_path):
    c = client
    secret = tmp_path / "secret.jpg"
    secret.write_bytes(picture(TEAL))
    pid = c.post("/api/playlists", json={"name": "Rock", "paths": [song(0)]}).json()["id"]
    c.put("/api/playlist-files/settings", json={"folder": "Playlists"})
    os.symlink(secret, c.music / "Playlists" / "Rock.jpg")
    assert shows(c.get(f"/api/playlists/{pid}/cover"), RED)


def test_the_files_are_the_owners_and_sharing_passes_the_picture_on(client):
    c = client
    pid = c.post("/api/playlists", json={"name": "Rock", "paths": [song(0)]}).json()["id"]
    c.put("/api/playlist-files/settings", json={"folder": "Playlists"})
    (c.music / "Playlists" / "Rock.jpg").write_bytes(picture(TEAL))
    c.post("/api/people", json={"username": "sam", "password": "correct horse 2"})
    sam = TestClient(c.app)
    sam.post("/api/auth/login", json={"username": "sam", "password": "correct horse 2"})
    url = f"/api/playlists/{pid}/cover"
    assert sam.get(url).status_code == 404 and sam.put(url, content=picture(RED)).status_code == 404 and sam.delete(url).status_code == 404
    theirs = sam.post("/api/playlists", json={"name": "Rock", "paths": [song(1)]}).json()["id"]
    assert theirs == pid and shows(sam.get(url), GREEN)  # the same number, and not the owner's picture
    assert sam.put(url, content=picture(RED)).status_code == 200 and shows(sam.get(url), RED) and shows(c.get(url), TEAL)
    # Shared, it goes along: on the page, in music apps' address, and into a copy of their own.
    assert c.put(f"/api/lists/{pid}/sharing", json={"shared": True}).status_code == 200
    assert shows(sam.get(f"/api/shared/owner/{pid}/cover"), TEAL)
    copy = sam.post(f"/api/shared/owner/{pid}/copy").json()["id"]
    assert shows(sam.get(f"/api/playlists/{copy}/cover"), TEAL)
