"""Mixes: playlists that build themselves from how you listen (Your music, and every music app).

Plain functions over plain data, so each mix can be tested on its own: the songs in the library
(``SongInfo``), what someone played (marks: all-time counts, favourites, last play; the play history
from ``Listening.play_history``) and the time. The web layer caches the result for the day.

Rules every mix follows:
- **Names never change.** A music app keeps a pinned playlist by its name and ID, so "Genre Mix 1"
  stays "Genre Mix 1"; the genre it's about this week goes in the description (and on its card).
- **Contents are stable until the mix says it's updated.** Randomness is seeded by the day, week or
  month, never the clock, so the same inputs give the same mix and playing a song doesn't reshuffle
  anything mid-afternoon. Every description ends by saying when it's updated (``UPDATED``).
- **Honest descriptions.** A mix that doesn't know enough yet says so ("Still learning…").
- **No album takes over:** at most ``PER_ALBUM`` songs from one album in a mixed playlist.
- **Your clock.** Times of day, days, weeks and months are the listener's own, daylight saving and
  all: a time zone name from their browser (``zone``), or a fixed offset from older pages.
- **One genre, however it's spelled** ("Hip-Hop", "Hip Hop"): see ``core/genres.py``.

Custom mixes (``Recipe``, up to ``CUSTOM_SLOTS`` each) are the same machinery with the listener's own
choices: which years, genres, artists and tempo, how much to favour what they love, and how long.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from codetta.core.genres import genre_key
from codetta.core.genretree import family_of

DAY = 86400
SIZE = 50
SIZES = (25, 50, 100, 200)  # what a mix's length can be, in songs (Settings → Listening → Mixes)
HOURS = (1, 2, 3, 5)  # or in hours
MAX_SONGS = 500  # "as many as fit" still stops here: music apps and phones slow down past it
PER_ALBUM = 3
PER_ARTIST = 4  # in a custom mix that isn't about chosen artists
LEARNING_PLAYS = 150  # plays in the history before the time-of-day mixes use it
QUIET_PLAYS = 8  # plays at one time of day before its mix is about that time of day
HALF_LIFE = 14 * DAY  # a play counts half as much every two weeks: the time-of-day mixes follow what you play lately
SLOTS = {"genre": 3, "artist": 3}
ENOUGH = {"genre": 8, "artist": 5}  # songs a subject needs (after the per-album limit) to make a mix
ALBUM_LIMIT = {"genre": PER_ALBUM, "artist": 6}
POOL = {"genre": 9, "artist": 15}  # the deeper pool each kind rotates through, a slot-full a week
TIMES = (("morning", "Morning Mix", 5, 12), ("afternoon", "Afternoon Mix", 12, 17), ("evening", "Evening Mix", 17, 22), ("night", "Night Mix", 22, 5))
CUSTOM_SLOTS = 3
TOP_ENOUGH = 10  # songs played in a week, month or year before its mix is made

# Whole sentences, so the page can translate them (Settings → Language). A mix's description is its
# note, then when it's updated.
UPDATED = {"daily": "Updated daily.", "weekly": "Updated weekly, on Mondays.", "monthly": "Updated monthly, on the 1st.",
           "library": "Updated as new music arrives."}
LEARNING = "Still learning when you listen to what, so for now this is built from your most played music. It gets more personal over the next few weeks."
KNOWN = {"morning": "Built from what you actually play in the morning.",
         "afternoon": "Built from what you actually play in the afternoon.",
         "evening": "Built from what you actually play in the evening.",
         "night": "Built from what you actually play at night."}
QUIET = {"morning": "You don't play much in the morning yet, so for now this is mostly your most played music.",
         "afternoon": "You don't play much in the afternoon yet, so for now this is mostly your most played music.",
         "evening": "You don't play much in the evening yet, so for now this is mostly your most played music.",
         "night": "You don't play much at night yet, so for now this is mostly your most played music."}
FEW = "You don't play much at this time of day yet, so it adds more by the artists you do play then."
ABOUT = {"genre": "Your favourites in this genre, and some you haven't played.",
         "artist": "Their songs you play most, and the deeper cuts."}
NOTES = {
    "onrepeat": "What you've played again and again in the last 30 days.",
    "onrepeat-learning": "Still learning what you play on repeat, so for now this is your most played music of the last 30 days. It gets sharper over the next week.",
    "rediscover": "Songs you've hardly played, close to what you've been playing lately.",
    "essentials": "Your most played songs of all time.",
    "new": "The newest music in your library, newest first.",
    "gems": "Songs you played once or twice, then left alone for months.",
    "daily": "A bit of everything: mostly your favourites and most played, some you've played only once or twice, and a few you haven't played yet.",
    "weekly": "Your most played songs last week.",
    "monthly": "Your most played songs last month.",
    "yearly": "Your most played songs this year so far.",
    "yearly-last": "Your most played songs last year.",
}
# What someone can switch off (Settings → Listening → Mixes), in the order it's listed: each
# time-of-day mix on its own, then each kind of mix. ("time" switched all four off before 0.19.0.)
FAMILIES = ("morning", "afternoon", "evening", "night", "onrepeat", "rediscover", "essentials", "new", "gems", "genre", "artist",
            "daily", "weekly", "monthly", "yearly", "custom")
FIRST_FAMILIES = FAMILIES[:11]  # the ones there were before Daily and the rest: settings saved then knew only these
DEFAULT_OFF = ("daily", "weekly", "monthly", "yearly")  # made only for those who switch them on
TIME_KEYS = ("morning", "afternoon", "evening", "night")
FAVOUR = ("standard", "only", "none")  # a custom mix: lean towards favourites, only favourites, or none of them
FRESH = ("day", "week", "month")


@dataclass
class SongInfo:
    path: str
    artist: str  # the album artist, as it reads
    artist_key: str  # the same artist whatever the spelling (the music-app artist ID)
    album_key: str
    genres: list[str] = field(default_factory=list)
    year: int | None = None
    added: float = 0.0
    secs: float = 0.0  # how long it plays
    bpm: float = 0.0  # its tempo, when it's tagged
    artist_keys: tuple[str, ...] = ()  # everyone it's by (song and album artists' IDs); artist_key alone when empty


@dataclass
class Mark:
    plays: int = 0
    starred: float | None = None
    last_played: float | None = None
    rating: int | None = None  # 1-5 stars


def unwanted(m: Mark | None) -> bool:
    """One star: "never play me this". It stays out of every mix (its album still has it)."""
    return m is not None and m.rating == 1


def liked(marks: dict[str, Mark]) -> set[str]:
    """Songs a mix leans towards: favourites, and those rated four or five stars."""
    return {p for p, m in marks.items() if m.starred or (m.rating or 0) >= 4}


@dataclass
class Mix:
    id: str  # stable: "morning", "genre-1", "custom-2"…
    family: str
    name: str  # stable too (a custom mix's is the listener's)
    description: str  # note, subject and when it's updated, for music apps
    paths: list[str]
    subject: str = ""  # what it's about this week ("Hip hop", "Radiohead"), shown big on its card
    note: str = ""  # the description without the subject or update (the page shows them apart, and translates this)
    updated: str = ""  # a key of UPDATED


@dataclass
class Length:
    """How long a mix is: a number of songs, or about this many minutes (then up to ``MAX_SONGS``)."""
    songs: int = SIZE
    minutes: int = 0

    @classmethod
    def read(cls, d: dict | None) -> Length:
        d = d or {}
        minutes = int(d.get("minutes") or 0)
        if minutes:
            return cls(MAX_SONGS, max(10, min(minutes, 24 * 60)))
        songs = d.get("songs")
        return cls(MAX_SONGS if songs == "all" else max(5, min(int(songs or SIZE), MAX_SONGS)))


# Recreate a mix (its page's ⟳): per mix, for one person. Fresh picks draw again today; the rest are
# choices kept from now on or just for today. Each mix uses the ones that mean something for it.
LEANS = {"week": 4 * DAY, "recent": 14 * DAY, "all": 5 * 365 * DAY}  # how fast an old play counts less (time of day)
FAVOUR_SHARES = {"standard": (0.6, 0.25), "more": (0.8, 0.15), "fewer": (0.35, 0.35)}  # the Daily Mix: loved, played once or twice
FAVOUR_BONUS = {"standard": 5, "more": 15, "fewer": 0}  # genre and artist mixes: what a favourite adds
CAN_FRESH = {"time", "daily", "rediscover", "gems", "genre", "artist"}  # mixes with a random part to draw again
CAN_FAVOUR = {"daily", "genre", "artist"}
CAN_LEAN = {"time"}


@dataclass
class Tweak:
    length: Length | None = None  # None: the length in Settings
    spin: int = 0  # how many times fresh picks were asked for today
    favour: str = "standard"
    lean: str = "recent"


@dataclass
class Recipe:
    """A custom mix: what goes in (every choice must match; within one, any of its values) and how it's ranked."""
    slot: int
    name: str = ""
    decades: list[int] = field(default_factory=list)
    years: tuple[int, int] | None = None  # from, to (either may be 0: open)
    genres: list[str] = field(default_factory=list)  # as chosen; matched by genre_key
    artists: list[str] = field(default_factory=list)  # artist IDs
    artist_names: list[str] = field(default_factory=list)
    bpm: tuple[int, int] | None = None
    favour: str = "standard"
    fresh: str = "week"
    length: Length = field(default_factory=Length)
    on: bool = True  # switched off in Settings: kept, but not made

    @property
    def title(self) -> str:
        return self.name.strip() or f"Custom Mix {self.slot}"

    @classmethod
    def read(cls, d: dict) -> Recipe:
        years = d.get("years")
        bpm = d.get("bpm")
        return cls(slot=int(d.get("slot") or 1), name=str(d.get("name") or "")[:60],
                   decades=sorted({int(x) for x in d.get("decades") or [] if 1000 <= int(x) <= 2900})[:30],
                   years=(int(years[0] or 0), int(years[1] or 0)) if years and any(years) else None,
                   genres=[str(g)[:200] for g in d.get("genres") or []][:50],
                   artists=[str(a)[:80] for a in d.get("artists") or []][:50],
                   artist_names=[str(a)[:300] for a in d.get("artist_names") or []][:50],
                   bpm=(int(bpm[0] or 0), int(bpm[1] or 999)) if bpm else None,
                   favour=d.get("favour") if d.get("favour") in FAVOUR else "standard",
                   fresh=d.get("fresh") if d.get("fresh") in FRESH else "week",
                   length=Length.read(d.get("length")), on=d.get("on", True) is not False)

    def dump(self) -> dict:
        ln = {"minutes": self.length.minutes} if self.length.minutes else {"songs": "all" if self.length.songs >= MAX_SONGS else self.length.songs}
        return {"slot": self.slot, "name": self.name, "decades": self.decades, "years": list(self.years) if self.years else None,
                "genres": self.genres, "artists": self.artists, "artist_names": self.artist_names,
                "bpm": list(self.bpm) if self.bpm else None, "favour": self.favour, "fresh": self.fresh, "length": ln, "on": self.on}


