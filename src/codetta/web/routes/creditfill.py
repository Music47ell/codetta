"""Library health's "Fill in credits": who wrote, produced and mixed the songs matched before (core/creditfill.py)."""
from __future__ import annotations

import threading
import time

from fastapi import HTTPException

from codetta.core import creditfill
from codetta.core.library import is_special
from codetta.core.musicbrainz import name_artists
from codetta.core.providers import ProviderError
from codetta.web.common import log

GIVE_UP = 5  # albums in a row it wouldn't answer for: it's down, stop for now


def register(app, shared) -> None:
    lib_index, library, mb, editions = shared.lib_index, shared.library, shared.mb, shared.editions
    connections, require_library = shared.connections, shared.require_library
    apply_per_file = shared.later("apply_per_file")  # routes/activity.py

    asked = creditfill.Asked(shared.settings.config_dir / "credit-fill.json")
    stop = threading.Event()
    lock = threading.Lock()
    job: dict = {"thread": None, "albums": 0, "done": 0, "songs": 0, "failed": 0, "album": "", "error": None, "finished": False, "made": []}
    memo: dict = {"version": None, "found": {}}

    def running() -> bool:
        return bool(job["thread"] and job["thread"].is_alive())

    def missing() -> dict:
        """Release -> its songs with no credits, never the Inbox's or a read-only library's."""
        if memo["version"] != lib_index.version:
            version, inbox, ro = lib_index.version, shared.inbox.settings.folder, library.readonly_roots()
            memo["found"] = creditfill.missing(
                (p, t) for p, t in lib_index.iter_tracks(include_folder_art=False)
                if not is_special(p) and not (inbox and p.startswith(inbox + "/")) and not (ro and library.in_readonly_library(p, ro)))
            memo["version"] = version
        return memo["found"]

    def fetch(release: str) -> dict | None:
        """The release (asked again a few times when MusicBrainz is busy); None when it's gone from there."""
        try:
            return mb.release(release)
        except ProviderError as exc:
            if "doesn't have that release" in str(exc):
                return None
            raise

    def run(todo: list[tuple[str, list]]) -> None:
        unanswered = 0
        for release, songs in todo:
            if stop.is_set() or not connections.enabled("musicbrainz"):
                break
            job["album"] = ((songs[0][1].get("tags") or {}).get("album") or [""])[0]
            try:
                found = fetch(release)
                changes = creditfill.credits_for(name_artists(found, editions.prefs.artist_names, editions.prefs.artist_language), songs) if found else {}
                if changes and not stop.is_set():
                    done, failed = apply_per_file(changes, f"Filled in credits: “{job['album']}”", source="musicbrainz", made=job["made"])
                    job["songs"] += len(done)
                    job["failed"] += len(failed)
                asked.add(release)
                unanswered = 0
            except ProviderError as exc:
                if stop.is_set():
                    break
                unanswered += 1
                if unanswered >= GIVE_UP:
                    job["error"] = f"{exc} Try again later: it carries on where it stopped."
                    break
            except Exception as exc:  # noqa: BLE001 - one album never stops the rest
                log.warning("Filling in credits, %s: %s", release, exc)
                job["failed"] += len(songs)
            job["done"] += 1
        job.update(album="", finished=True)
        if stop.is_set():
            return  # you stopped it: you know
        n = job["songs"]
        said = f"{n} song{'s' if n != 1 else ''}"
        again = [{"label": "Carry on", "do": "credits"}] if job["error"] else []
        if job["error"]:
            shared.notices.put("done", "done:credits", "Filling in credits stopped early", job["error"], {"open": "health"}, buttons=again, undo=list(job["made"]))
        elif n:
            shared.notices.put("done", "done:credits", f"Credits filled in for {said}", "From MusicBrainz, written into your files.", {"open": "health"}, undo=list(job["made"]))
        else:
            shared.notices.put("done", "done:credits", "No credits to fill in", "MusicBrainz has none for these songs yet.", {"open": "health"})

    def state() -> dict:
        busy = running()
        left = {} if busy else {r: s for r, s in missing().items() if not asked.lately(r)}
        return {"running": busy, "available": connections.enabled("musicbrainz"),
                "left": {"albums": len(left), "songs": sum(map(len, left.values()))},
                **{k: job[k] for k in ("albums", "done", "songs", "failed", "album", "error", "finished")}}

    @app.get("/api/credits-fill")
    def credits_fill() -> dict:
        """Matched songs that credit nobody and could be filled in, and how a run is getting on."""
        require_library()
        return state()

    @app.post("/api/credits-fill")
    def credits_fill_start() -> dict:
        """Ask MusicBrainz for each of those albums and write the credits it has into the files, in the
        background: one undoable activity entry per album. Songs that credit someone already are left alone."""
        require_library()
        shared.require_connection("musicbrainz")
        if not lib_index.status().ready:
            raise HTTPException(409, "Codetta is still reading your library. Try again in a moment.")
        with lock:
            if not running():
                todo = [(r, s) for r, s in missing().items() if not asked.lately(r)]
                stop.clear()
                job.update(albums=len(todo), done=0, songs=0, failed=0, album="", error=None, finished=False, made=[])
                job["thread"] = threading.Thread(target=run, args=(todo,), name="codetta-credits", daemon=True)
                job["thread"].start()
        return state()

    @app.delete("/api/credits-fill")
    def credits_fill_stop() -> dict:
        """Stop after the album it's on. What's written stays; the next run goes on from there."""
        stop.set()
        end = time.time() + 5
        while running() and time.time() < end:
            time.sleep(0.05)
        return state()

    app.state.creditfill_stop = stop.set
    shared.live_jobs.add("credits", "Filling in credits", lambda: {"done": job["done"], "total": job["albums"], "unit": "album", "now": job["album"]} if running() else None,
                         stop=stop.set, open={"open": "health"})
