"""Browsing the library, streaming a track and its lyrics."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re
import time
from typing import Literal

from fastapi import HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from codetta.core.albumfacts import album_facts
from codetta.core import riplog
from codetta.core.leanstream import lean
from codetta.core.library import is_special, read_lrc
from codetta.core.lyricsfind import keep, undo_of
from codetta.core.engine import MetadataError
from codetta.core.library import LibraryPathError
from codetta.core.playable import ConvertError
from codetta.core.providers import ProviderError, TrackQuery
from codetta.web.common import (
    MAX_PATH_CHARS,
    STREAM_TYPES,
    BrowseOut,
    Crumb,
    FolderCoversIn,
    LyricsSaveIn,
    TrackOut,
)


def register(app, shared) -> None:
    engine = shared.engine
    folder_out = shared.folder_out
    lib_index = shared.lib_index
    library = shared.library

    @app.post("/api/library/refresh")
    def refresh_library() -> dict:
        """Look at the music folder again now: music added, moved or changed outside Codetta (a file
        manager, a sync) shows up everywhere. Waits for the look (up to half a minute) and says
        what changed; a bigger library carries on in the background."""
        require_library()
        before = lib_index.status().files
        version = lib_index.version
        lib_index.folder_covers.forget()  # cover.jpg files dropped in meanwhile
        lib_index.request_rescan(force=True)
        shared.later("rescan_smart")()  # .nsp files added or changed too
        start = time.monotonic()
        while time.monotonic() - start < 2 and not lib_index.status().scanning and lib_index.version == version:
            time.sleep(0.05)  # until the scan has begun (or finished already, on a small library)
        while time.monotonic() - start < 30 and lib_index.status().scanning:
            time.sleep(0.1)
        status = lib_index.status()
        return {"files": status.files, "added": max(0, status.files - before), "removed": max(0, before - status.files),
                "changed": lib_index.version != version, "done": not status.scanning}

    lrclib = shared.lrclib
    require_connection = shared.require_connection
    require_library = shared.require_library
    to_out = shared.to_out
    tracks_out = shared.tracks_out

    # Only the first read of a library: the quick looks for changes after that are over in moments.
    shared.live_jobs.add("scan", "Reading your library",
                         lambda: {"done": st.seen} if (st := lib_index.status()).scanning and not st.ready else None)

    @app.get("/api/browse", response_model=BrowseOut)
    def browse(path: str = Query("", max_length=MAX_PATH_CHARS, description="Folder, relative to the music folder")):
        """One folder: its subfolders and the tags of its audio files."""
        require_library()
        listing = library.list_folder(path)
        crumbs = [Crumb(name="Library", path="")]
        parts = listing.path.split("/") if listing.path else []
        for i, part in enumerate(parts):
            crumbs.append(Crumb(name=part, path="/".join(parts[: i + 1])))
        if len(listing.folders) > 16:
            with ThreadPoolExecutor(max_workers=8, thread_name_prefix="codetta-ls") as pool:
                folders_out = list(pool.map(folder_out, listing.folders))
        else:
            folders_out = [folder_out(f) for f in listing.folders]
        tracks = tracks_out(listing.files)
        songs = [t.tags for t in tracks if not t.error]
        names = {v for t in songs if (v := (t.get("album") or [""])[0])}
        return BrowseOut(
            path=listing.path,
            name=crumbs[-1].name,
            breadcrumbs=crumbs,
            folders=folders_out,
            skipped=listing.skipped,
            tracks=tracks,
            facts=album_facts(names.pop() if len(names) == 1 else crumbs[-1].name, songs) if songs else {},
            rip=[lg.summary() for lg in riplog.in_folder(library.resolve(listing.path))] if listing.files else [],
        )

    @app.post("/api/folder-covers")
    def folder_covers(body: FolderCoversIn) -> dict:
        """A cover for each folder in the grid: a track inside it with embedded art (from the
        search index, so nothing is read from disk). The page shows it with /api/art."""
        require_library()
        folders = []
        for rel in body.paths:
            try:
                folders.append(library.relative(library.resolve(rel)))  # rejects anything outside the library
            except (LibraryPathError, ValueError):
                continue
        found = lib_index.cover_tracks(f for f in folders if not is_special(f))
        return {"covers": {f: {"path": p, "hash": h} for f, (p, h) in found.items()}}

    @app.get("/api/track", response_model=TrackOut)
    def get_track(path: str = Query(..., max_length=MAX_PATH_CHARS, description="File, relative to the music folder")):
        require_library()
        return to_out(path, engine.load_metadata(library.resolve(path)))

    @app.get("/api/stream", responses={200: {"content": {"audio/*": {}}}, 206: {"description": "Part of the file"}})
    def stream(request: Request, path: str = Query(..., max_length=MAX_PATH_CHARS, description="File, relative to the music folder"),
               as_: Literal["flac"] | None = Query(None, alias="as", description="A FLAC copy, for a file the browser can't play"),
               original: bool = Query(False, description="Send the file exactly as it is, cover and all (bit-perfect mode)")):
        """The audio for the in-browser player. Supports seeking (HTTP range requests). The file as it is,
        or with ``as=flac`` a converted copy (core/playable.py). A FLAC or MP3 with a big picture inside comes without it
        (core/leanstream.py), so the sound starts sooner: the player shows the cover from /api/art. With
        ``original=1`` none of it is changed: the bytes are the file's own, for bit-perfect playback."""
        require_library()
        target = library.resolve(path)
        mime = STREAM_TYPES.get(target.suffix.lower())
        if mime is None or not target.is_file():
            raise HTTPException(404, "No such audio file")
        if as_:
            try:
                rate = engine.load_metadata(target).sample_rate
            except (MetadataError, OSError):
                rate = None
            try:
                copy = shared.playable.get(target, rate)
            except ConvertError as exc:
                raise HTTPException(415, str(exc)) from exc
            return FileResponse(copy, media_type="audio/flac", content_disposition_type="inline",
                                headers={"Cache-Control": "private, max-age=3600"})
        headers = {"Cache-Control": "private, max-age=3600", "Accept-Ranges": "bytes"}
        slim = None if original else lean(target)
        if slim is None:
            # The type comes from Codetta's own list (always audio/*), never from the file.
            return FileResponse(target, media_type=mime, content_disposition_type="inline",
                                headers={"Cache-Control": "private, max-age=3600"})
        start, end, partial = 0, slim.size - 1, False
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (request.headers.get("range") or "").strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), slim.size - 1) if m.group(2) else slim.size - 1
            else:  # the last n bytes
                start = max(0, slim.size - int(m.group(2)))
            if start > end or start >= slim.size:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{slim.size}"})
            partial = True

        def body():
            with target.open("rb") as f:
                for source, offset, length in slim.ranges(start, end):
                    if source == "head":
                        yield slim.head[offset:offset + length]
                        continue
                    f.seek(offset)
                    while length > 0:
                        chunk = f.read(min(length, 256 * 1024))
                        if not chunk:
                            return
                        length -= len(chunk)
                        yield chunk

        headers["Content-Length"] = str(end - start + 1)
        if partial:
            headers["Content-Range"] = f"bytes {start}-{end}/{slim.size}"
        return StreamingResponse(body(), status_code=206 if partial else 200, media_type=mime, headers=headers)

    LRC_LINE = re.compile(r"^\s*\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")

    WORD_TIMES = re.compile(r"<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>")
    timed = lambda text: sum(1 for line in text.splitlines() if LRC_LINE.match(line)) >= 2  # noqa: E731

    @app.get("/api/lyrics")
    def get_lyrics(path: str = Query(..., max_length=MAX_PATH_CHARS, description="File, relative to the music folder")) -> dict:
        """The track's lyrics for the player: the lyrics tag, or the ``.lrc`` file next to it (as
        Navidrome reads them) when the tag is empty or only the file is timed. ``synced`` when
        it's timed LRC; ``words`` when it times each word too (enhanced LRC: ``<00:12.34>word``)."""
        require_library()
        target = library.resolve(path)
        text, source = "", None
        try:
            text = "\n".join(engine.load_metadata(target).tags.get("lyrics", [])).strip()
            source = "tag" if text else None
        except (MetadataError, OSError):
            pass
        if not text or not timed(text):  # a timed file beats plain words in the tag: it can follow the song
            try:
                beside = read_lrc(target) or (read_lrc(target, suffix=".txt") if not text else "")
                if beside and (not text or timed(beside)):
                    text, source = beside, "file"
            except OSError:
                pass
        synced = timed(text)
        return {"lyrics": text, "source": source, "synced": synced, "words": synced and bool(WORD_TIMES.search(text))}

    @app.get("/api/lyrics/lookup")
    def lyrics_lookup(path: str = Query(..., max_length=MAX_PATH_CHARS, description="File, relative to the music folder")) -> dict:
        """Look up lyrics for a track on LRCLIB (sends artist, title, album and length only).
        Returns a suggestion; nothing is written."""
        require_connection("lyrics")
        require_library()
        meta = engine.load_metadata(library.resolve(path))
        first = lambda key: (meta.tags.get(key) or [""])[0].strip()
        artist = first("artist") or first("albumartist")
        title = first("title")
        if not artist or not title:
            raise HTTPException(422, "Add the artist and title first, so the right song can be found.")
        try:
            result = lrclib.lyrics(TrackQuery(artist=artist, title=title, album=first("album"), duration=meta.duration))
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc
        return {"found": result is not None, "result": result.to_dict() if result else None}

    @app.post("/api/lyrics/save")
    def save_lyrics(body: LyricsSaveIn) -> dict:
        """Keep lyrics with a song: inside the file (the lyrics tag), in a file beside it named like the
        song (``.lrc``, which Navidrome and most players read, or ``.txt``), or both (the tag and a
        ``.lrc``). Enhanced LRC (word by word) is kept as it is. One Activity entry; Undo takes it back."""
        require_library()
        rel = body.path
        target = library.resolve(rel)
        if library.in_readonly_library(rel):
            raise HTTPException(409, "That library is read-only.")
        if not target.is_file():
            raise HTTPException(404, "That song isn't there any more.")
        text = body.lyrics.replace("\r\n", "\n").strip()
        if not text:
            raise HTTPException(422, "There are no lyrics to save.")
        files, saved = [rel], []
        try:
            kept = keep(engine, library, shared.art_store, rel, text, body.where)
        except (MetadataError, OSError) as exc:
            raise HTTPException(500, f"Those lyrics couldn't be saved: {library.message(exc)}") from exc
        if body.where in ("tag", "both"):
            saved.append("in the file")
        if kept["beside"]:
            files.append(kept["beside"])
            saved.append(f"as {kept['beside'].rsplit('/', 1)[-1]}")
        undo = undo_of([kept])
        shared.activity.add("edit", f"Saved lyrics for {target.stem}", files=files, undo=undo,
                            changes=[{"key": "lyrics", "old": "", "new": " and ".join(saved)}])
        lib_index.mark_dirty([rel])
        return {"ok": True, "source": "file" if body.where in ("lrc", "txt") else "tag", "saved": saved}