# ---- Time ----------------------------------------------------------------------------------------------

def zone(tz: int | str | tzinfo | None) -> tzinfo:
    """The listener's clock: a time zone ("Europe/London", daylight saving and all), or a fixed offset
    in minutes (what pages sent before), or UTC."""
    if isinstance(tz, tzinfo):
        return tz
    if isinstance(tz, str):
        try:
            return ZoneInfo(tz) if tz else UTC
        except (ZoneInfoNotFoundError, ValueError):
            return UTC
    return timezone(timedelta(minutes=int(tz or 0))) if tz else UTC


def _local(ts: float, tz) -> datetime:
    return datetime.fromtimestamp(ts, zone(tz))


def week_key(now: float, offset_minutes=0) -> int:
    """A number that goes up by one every Monday (local time)."""
    iso = _local(now, offset_minutes).isocalendar()
    return iso.year * 53 + iso.week


def day_key(now: float, offset_minutes=0) -> str:
    return _local(now, offset_minutes).date().isoformat()


def month_key(now: float, tz=0) -> str:
    return _local(now, tz).strftime("%Y-%m")


def _start(d: date, tz) -> float:
    return datetime(d.year, d.month, d.day, tzinfo=zone(tz)).timestamp()


def history_since(now: float, tz=0) -> float:
    """How far back the mixes look: six months, or to the start of last year for the Yearly Mix in January."""
    today = _local(now, tz).date()
    return min(now - 180 * DAY, _start(date(today.year - (1 if today.month == 1 else 0), 1, 1), tz))


