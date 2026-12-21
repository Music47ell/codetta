"""Artist pages in Home (core/artistpages.py and /api/yours?view=artist)."""

from codetta.core import artistpages
from codetta.core.subsonic import Catalog, artist_id
from codetta.web.routes.listening import tagged_library


def song(path, title, artist, album, albumartist, n, year="2020", **extra):
    tags = {"title": [title], "artist": artist if isinstance(artist, list) else [artist], "album": [album],
            "albumartist": [albumartist], "tracknumber": [str(n)], "date": [year], **{k: [v] if isinstance(v, str) else v for k, v in extra.items()}}
    return (path, 1000, 1e18, {"tags": tags, "duration": 180})


ROWS = [
    # Jeezy alone, and Jeezy & Metro Boomin together (one album credited to both)
    song("Jeezy/TM101/01.flac", "Go Getta", "Jeezy", "TM101", "Jeezy", 1, "2005"),
    song("Jeezy/TM101/02.flac", "Soul Survivor", "Jeezy feat. Akon", "TM101", "Jeezy", 2, "2005"),
    song("Jeezy/Recession/01.flac", "Crazy World", "Jeezy", "The Recession", "Jeezy", 1, "2008"),
    song("Jeezy & Metro Boomin/Pressure/01.flac", "Pressure", "Jeezy & Metro Boomin", "Pressure", "Jeezy & Metro Boomin", 1, "2026"),
    song("Jeezy & Metro Boomin/Pressure/02.flac", "Heat", "Jeezy & Metro Boomin", "Pressure", "Jeezy & Metro Boomin", 2, "2026"),
    song("Metro Boomin/Heroes/01.flac", "Superhero", "Metro Boomin", "Heroes & Villains", "Metro Boomin", 1, "2022"),
    # A band with "&" in its name stays one artist
    song("Simon & Garfunkel/Bookends/01.flac", "America", "Simon & Garfunkel", "Bookends", "Simon & Garfunkel", 1, "1968"),
    song("Simon & Garfunkel/Bridge/01.flac", "The Boxer", "Simon & Garfunkel", "Bridge over Troubled Water", "Simon & Garfunkel", 1, "1970"),
    # A single (its release type says so) and a compilation
    song("Jeezy/Put On/01.flac", "Put On", "Jeezy", "Put On", "Jeezy", 1, "2008", releasetype="single"),
    song("Various/Hits/01.flac", "Hit", "Akon", "Hits", "Various Artists", 1, "2010"),
]


def pages():
    cat = Catalog(ROWS)
    lib = tagged_library(cat)
    return cat, artistpages.build(cat, lib["albums"], lib["songs"], {})


def names(cat, ids):
    return [cat.albums[a].name for a in ids]


def test_a_collaboration_is_on_both_artists_pages():
    cat, p = pages()
    jeezy, metro = p[artist_id("Jeezy")], p[artist_id("Metro Boomin")]
    assert "Pressure" in names(cat, jeezy.albums) and "Pressure" in names(cat, metro.albums)
    pressure = next(a for a in jeezy.albums if cat.albums[a].name == "Pressure")
    assert jeezy.with_[pressure] == ["Metro Boomin"] and metro.with_[pressure] == ["Jeezy"]
    assert artist_id("Jeezy & Metro Boomin") not in p  # the duo's folder isn't an artist of its own


def test_a_band_with_an_ampersand_stays_whole():
    cat, p = pages()
    assert artist_id("Simon & Garfunkel") in p and artist_id("Simon") not in p and artist_id("Garfunkel") not in p
    assert len(p[artist_id("Simon & Garfunkel")].albums) == 2


def test_a_featured_artist_appears_on_the_album():
    cat, p = pages()
    akon = p[artist_id("Akon")]
    assert set(names(cat, akon.appears)) == {"TM101", "Hits"}  # featured, and on a compilation
    assert not akon.albums
    assert artist_id("Various Artists") not in p


def test_singles_are_told_apart_from_albums():
    cat, _ = pages()
    put_on = next(a for a in cat.albums.values() if a.name == "Put On")
    tm101 = next(a for a in cat.albums.values() if a.name == "TM101")
    assert artistpages.kind_of(put_on.tags, 1) == "single"
    assert artistpages.kind_of(tm101.tags, 2) == "single"  # no release type, two songs: short enough to be one
    assert artistpages.kind_of({"releasetype": ["album"]}, 2) == "album"
    assert artistpages.kind_of({"releasetype": ["EP"]}, 5) == "ep"
    assert artistpages.kind_of({}, 12) == "album"
