"""Stats: your listening in numbers (core/stats.py), Codetta Wrapped, your year in music
(core/wrapped.py), and bringing in your ListenBrainz or Last.fm history (core/lbimport.py,
core/lfimport.py). Each person sees only their own."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from functools import partial

from fastapi import HTTPException, Query

from codetta.core.hidden import PerView
from codetta.core import lbimport, lfimport
from codetta.core import wrapped as wrapped_mod
from codetta.core.listenbrainz import ListenBrainzError, http_get
from codetta.core.moments import moments, today_so_far
from codetta.core.people import current_person
from codetta.core.stats import DAY, PERIODS, SongInfo, summarize

IMPORT_BYTES = 20_000_000  # one page of 1,000 listens is a few MB at most
now = time.time  # tests set the date (Wrapped opens in December and January)


def song_infos(cat) -> dict[str, SongInfo]:
    """What Stats needs to know about every song, from the music apps' catalogue."""
    from codetta.core.subsonic import _all, _first, _split
    from codetta.core.suggest import credit_names

    out: dict[str, SongInfo] = {}
    hashes: dict[str, str] = {}  # each album's cover, looked up once and not for every song on it
    for s in cat.songs.values():
        tags = s.track.get("tags") or {}
        album = cat.albums.get(s.album_id)
        names: list[str] = []
        for credit in _all(tags, "artist") or ([album.artist] if album and album.artist else []):
            parts = credit_names(credit)
            for n in (parts[:-1] if len(parts) > 1 else parts):  # each name, not the whole "A & B" again
                if n and n not in names:
                    names.append(n)
        cover_hash = ""
        if album and album.cover:
            if album.id not in hashes:
                first = next((cat.songs[x] for x in album.songs if cat.songs[x].path == album.cover), None)
                hashes[album.id] = ((first.track.get("art") or {}).get("hash") or "") if first else ""
            cover_hash = hashes[album.id]
        out[s.path] = SongInfo(
            title=_first(tags, "title") or s.path.rsplit("/", 1)[-1].rsplit(".", 1)[0],
            artists=tuple(names) or ("Unknown artist",),
            album=album.name if album else "", album_id=album.id if album else "",
            album_artist=album.artist if album else "",
            genres=tuple(_split(_all(tags, "genre"))),  # "Rap, Hip-Hop" in one tag is two genres, as everywhere else
            duration=float(s.track.get("duration") or 0), cover=album.cover if album and album.cover else "",
            cover_hash=cover_hash)
    return out