# ---- Helpers ----------------------------------------------------------------------------------------

def _spread(paths: Iterable[str], album_of: dict[str, str], limit: int = SIZE, per_album: int = PER_ALBUM) -> list[str]:
    out, per = [], Counter()
    for p in paths:
        a = album_of.get(p, p)
        if per[a] >= per_album:
            continue
        per[a] += 1
        out.append(p)
        if len(out) >= limit:
            break
    return out


def _fit(paths: list[str], length: Length, secs_of: dict[str, float]) -> list[str]:
    """``paths`` cut to the mix's length: a number of songs, or the songs that come closest to the time."""
    if not length.minutes:
        return paths[:length.songs]
    want, out, total = length.minutes * 60, [], 0.0
    for p in paths:
        s = secs_of.get(p) or 210  # a song of unknown length: about three and a half minutes
        if total + s > want + 90 and total >= want - 240:
            break
        out.append(p)
        total += s
        if total >= want or len(out) >= MAX_SONGS:
            break
    return out


def _no_neighbours(paths: list[str], artist_of: dict[str, str]) -> list[str]:
    """The same order, but two songs by one artist aren't back to back where it can be helped."""
    out = list(paths)
    for i in range(1, len(out)):
        if artist_of.get(out[i]) == artist_of.get(out[i - 1]):
            j = next((k for k in range(i + 1, len(out)) if artist_of.get(out[k]) != artist_of.get(out[i - 1])), 0)
            if j:
                out[i], out[j] = out[j], out[i]
    return out


def _describe(note: str, updated: str, subject: str = "") -> str:
    return " ".join(x for x in (f"{subject}: {note}" if subject else note, UPDATED.get(updated, "")) if x)


def _mix(mix_id: str, family: str, name: str, note: str, updated: str, paths: list[str], subject: str = "") -> Mix:
    return Mix(mix_id, family, name, _describe(note, updated, subject), paths, subject=subject, note=note, updated=updated)


# ---- The mixes ---------------------------------------------------------------------------------------

