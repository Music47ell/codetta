"""Hide from listeners: music the owner keeps to themselves is nowhere in a listener's Codetta, in the page
or in music apps, and stays whole for the owner and library managers."""

import hashlib
import json
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from codetta.core.engine import MetadataEngine
from codetta.core.hidden import HiddenMusic, PerView
from codetta.core.library import music_only
from codetta.web.app import Settings, create_app
from codetta.web.common import LISTENER_ROUTES
from tests.conftest import FIXTURES_DIR

SECRET = "Zanzibarite"  # in the name of everything about the hidden album
HERE = f"{SECRET} Band/{SECRET} Album"
PW = "a password 12"


def add(root, artist, album, n, title, genre="Pop", folder=None):
    dest = root / (folder or f"{artist}/{album}") / f"{n:02} {title}.flac"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIXTURES_DIR / "sample.flac", dest)
    MetadataEngine().update_tags(dest, {"title": title, "artist": artist, "albumartist": artist, "album": album, "tracknumber": str(n), "genre": genre,
                                        "date": "2020", "lyrics": f"{title} is the word we sing", "composer": f"{title} Writer"})
    dest.with_suffix(".lrc").write_text(f"[00:00.10]{title} is the word we sing\n")
    return dest


@pytest.fixture
def env(tmp_path):
    music = tmp_path / "music"
    for a in range(3):
        for n in range(1, 4):
            add(music, f"Singer {a}", f"Record {a}", n, f"Tune {a}{n}")
    for n in range(1, 4):
        add(music, f"{SECRET} Band", f"{SECRET} Album", n, f"{SECRET} Song {n}", genre=f"{SECRET} Core")
    app = create_app(Settings(music_dir=music, config_dir=tmp_path / "config"))
    with TestClient(app) as owner:
        owner.post("/api/auth/setup", json={"username": "owner", "password": PW})
        end = time.time() + 15
        while not owner.get("/api/search", params={"q": SECRET}).json().get("tracks") or not app.state.music_catalog.get().whole:
            assert time.time() < end
            time.sleep(0.05)
        while len(app.state.music_catalog.get().albums) < 4:
            assert time.time() < end + 10
            time.sleep(0.1)
        people = {}
        for name in ("sam", "robin"):
            pid = owner.post("/api/people", json={"username": name, "password": PW}).json()["id"]
            people[name] = (TestClient(app), pid)
            people[name][0].post("/api/auth/login", json={"username": name, "password": PW})
        owner.put(f"/api/people/{people['robin'][1]}", json={"manager": True})
        owner.put("/api/subsonic", json={"enabled": True})
        album = next(a for a in owner.get("/api/yours", params={"view": "albums"}).json()["albums"] if SECRET in a["name"])["id"]
        yield {"owner": owner, "sam": people["sam"][0], "sam_id": people["sam"][1], "manager": people["robin"][0], "app": app, "album": album,
               "music": music, "config": tmp_path / "config"}


def rest(env, method, **params):
    pw = env["owner"].post(f"/api/people/{env['sam_id']}/invite").json()["app_password"]
    return env["sam"].get(f"/rest/{method}", params={"u": "sam", "t": hashlib.md5((pw + "salt").encode()).hexdigest(), "s": "salt", "v": "1.16.1", "c": "t", "f": "json", **params})


def hide(env, on=True):
    r = env["owner"].post("/api/hidden", json={"album": env["album"], "hidden": on})
    assert r.status_code == 200, r.text
    return r.json()


