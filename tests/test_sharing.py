"""Playlists shared with the people on this Codetta, and lists kept out of music apps (routes/sharing.py)."""

import pytest
from fastapi.testclient import TestClient

from tests.test_people import LISTENER_PW, SONG, env, rest  # noqa: F401 (fixture)
from tests.test_musicbrainz import album_dir  # noqa: F401 (fixture)


@pytest.fixture
def home(env):  # noqa: F811
    owner, sam = env["owner"], env["sam"]
    account = owner.put("/api/subsonic", json={"enabled": True}).json()
    owner.post("/api/people", json={"username": "alex", "password": LISTENER_PW})
    alex = TestClient(env["app"])
    assert alex.post("/api/auth/login", json={"username": "alex", "password": LISTENER_PW}).status_code == 200
    songs = [t["path"] for t in owner.get("/api/yours", params={"view": "songs"}).json()["tracks"]]
    pw = {"owner": account["password"], "sam": sam.get("/api/me/music-apps").json()["password"]}

    def apps(user):
        return {p["name"]: p for p in rest(owner, "getPlaylists", user, pw[user])["playlists"]["playlist"] if p["owner"] != user or p["id"].isdigit() or "smart" in p["id"]}
    return {**env, "alex": alex, "songs": songs, "pw": pw, "apps": apps, "owner_name": account["username"]}


def shared_with(c):
    return c.get("/api/yours").json()["shared"]


def test_private_until_shared_then_theirs_to_play_and_copy_but_not_to_change(home):
    owner, sam, alex = home["owner"], home["sam"], home["alex"]
    pid = sam.post("/api/playlists", json={"name": "Sam's", "paths": [SONG]}).json()["id"]
    sam.put(f"/api/playlists/{pid}", json={"comment": "Mine"})
    at = f"/api/lists/{pid}/sharing"
    assert sam.get(at).json() == {"shared": False, "apps": True, "can_share": True, "others": True}
    who = home["person"]["id"]
    url = f"/api/shared/{who}/{pid}"
    for c in (owner, alex):  # private: not listed, and its address gives nothing away
        assert shared_with(c) == [] and c.get(url).status_code == 404 and c.get(url + "/cover").status_code == 404 and c.post(url + "/copy").status_code == 404
    assert sam.put(at, json={"shared": True}).json()["shared"] is True
    assert [(x["name"], x["by"], x["tracks"]) for x in shared_with(owner)] == [("Sam's", "sam", 1)] and shared_with(sam) == []
    page = alex.get(url).json()
    assert page["comment"] == "Mine" and [t["path"] for t in page["tracks"]] == [SONG] and page["plays"] == {}
    # Plays and favourites on it are the reader's own.
    sam.post("/api/yours/star", json={"paths": [SONG]})
    sam.post("/api/played", json={"path": SONG})
    page = alex.get(url).json()
    assert page["starred"] == [] and page["plays"] == {}
    # Only Sam changes it: the others have no address that would.
    for c in (owner, alex):
        assert c.put(f"/api/playlists/{pid}", json={"name": "Hijacked"}).status_code == 404 and c.delete(f"/api/playlists/{pid}").status_code == 404
        assert c.put(at, json={"shared": False}).status_code == 404 and c.get(at).status_code == 404
    # It keeps up with Sam; a copy is one's own, private, and doesn't.
    copy = alex.post(url + "/copy").json()["id"]
    sam.put(f"/api/playlists/{pid}", json={"remove": [SONG]})
    assert alex.get(url).json()["tracks"] == [] and len(alex.get("/api/yours", params={"view": "playlist", "id": copy}).json()["tracks"]) == 1
    assert alex.get(f"/api/lists/{copy}/sharing").json()["shared"] is False and all(x["by"] != "alex" for x in shared_with(owner))
    sam.put(at, json={"shared": False})
    assert shared_with(owner) == [] and alex.get(url).status_code == 404


def test_a_new_playlist_never_inherits_an_old_ones_sharing(home):
    sam, owner = home["sam"], home["owner"]
    pid = sam.post("/api/playlists", json={"name": "Old", "paths": [SONG]}).json()["id"]
    sam.put(f"/api/lists/{pid}/sharing", json={"shared": True, "apps": False})
    sam.delete(f"/api/playlists/{pid}")
    again = sam.post("/api/playlists", json={"name": "Secret", "paths": [SONG]}).json()["id"]
    assert again == pid and shared_with(owner) == []  # the same number, private
    assert sam.get(f"/api/lists/{again}/sharing").json()["apps"] is True


def test_someone_removed_takes_their_shared_playlists_with_them(home):
    owner, sam = home["owner"], home["sam"]
    pid = sam.post("/api/playlists", json={"name": "Sam's", "paths": [SONG]}).json()["id"]
    sam.put(f"/api/lists/{pid}/sharing", json={"shared": True})
    assert shared_with(owner)
    owner.delete(f"/api/people/{home['person']['id']}")
    assert shared_with(owner) == [] and owner.get(f"/api/shared/{home['person']['id']}/{pid}").status_code == 404