def build(songs: list[SongInfo], marks: dict[str, Mark], history: list[tuple[str, float]], now: float,
          offset_minutes=0, off: Iterable[str] = (), length: Length | None = None,
          recipes: Iterable[Recipe] = (), tweaks: dict[str, Tweak] | None = None, taste: Iterable[str] = ()) -> list[Mix]:
    """Every mix with something in it, in the order they're shown. ``history``: (path, when) plays,
    oldest first (``history_since`` is far enough back). ``offset_minutes``: the listener's clock (see
    ``zone``). ``off``: families switched off. ``length``: how long Codetta's own mixes are.
    ``recipes``: their custom mixes. ``tweaks``: what Recreate changed, by mix id. ``taste``: artists
    (IDs) someone new said they like: their songs count as liked, until there are plays to go by."""
    off = set(off)
    tweaks = tweaks or {}
    tw = lambda mid: tweaks.get(mid) or Tweak()  # noqa: E731
    if "time" in off:
        off |= set(TIME_KEYS)
    tz = zone(offset_minutes)
    length = length or Length()
    songs = [s for s in songs if not unwanted(marks.get(s.path))]
    by_path = {s.path: s for s in songs}
    album_of = {s.path: s.album_key for s in songs}
    secs_of = {s.path: s.secs for s in songs}
    marks = {p: m for p, m in marks.items() if p in by_path}
    history = [(p, at) for p, at in history if p in by_path]
    day, week = day_key(now, tz), week_key(now, tz)
    # Daily (or weekly), the same all day, unless fresh picks were asked for: then a new draw each time.
    spun = lambda key: f":{tw(key).spin}" if tw(key).spin else ""  # noqa: E731
    rng = lambda key: random.Random(f"{key}:{day}{spun(key)}")  # noqa: E731
    weekly = lambda key: random.Random(f"{key}:{week}{spun(key)}")  # noqa: E731

    def size_of(mid: str) -> int:
        """How many songs mix ``mid`` takes: its own length from Recreate, or the one in Settings."""
        return (tw(mid).length or length).songs
    most_played = sorted((p for p, m in marks.items() if m.plays > 0), key=lambda p: (-marks[p].plays, p))
    size = length.songs
    out: list[Mix] = []

    if not off.issuperset(TIME_KEYS):
        out += [m for m in _time_of_day(history, most_played, album_of, by_path, tz, rng, now,
                                        size_of, lambda k: LEANS.get(tw(k).lean, HALF_LIFE),
                                        lambda k: tw(k).spin > 0) if m.id not in off]

    if "onrepeat" not in off:
        recent = Counter(p for p, at in history if at >= now - 30 * DAY)
        repeat = [p for p, n in sorted(recent.items(), key=lambda kv: (-kv[1], kv[0])) if n >= 2]
        if history and history[0][1] <= now - 7 * DAY and repeat:
            out.append(_mix("onrepeat", "onrepeat", "On Repeat", NOTES["onrepeat"], "daily", repeat[:size_of("onrepeat")]))
        else:  # not a week of history yet: what you've been playing lately, by all-time plays
            lately = [p for p in most_played if (marks[p].last_played or 0) >= now - 30 * DAY]
            if lately:
                out.append(_mix("onrepeat", "onrepeat", "On Repeat", NOTES["onrepeat-learning"], "daily", lately[:size_of("onrepeat")]))

    if "rediscover" not in off:
        # It was called Rediscover, and keeps that id so app playlists and settings carry on.
        found = discovery(songs, marks, history, now, rng("rediscover"), size_of("rediscover"))
        if found:
            out.append(_mix("rediscover", "rediscover", "Discovery", NOTES["rediscover"], "daily", found))

    if "essentials" not in off and most_played:
        out.append(_mix("essentials", "essentials", "Essentials", NOTES["essentials"], "daily", most_played[:size_of("essentials")]))

    if "new" not in off:
        out += new_mix(songs, length)

    if "gems" not in off:
        gems = [p for p, m in marks.items() if 1 <= m.plays <= 2 and (m.last_played or 0) < now - 60 * DAY]
        if gems:
            gems.sort()
            weekly("gems").shuffle(gems)
            out.append(_mix("gems", "gems", "Forgotten Gems", NOTES["gems"], "weekly", _spread(gems, album_of, size_of("gems"))))

    plays_of = {p: m.plays for p, m in marks.items()}
    taste = set(taste)
    fits = {s.path for s in songs if taste and not taste.isdisjoint(s.artist_keys or (s.artist_key,))}
    starred = liked(marks) | fits

    if "daily" not in off:
        # What it says: mostly favourites and your most played, some you've played only once or twice,
        # and a few you haven't played yet, in that proportion (a single score let the favourites take
        # every place). Each part is drawn fresh every day; a short part's places go to the others.
        r = rng("daily")
        loved = [p for p in by_path if p in starred or plays_of.get(p, 0) >= 3]
        loved.sort(key=lambda p: -(math.log1p(plays_of.get(p, 0)) + (1 if p in starred else 0) + r.random() * 2))
        few = [p for p in by_path if p not in starred and 1 <= plays_of.get(p, 0) <= 2]
        new = [p for p in by_path if p not in starred and not plays_of.get(p, 0)]
        r.shuffle(few)
        r.shuffle(new)
        dsize = size_of("daily")
        loved_share, few_share = FAVOUR_SHARES.get(tw("daily").favour, FAVOUR_SHARES["standard"])
        want = {"loved": round(dsize * loved_share), "few": round(dsize * few_share)}
        want["new"] = dsize - want["loved"] - want["few"]
        parts = {"loved": _spread(loved, album_of, dsize, 2), "few": _spread(few, album_of, dsize, 2), "new": _spread(new, album_of, dsize, 2)}
        picked, seen = [], set()
        for key in ("loved", "few", "new"):
            took = [p for p in parts[key] if p not in seen][:want[key]]
            picked += took
            seen.update(took)
        for key in ("loved", "few", "new"):  # a part with too few songs: the others fill its places
            picked += [p for p in parts[key] if p not in seen][:dsize - len(picked)]
            seen.update(picked)
        picked = _spread(picked, album_of, dsize, 2)
        r.shuffle(picked)
        if len(picked) >= 10:
            out.append(_mix("daily", "daily", "Daily Mix", NOTES["daily"], "daily", _no_neighbours(picked, {s.path: s.artist_key for s in songs})))
    out += _tops(history, by_path, album_of, now, tz, off, size_of)

    leaning: set[str] = set()  # with ``taste``: the subjects it reaches, which then fill the places first

    def strength(key_of) -> list[str]:
        """Subjects (genres, artists) strongest first: by plays, then by how much music you have."""
        played, have = Counter(), Counter()
        for s in songs:
            for k in key_of(s):
                played[k] += plays_of.get(s.path, 0) + (s.path in fits)
                have[k] += 1
        leaning.clear()
        if fits:
            leaning.update(k for k in have if played[k])
        return sorted(have, key=lambda k: (-played[k], -have[k], str(k)))

    def rotating(kind: str, ranked: list, members_of) -> list:
        """This week's subjects: the window moves through the pool every Monday. Only subjects with enough
        music for a real mix are in the pool (a genre with one album would make a 3-song "mix")."""
        pool, slots = [], SLOTS[kind]
        for k in ranked:  # strongest first, until the pool is full: never every subject in a big library
            if len(_spread(members_of(k), album_of, ENOUGH[kind], ALBUM_LIMIT[kind])) >= ENOUGH[kind]:
                pool.append(k)
                if len(pool) == POOL[kind]:
                    break
        mine = [k for k in pool if k in leaning]
        if len(mine) >= slots:
            pool = mine
        elif mine:  # fewer than there are places: all of them, then the library's strongest
            return (mine + [k for k in pool if k not in leaning])[:slots]
        if len(pool) <= slots:
            return pool
        windows = -(-len(pool) // slots)
        start = (week % windows) * slots
        picked = pool[start:start + slots]
        return picked + [k for k in pool if k not in picked][:slots - len(picked)]

    def subject_mix(kind: str, i: int, label: str, members: list[str]) -> Mix | None:
        if len(members) < ENOUGH[kind]:
            return None
        mid = f"{kind}-{i}"
        r = weekly(mid)
        bonus = FAVOUR_BONUS.get(tw(mid).favour, 5)
        ranked = sorted(members, key=lambda p: -(plays_of.get(p, 0) + (bonus if p in starred else 0) + r.random() * 4))
        picked = _spread(ranked, album_of, size_of(mid), ALBUM_LIMIT[kind])
        r.shuffle(picked)
        name = {"genre": "Genre Mix", "artist": "Artist Mix"}[kind]
        return _mix(f"{kind}-{i}", kind, f"{name} {i}", ABOUT[kind], "weekly", picked, subject=label)

    if "genre" not in off:
        # One genre however it's spelled ("Hip-Hop", "Hip Hop"), named the way most of its songs spell it;
        # and a family of genres as one (core/genretree.py): a Hip-Hop mix takes in Trap and Drill too.
        # A genre in no family (or alone in its family, in this library) is a subject of its own, as before.
        fam_of = {}
        members: dict[str, set[str]] = {}
        for s in songs:
            for g in s.genres:
                if (k := genre_key(g)) and (fam := family_of(g)):
                    members.setdefault(fam, set()).add(k)
        for fam, keys in members.items():
            if len(keys) > 1:
                for k in keys:
                    fam_of[k] = fam
        subject = lambda g: f"family:{fam_of[k]}" if (k := genre_key(g)) in fam_of else k  # noqa: E731
        spelled: dict[str, Counter] = {}
        by_genre: dict[str, list[str]] = {}
        for s in songs:
            for g in dict.fromkeys(s.genres):
                if (k := subject(g)):
                    spelled.setdefault(k, Counter())[fam_of[genre_key(g)] if k.startswith("family:") else g] += 1
                    if not by_genre.setdefault(k, []) or by_genre[k][-1] != s.path:
                        by_genre[k].append(s.path)
        ranked = strength(lambda s: {k for g in s.genres if (k := subject(g))})
        genre_members = lambda g: by_genre.get(g, [])  # noqa: E731
        for i, g in enumerate(rotating("genre", ranked, genre_members), 1):
            if (m := subject_mix("genre", i, spelled[g].most_common(1)[0][0], genre_members(g))):
                out.append(m)

    if "artist" not in off:
        ranked = strength(lambda s: {s.artist_key} if s.artist_key else set())
        names = {s.artist_key: s.artist for s in songs}
        by_artist: dict[str, list[str]] = {}
        for s in songs:
            by_artist.setdefault(s.artist_key, []).append(s.path)
        artist_members = lambda a: by_artist.get(a, [])  # noqa: E731
        for i, a in enumerate(rotating("artist", ranked, artist_members), 1):
            if (m := subject_mix("artist", i, names[a], artist_members(a))):
                out.append(m)

    if "custom" not in off:
        for recipe in recipes:
            if not recipe.on:
                continue
            made = custom_mix(recipe, songs, marks, now, tz)
            if made.paths:
                out.append(made)
        out.sort(key=lambda m: (m.family != "custom", m.id if m.family == "custom" else ""))  # their own first

    for m in out:  # by time: each mix as close to it as its songs come
        own = tw(m.id).length or length
        if own.minutes and m.family != "custom":
            m.paths = _fit(m.paths, own, secs_of)
    return out


def new_mix(songs: list[SongInfo], length: Length | None = None) -> list[Mix]:
    """New in Your Library: the newest arrivals, whole albums in their own order (no play data needed,
    so it's worked out again whenever the library changes, not once a day)."""
    length = length or Length()
    newest = sorted(songs, key=lambda s: (-s.added, s.path))[:length.songs]
    if not newest:
        return []
    paths = _fit([s.path for s in newest], length, {s.path: s.secs for s in newest})
    return [_mix("new", "new", "New in Your Library", NOTES["new"], "library", paths)]


def _tops(history, by_path, album_of, now, tz, off, size_of) -> list[Mix]:
    """The Weekly, Monthly and Yearly Mixes: what you played most last week, last month and this year
    (last year's, until this one has enough)."""
    today = _local(now, tz).date()
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    last_month = (first - timedelta(days=1)).replace(day=1)
    spans = {"weekly": (_start(monday - timedelta(days=7), tz), _start(monday, tz), "weekly", NOTES["weekly"], ""),
             "monthly": (_start(last_month, tz), _start(first, tz), "monthly", NOTES["monthly"], "")}
    year_start = _start(date(today.year, 1, 1), tz)
    this_year = [p for p, at in history if year_start <= at < _start(monday, tz)]
    if len(set(this_year)) >= TOP_ENOUGH:
        spans["yearly"] = (year_start, _start(monday, tz), "weekly", NOTES["yearly"], str(today.year))
    else:
        spans["yearly"] = (_start(date(today.year - 1, 1, 1), tz), year_start, "weekly", NOTES["yearly-last"], str(today.year - 1))
    out = []
    for key in ("weekly", "monthly", "yearly"):
        if key in off:
            continue
        lo, hi, updated, note, subject = spans[key]
        counts = Counter(p for p, at in history if lo <= at < hi)
        if len(counts) < TOP_ENOUGH:
            continue
        ranked = sorted(counts, key=lambda p: (-counts[p], p))
        name = {"weekly": "Weekly Mix", "monthly": "Monthly Mix", "yearly": "Yearly Mix"}[key]
        out.append(_mix(key, key, name, note, updated, _spread(ranked, album_of, size_of(key)), subject=subject))
    return out


def _time_of_day(history, most_played, album_of, by_path, tz, rng, now, size_of, lean_of, fresh_of=lambda key: False) -> list[Mix]:
    """What you play at each time of day, lately: every play counts, a recent one much more than an
    old one (``HALF_LIFE``). So a long history, such as one brought in from ListenBrainz, fills the
    quiet hours without drowning out the last few weeks. A time of day you rarely listen at says so,
    and leans on your most played music instead of disappearing (a music app may have it pinned)."""
    def bucket(ts: float) -> str:
        h = _local(ts, tz).hour
        for key, _name, start, end in TIMES:
            if (start <= h < end) if start < end else (h >= start or h < end):
                return key
        return "night"

    out = []
    learning = len(history) < LEARNING_PLAYS
    counts: dict[str, Counter] = {k: Counter() for k, *_ in TIMES}
    plays: Counter = Counter()
    if not learning:
        for p, at in history:
            b = bucket(at)
            counts[b][p] += 0.5 ** (max(0.0, now - at) / lean_of(b))
            plays[b] += 1
    pool = list(most_played[:200])
    rng("time").shuffle(pool)  # each part of the day takes its own slice of your most played (while learning)
    pool += most_played[200:]  # a long mix goes on down the list
    for i, (key, name, _start_h, _end_h) in enumerate(TIMES):
        size = size_of(key)
        if learning or plays[key] < QUIET_PLAYS:
            paths = _spread(pool[i::4], album_of, size)
            desc = LEARNING if learning else QUIET[key]
        else:
            r = rng(key)
            ranked = sorted(counts[key], key=lambda p: -(counts[key][p] + r.random() * 0.25))  # a little daily variety
            if fresh_of(key):  # fresh picks: a real new draw, from your top songs at this time (not the same few)
                head = ranked[:size * 3]
                r.shuffle(head)
                ranked = head + ranked[len(head):]
            paths = _spread(ranked, album_of, size)
            desc = KNOWN[key]
            if len(paths) < size:  # fewer songs than the mix is long: more by the artists you play then
                few = len(paths) < min(20, size)
                artists = {by_path[p].artist_key for p in paths}
                more = [p for p in most_played if p not in paths and by_path[p].artist_key in artists]
                paths = _spread(paths + more, album_of, size)
                if few:  # a quiet part of the day: the page says so
                    desc = f"{KNOWN[key]} {FEW}"
        if paths:
            out.append(Mix(key, "time", name, _describe(desc, "daily"), paths, note=desc, updated="daily"))
    return out


# ---- Discovery -------------------------------------------------------------------------------------

DISCOVERY_WINDOWS = (7 * DAY, 30 * DAY, 180 * DAY)  # what you're into: this week, or further back when that says too little
DISCOVERY_PLAYS = 20  # plays that say enough
DISCOVERY_ENOUGH = 10  # songs that make a mix
DISCOVERY_HARDLY = 2  # played this often at most


def discovery(songs: list[SongInfo], marks: dict[str, Mark], history: list[tuple[str, float]], now: float,
              r: random.Random, size: int) -> list[str]:
    """Songs you've hardly played (never, or once or twice and not this past month), closest to what you've
    been playing: the same genres in about the same shares, with a nudge for the artists you're on."""
    by_path = {s.path: s for s in songs}
    plays: list[str] = []
    for window in DISCOVERY_WINDOWS:
        plays = [p for p, at in history if at >= now - window and p in by_path]
        if len(plays) >= DISCOVERY_PLAYS:
            break
    if not plays:
        return []
    keys_of = {s.path: frozenset(k for g in s.genres if (k := genre_key(g))) for s in songs}
    have = Counter(k for keys in keys_of.values() for k in keys)
    says = {k: math.log(1 + len(songs) / n) for k, n in have.items()}  # Trap says more about a song than Hip-Hop, which half of them are
    # One song on repeat says less than ten different ones.
    heard = {p: math.sqrt(n) for p, n in Counter(plays).items()}
    artists: Counter = Counter()
    for p, n in heard.items():
        artists[by_path[p].artist_key] += n
    most = max(artists.values())

    def hardly(p: str) -> bool:
        m = marks.get(p)
        return m is None or (not m.starred and m.plays <= DISCOVERY_HARDLY and (m.last_played or 0) < now - 30 * DAY)

    # How much each could be picked whatever it's compared to: a nudge for your artists and for never played, and chance.
    pull = {s.path: 0.2 * artists[s.artist_key] / most - 0.05 * (marks[s.path].plays if s.path in marks else 0) + r.random() * 0.35
            for s in songs if hardly(s.path)}
    alike_memo: dict[tuple, float] = {}

    def alike(a: frozenset, b: frozenset) -> float:
        """How much of what two songs' genres say is the same: 0 (nothing) to 1."""
        if (a, b) not in alike_memo:
            both = sum(says[k] for k in a & b)
            alike_memo[a, b] = both / sum(says[k] for k in a | b) if both else 0.0
        return alike_memo[a, b]

    ranked: dict = {}

    def like(p: str) -> list[str]:
        """What to pick for a song you played, best first: its genres, or its artist when it has none."""
        keys, artist = keys_of[p], by_path[p].artist_key
        which = keys or artist
        if which not in ranked:
            score = {q: near + pull[q] for q in pull
                     if (near := alike(keys, keys_of[q]) if keys else float(by_path[q].artist_key == artist))}
            ranked[which] = sorted(score, key=lambda q: (-score[q], q))
        return ranked[which]

    # Each place goes to something like one song you played, drawn by how much you played it: a week that's
    # half hip hop and a tenth jazz makes a mix that is too.
    picked: list[str] = []
    seen, albums, by = set(), Counter(), Counter()
    for per_album, per_artist in ((2, 3), (PER_ALBUM, 6), (6, 12)):  # looser only when the library is small
        left = dict(heard)
        while left and len(picked) < size:
            p = r.choices(list(left), weights=list(left.values()))[0]
            q = next((q for q in like(p) if q not in seen and albums[by_path[q].album_key] < per_album
                      and by[by_path[q].artist_key] < per_artist), None)
            if q is None:
                del left[p]
                continue
            seen.add(q)
            albums[by_path[q].album_key] += 1
            by[by_path[q].artist_key] += 1
            picked.append(q)
    if len(picked) < min(DISCOVERY_ENOUGH, size):
        return []
    return _no_neighbours(picked, {p: by_path[p].artist_key for p in picked})


# ---- Custom mixes ----------------------------------------------------------------------------------

def matches(recipe: Recipe, songs: list[SongInfo]) -> list[SongInfo]:
    """The songs a custom mix can pick from: every choice made must match (any of its values)."""
    genres = {k for g in recipe.genres if (k := genre_key(g))}
    artists = set(recipe.artists)
    decades = set(recipe.decades)
    out = []
    for s in songs:
        if recipe.years:
            lo, hi = recipe.years
            if not s.year or (lo and s.year < lo) or (hi and s.year > hi):
                continue
        elif decades and not (s.year and s.year // 10 * 10 in decades):
            continue
        if genres and not any(genre_key(g) in genres for g in s.genres):
            continue
        if artists and not artists.intersection(s.artist_keys or (s.artist_key,)):
            continue
        if recipe.bpm and not (s.bpm and recipe.bpm[0] <= s.bpm <= recipe.bpm[1]):
            continue
        out.append(s)
    return out


def seed_period(fresh: str, now: float, tz) -> str:
    return {"day": day_key, "week": lambda n, z: str(week_key(n, z)), "month": month_key}[fresh](now, tz)


def custom_mix(recipe: Recipe, songs: list[SongInfo], marks: dict[str, Mark], now: float, tz=0) -> Mix:
    """A listener's own mix: the songs that match, ranked as they chose (``favour``), spread over albums
    and artists, cut to its length. New songs come in when it's updated (daily, weekly or monthly)."""
    pool = [s for s in matches(recipe, songs) if not unwanted(marks.get(s.path))]
    starred = {p for p, m in marks.items() if m.starred}  # "only" and "no favourites" mean favourites, nothing else
    loved = liked(marks)
    plays = {p: m.plays for p, m in marks.items()}
    if recipe.favour == "only":
        pool = [s for s in pool if s.path in starred]
    elif recipe.favour == "none":
        pool = [s for s in pool if s.path not in starred]
    r = random.Random(f"custom-{recipe.slot}:{recipe.title}:{seed_period(recipe.fresh, now, tz)}")

    def score(s: SongInfo) -> float:
        n = math.log1p(plays.get(s.path, 0))
        if recipe.favour == "only":
            return n + r.random() * 3
        if recipe.favour == "none":  # discovery: the least played first, with plenty of chance
            return -n * 1.5 + r.random() * 5
        return n * 1.5 + (3 if s.path in loved else 0) + r.random() * 6  # standard: leans towards what you love

    ranked = sorted(pool, key=lambda s: (-score(s), s.path))
    album_of = {s.path: s.album_key for s in pool}
    by_artist = {s.path: s.artist_key for s in pool}
    per_album, per_artist = (6, MAX_SONGS) if recipe.artists else (PER_ALBUM, PER_ARTIST)
    if recipe.favour == "only":  # favourites are few: let more of an album in
        per_album = max(per_album, 6)
    picked, artists = [], Counter()
    for p in _spread((s.path for s in ranked), album_of, MAX_SONGS, per_album):
        if artists[by_artist[p]] >= per_artist:
            continue
        artists[by_artist[p]] += 1
        picked.append(p)
    picked = _fit(picked, recipe.length, {s.path: s.secs for s in pool})
    updated = {"day": "daily", "week": "weekly", "month": "monthly"}[recipe.fresh]
    note = describe_recipe(recipe)
    return Mix(f"custom-{recipe.slot}", "custom", recipe.title, _describe(note, updated), _no_neighbours(picked, by_artist),
               note=note, updated=updated)


def describe_recipe(recipe: Recipe) -> str:
    """What a custom mix is made of, in a line ("1990s, 2000s · Hip-Hop, R&B · Your favourites only")."""
    parts = []
    if recipe.years:
        lo, hi = recipe.years
        parts.append(f"{lo or '…'}–{hi or '…'}")
    elif recipe.decades:
        parts.append(", ".join(f"{d}s" for d in recipe.decades))
    if recipe.genres:
        parts.append(", ".join(recipe.genres[:3]) + (f" +{len(recipe.genres) - 3}" if len(recipe.genres) > 3 else ""))
    if recipe.artist_names:
        parts.append(", ".join(recipe.artist_names[:2]) + (f" +{len(recipe.artist_names) - 2}" if len(recipe.artist_names) > 2 else ""))
    if recipe.bpm:
        parts.append(f"{recipe.bpm[0]}–{recipe.bpm[1]} BPM")
    if recipe.favour == "only":
        parts.append("Favourites only")
    elif recipe.favour == "none":
        parts.append("No favourites")
    return " · ".join(parts) or "Your whole library"
