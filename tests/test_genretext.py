"""Links and Markdown in a genre's description (core/genretext.py)."""

import pytest

from codetta.core.genres import genre_key
from codetta.core.genretext import pieces, plain


def pages(*names):
    return {genre_key(n): n for n in names}


MINE = pages("Hip-Hop", "Trap", "Plugg", "Dark Plugg", "House", "Rage", "R&B", "Jazz", "Soul", "Drill")


def links(text, here="Dark Plugg", mine=MINE, **kw):
    return [(p["t"], p["genre"]) for p in pieces(text, mine, here, **kw) if "genre" in p]


def test_the_first_mention_links_and_the_page_itself_never():
    text = "Dark plugg is a subgenre of Plugg that grew out of hip hop. Plugg and dark plugg share plugg producers."
    assert links(text) == [("Plugg", "Plugg"), ("hip hop", "Hip-Hop")]
    assert "".join(p["t"] for p in pieces(text, MINE, "Dark Plugg")) == text  # not a letter lost
    assert links("Dark plugg came from it.", here="Plugg") == [("Dark plugg", "Dark Plugg")]


def test_other_spellings_and_names_of_a_genre_you_have():
    assert links("Rhythm and blues, then R&B again") == [("Rhythm and blues", "R&B")]
    assert links("a kind of hip hop music") == [("hip hop", "Hip-Hop")]


def test_the_page_gets_both_texts_the_same_way(tmp_path):
    from fastapi.testclient import TestClient

    from codetta.web.app import Settings, create_app
    from tests.test_yours import wait_for_index
    from tests.test_genretree import library
    with TestClient(create_app(Settings(music_dir=library(tmp_path), config_dir=tmp_path / "config", auth=False))) as c:
        wait_for_index(c, 6)
        c.put("/api/genres/info", json={"name": "UK Drill", "text": "A subgenre of trap, **loud**. Trap from London."})
        d = c.get("/api/genres/info", params={"name": "UK Drill"}).json()
        assert d["own"].startswith("A subgenre of trap, **loud**")  # what you edit is what you wrote
        assert [p for p in d["own_parts"] if len(p) > 1] == [{"t": "trap", "genre": "Trap"}, {"t": "loud", "b": True}]
        assert c.post("/api/genres/lines", json={"names": ["UK Drill"], "lang": "en"}).json()["lines"]["UK Drill"]["text"] == \
            "A subgenre of trap, loud. Trap from London."


def test_a_genre_you_dont_have_keeps_its_words_together():
    assert links("It borrows from trap metal.") == []


@pytest.mark.parametrize("text", ["Made in a house in Atlanta, full of rage.", "House parties were common.",
                                  "They drill holes. The soul of the city.", "a style from the house next door"])
def test_everyday_words_stay_words(text):
    assert links(text) == []


@pytest.mark.parametrize(("text", "name"), [("a subgenre of house", "House"), ("rappers of the Rage era", "Rage"), ("early drill music", "Drill"),
                                            ("a mix of jazz and soul", "Soul"), ("un subgénero del trap", "Trap"), ("the trap scene", "Trap")])
def test_everyday_words_about_music_link(text, name):
    assert name in [g for _, g in links(text)]


def test_markdown_in_your_own_text_only():
    text = "**Dark** and *slow*, from [[plugg|this sound]] and [[Polka]]. See [more](https://example.org/a_(b)). Plugg again."
    parts = pieces(text, MINE, "Dark Plugg", markdown=True)
    assert parts[0] == {"t": "Dark", "b": True} and {"t": "slow", "i": True} in parts
    assert {"t": "this sound", "genre": "Plugg"} in parts and {"t": "Polka"} in parts
    assert {"t": "more", "url": "https://example.org/a_(b)"} in parts
    assert sum(p.get("genre") == "Plugg" for p in parts) == 1  # yours is the one link
    assert pieces("**x** [[Plugg]]", {}, "") == [{"t": "**x** [[Plugg]]"}]  # Wikipedia's stays as it's written
    assert {"t": "Plugg", "b": True, "genre": "Plugg"} in pieces("**[[Plugg]]**", MINE, "", markdown=True)
    assert plain(text) == "Dark and slow, from this sound and Polka. See more. Plugg again."


@pytest.mark.parametrize("text", ["5 * 3 * 2 and snake_case_name", "[x](javascript:alert(1))", "[x](data:text/html,1)", "<b onclick=x>hi</b>", "** not bold **", "[[]] [ [ ]("])
def test_what_isnt_markdown_stays_as_written(text):
    parts = pieces(text, MINE, "", markdown=True)
    assert "".join(p["t"] for p in parts) == text and not any({"url", "b", "i"} & p.keys() for p in parts)


@pytest.mark.parametrize("text", ["*" * 5000, "[[" * 2500, "_a" * 2500, "**a" * 1600, "[a](https://" * 400, "a " * 2500, "[" * 5000])
def test_a_strange_text_never_holds_the_server_up(text):
    import time
    start = time.monotonic()
    pieces(text, MINE, "", markdown=True)
    assert time.monotonic() - start < 2
