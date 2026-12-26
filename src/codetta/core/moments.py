"""Moments: the small milestones in your listening, for the Stats page. A song's 50th play, an artist
you'd never heard, an album you've now heard all of, a month of music every day. Worked out from the
same play history as the rest of Stats (core/stats.py), so nothing extra is kept.
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from codetta.core.stats import DAY, PERIODS, SongInfo, _day, day_start, local

SHOWN = 6
SONG_STEPS = {10: 0, 25: 1, 50: 3, 100: 4}  # plays -> how much it says (then every hundred)
ARTIST_STEPS = {100: 1, 250: 2, 500: 3, 1000: 5}  # (then every thousand)
TOTAL_STEPS = {1000: 3, 5000: 4, 10_000: 5}  # (then every ten thousand)
STREAK_STEPS = {7: 1, 14: 2, 30: 3, 50: 4, 100: 5, 200: 5, 365: 6}  # days in a row
SETTLED = 14 * DAY  # before this much history, everything is a first and every day a record
BUSY_DAY = 20  # plays, for a day to count as a busy one
AWAY = 180 * DAY
KNOWN = 10  # plays of an artist before "back after a year" means anything
FULL_ALBUM = 4  # songs, for hearing all of it to be something


def _step(n: int, steps: dict[int, int]) -> int | None:
    """How much reaching ``n`` says, or None when it's no milestone."""
    if (found := steps.get(n)) is not None:
        return found
    top = next(reversed(steps))  # the last is the biggest
    return steps[top] if n > top and n % top == 0 else None


def moments(history: list[tuple[str, float, str]], songs: dict[str, SongInfo], now: float, period: str = "month",
            tz: int = 0, folders: dict[str, str] | None = None) -> list[dict]:
    """The milestones reached in ``period``, newest first: at most ``SHOWN``, and two of a kind while
    there are others. A week or a month shows the latest; a year or all time, the biggest."""
    from codetta.core.subsonic import sfold

    folders = folders or {}
    days = PERIODS.get(period, 30)
    since = day_start(local(now, tz).date() - timedelta(days=days - 1), tz) if days else 0.0
    short = bool(days) and days <= 31
    found: dict[tuple[str, str], dict] = {}

    def add(kind: str, key: str, at: float, weight: int, **what) -> None:
        before = found.get((kind, key))
        # A later one of the same (25 plays, then 50) takes its place, unless it's
        # smaller and this is a long view (a new, shorter streak against the year's longest).
        if at >= since and (short or not before or what.get("n", 0) >= before.get("n", 0)):
            found[(kind, key)] = {"kind": kind, "at": at, "weight": weight, **what}

    def song_out(path: str, info: SongInfo) -> dict:
        return {"name": info.title, "path": path, "artist": ", ".join(info.artists[:2]), "cover": cover(info, path)}

    def cover(info: SongInfo, path: str) -> dict | None:
        return {"path": info.cover or path, "hash": info.cover_hash} if info.cover_hash else None

    album_songs = Counter(i.album_id for i in songs.values() if i.album_id)
    song_plays: Counter = Counter()
    artist_plays: Counter = Counter()
    artist_last: dict[str, float] = {}
    album_heard: Counter = Counter()
    total = run = busiest = today_plays = 0
    today: int | None = None  # days since 1970: years of plays go by much faster than with a date for each
    names: dict[str, list[tuple[str, str]]] = {}  # a song's artists and their search forms, worked out once
    start = history[0][1] if history else 0.0

    def day_done(at: float) -> None:
        nonlocal busiest
        if today_plays > busiest:
            if today_plays >= BUSY_DAY and at - start >= SETTLED:
                add("busiest", "", at, 4, n=today_plays)
            busiest = today_plays

    last_at = start
    for path, at, _ in history:
        if at > now:
            break
        d = _day(at, tz)
        if d != today:
            day_done(last_at)
            run = run + 1 if today is not None and d - today == 1 else 1
            today, today_plays = d, 0
            if (w := STREAK_STEPS.get(run)) is not None:
                add("streak", "", at, w, n=run)
        today_plays += 1
        last_at = at
        total += 1
        if (w := _step(total, TOTAL_STEPS)) is not None:
            add("total", "", at, w, n=total)
        info = songs.get(path)
        if info is None:
            continue  # gone from the library: it still counts, with nothing to show for it
        song_plays[path] += 1
        if (w := _step(song_plays[path], SONG_STEPS)) is not None:
            add("song", path, at, w, n=song_plays[path], **song_out(path, info))
        if song_plays[path] == 1 and info.album_id:
            album_heard[info.album_id] += 1
            if album_heard[info.album_id] == album_songs[info.album_id] >= FULL_ALBUM:
                add("album", info.album_id, at, 2, id=info.album_id, name=info.album, artist=info.album_artist, cover=cover(info, path))
        if path not in names:
            names[path] = [(name, sfold(name)) for name in info.artists if name != "Unknown artist"]
        for name, k in names[path]:
            n = artist_plays[k] = artist_plays[k] + 1
            if n == 1:
                if at - start >= SETTLED:
                    add("first", k, at, 1, name=name, folder=folders.get(k))
            elif n > KNOWN and at - artist_last[k] >= AWAY:
                add("back", k, at, 3, days=int((at - artist_last[k]) // DAY), name=name, folder=folders.get(k))
            if (w := _step(n, ARTIST_STEPS)) is not None:
                add("artist", k, at, w, n=n, name=name, folder=folders.get(k))
            artist_last[k] = at
    day_done(last_at)

    if short:
        order = sorted(found.values(), key=lambda m: (m["weight"] == 0, -m["at"]))
    else:
        order = sorted(found.values(), key=lambda m: (-m["weight"], -m["at"]))
    kinds: Counter = Counter()
    first, rest = [], []
    for m in order:
        kinds[m["kind"]] += 1
        (first if kinds[m["kind"]] <= 2 else rest).append(m)
    shown = sorted((first + rest)[:SHOWN], key=lambda m: -m["at"])
    return [{k: v for k, v in m.items() if k != "weight"} for m in shown]


def today_so_far(plays: list[tuple[str, float, str]], songs: dict[str, SongInfo], now: float, tz: int = 0) -> dict:
    """Since midnight on the listener's clock: how much, and who most (once they're ahead with two plays)."""
    from codetta.core.subsonic import sfold

    since = day_start(local(now, tz).date(), tz)
    mine = [p for p, at, _ in plays if since <= at <= now]
    artists: Counter = Counter()
    spelled: dict[str, str] = {}
    for p in mine:
        for name in songs[p].artists if p in songs else ():
            artists[sfold(name)] += 1
            spelled.setdefault(sfold(name), name)
    top = artists.most_common(1)
    return {"plays": len(mine), "minutes": round(sum(songs[p].duration for p in mine if p in songs) / 60),
            "artist": spelled[top[0][0]] if top and top[0][1] >= 2 else None}
