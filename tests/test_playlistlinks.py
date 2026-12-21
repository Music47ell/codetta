"""Playlists from a link or a pasted list (core/playlistlinks.py, POST /api/playlists/import-songs). Stand-in
pages shaped like the real ones: never the internet."""

import json
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from codetta.core import playlistlinks as pl
from codetta.core.engine import MetadataEngine
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR
from tests.test_musicbrainz import PASSWORD


def deezer_pages():
    first = {"title": "Road Trip", "tracks": {"data": [
        {"title": "Dreams", "duration": 257, "isrc": "USWB19900001", "artist": {"name": "Fleetwood Mac"}, "album": {"title": "Rumours"}},
        {"title": "Hyperballad", "duration": 321, "artist": {"name": "Björk"}, "album": {"title": "Post"}}],
        "next": "https://api.deezer.com/playlist/42/tracks?index=2"}}
    second = {"data": [{"title": "Nowhere", "duration": 200, "artist": {"name": "Nobody"}, "album": {"title": "Nothing"}}]}
    return {"https://api.deezer.com/playlist/42": first, "https://api.deezer.com/playlist/42/tracks?index=2": second}


def spotify_page(n=3):
    tracks = [{"title": f"Song {i}", "subtitle": "Artist A, Artist B", "duration": 180_000 + i} for i in range(n)]
    data = {"props": {"pageProps": {"state": {"data": {"entity": {"name": "Mix", "trackList": tracks}}}}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></html>'


def apple_page():
    ld = {"@type": "MusicPlaylist", "name": "Late Night", "track": [{"name": "Dreams"}]}
    song = {"title": "Dreams", "artistName": "Fleetwood Mac", "duration": 257000, "contentDescriptor": {"kind": "song", "identifiers": {"storeAdamID": "1"}},
            "tertiaryLinks": [{"title": "Rumours - Single"}]}
    server = {"data": [{"sections": [{"items": [song, dict(song)]}]}]}  # listed twice on the page: once in the list
    return (f'<script type="application/ld+json">{json.dumps(ld)}</script>'
            f'<script type="application/json" id="serialized-server-data">{json.dumps(server)}</script>')


def getter(pages: dict):
    def get(url):
        v = pages.get(url)
        return None if v is None else (v if isinstance(v, bytes) else (v if isinstance(v, str) else json.dumps(v)).encode())
    return get


def test_deezer_reads_every_page():
    f = pl.read("https://www.deezer.com/en/playlist/42", getter(deezer_pages()))
    assert (f.name, f.source, len(f.songs)) == ("Road Trip", "Deezer", 3)
    assert (f.songs[0].artist, f.songs[0].title, f.songs[0].album, f.songs[0].isrc) == ("Fleetwood Mac", "Dreams", "Rumours", "USWB19900001")


def test_spotify_says_when_it_only_showed_the_first_hundred():
    url = "https://open.spotify.com/embed/playlist/" + "a" * 22
    f = pl.read("https://open.spotify.com/playlist/" + "a" * 22 + "?si=x", getter({url: spotify_page()}))
    assert (f.name, len(f.songs), f.capped, f.songs[0].artist, f.songs[0].duration) == ("Mix", 3, False, "Artist A, Artist B", 180)
    assert pl.read("spotify:playlist:" + "a" * 22, getter({url: spotify_page(100)})).capped


def test_apple_music_lists_each_song_once():
    url = "https://music.apple.com/us/playlist/pl.u-abcdefgh12"
    f = pl.read("https://music.apple.com/us/playlist/late-night/pl.u-abcdefgh12", getter({url: apple_page()}))
    assert (f.name, len(f.songs), f.songs[0].album, f.songs[0].duration) == ("Late Night", 1, "Rumours", 257)


def test_a_pasted_list_or_csv():
    f = pl.read("1. Fleetwood Mac - Dreams\n2) Björk – Hyperballad\n\nnot a song line", getter({}))
    assert [(s.artist, s.title) for s in f.songs] == [("Fleetwood Mac", "Dreams"), ("Björk", "Hyperballad")]
    f = pl.read('Track Name,Artist Name(s),Album Name\nDreams,Fleetwood Mac,Rumours\n"Hey, You",Pink Floyd;Someone,The Wall\n', getter({}))
    assert [(s.artist, s.title, s.album) for s in f.songs] == [("Fleetwood Mac", "Dreams", "Rumours"), ("Pink Floyd, Someone", "Hey, You", "The Wall")]


def test_what_cant_be_read_says_why():
    with pytest.raises(pl.LinkError, match="Deezer, Spotify and Apple Music"):
        pl.read("https://example.com/playlist/1", getter({}))
    with pytest.raises(pl.LinkError, match="Is it public"):
        pl.read("https://www.deezer.com/playlist/7", getter({}))
    with pytest.raises(pl.LinkError, match="data export"):
        pl.read("https://open.spotify.com/playlist/" + "b" * 22, getter({"https://open.spotify.com/embed/playlist/" + "b" * 22: "<html>changed</html>"}))
    with pytest.raises(pl.LinkError, match="Artist - Title"):
        pl.read("just some words", getter({}))


@pytest.fixture
def client(tmp_path):
    engine = MetadataEngine()
    d = tmp_path / "music" / "Fleetwood Mac" / "Rumours"
    d.mkdir(parents=True)
    for n, title in ((1, "Dreams"), (2, "Go Your Own Way")):
        shutil.copy2(FIXTURES_DIR / "sample.flac", d / f"0{n}.flac")
        engine.update_tags(d / f"0{n}.flac", {"title": title, "artist": "Fleetwood Mac", "albumartist": "Fleetwood Mac",
                                              "album": "Rumours", "tracknumber": str(n), "isrc": "USWB19900001" if n == 1 else None})
    app = create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config"), fetch_playlist=getter(deezer_pages()))
    with TestClient(app) as c:
        c.post("/api/auth/setup", json={"username": "owner", "password": PASSWORD})
        for _ in range(100):
            if c.get("/api/search", params={"q": "dreams"}).json().get("tracks"):
                break
            time.sleep(0.05)
        yield c


def test_a_pasted_list_works_with_every_connection_off(client):
    """No Playlist links, no Soulseek: a pasted list still finds your songs, and makes the playlist."""
    assert client.get("/api/connections").json()["offline"]  # nothing on: Codetta talks to no one
    r = client.post("/api/playlists/import-songs", json={"text": "Fleetwood Mac - Go Your Own Way\nNobody - Nowhere"}).json()
    assert r["found"] == 1 and r["songs"][0]["path"] == "Fleetwood Mac/Rumours/02.flac" and r["songs"][1]["path"] is None
    made = client.post("/api/playlists", json={"name": r["name"], "paths": [s["path"] for s in r["songs"] if s["path"]]}).json()
    assert client.get("/api/yours", params={"view": "playlist", "id": made["id"]}).json()["tracks"][0]["path"] == "Fleetwood Mac/Rumours/02.flac"


def test_a_link_asks_for_its_connection_first(client):
    r = client.post("/api/playlists/import-songs", json={"text": "https://www.deezer.com/playlist/42"})
    assert r.status_code == 428 and "Playlist links" in r.json()["detail"]
    client.put("/api/connections", json={"enabled": {"playlistlinks": True}})
    r = client.post("/api/playlists/import-songs", json={"text": "https://www.deezer.com/playlist/42"}).json()
    assert r["name"] == "Road Trip" and r["found"] == 1
    assert r["songs"][0]["path"] == "Fleetwood Mac/Rumours/01.flac"  # by its ISRC
    assert [s["path"] for s in r["songs"][1:]] == [None, None]