def register(app, shared) -> None:
    settings = shared.settings
    cache = PerView({"cat": None, "infos": {}})
    cache_lock = threading.Lock()
    jobs: dict[str, lbimport.ImportJob] = {}
    jobs_lock = threading.Lock()
    fake = shared.listenbrainz_post  # tests
    get = (lambda url, headers: fake(url, headers, None)) if fake else partial(http_get, timeout=30, limit=IMPORT_BYTES)

    def infos(cat) -> dict[str, SongInfo]:
        with cache_lock:
            if cache["cat"] is not cat.key:
                cache.update(cat=cat.key, infos=song_infos(cat))
            return cache["infos"]

    def track_of(cat, path: str) -> dict:
        """The whole song at ``path``, so the page can play it like any other row (just the path when it's gone)."""
        from codetta.core.subsonic import make_id
        song = cat.songs.get(make_id("s", path)) if cat else None
        return {**(song.track if song else {}), "path": path}

    def who() -> str:
        return current_person.get() or ""

    def import_out() -> dict:
        """Both imports: ListenBrainz's at the top level (as it always was), Last.fm's under "lastfm"."""
        job = jobs.get(job_key("listenbrainz"))
        lb = shared.scrobbler
        lfm = shared.lastfm
        lfm_job = jobs.get(job_key("lastfm"))
        return {"available": bool(lb.token) and shared.lb_enabled(), "has_token": bool(lb.token),
                "user_name": lb.user_name, "imported": shared.listening.history_from(lbimport.CLIENT),
                "job": job.out() if job else None,
                "lastfm": {"available": lfm.connected and lfm.app.ready and shared.lfm_enabled(), "connected": lfm.connected,
                           "user_name": lfm.user_name if lfm.connected else "",
                           "imported": shared.listening.history_from(lfimport.CLIENT),
                           "job": lfm_job.out() if lfm_job else None}}

    @app.get("/api/stats")
    def get_stats(period: str = Query("month", max_length=10), tz: int = Query(0, ge=-900, le=900)) -> dict:
        """This person's listening for a week, month, year or all time. ``tz``: their clock's minutes
        east of UTC, so "at 11 pm" and "on Monday" are theirs."""
        if period not in PERIODS:
            raise HTTPException(422, "period is week, month, year or all")
        shared.require_library()
        from codetta.core.artists import top_folders
        try:
            cat = shared.music_catalog.get()
            songs = infos(cat)
        except Exception:  # noqa: BLE001 - no catalogue yet (still reading the library)
            cat, songs = None, {}
        folders = top_folders(settings.music_dir)
        history, t = shared.listening.play_history(), time.time()
        out = summarize(history, songs, t, period, tz, folders)
        out["today"] = today_so_far(history, songs, t, tz)
        out["moments"] = moments(history, songs, t, period, tz, folders)
        for song in [*out["top_songs"], *(m for m in out["moments"] if m["kind"] == "song")]:  # the whole song, so the page can play it like any other row
            song["track"] = track_of(cat, song["path"])
        return {**out, "import": import_out(), "wrapped": wrapped_teaser(always=True)}

    @app.get("/api/stats/today")
    def get_stats_today(tz: int = Query(0, ge=-900, le=900)) -> dict:
        """Only "Today so far", which the open page asks for again as you listen."""
        shared.require_library()
        try:
            songs = infos(shared.music_catalog.get())
        except Exception:  # noqa: BLE001 - no catalogue yet (still reading the library)
            songs = {}
        t = time.time()
        return today_so_far(shared.listening.play_history(since=t - DAY), songs, t, tz)

    # ---- Codetta Wrapped: your year in music (core/wrapped.py) -------------------------------------

    def wrapped_clock():
        """The listener's clock, the one their mixes use (their time zone's name, else an offset)."""
        cfg = shared.mix_settings()
        return cfg["zone"] or cfg["tz"]

    def wrapped_now(zone: str = "") -> tuple[int | None, float, object]:
        """The year open now, the time, and the clock: the page's own time zone when it sends a real one."""
        t = now()
        tz = zone if zone and wrapped_mod.known_zone(zone) else wrapped_clock()
        return wrapped_mod.season(t, tz), t, tz

    def wrapped_teaser(always: bool = False) -> dict | None:
        """For Home: this person's Wrapped while it's open and there's a story to tell, unless they
        put it away (``always``: even then, for the Stats page). Cheap: counts the year's plays."""
        year, t, tz = wrapped_now()
        if year is None or (not always and shared.listening.pref("wrapped_hidden", None) == year):
            return None
        start = datetime(year, 1, 1, tzinfo=wrapped_mod.zone(tz)).timestamp()
        if shared.listening.count_history(start, t) < wrapped_mod.MIN_PLAYS:
            return None
        return {"year": year, "preview": year in wrapped_mod.PREVIEW_YEARS, "open_until": wrapped_mod.open_until(year).isoformat()}

    shared.share(wrapped_teaser=wrapped_teaser)

    def wrapped_data(zone: str = "") -> tuple[dict, object]:
        year, t, tz = wrapped_now(zone)
        if year is None:
            raise HTTPException(404, "Codetta Wrapped opens in December. See you then.")
        shared.require_library()
        from codetta.core.artists import top_folders
        try:
            cat = shared.music_catalog.get()
            songs = infos(cat)
        except Exception:  # noqa: BLE001 - no catalogue yet (still reading the library)
            cat, songs = None, {}
        stars = {p: m.starred for p, m in shared.listening.marks().get("s", {}).items() if m.starred}
        out = wrapped_mod.build(shared.listening.play_history(), songs, year, t, tz, stars, top_folders(settings.music_dir))
        if out is None:
            raise HTTPException(404, f"There isn't enough listening in {year} for a Wrapped yet. Play some music and come back.")
        return out, cat

    @app.get("/api/wrapped")
    def get_wrapped(zone: str = Query("", max_length=64, description="The page's time zone (\"America/Chicago\")")) -> dict:
        """This person's year in music, while it's open (December, and January for the year before)."""
        out, cat = wrapped_data(zone)
        paths = out.pop("playlist")
        # The whole songs, so the page can play them like any other row: the top songs, then the rest
        # of the year's most played for "Play your top songs".
        for song in [*out["top_songs"], *(x for x in (out["loyal"], out["repeat"]) if x)]:
            song["track"] = track_of(cat, song["path"])
        out["top_tracks"] = [t for t in (track_of(cat, p) for p in paths) if len(t) > 1]
        out["hidden"] = shared.listening.pref("wrapped_hidden", None) == out["year"]
        return out

    @app.post("/api/wrapped/playlist")
    def save_wrapped_playlist(zone: str = Query("", max_length=64)) -> dict:
        """Your top songs of the year as a playlist (in your music apps too). Saved again, it's updated."""
        out, _cat = wrapped_data(zone)
        name = f"Your Top Songs {out['year']}"
        kept = shared.listening.pref("wrapped_playlists", {}) or {}
        pid = kept.get(str(out["year"]))
        if pid and shared.listening.playlist(int(pid)) is not None:
            shared.listening.replace_playlist(int(pid), out["playlist"])
        else:
            pid = shared.listening.create_playlist(name, out["playlist"])
            shared.listening.update_playlist(pid, comment=f"Your most played songs of {out['year']}, from Codetta Wrapped.")
            shared.listening.set_pref("wrapped_playlists", {**kept, str(out["year"]): pid})
        pl = shared.listening.playlist(int(pid))
        return {"id": int(pid), "name": pl.name if pl else name, "songs": len(out["playlist"])}

    @app.put("/api/wrapped/hidden")
    def hide_wrapped(hidden: bool = Query(True), zone: str = Query("", max_length=64)) -> dict:
        """Put Wrapped away from Home (it stays a tap away on the Stats page), or bring it back."""
        year, _t, _tz = wrapped_now(zone)
        if year is None:
            raise HTTPException(404, "Codetta Wrapped opens in December. See you then.")
        shared.listening.set_pref("wrapped_hidden", year if hidden else None)
        return {"year": year, "hidden": hidden}

    def bring_in(run, source: str, person, job, *args) -> None:
        """An import to its end, then what came of it for the bell (which is the owner's)."""
        run(job, *args)
        if person is not None or job.stop.is_set():
            return
        name = "Last.fm" if source == "lastfm" else "ListenBrainz"
        if job.state == "failed":
            shared.notices.put("done", f"done:{source}", f"Your {name} history couldn't be brought in", job.error, {"open": "settings", "section": "listening"})
        elif job.state == "done":
            shared.notices.put("done", f"done:{source}", f"Your {name} history is in", f"{job.added:,} plays added.", {"open": "stats"})

    def importing(source: str) -> dict | None:
        job = jobs.get(f"|{source}")  # the owner's
        return {"done": job.read, "unit": "play"} if job and job.state == "running" else None

    for src, title in (("listenbrainz", "Bringing in your ListenBrainz history"), ("lastfm", "Bringing in your Last.fm history")):
        shared.live_jobs.add(f"import-{src}", title, lambda src=src: importing(src), open={"open": "settings", "section": "listening"},
                             stop=lambda src=src: [j.stop.set() for k, j in jobs.items() if k == f"|{src}"])

    def job_key(source: str) -> str:
        return f"{who()}|{source}"

    def stop_job(source: str) -> None:
        job = jobs.get(job_key(source))
        if job and job.state == "running":
            job.stop.set()
            for _ in range(50):
                if job.state != "running":
                    break
                time.sleep(0.1)

    @app.post("/api/stats/import")
    def start_import(source: str = Query("listenbrainz", pattern="^(listenbrainz|lastfm)$")) -> dict:
        """Bring in this person's ListenBrainz (or Last.fm) history, in the background (GET
        /api/stats/import: how far)."""
        if source == "lastfm":
            return start_lastfm_import()
        if not shared.lb_enabled():
            shared.require_connection("listenbrainz")
        lb = shared.scrobbler
        if not lb.token:
            raise HTTPException(409, "Add your ListenBrainz token in Settings → Listening first.")
        if not lb.user_name:
            try:
                lb.validate()
            except ListenBrainzError as exc:
                raise HTTPException(409, str(exc)) from None
        with jobs_lock:
            if job_key(source) in jobs and jobs[job_key(source)].state == "running":
                return import_out()
            job = jobs[job_key(source)] = lbimport.ImportJob(state="running", started=time.time())
        store = shared.listening_hub.get(current_person.get())  # this person's, fixed now: the thread has no sign-in
        cat = shared.music_catalog.get()
        matcher = lbimport.Matcher([(s.path, s.track) for s in cat.songs.values()])
        user, token = lb.user_name, lb.token
        threading.Thread(target=bring_in, name="listenbrainz-import", daemon=True,
                         args=(lbimport.run, source, current_person.get(), job, user, token, get, matcher, store)).start()
        return import_out()

    def start_lastfm_import() -> dict:
        if not shared.lfm_enabled():
            shared.require_connection("lastfm")
        person = current_person.get()
        lfm = shared.lastfm_hub.get(person)  # this person's, fixed now: the thread has no sign-in
        if not lfm.app.ready:
            raise HTTPException(409, "Last.fm needs its API key first: the owner adds it in Settings → Listening.")
        if not lfm.connected or not lfm.user_name:
            raise HTTPException(409, "Connect your Last.fm account in Settings → Listening first.")
        with jobs_lock:
            if job_key("lastfm") in jobs and jobs[job_key("lastfm")].state == "running":
                return import_out()
            job = jobs[job_key("lastfm")] = lbimport.ImportJob(state="running", started=time.time())
        store = shared.listening_hub.get(person)
        cat = shared.music_catalog.get()
        matcher = lbimport.Matcher([(s.path, s.track) for s in cat.songs.values()])
        threading.Thread(target=bring_in, name="lastfm-import", daemon=True, args=(lfimport.run, "lastfm", person, job, lfm, matcher, store)).start()
        return import_out()

    @app.get("/api/stats/import")
    def import_status() -> dict:
        return import_out()

    @app.delete("/api/stats/import")
    def remove_import(source: str = Query("listenbrainz", pattern="^(listenbrainz|lastfm)$")) -> dict:
        """Take every play brought in from ListenBrainz (or Last.fm) back out (plays Codetta counted itself stay)."""
        stop_job(source)
        removed = shared.listening.remove_history(lfimport.CLIENT if source == "lastfm" else lbimport.CLIENT)
        with jobs_lock:
            jobs.pop(job_key(source), None)
        return {**import_out(), "removed": removed}