def everything(env) -> dict[str, str]:
    """What a listener gets for every question the page can ask, with the hidden album's names put in."""
    c, song, album = env["sam"], f"{HERE}/01 {SECRET} Song 1.flac", env["album"]
    artist = f"{SECRET} Band"
    from codetta.core.subsonic import artist_id
    asked: dict[str, str] = {}
    params = {"path": song, "song": song, "folder": HERE, "name": artist, "artist": artist, "album": album, "q": SECRET, "id": album, "title": f"{SECRET} Song 1", "genre": f"{SECRET} Core"}
    values = {"mix_id": "new", "pid": "1", "key": "new", "who": "owner"}
    for method, path in sorted(LISTENER_ROUTES):
        if method != "GET" or path in ("/api/changelog",):
            continue
        url = path
        for k, v in values.items():
            url = url.replace("{" + k + "}", v)
        for extra in ({}, params, {"q": SECRET[:5]}):
            r = c.get(url, params=extra)
            asked[f"{path} {sorted(extra)[:3]}"] = r.text
    for view in ("", "albums", "songs", "artists", "genres", "starred", "most", "recent", "activity"):
        asked[f"yours {view}"] = c.get("/api/yours", params={"view": view} if view else {}).text
    for q in ({"view": "album", "album": album}, {"view": "artist", "artist": artist_id(artist)}, {"view": "genre", "genre": f"{SECRET} Core"}, {"view": "mix", "mix": "new"}):
        asked[f"yours {q}"] = c.get("/api/yours", params=q).text
    for path in ("", artist, HERE, song, HERE.upper()):
        asked[f"browse {path}"] = c.get("/api/browse", params={"path": path}).text
    for p in ("/api/stream", "/api/art", "/api/track", "/api/lyrics"):
        r = c.get(p, params={"path": song})
        assert r.status_code in (400, 404), (p, r.status_code)
    r = c.get("/api/stream", params={"path": song.upper().replace(".FLAC", ".flac")})
    assert r.status_code in (400, 404)
    sid = "s-x"
    from codetta.core.subsonic import make_id
    sid = make_id("s", song)
    for m, kw in (("getAlbumList2", {"type": "newest", "size": 500}), ("getAlbumList2", {"type": "random", "size": 500}), ("getAlbumList", {"type": "alphabeticalByName", "size": 500}),
                  ("getArtists", {}), ("getIndexes", {}), ("getGenres", {}), ("getRandomSongs", {"size": 500}), ("search3", {"query": SECRET}), ("search3", {"query": "", "songCount": 500, "albumCount": 500, "artistCount": 500}),
                  ("search2", {"query": SECRET}), ("getStarred2", {}), ("getPlaylists", {}), ("getAlbum", {"id": album}), ("getSong", {"id": sid}), ("getArtist", {"id": artist_id(artist)}),
                  ("getMusicDirectory", {"id": album}), ("getSongsByGenre", {"genre": f"{SECRET} Core", "count": 100}), ("getLyrics", {"artist": artist, "title": f"{SECRET} Song 1"}),
                  ("getLyricsBySongId", {"id": sid}), ("getTopSongs", {"artist": artist}), ("getSimilarSongs2", {"id": sid}), ("getPlayQueue", {}), ("getBookmarks", {}), ("getNowPlaying", {})):
        asked[f"rest {m} {kw}"] = rest(env, m, **kw).text
    for m in ("stream", "download", "getCoverArt"):
        r = rest(env, m, id=sid)
        if m != "getCoverArt":
            assert "audio" not in r.headers["content-type"], m
    asked["cover"] = rest(env, "getCoverArt", id=sid).text
    return asked


def leaks(asked) -> list[str]:
    """Answers that name the hidden music, beyond repeating the question."""
    out = []
    for q, text in asked.items():
        said = text
        if f"{SECRET} Song" in said or f"{SECRET} Album" in said or f"{SECRET} Writer" in said:
            out.append(q + " -> " + said[max(0, said.find(SECRET) - 80):][:200])
    return out


