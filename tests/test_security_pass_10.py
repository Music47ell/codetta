"""The security pass before 1.0, for what only 1.0 has: song recognition, shared playlists, the dashboard
key, Replace file. (tests/test_security_pass.py has what older versions had too.)"""

import time

from fastapi.testclient import TestClient

from codetta.core.heard import parse
from tests.test_security_pass import KID, OWNER, SECRET, home  # noqa: F401 (fixture)


def test_a_song_name_made_to_be_slow_isnt():
    for text in ("discovered " + " " * 1980, "discovered a" + " " * 1900 + "by", "x" + "\n \t" * 600, "a by " * 390, " - " * 650, "discover " + "a by " * 390,
                 "discover " + "x " * 600 + "by " + "y " * 350, "discover a by " + "https:/" * 270):
        start = time.perf_counter()
        parse(text, "", "")
        parse("", text, "")
        parse("", "x", text)
        assert time.perf_counter() - start < 0.5, text[:20]


def _shared_with(c):
    return [x["name"] for x in c.get("/api/yours").json().get("shared") or []]


def test_a_new_playlist_is_private_even_when_a_shared_one_had_its_number(home):  # noqa: F811
    owner, kid = home["owner"], home["kid"]
    new = lambda name: next(p["id"] for p in owner.post("/api/playlists", json={"name": name, "paths": ["A/1.flac"]}).json()["playlists"] if p["name"] == name)  # noqa: E731
    first = new("Party")
    assert owner.put(f"/api/lists/{first}/sharing", json={"shared": True}).status_code == 200
    assert kid.get(f"/api/shared/owner/{first}").status_code == 200
    owner.delete(f"/api/playlists/{first}")
    second = new("My diary")
    assert not owner.get(f"/api/lists/{second}/sharing").json()["shared"]
    assert kid.get(f"/api/shared/owner/{second}").status_code == 404 and "My diary" not in str(kid.get("/api/yours").json())


def test_a_shared_playlist_leaves_out_what_a_listener_may_not_see(home):  # noqa: F811
    owner, kid = home["owner"], home["kid"]
    pid = owner.post("/api/playlists", json={"name": "Mixed", "paths": [SECRET, "A/1.flac"]}).json()["playlists"][0]["id"]
    owner.put(f"/api/lists/{pid}/sharing", json={"shared": True})
    seen = kid.get(f"/api/shared/owner/{pid}")
    assert seen.status_code == 200 and [t["path"] for t in seen.json()["tracks"]] == ["A/1.flac"]
    assert kid.post(f"/api/shared/owner/{pid}/copy").status_code == 200
    assert kid.put(f"/api/lists/{pid}/sharing", json={"shared": False}).status_code in (200, 404)
    assert owner.get(f"/api/lists/{pid}/sharing").json()["shared"]  # someone else can't stop it, or start it
    for who in ("owner", "nobody", "../owner"):
        assert kid.get(f"/api/shared/{who}/999").status_code == 404


def test_the_dashboard_key_and_an_app_password_open_only_their_own_door(home):  # noqa: F811
    owner, app = home["owner"], home["app"]
    key = owner.put("/api/dashboard", json={"on": True}).json()["key"]
    owner.put("/api/subsonic", json={"enabled": True})
    app_pw = owner.get("/api/subsonic").json()["password"]
    c = TestClient(app)
    bearer = lambda k: {"Authorization": f"Bearer {k}"}  # noqa: E731
    assert c.get("/hooks/dashboard", headers=bearer(key)).status_code == 200
    assert c.get("/hooks/dashboard", headers=bearer(app_pw)).status_code == 401
    assert c.post("/hooks/heard", headers=bearer(key), json={"title": "x"}).status_code == 401
    for url in ("/api/people", "/api/backup/download", "/api/browse"):
        assert c.get(url, headers=bearer(key)).status_code == 401 and c.get(url, headers=bearer(app_pw)).status_code == 401
    for person in ("kid", "mia"):
        assert home[person].get("/api/dashboard").status_code == 403 and home[person].put("/api/dashboard", json={"on": True, "new_key": True}).status_code == 403
        assert home[person].get("/api/backup/download").status_code == 403


def test_a_replacement_only_goes_onto_a_library_song(home):  # noqa: F811
    from tests.conftest import FIXTURES_DIR
    data = (FIXTURES_DIR / "sample.flac").read_bytes()
    for path in (SECRET, f"./{SECRET}", "../config/auth.json", "@deleted/x/gone.flac"):
        r = home["mia"].put("/api/files/replacement", params={"path": path, "name": "a.flac"}, content=data)
        assert r.status_code in (400, 404, 422), path
    assert home["kid"].put("/api/files/replacement", params={"path": "A/1.flac", "name": "a.flac"}, content=data).status_code == 403
