"""Check quality (core/sourcecheck.py): is a lossless song really lossless?

- ``POST /api/quality/songs``: the songs of a selection or folder, with what's already known about each.
- ``POST /api/quality/check``: measure one song (a few seconds). The page asks song by song, so closing it stops.
- ``GET /api/quality/picture``: the song's spectrum, drawn when it's looked at and never kept on disk.
- ``POST /api/quality/fine``: "this one's fine", until its sound changes.
"""

from __future__ import annotations

import subprocess  # nosec B404: only for the name of its errors
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import HTTPException, Query, Response

from codetta.core import quality
from codetta.core.describe import describe_file
from codetta.core.library import INBOX, LibraryPathError, TooManyFilesError, audio_files, is_special
from codetta.core.sourcecheck import SAMPLE, Helper, SourceChecker, SourceStore, identity, judge, lossless, odd, suspicious
from codetta.web.common import MAX_PATH_CHARS, MAX_PATHS_PER_REQUEST, QualityCheckIn, QualityFineIn, QualitySongsIn, _unique

LOSSY_ONLY = {".mp3", ".aac", ".ogg", ".opus", ".mpc", ".wma"}  # nothing to look for, so not even opened


def register(app, shared) -> None:
    library, lib_index = shared.library, shared.lib_index
    helper = Helper()
    store = SourceStore(shared.settings.config_dir / "sourcecheck.sqlite3")
    listed: dict = {"version": None, "songs": []}

    def lossless_songs() -> list[tuple[str, str, int]]:
        """Every lossless song, worked out again only when the library changes."""
        v = lib_index.version
        if listed["version"] != v:
            listed["songs"] = [(p, identity(t, size, mtime), t.get("sample_rate") or 0)
                               for p, size, mtime, t in lib_index.tracks_of(lossless)]
            listed["version"] = v
        return listed["songs"]

    def wanted() -> bool:
        return shared.health_store.enabled and "lossy_source" not in shared.health_store.disabled and lib_index.status().ready

    checker = SourceChecker(store, lossless_songs, library.resolve, lambda: wanted() and not shared.live_jobs.paused("lossless"), helper)
    shared.live_jobs.add_check("lossless", "Checking what's really lossless", lambda: checker.live() if wanted() else None, checker.nudge, open={"open": "health"})
    app.state.source_start, app.state.source_stop = checker.start, checker.stop  # with the app (web/app.py)
    app.state.source_checker = checker  # tests check a song directly
    shared.share(source_store=store, source_checker=checker)

    def ready() -> None:
        shared.require_library()
        if not helper.available:
            raise HTTPException(409, "Check quality needs ffmpeg and numpy, which aren't installed on this server "
                                     "(both are included in the Docker image).")

    def off_limits(rel: str) -> bool:
        """Recently deleted and the like. The Inbox is fine: that's where a check matters most."""
        return is_special(rel) and not rel.startswith(INBOX + "/")

    def look(rel: str) -> tuple[dict, str]:
        """A song's details as the file is now (not as the index last saw it), and whose sound it has."""
        if off_limits(rel):
            raise HTTPException(422, "Choose songs inside your music folder.")
        file = library.resolve(rel)
        if not file.is_file():
            raise HTTPException(404, "That song isn't there any more.")
        stat = file.stat()
        known = lib_index.stored([rel]).get(rel)
        if known and known[:2] == (stat.st_mtime_ns, stat.st_size):
            track = known[2]
        else:
            try:
                track = describe_file(file, rel)
            except Exception as exc:  # noqa: BLE001 - mutagen raises many kinds for broken files
                raise HTTPException(422, "Codetta can't read that file as music.") from exc
        return track, identity(track, stat.st_size, stat.st_mtime_ns)

    def answer(rel: str, track: dict, found: tuple[dict, bool] | None) -> dict:
        tags = track.get("tags") or {}
        badge = quality.quality(track) or {}
        return {"path": rel, "title": (tags.get("title") or [rel.rsplit("/", 1)[-1]])[0], "artist": (tags.get("artist") or [""])[0],
                "quality": badge.get("detail") or badge.get("label") or "", "rate": track.get("sample_rate") or 44100,
                "lossless": lossless(track), "result": judge(found[0]) if found else None, "fine": bool(found and found[1])}

    def known_or_measured(rel: str, measure: bool = True) -> str | None:
        """A song's verdict ("clean" when you said it's fine), or None when there's none to give."""
        try:
            track, who = look(rel)
            if not lossless(track):
                return None
            found = store.get(rel, who)
            if found is None:
                if not measure:
                    return None
                store.record(rel, who, helper.measure(library.resolve(rel), track.get("sample_rate") or 0))
                found = store.get(rel, who)
        except (HTTPException, LibraryPathError, OSError, ValueError, subprocess.SubprocessError):
            return None  # gone, or not to be read: never a reason to stop
        return "clean" if found is None or found[1] else judge(found[0])["verdict"]

    def album_quality(rels: list[str], measure: bool = True) -> dict:
        """New music (the Inbox): a few songs of the album, and all of them once one looks odd.
        {} when there's nothing to say, else {"odd": n, "of": checked, "flag": worth a warning}."""
        if not helper.available:
            return {}
        songs = [p for p in rels if Path(p).suffix.lower() not in LOSSY_ONLY]
        some = songs[::max(1, len(songs) // SAMPLE)][:SAMPLE] if measure else songs
        with ThreadPoolExecutor(2) as pool:
            said = list(pool.map(lambda p: known_or_measured(p, measure), some))
            if measure and any(odd(v) for v in said):
                said += pool.map(known_or_measured, [p for p in songs if p not in set(some)])
        said = [v for v in said if v]
        return {"odd": sum(map(odd, said)), "of": len(said), "flag": suspicious(said)} if said else {}

    def upload_quality(file: Path, track: dict) -> bool:
        """Does a file that isn't in the library (Replace file) look made from a lossy copy?"""
        if not helper.available or not lossless(track):
            return False
        try:
            return odd(judge(helper.measure(file, track.get("sample_rate") or 0))["verdict"])
        except (OSError, ValueError, subprocess.SubprocessError):
            return False

    shared.share(album_quality=album_quality, upload_quality=upload_quality)

    @app.post("/api/quality/songs")
    def quality_songs(body: QualitySongsIn) -> dict:
        ready()
        try:
            rels = _unique(body.paths) if body.paths else (
                audio_files(library, body.folder.strip("/"), True, MAX_PATHS_PER_REQUEST) if body.folder else [])
        except TooManyFilesError as exc:
            raise HTTPException(422, str(exc)) from exc
        except LibraryPathError as exc:
            raise HTTPException(400, str(exc)) from exc
        out = []
        for rel in rels:
            try:
                track, who = look(rel)
            except HTTPException:
                if len(rels) == 1 or off_limits(rel):
                    raise
                continue  # one broken file among many: Library health says so
            out.append(answer(rel, track, store.get(rel, who)))
        if not out:
            raise HTTPException(422, "There are no songs here.")
        return {"songs": out}

    @app.post("/api/quality/check")
    def quality_check(body: QualityCheckIn) -> dict:
        ready()
        rel = body.path.strip("/")
        track, who = look(rel)
        if not lossless(track):
            return answer(rel, track, None)
        found = store.get(rel, who)
        if found is None:
            try:
                store.record(rel, who, helper.measure(library.resolve(rel), track.get("sample_rate") or 0))
            except subprocess.TimeoutExpired as exc:
                raise HTTPException(504, "That song took too long to check.") from exc
            except (OSError, ValueError) as exc:
                raise HTTPException(500, "Couldn't check that song.") from exc
            found = store.get(rel, who)
        else:  # known from another place (it was moved): kept here too
            store.record(rel, who, found[0])
            store.set_fine([(rel, who)], found[1])
        return answer(rel, track, found)

    @app.get("/api/quality/picture")
    def quality_picture(path: str = Query(..., min_length=1, max_length=MAX_PATH_CHARS)) -> Response:
        ready()
        rel = path.strip("/")
        track, who = look(rel)
        try:
            data = helper.picture(library.resolve(rel), track.get("sample_rate") or 0, who)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise HTTPException(422, "Couldn't draw that song.") from exc
        return Response(data, media_type="image/webp", headers={"Cache-Control": "private, max-age=600"})

    @app.post("/api/quality/fine")
    def quality_fine(body: QualityFineIn) -> dict:
        """No file changes, so nothing goes in Activity."""
        shared.require_library()
        rel = body.path.strip("/")
        track, who = look(rel)
        found = store.get(rel, who)
        if found is None:
            raise HTTPException(409, "Check that song first.")
        store.record(rel, who, found[0])
        store.set_fine([(rel, who)], body.fine)
        shared.inbox_quality_again(rel)  # its album may be waiting in the Inbox with a warning
        return answer(rel, track, store.get(rel, who))
