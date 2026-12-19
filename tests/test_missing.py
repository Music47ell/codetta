"""Missing albums from an artist: what MusicBrainz lists that the library doesn't have."""

import urllib.parse

from codetta.core import missing
from tests.test_musicbrainz import album_dir, make_client  # noqa: F401 (fixtures)

AID = "77777777-7777-4777-8777-777777777777"
OTHER = "88888888-8888-4888-8888-888888888888"


def rg(n, title, kind="Album", secondary=(), date="2020-01-01"):
    return {"id": f"99999999-0000-4000-8000-{n:012d}", "title": title, "primary-type": kind,
            "secondary-types": list(secondary), "first-release-date": date,
            "artist-credit": [{"name": "Coda Tester", "joinphrase": "", "artist": {"id": AID, "name": "Coda Tester"}}]}


GROUPS = [
    rg(1, "Fixture Album (Deluxe Edition)", date="2024-03-01"),  # had: same title without the suffix
    rg(2, "Second Album", date="2022-05-01"),
    rg(3, "Little EP", "EP", date="2021-01-01"),
    rg(4, "Live at Home", secondary=["Live"], date="2019-01-01"),
    rg(5, "A Single", "Single"),
    rg(6, "Interviews", secondary=["Interview"]),
    rg(7, "Next Year", date="2099-01-01"),
]


class FakeMB:
    def __init__(self, artists=None):
        self.urls = []
        self.artists = artists if artists is not None else [{"id": AID, "name": "Coda Tester", "score": 100}]

    def __call__(self, url):
        self.urls.append(url)
        path = urllib.parse.urlparse(url).path
        if path.endswith("/artist"):
            return {"artists": self.artists}
        if path.endswith("/release-group"):
            return {"release-groups": GROUPS}
        return None


def titles(d):
    return [a["title"] for a in d["albums"]]


def test_kinds():
    assert missing.kind_of({"type": "Album"}) == "album"
    assert missing.kind_of({"type": "EP"}) == "ep"
    assert missing.kind_of({"type": "Album", "secondary": ["Live"]}) == "other"
    assert missing.kind_of({"type": "Album", "secondary": ["Mixtape/Street"]}) == "other"
    assert missing.kind_of({"type": "Single"}) is None
    assert missing.kind_of({"type": "Album", "secondary": ["Interview"]}) is None


def test_one_namesake_only():
    assert missing.pick_artist("Genesis", [{"id": AID, "name": "Genesis", "score": 100}]) == AID
    two = [{"id": AID, "name": "Genesis", "score": 100}, {"id": OTHER, "name": "Genesis", "score": 100}]
    assert missing.pick_artist("Genesis", two) is None  # which one? Don't guess
    assert missing.pick_artist("Genesis", [{"id": AID, "name": "Genesis Owens", "score": 95}]) is None


def test_owned_by_release_group_title_and_collaboration():
    tracks = [("Jeezy & Metro Boomin/Abominable/01.flac", {"tags": {
        "album": ["Abominable"], "albumartist": ["Jeezy & Metro Boomin"], "musicbrainz_releasegroupid": [OTHER]}})]
    o = missing.Owned(tracks)
    assert o.has({"id": OTHER, "title": "Anything"}, "Someone")  # its release group
    assert o.has({"id": AID, "title": "Abominable (Deluxe)"}, "Jeezy")  # each artist in the credit
    assert o.has({"id": AID, "title": "Abominable"}, "Metro Boomin")
    assert not o.has({"id": AID, "title": "Abominable"}, "Future")
    tm = missing.Owned([("Jeezy/TM101/01.flac", {"tags": {"album": ["Thug Motivation 101"], "albumartist": ["Jeezy"]}}),
                        ("Jeezy/Live/01.flac", {"tags": {"album": ["Live"], "albumartist": ["Jeezy"]}})])
    assert tm.has({"id": AID, "title": "Let’s Get It: Thug Motivation 101"}, "Jeezy")  # the part after the colon
    assert not tm.has({"id": AID, "title": "Live: Something Else Entirely"}, "Jeezy")  # "live" is too short to go by


def test_artist_id_from_the_albums_tags():
    t = lambda folder, ids: (f"{folder}/01.flac", {"tags": {"musicbrainz_albumartistid": ids}})
    o = missing.Owned([t("Jeezy/A", [AID]), t("Jeezy/B", [AID, OTHER]), t("Jeezy/C", [AID])])
    assert o.artist_id("Jeezy") == AID
    assert missing.Owned([t("X/A", [AID, OTHER])]).artist_id("X") is None  # a tie: not sure


def test_route_lists_studio_albums_then_more(make_client):
    c = make_client(fake=FakeMB())
    d = c.get("/api/artists/missing", params={"folder": "Coda Tester"}).json()
    assert d["available"] and d["artist"]["id"] == AID
    # Newest first; the one you have, the single, the interview and next year's are left out.
    assert titles(d) == ["Second Album"]
    assert titles(c.get("/api/artists/missing", params={"folder": "Coda Tester", "show": "ep"}).json()) == ["Second Album", "Little EP"]
    assert titles(c.get("/api/artists/missing", params={"folder": "Coda Tester", "show": "all"}).json()) == [
        "Second Album", "Little EP", "Live at Home"]


def test_cached_dismissed_and_have(make_client):
    fake = FakeMB()
    c = make_client(fake=fake)
    c.get("/api/artists/missing", params={"folder": "Coda Tester", "show": "all"})
    asked = len(fake.urls)
    c.get("/api/artists/missing", params={"folder": "Coda Tester", "show": "all"})
    assert len(fake.urls) == asked  # a week from memory
    gid = "99999999-0000-4000-8000-000000000002"
    assert c.post("/api/artists/missing/dismiss", json={"id": gid}).status_code == 200
    assert c.post("/api/artists/missing/have", json={"id": "99999999-0000-4000-8000-000000000003", "folder": "Nope"}).status_code == 422
    c.post("/api/artists/missing/have", json={"id": "99999999-0000-4000-8000-000000000003", "folder": "Coda Tester/Fixture Album"})
    d = c.get("/api/artists/missing", params={"folder": "Coda Tester", "show": "all"}).json()
    assert titles(d) == ["Live at Home"] and d["hidden"] == 2
    assert c.post("/api/artists/missing/restore").json()["restored"] == 2
    assert len(titles(c.get("/api/artists/missing", params={"folder": "Coda Tester", "show": "all"}).json())) == 3


def test_nothing_when_unsure_off_or_not_an_artist_folder(make_client):
    c = make_client(fake=FakeMB(artists=[]))
    assert c.get("/api/artists/missing", params={"folder": "Coda Tester"}).json() == {"available": False, "albums": []}
    assert c.get("/api/artists/missing", params={"folder": "Nope"}).status_code == 404
    c.put("/api/connections", json={"enabled": {"musicbrainz": False}})
    assert c.get("/api/artists/missing", params={"folder": "Coda Tester"}).json()["available"] is False
    assert c.post("/api/artists/missing/dismiss", json={"id": "not-an-id"}).status_code == 422