def test_nothing_of_a_hidden_album_reaches_a_listener(env):
    owner, sam = env["owner"], env["sam"]
    song = f"{HERE}/01 {SECRET} Song 1.flac"
    # Before it's hidden they knew it: a heart, a play, a playlist, their queue, and the owner shared a list with it.
    for body in ({"kind": "song", "path": song, "on": True}, {"kind": "album", "folder": HERE, "name": f"{SECRET} Album", "on": True}, {"kind": "artist", "name": f"{SECRET} Band", "on": True}):
        sam.post("/api/yours/favourite", json=body)
    sam.post("/api/playlists", json={"name": "Mine", "paths": [song, "Singer 0/Record 0/01 Tune 01.flac"]})
    sam.put("/api/queue", json={"paths": [song], "index": 0, "position": 0})
    from codetta.core.subsonic import make_id
    rest(env, "scrobble", id=make_id("s", song))
    before = everything_known(env)
    assert before >= 8, "the test's questions should find it while it isn't hidden"
    assert sam.get("/api/search/suggest", params={"q": SECRET}).status_code == 200  # fills the shared memories

    got = hide(env)
    assert got["paths"] == [HERE] and got["albums"] == [env["album"]]
    assert got["items"][0]["name"] == f"{SECRET} Album" and got["items"][0]["songs"] == 3
    found = leaks(everything(env))
    assert not found, "\n".join(found)
    # The owner sees all of it, straight after a listener asked the same things, and the other way round.
    for who in (owner, env["manager"]):
        assert SECRET in who.get("/api/yours", params={"view": "albums"}).text
        assert SECRET in who.get("/api/search", params={"q": SECRET}).text
        assert who.get("/api/stream", params={"path": song}).status_code in (200, 206)
    assert owner.get("/api/search/suggest", params={"q": SECRET}).text.count(SECRET) > 0
    assert leaks(everything(env)) == []
    # Shown again: all theirs is still there.
    assert hide(env, False)["paths"] == []
    assert SECRET in sam.get("/api/yours", params={"view": "albums"}).text
    assert SECRET in sam.get("/api/yours", params={"view": "starred"}).text


def everything_known(env) -> int:
    c = env["sam"]
    return sum(SECRET in t for t in (
        c.get("/api/yours", params={"view": "albums"}).text, c.get("/api/yours", params={"view": "starred"}).text, c.get("/api/browse").text,
        c.get("/api/search", params={"q": SECRET}).text, c.get("/api/search/suggest", params={"q": SECRET}).text, c.get("/api/queue").text,
        rest(env, "getArtists").text, rest(env, "getStarred2").text, rest(env, "getGenres").text, rest(env, "search3", query=SECRET).text))


def test_folder_covers_leave_out_whats_hidden(env):
    ask = {"paths": ["Singer 0", f"{SECRET} Band", HERE]}
    assert env["sam"].post("/api/folder-covers", json=ask).status_code == 200  # a listener's Library shows pictures too
    hide(env)
    assert SECRET not in env["sam"].post("/api/folder-covers", json=ask).text


def test_only_the_owner_hides_and_the_rest_play_on(env):
    for who in (env["sam"], env["manager"]):
        assert who.get("/api/hidden").status_code == 403
        assert who.post("/api/hidden", json={"album": env["album"], "hidden": False}).status_code == 403
    hide(env)
    assert env["sam"].get("/api/stream", params={"path": "Singer 0/Record 0/01 Tune 01.flac"}).status_code in (200, 206)
    assert len(env["sam"].get("/api/yours", params={"view": "albums"}).json()["albums"]) == 3
    for bad in ({}, {"paths": ["../etc"]}, {"paths": ["@inbox/x"]}, {"album": "a-nope"}):
        assert env["owner"].post("/api/hidden", json=bad).status_code in (400, 404, 422), bad


def test_an_album_beside_another_hides_only_its_own_songs(env):
    owner = env["owner"]
    add(env["music"], "Singer 0", "Record 0b", 9, "Extra 9", folder="Singer 0/Record 0")
    env["app"].state.index.mark_dirty(["Singer 0/Record 0/09 Extra 9.flac"])
    end = time.time() + 20
    while not (found := [a for a in owner.get("/api/yours", params={"view": "albums"}).json()["albums"] if a["name"] == "Record 0b"]):
        assert time.time() < end
        time.sleep(0.2)
    got = owner.post("/api/hidden", json={"album": found[0]["id"]}).json()
    assert got["paths"] == ["Singer 0/Record 0/09 Extra 9.flac"]
    names = [t["name"] for t in env["sam"].get("/api/browse", params={"path": "Singer 0/Record 0"}).json()["tracks"]]
    assert len(names) == 3 and "09 Extra 9.flac" not in names


