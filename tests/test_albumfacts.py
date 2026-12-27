"""The facts beside an album's title: label, kind of release, edition, explicit, discs."""

from codetta.core.albumfacts import album_facts, edition


def test_edition_is_read_from_the_end_of_the_name():
    assert edition("Grand Theft Auto VI: The Album (deluxe edition)") == "Deluxe edition"
    assert edition("Rumours [2004 Remaster]") == "2004 Remaster"
    assert edition("In Rainbows") == ""
    assert edition("Songs (About You)") == ""  # a bracket that isn't an edition
    assert edition("(Deluxe) Something Else") == ""  # only at the end


def test_facts_from_tags():
    songs = [{"releasetype": ["album", "soundtrack"], "compilation": ["1"], "label": ["Atlantic"], "itunesadvisory": ["1"],
              "discnumber": ["1/2"], "date": ["2026-11-20"], "media": ["CD"], "originaldate": ["2026-11-20"]},
             {"itunesadvisory": ["0"], "discnumber": ["2/2"]}]
    f = album_facts("The Album (deluxe edition)", songs)
    assert f == {"labels": ["Atlantic"], "types": ["soundtrack", "compilation"], "edition": "Deluxe edition", "explicit": "explicit",
                 "discs": 2, "media": "CD", "date": "2026-11-20", "original": "", "version": "", "country": [], "more": {}}


def test_plain_album_says_little():
    f = album_facts("Rumours", [{"releasetype": ["album"], "discnumber": ["1"], "date": ["2004"], "originaldate": ["1977-02-04"]}])
    assert f["types"] == [] and f["discs"] == 0 and f["explicit"] == "" and f["date"] == "" and f["original"] == "1977"
    assert album_facts("Nothing", [])["labels"] == []
    assert album_facts("Kids", [{"itunesadvisory": ["2"]}, {"itunesadvisory": ["2"]}])["explicit"] == "clean"
    assert album_facts("One label, with a comma", [{"label": ["Rough Trade, Ltd."]}])["labels"] == ["Rough Trade, Ltd."]


def test_the_songs_that_have_a_tag_speak_for_the_album_when_they_agree():
    rest = {"releasetype": ["ep"], "releasecountry": ["XW"], "media": ["Digital Media"], "musicbrainz_albumcomment": ["demo tape"]}
    f = album_facts("GS1", [{}, rest, rest])
    assert f["types"] == ["ep"] and f["country"] == ["XW"] and f["media"] == "Digital Media" and f["version"] == "Demo tape"
    f = album_facts("GS1", [{}, rest, {"releasecountry": ["US"], "releasetype": ["live"], "media": ["CD"], "musicbrainz_albumcomment": ["x"]}])
    assert f["types"] == [] and f["country"] == [] and f["media"] == "" and f["version"] == ""
    assert album_facts("A (deluxe edition)", [{"musicbrainz_albumcomment": ["Deluxe Edition"]}])["version"] == ""  # its name says so already
    assert album_facts("A", [{"releasecountry": ["GB; us; Mars"]}])["country"] == ["GB", "US"]


def test_the_extra_tags_are_there_only_when_filled_in():
    song = {"catalognumber": ["ABC 1"], "comment": ["Ripped, with care"], "language": ["eng"], "mood": ["Calm; Dark"], "barcode": [""]}
    assert album_facts("A", [song, song])["more"] == {"catalog": ["ABC 1"], "comment": ["Ripped, with care"], "language": ["eng"], "mood": ["Calm", "Dark"]}
    assert len(album_facts("A", [{"comment": ["x" * 500]}])["more"]["comment"][0]) == 80
