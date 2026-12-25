"""Moments and "Today so far" on the Stats page (core/moments.py)."""

from datetime import UTC, datetime

from codetta.core.moments import moments, today_so_far
from codetta.core.stats import DAY, SongInfo

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=UTC).timestamp()

SONGS = {f"a/{n}.flac": SongInfo(f"Song {n}", ("Ann",), "First", "al-1", "Ann", (), 180.0) for n in range(1, 5)}
SONGS |= {"b/1.flac": SongInfo("Three", ("Bob",), "Second", "al-2", "Bob", (), 120.0),
          "x.flac": SongInfo("Loose", ("Unknown artist",), duration=60.0)}
OLD = ("gone.flac", NOW - 400 * DAY, "")  # history that began long ago


def of(kind, rows, period="month", **kw):
    return [m for m in moments(sorted(rows, key=lambda r: r[1]), SONGS, NOW, period, **kw) if m["kind"] == kind]


def test_a_song_reaching_a_round_number_shows_the_highest_once():
    rows = [("a/1.flac", NOW - DAY - i * 600, "") for i in range(26)]
    (m,) = of("song", rows)
    assert (m["n"], m["name"], m["path"], m["artist"]) == (25, "Song 1", "a/1.flac", "Ann")
    assert not of("song", rows[:9])
    assert not of("song", [(p, at - 60 * DAY, c) for p, at, c in rows])  # reached, but not in this month
    assert of("song", [(p, at - 60 * DAY, c) for p, at, c in rows], "year")


def test_an_album_heard_all_through_counts_when_its_last_song_plays():
    rows = [(f"a/{n}.flac", NOW - n * DAY, "") for n in range(1, 5)]
    (m,) = of("album", rows)
    assert m["id"] == "al-1" and m["at"] == NOW - DAY
    assert not of("album", rows[1:])
    assert not of("album", [("b/1.flac", NOW - DAY, "")])  # one song isn't an album's worth


def test_first_listens_need_some_history_first():
    assert not of("first", [("b/1.flac", NOW - DAY, "")])  # everything is new on day one
    (m,) = of("first", [OLD, ("b/1.flac", NOW - DAY, ""), ("x.flac", NOW - DAY + 9, "")], folders={"bob": "Bob"})
    assert (m["name"], m["folder"]) == ("Bob", "Bob")


def test_someone_back_after_a_long_time():
    rows = [("b/1.flac", NOW - 400 * DAY + i * 600, "") for i in range(10)]
    (m,) = of("back", [*rows, ("b/1.flac", NOW - DAY, "")])
    assert m["name"] == "Bob" and m["days"] == 398
    assert not of("back", [*rows[:3], ("b/1.flac", NOW - DAY, "")])  # hardly knew them


def test_streaks_and_the_busiest_day_on_your_own_clock():
    (m,) = of("streak", [("a/1.flac", NOW - n * DAY, "") for n in range(8)])
    assert m["n"] == 7 and m["at"] == NOW - DAY
    old = [("a/1.flac", NOW - n * DAY, "") for n in (*range(9), *range(100, 131))]
    assert [m["n"] for m in of("streak", old, "all")] == [30]  # the long one, not the latest
    recent = [("a/1.flac", NOW - n * DAY, "") for n in (*range(8), *range(9, 24))]
    assert [m["n"] for m in of("streak", recent)] == [7] and [m["n"] for m in of("streak", recent, "year")] == [14]
    (m,) = of("busiest", [OLD, *(("gone.flac", NOW - 3 * DAY + i, "") for i in range(30)), *(("gone.flac", NOW - DAY + i, "") for i in range(22))])
    assert m["n"] == 30


def test_six_at_most_and_a_mix_of_kinds_newest_first():
    rows = [OLD, *((f"a/{1 + i % 4}.flac", NOW - 20 * DAY + i * 3600, "") for i in range(420)), ("b/1.flac", NOW - 60, "")]
    out = moments(sorted(rows, key=lambda r: r[1]), SONGS, NOW, "month")
    assert len(out) == 6 and [m["at"] for m in out] == sorted((m["at"] for m in out), reverse=True)
    assert len({m["kind"] for m in out}) >= 4
    assert all("weight" not in m for m in out)
    assert moments([], SONGS, NOW, "all") == []


def test_today_starts_at_your_own_midnight():
    midnight = NOW - 15 * 3600
    rows = [("a/1.flac", midnight - 60, ""), ("a/2.flac", midnight + 60, ""), ("a/3.flac", NOW - 60, ""), ("gone.flac", NOW, "")]
    assert today_so_far(rows, SONGS, NOW) == {"plays": 3, "minutes": 6, "artist": "Ann"}
    assert today_so_far(rows, SONGS, NOW, tz=120)["plays"] == 4  # two hours east, the first one was today too
    assert today_so_far(rows[:2], SONGS, NOW)["artist"] is None  # one song doesn't make a favourite
    assert today_so_far([], SONGS, NOW) == {"plays": 0, "minutes": 0, "artist": None}