def test_music_apps_show_shared_lists_read_only_and_leave_out_the_ones_only_in_codetta(home):
    owner, sam, apps, pw = home["owner"], home["sam"], home["apps"], home["pw"]
    pid = sam.post("/api/playlists", json={"name": "Road trip", "paths": [SONG]}).json()["id"]
    at = f"/api/lists/{pid}/sharing"
    assert "Road trip" in apps("sam") and apps("sam")["Road trip"]["public"] is False and "Road trip" not in apps("owner")
    # An app marking it public shares nothing: some do that to every playlist they make.
    rest(owner, "updatePlaylist", "sam", pw["sam"], playlistId=pid, public="true")
    assert "Road trip" not in apps("owner") and shared_with(owner) == []
    sam.put(at, json={"shared": True})
    mine, theirs = apps("sam")["Road trip"], apps("owner")["Road trip"]
    assert mine["public"] is True and theirs["owner"] == "sam" and theirs["readonly"] is True and theirs["id"] != mine["id"]
    got = rest(owner, "getPlaylist", "owner", pw["owner"], id=theirs["id"])["playlist"]
    assert [e["title"] for e in got["entry"]] and got["songCount"] == 1
    for method, key in (("updatePlaylist", "playlistId"), ("deletePlaylist", "id"), ("createPlaylist", "playlistId")):
        assert rest(owner, method, "owner", pw["owner"], **{key: theirs["id"], "name": "Hijacked"})["error"]["code"] == 50
    assert sam.get("/api/yours", params={"view": "playlist", "id": pid}).json()["name"] == "Road trip"
    # Only in Codetta: gone from everyone's apps, still on everyone's Home.
    sam.put(at, json={"apps": False})
    assert "Road trip" not in apps("sam") and "Road trip" not in apps("owner") and [x["name"] for x in shared_with(owner)] == ["Road trip"]
    assert rest(owner, "getPlaylist", "owner", pw["owner"], id=theirs["id"])["error"]["code"] == 70
    # Unshared: an app that kept its ID, or its cover's, gets nothing.
    sam.put(at, json={"apps": True, "shared": False})
    assert rest(owner, "getPlaylist", "owner", pw["owner"], id=theirs["id"])["error"]["code"] == 70
    assert rest(owner, "getCoverArt", "owner", pw["owner"], id=theirs["id"] + "~x")["error"]["code"] == 70


def test_smart_playlists_share_as_their_owner_hears_them(home):
    owner, sam = home["owner"], home["sam"]
    sam.post("/api/smart-playlists", json={"text": '{"name": "Loved", "all": [{"is": {"loved": true}}]}'})
    sam.post("/api/yours/star", json={"paths": [SONG]})
    key = next(p["id"] for p in sam.get("/api/smart-playlists").json()["playlists"] if p["name"] == "Loved")
    assert sam.put(f"/api/lists/{key}/sharing", json={"shared": True}).json()["shared"] is True
    got = shared_with(owner)
    assert [(x["name"], x["tracks"]) for x in got] == [("Loved", 1)]  # Sam's favourites pick the songs, not the reader's
    url = f"/api/shared/{home['person']['id']}/{key}"
    assert [t["path"] for t in owner.get(url).json()["tracks"]] == [SONG] and owner.get(url).json()["smart"] is True
    assert owner.get(url + "/cover").headers["content-type"] == "image/jpeg"
    assert owner.put(f"/api/lists/{key}/sharing", json={"shared": False}).status_code == 404
    pid = owner.post(url + "/copy").json()["id"]
    assert owner.get("/api/yours", params={"view": "playlist", "id": pid}).json()["own_cover"] is True


def test_mixes_stay_private_but_todays_songs_can_be_shared(home):
    owner, sam = home["owner"], home["sam"]
    mix = sam.get("/api/yours").json()["mixes"][0]
    at = f"/api/lists/{mix['id']}/sharing"
    assert sam.get(at).json()["can_share"] is False and sam.put(at, json={"shared": True}).status_code == 422 and shared_with(owner) == []
    pid = sam.post(f"/api/mixes/{mix['id']}/share").json()["id"]
    got = shared_with(owner)
    assert len(got) == 1 and got[0]["key"] == str(pid) and got[0]["name"].startswith(mix["subject"] or mix["name"])
    # One mix kept out of music apps, the others still there.
    before = {p["id"] for p in rest(owner, "getPlaylists", "sam", home["pw"]["sam"])["playlists"]["playlist"]}
    sam.put(at, json={"apps": False})
    after = {p["id"] for p in rest(owner, "getPlaylists", "sam", home["pw"]["sam"])["playlists"]["playlist"]}
    assert before - after == {f"mix-{mix['id']}"} and any(m["id"] == mix["id"] for m in sam.get("/api/yours").json()["mixes"])


def test_addresses_that_make_no_sense(home):
    owner = home["owner"]
    who = home["person"]["id"]
    for path in (f"/api/shared/{who}/999", f"/api/shared/{who}/..%2f..", "/api/shared/nobody/1", "/api/shared/owner/1", f"/api/shared/{who}/{'9' * 40}", "/api/lists/nope!/sharing", "/api/lists/999/sharing"):
        assert owner.get(path).status_code == 404, path
