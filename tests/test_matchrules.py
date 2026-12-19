"""Rules after every match: Fill-a-tag rules saved in Settings that run in the match's own preview,
write and undo (Match on MusicBrainz, the Inbox, Auto-match)."""

import json

import pytest

from codetta.core import matchrules, patterns
from codetta.core.matchrules import RuleStore
from tests.test_musicbrainz import FOLDER, REL, make_client, album_dir, tags  # noqa: F401 (fixtures)

SORT = {"tag": "albumartistsort", "pattern": "$swapprefix({albumartist})"}


def rules(*pairs):
    return [(matchrules.Rule(t, p), patterns.parse(p)) for t, p in pairs]


def test_rules_run_in_order_and_see_each_other():
    got = matchrules.run(rules(("albumartist", "The {albumartist}"), ("albumartistsort", "$swapprefix({albumartist})")),
                         "a.flac", {"albumartist": ["Beatles"]}, "flac", False)
    assert got == {"albumartist": ["The Beatles"], "albumartistsort": ["Beatles, The"]}


def test_an_empty_result_leaves_the_tag_alone_and_same_value_is_no_change():
    tags_ = {"title": ["Song"], "comment": ["keep"]}
    assert matchrules.run(rules(("comment", "{label}")), "a.flac", tags_, "flac", False) == {}
    assert matchrules.run(rules(("title", "{title}")), "a.flac", tags_, "flac", False) == {}


def test_a_rule_on_a_multi_value_tag_keeps_every_value():
    got = matchrules.run(rules(("artist", "$upper({artist})")), "a.flac", {"artist": ["Ann", "Bob"]}, "flac", False)
    assert got == {"artist": ["ANN", "BOB"]}


def test_store_checks_rules_and_survives_a_bad_file(tmp_path):
    f = tmp_path / "match-rules.json"
    store = RuleStore(f)
    store.set([SORT, {"tag": "catno", "pattern": "{catalognumber}", "on": False}])
    assert [(r.tag, r.on) for r in RuleStore(f).rules] == [("albumartistsort", True), ("catalognumber", False)]
    for bad in ([{"tag": "albumartistsort", "pattern": "$nope({x})"}], [{"tag": "", "pattern": "{a}"}],
                [{"tag": "coverart", "pattern": "{a}"}], [{"tag": "a", "pattern": "  "}], [SORT] * 21):
        with pytest.raises((ValueError, patterns.PatternError)):
            store.set(bad)
    assert len(RuleStore(f).rules) == 2  # a refused change keeps what was there
    f.write_text(json.dumps({"rules": [SORT, {"tag": "x", "pattern": "$nope("}, "junk"]}))
    assert [r.tag for r in RuleStore(f).rules] == ["albumartistsort"]
    f.write_text("not json")
    assert RuleStore(f).rules == []


def test_rules_api_is_private_and_validates(make_client):
    c = make_client()
    assert c.get("/api/match-rules").json()["rules"] == []
    assert c.put("/api/match-rules", json={"rules": [{"tag": "date", "pattern": "$left({date},"}]}).status_code == 422
    assert c.put("/api/match-rules", json={"rules": [SORT]}).json()["rules"] == [{**SORT, "on": True}]
    c.post("/api/auth/logout")
    assert c.get("/api/match-rules").status_code == 401
    assert c.put("/api/match-rules", json={"rules": []}).status_code == 401


def test_a_match_runs_the_rules_in_its_preview_write_and_undo(make_client):
    c = make_client()
    c.put("/api/match-rules", json={"rules": [
        {"tag": "date", "pattern": "$left({date},4)"},
        {"tag": "comment", "pattern": "{label}[ {catalognumber}]"},
        {"tag": "grouping", "pattern": "never", "on": False},
    ]})
    p = c.post("/api/musicbrainz/preview", json={"folder": FOLDER, "release": REL}).json()
    flac = next(f for f in p["files"] if f["path"].endswith("01.flac"))
    # The release says 2024-03-01; the rule makes it 2024, which this file already has: no change.
    assert "date" not in flac["changes"]
    assert flac["changes"]["comment"]["new"] == ["Fixture Records CODA-001"]
    assert flac["rules"] == ["comment"] and "grouping" not in flac["changes"]
    without = c.post("/api/musicbrainz/preview", json={"folder": FOLDER, "release": REL, "rules": False}).json()
    assert next(f for f in without["files"] if f["path"].endswith("01.flac"))["changes"]["date"]["new"] == ["2024-03-01"]
    before = tags(c, "01.flac")
    c.post("/api/musicbrainz/apply", json={"folder": FOLDER, "release": REL})
    after = tags(c, "01.flac")
    assert after["date"] == ["2024"] and after["comment"] == ["Fixture Records CODA-001"]
    assert after["musicbrainz_albumid"] == [REL]
    entries = c.get("/api/activity").json()
    assert len(entries) == 1  # one write, one undo
    c.post(f"/api/activity/{entries[0]['id']}/undo")
    assert tags(c, "01.flac") == before


def test_rules_off_for_a_match_and_fill_mode_keeps_existing_tags(make_client):
    c = make_client()
    c.put("/api/match-rules", json={"rules": [{"tag": "comment", "pattern": "{label}"}]})
    p = c.post("/api/musicbrainz/preview", json={"folder": FOLDER, "release": REL, "rules": False}).json()
    assert all("comment" not in f["changes"] and f["rules"] == [] for f in p["files"])
    c.patch("/api/tracks", json={"paths": [f"{FOLDER}/01.flac"], "changes": {"comment": "mine"}})
    p = c.post("/api/musicbrainz/preview", json={"folder": FOLDER, "release": REL, "mode": "fill"}).json()
    flac = next(f for f in p["files"] if f["path"].endswith("01.flac"))
    mp3 = next(f for f in p["files"] if f["path"].endswith("02.mp3"))
    assert "comment" not in flac["changes"] and mp3["changes"]["comment"]["new"] == ["Fixture Records"]


def test_a_refresh_with_nothing_new_offers_nothing_from_the_rules(make_client):
    c = make_client()
    c.post("/api/musicbrainz/apply", json={"folder": FOLDER, "release": REL})
    c.put("/api/match-rules", json={"rules": [{"tag": "comment", "pattern": "{label}"}]})
    p = c.post("/api/musicbrainz/preview", json={"folder": FOLDER, "refresh": True}).json()
    assert not any(f["changes"] for f in p["files"])