def test_an_artist_is_marked_only_once_nothing_of_theirs_shows(env):
    """The page marks the album, or, when listeners see nothing at all by its artist, the artist."""
    from codetta.core.subsonic import artist_id
    who = artist_id(f"{SECRET} Band")
    assert env["owner"].get("/api/hidden").json()["artists"] == []
    got = hide(env)
    assert who in got["artists"] and got["by_artist"] == [env["album"]]
    add(env["music"], f"{SECRET} Band", "Out in the open", 1, "Seen", folder=f"{SECRET} Band/Open")
    env["app"].state.index.mark_dirty([f"{SECRET} Band/Open/01 Seen.flac"])
    end = time.time() + 20
    while who in (got := env["owner"].get("/api/hidden").json())["artists"]:
        assert time.time() < end
        time.sleep(0.2)
    assert got["albums"] == [env["album"]] and got["by_artist"] == []
    assert hide(env, False)["artists"] == []


def test_a_hidden_album_stays_hidden_when_its_moved_and_after_a_restart(env):
    hide(env)
    r = env["owner"].post("/api/files/rename", json={"path": HERE, "name": "Renamed"})
    assert r.status_code == 200, r.text
    new = f"{SECRET} Band/Renamed"
    assert new in env["owner"].get("/api/hidden").json()["paths"]
    assert env["sam"].get("/api/browse", params={"path": new}).status_code == 404
    assert env["sam"].get("/api/stream", params={"path": f"{new}/01 {SECRET} Song 1.flac"}).status_code == 404
    assert HiddenMusic(env["config"] / "hidden.json", env["music"]).covers(f"{new}/02 {SECRET} Song 2.flac")


def test_a_damaged_list_hides_rather_than_shows(tmp_path):
    (tmp_path / "hidden.json").write_text("{not json")
    h = HiddenMusic(tmp_path / "hidden.json", tmp_path)
    assert not h.hides("A/B/1.flac")  # never from the owner
    token = music_only.set(True)
    try:
        assert h.hides("A/B/1.flac")
    finally:
        music_only.reset(token)
    h.hide(["A/B"])  # saving a new list repairs it
    assert json.loads((tmp_path / "hidden.json").read_text()) == {"paths": ["A/B"]} and not h.covers("A/C/1.flac")


def test_other_spellings_are_the_same_place(tmp_path):
    h = HiddenMusic(tmp_path / "hidden.json", tmp_path)
    h.hide(["Björk/Début"])
    for same in ("BJÖRK/début/1.flac", "Bjo\u0308rk/De\u0301but/1.flac", "./Björk//Début"):
        assert h.covers(same), same
    assert not h.covers("Björk") and not h.covers("Björk/Début 2/1.flac")
    h.show(["björk/début"])
    assert h.paths() == []


def test_each_view_keeps_its_own_copy():
    c = PerView({"cat": None})
    c["cat"] = "whole"
    token = music_only.set(True)
    try:
        assert c["cat"] is None
        c.update(cat="theirs")
    finally:
        music_only.reset(token)
    assert c["cat"] == "whole"


def test_a_library_hidden_whole_keeps_its_name_to_itself(env, tmp_path):
    """Another drive or share inside the music folder, hidden: not even its name reaches a listener, as a
    music folder in their app or in what the page asks about Codetta."""
    name = f"{SECRET} Library"
    for lib in (name, "Second"):
        (tmp_path / lib / "Someone").mkdir(parents=True)
        (env["music"] / lib).symlink_to(tmp_path / lib)
    env["owner"].put("/api/subsonic", json={"enabled": True})

    def seen(who="sam"):
        return env[who].get("/api/status").text + "".join(rest(env, m).text for m in ("getMusicFolders", "getUser", "getIndexes"))

    assert name in seen()
    folders = {f["name"]: f["id"] for f in rest(env, "getMusicFolders").json()["subsonic-response"]["musicFolders"]["musicFolder"]}
    r = env["owner"].post("/api/hidden", json={"paths": [name], "hidden": True})
    assert r.status_code == 200, r.text
    assert SECRET not in seen().replace(f"{SECRET} Band", "")  # (that one isn't hidden here)
    assert "Second" in seen()
    # An app that kept its number gets the same answer as for one that never was.
    for m in ("getIndexes", "getArtists", "getRandomSongs"):
        gone, never = (rest(env, m, musicFolderId=i).json()["subsonic-response"] for i in (folders[name], 99))
        assert gone["error"] == never["error"]
    for who in ("owner", "manager"):
        assert name in env[who].get("/api/status").text
