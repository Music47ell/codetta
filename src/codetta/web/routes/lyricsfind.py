"""Library health's "Find lyrics": a library-wide (or one album's) look on LRCLIB (core/lyricsfind.py)."""
from __future__ import annotations

import threading
import time

from fastapi import HTTPException, Query

from codetta.core import lyricsfind
from codetta.core.engine import MetadataError
from codetta.core.index import timed_lyrics
from codetta.core.library import LibraryPathError, is_special
from codetta.core.providers import LRCLib, ProviderError
from codetta.web.common import LyricsFillIn, LyricsReviewIn, log

EVERY = 0.7  # seconds between two questions: LRCLIB allows about 90 a minute
AT_ONCE = 50  # songs saved together, as one Activity entry
GIVE_UP = 5  # songs in a row it wouldn't answer for: it's down, stop for now
WAITS = (10, 30, 90)  # seconds before asking again when it's busy, unless it says how long


def register(app, shared) -> None:
    engine, library, lib_index, art_store = shared.engine, shared.library, shared.lib_index, shared.art_store
    connections, require_library = shared.connections, shared.require_library
    undo = shared.later("undo")  # routes/activity.py

    mind = lyricsfind.Remembered(shared.settings.config_dir / "lyrics-find.json")
    every = min(EVERY, shared.settings.care_pause_seconds)
    stop, lock, saving = threading.Event(), threading.Lock(), threading.Lock()
    job: dict = {"thread": None, "total": 0, "done": 0, "found": 0, "saved": 0, "close": 0, "failed": 0, "song": "", "folder": "", "error": None, "finished": False,
                 "cut": False}
    memo: dict = {"version": None, "songs": []}
    last = [0.0]

    def asked(url: str) -> object:
        """LRCLIB, never faster than it likes, and again after a wait when it's busy."""
        for tries in range(len(WAITS) + 1):
            stop.wait(max(0.0, last[0] + every - time.monotonic()))
            if stop.is_set():
                raise ProviderError("Stopped")
            last[0] = time.monotonic()
            try:
                return shared.lrclib.fetch(url)
            except ProviderError as exc:
                if not exc.transient or tries == len(WAITS):
                    raise
                stop.wait(min(300.0, exc.retry_after if exc.retry_after is not None else WAITS[tries] * min(1.0, every / EVERY)))
        raise AssertionError

    def running() -> bool:
        return bool(job["thread"] and job["thread"].is_alive())

    def without() -> list[tuple]:
        """(path, what to ask, its key, whether it has the words) for every song whose lyrics don't follow it."""
        if memo["version"] != lib_index.version:
            version, inbox, ro = lib_index.version, shared.inbox.settings.folder, library.readonly_roots()
            memo["songs"] = [(p, q, lyricsfind.key_of(q), words) for p, t, words in lib_index.without_timed_lyrics()
                             if not is_special(p) and not (inbox and p.startswith(inbox + "/")) and not (ro and library.in_readonly_library(p, ro))
                             and (q := lyricsfind.query(t))]
            memo["version"] = version
        return memo["songs"]

    def save(found: list[tuple[str, str]], where: str, message: str, still: bool = True, one_undo: bool = True) -> int:
        """Keep lyrics with their songs, as one Activity entry. ``still``: only where nothing (or only the same
        words, untimed) has come since. ``one_undo``: part of what the whole run's Undo takes back. Returns how many were saved."""
        kept, done, errors = [], [], []
        with saving, engine.batch() as wb:
            for rel, text in found:
                try:
                    now = lyricsfind.lyrics_now(engine, library.resolve(rel))
                    if still and now and (timed_lyrics(now) or not timed_lyrics(text) or not lyricsfind.same_words(now, text)):
                        continue
                    kept.append(lyricsfind.keep(engine, library, art_store, rel, text, where, wb))
                    done.append(rel)
                except (MetadataError, LibraryPathError, OSError) as exc:
                    errors.append({"path": rel, "error": library.message(exc)})
        if done or errors:
            beside = [k["beside"] for k in kept if k["beside"]]
            entry = shared.activity.add("edit", message, ok=not errors, files=(done if where != "lrc" and where != "txt" else beside) + [e["path"] for e in errors],
                                        changes=[{"key": "lyrics", "old": "", "new": "various"}] if done else [], errors=errors, undo=lyricsfind.undo_of(kept))
            if done and one_undo:
                with mind.lock:
                    mind.run.append(entry["id"])
            lib_index.mark_dirty(done)
        job["failed"] += len(errors)
        return len(done)

    def run(todo: list[tuple], where: str, what: str) -> None:
        ready: list[tuple[str, str]] = []
        unanswered = 0
        lrclib = LRCLib(asked)  # a new one each run: it remembers answers, and they may have changed

        def flush() -> None:
            if ready:
                job["saved"] += save(ready, where, f"Found lyrics{f': “{what}”' if what else ''}", one_undo=not job["folder"])
                ready.clear()
            mind.save()

        try:
            for path, q, key, words in todo:
                if stop.is_set() or not connections.enabled("lyrics"):
                    break
                job["song"] = q.title
                try:
                    found = lrclib.lyrics(q)
                    unanswered = 0
                    text = (found.synced or found.plain) if found else ""
                    if found and found.instrumental and not text:
                        mind.note(key, "instrumental")
                    elif not text or (words and not found.synced):
                        mind.note(key, "none")  # nothing there, or nothing better than the words it has
                    elif found.exact and (not words or lyricsfind.same_words(lyricsfind.lyrics_now(engine, library.resolve(path)), text)):
                        ready.append((path, text))
                        job["found"] += 1
                    else:
                        mind.wait(key, path, found, text, words)
                        job["close"] += 1
                except ProviderError as exc:
                    if stop.is_set():
                        break
                    unanswered += 1
                    if unanswered >= GIVE_UP:
                        job["error"] = f"{exc} Try again later: it carries on where it stopped."
                        break
                except Exception as exc:  # noqa: BLE001 - one song never stops the rest
                    log.warning("Finding lyrics, %s: %s", path, exc)
                    job["failed"] += 1
                job["done"] += 1
                if len(ready) >= AT_ONCE:
                    flush()
        finally:
            flush()
            if not job["folder"]:
                job["cut"] = job["done"] < job["total"]
            job.update(song="", finished=True)
            if not job["folder"] and todo and not stop.is_set():
                tell()

    def tell() -> None:
        """The whole library's search is over: what came of it, for the bell. (An album's answers on the page.)"""
        n, close = job["saved"], len(mind.waiting)
        buttons = [{"label": f"Check {close}", "do": "lyrics-check"}] if close else []
        if job["error"]:
            buttons.append({"label": "Carry on", "do": "lyrics"})
        title = ("Looking for lyrics stopped early" if job["error"] else f"Lyrics found for {n} song{'s' if n != 1 else ''}" if n
                 else f"Lyrics to check for {close} song{'s' if close != 1 else ''}" if close else "No new lyrics found")
        body = job["error"] or ("Some matches are close but not certain. Check those yourself." if close else "The rest have none on LRCLIB yet.")
        shared.notices.put("done", "done:lyrics", title, body, {"open": "health"}, buttons=buttons, undo=entries())

    def entries() -> list[int]:
        """The last run's Activity entries that can still be undone."""
        with mind.lock:
            ids = list(mind.run)
        return [i for i in ids if (e := shared.activity.get(i)) and e.get("undo") and not shared.activity.is_undone(i)]

    def state() -> dict:
        busy = running()
        left = [] if busy else [w for _, _, key, w in without() if not mind.done_with(key)]
        return {"running": busy, "available": connections.enabled("lyrics"), "left": {"none": left.count(False), "words": left.count(True)},
                "waiting": len(mind.waiting), "can_undo": not busy and bool(entries()),
                **{k: job[k] for k in ("total", "done", "found", "saved", "close", "failed", "song", "folder", "error", "finished")}}

    @app.get("/api/lyrics-fill")
    def lyrics_fill() -> dict:
        """Songs with no lyrics (``left.none``) or with words and no timing (``left.words``) that LRCLIB hasn't
        been asked about lately, close matches waiting to be looked at, and how a run is getting on."""
        require_library()
        return state()

    @app.post("/api/lyrics-fill")
    def lyrics_fill_start(body: LyricsFillIn) -> dict:
        """Ask LRCLIB about each of them, in the background and no faster than it likes. Sure matches are saved
        (``where``), 50 songs to an undoable Activity entry; close ones wait to be looked at. With ``folder``
        (the songs in it) or ``paths``: only those, also the ones it had nothing for before."""
        require_library()
        shared.require_connection("lyrics")
        if not lib_index.status().ready:
            raise HTTPException(409, "Codetta is still reading your library. Try again in a moment.")
        folder, only = body.folder.strip("/"), set(body.paths)
        some = bool(folder or only)
        if folder:
            library.resolve(folder)
        with lock:
            if running():
                if some:
                    raise HTTPException(409, "Codetta is already looking for lyrics. Try again when it's done.")
            else:
                todo = [s for s in without() if s[0] in only or (folder and s[0].startswith(folder + "/"))] if some else [s for s in without() if not mind.done_with(s[2])]
                stop.clear()
                with mind.lock:
                    if not some and not job["cut"]:  # one that was cut short goes on, and so does its Undo
                        mind.run.clear()
                    for s in todo if some else ():
                        mind.waiting.pop(s[2], None)  # asked about afresh
                job.update(total=len(todo), done=0, found=0, saved=0, close=0, failed=0, song="", folder=folder or ("some" if some else ""), error=None, finished=False)
                job["thread"] = threading.Thread(target=run, args=(todo, body.where, folder.rsplit("/", 1)[-1] if folder else ""), name="codetta-lyrics", daemon=True)
                job["thread"].start()
        return state()

    @app.delete("/api/lyrics-fill")
    def lyrics_fill_stop() -> dict:
        """Stop. What's found so far is saved; the next run goes on from there."""
        stop.set()
        end = time.time() + 10
        while running() and time.time() < end:
            time.sleep(0.05)
        return state()

    @app.post("/api/lyrics-fill/undo")
    def lyrics_fill_undo() -> dict:
        """Take the whole last run back: every song as it was. Songs changed since are left alone."""
        require_library()
        if running():
            raise HTTPException(409, "Stop it first, then undo.")
        ids = entries()
        if not ids:
            raise HTTPException(409, "There's nothing to undo.")
        done = skipped = 0
        for i in reversed(ids):
            try:
                res = undo(i)
                done, skipped = done + res["undone"], skipped + res["skipped"] + res["failed"]
            except HTTPException:
                continue  # undone from Activity meanwhile
        job.update(finished=False, saved=0, cut=False)
        return {**state(), "undone": done, "skipped": skipped}

    @app.get("/api/lyrics-fill/waiting")
    def lyrics_waiting(limit: int = Query(50, ge=1, le=200)) -> dict:
        """The close matches: each song beside what LRCLIB has, to say yes or no to."""
        require_library()
        with mind.lock:
            items = list(mind.waiting.items())
        out, gone = [], []
        for key, w in items:
            if len(out) >= limit:
                break
            row = lib_index.stored([w["path"]]).get(w["path"])
            if row is None:
                gone.append(key)  # moved or deleted since: a new run finds it where it is now
                continue
            track = row[2]
            q = lyricsfind.query(track)
            out.append({"id": key, "path": w["path"], "title": q.title if q else track.get("name", ""), "artist": q.artist if q else "",
                        "album": q.album if q else "", "duration": track.get("duration"), "synced": timed_lyrics(w["text"]), "words": bool(w.get("words")),
                        "found": {k: w.get(k) for k in ("title", "artist", "album", "duration")}, "text": w["text"]})
        if gone:
            with mind.lock:
                for key in gone:
                    mind.waiting.pop(key, None)
            mind.save()
        return {"items": out, "total": len(mind.waiting)}

    @app.post("/api/lyrics-fill/waiting")
    def lyrics_decide(body: LyricsReviewIn) -> dict:
        """Say yes (saved with the song, one Activity entry) or no (never offered again) to close matches."""
        require_library()
        with mind.lock:
            picked = {i: mind.waiting[i] for i in body.ids if i in mind.waiting}
        saved = 0
        if body.keep and picked:
            one = next(iter(picked.values()))["title"] if len(picked) == 1 else ""
            before = job["failed"]
            saved = save([(w["path"], w["text"]) for w in picked.values()], body.where, f"Saved lyrics for {one}" if one else "Saved lyrics", still=False)
            if job["failed"] > before and not saved:
                raise HTTPException(500, "Those lyrics couldn't be saved. Activity says why.")
        with mind.lock:
            for i in picked:
                mind.waiting.pop(i, None)
                if not body.keep:
                    mind.note(i, "no")
        mind.save()
        return {"saved": saved, "waiting": len(mind.waiting)}

    app.state.lyricsfill_stop = stop.set
    shared.live_jobs.add("lyrics", "Looking for lyrics", lambda: {"done": job["done"], "total": job["total"], "now": job["song"]} if running() else None,
                         stop=stop.set, open={"open": "health"})
