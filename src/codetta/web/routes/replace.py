"""Replace a song's file (core/replacefile.py): upload the new one, see the two side by side, then swap.

- ``PUT /api/files/replacement``: the new file, streamed to the config folder (never into the library);
  answers with both files' quality, length and size, and anything worth a second look.
- ``POST /api/files/replace``: does it, as one undoable entry in Activity.
- ``DELETE /api/files/replacement/{token}``: changed your mind.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import threading
import time

from fastapi import HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from codetta.core import importer
from codetta.core import replacefile as rf
from codetta.core.engine import SUPPORTED_EXTENSIONS, MetadataError
from codetta.core.library import is_special
from codetta.web.common import MAX_PATH_CHARS, FileReplaceIn

_TOKEN = re.compile(r"^[0-9a-f]{24}$")


def register(app, shared) -> None:
    library, engine, activity, lib_index = shared.library, shared.engine, shared.activity, shared.lib_index
    folder = shared.settings.config_dir / "replacing"
    shutil.rmtree(folder, ignore_errors=True)  # uploads from before a restart: nobody can confirm those
    waiting: dict[str, rf.Staged] = {}
    lock = threading.Lock()

    def song(path: str) -> str:
        """The library song meant, when it's one that may be replaced."""
        shared.require_library()
        rel = path.strip().strip("/")
        if not rel or is_special(rel):
            raise HTTPException(422, "Choose a song in your music folder.")
        target = library.resolve(rel)
        if not target.is_file() or target.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise HTTPException(404, "That song isn't there any more.")
        if library.in_readonly_library(rel):
            raise HTTPException(409, "That library is read-only.")
        return library.relative(target) if not target.is_symlink() else rel

    def drop(token: str) -> None:
        with lock:
            gone = waiting.pop(token, None)
        if gone:
            gone.file.unlink(missing_ok=True)

    @app.put("/api/files/replacement")
    async def upload_replacement(request: Request, path: str = Query(..., max_length=MAX_PATH_CHARS), name: str = Query(..., max_length=500)) -> dict:
        """The file that would take this song's place. Nothing in the library changes yet."""
        rel = await run_in_threadpool(song, path)
        ext = os.path.splitext(name)[1].lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise HTTPException(422, "That isn't a music file Codetta can use.")
        for token in [t for t, s in list(waiting.items()) if time.time() - s.at > rf.KEEP_STAGED]:
            drop(token)
        token = secrets.token_hex(12)
        try:
            file = await importer.receive_stream(folder, [token + ext], request.stream())
        except importer.ImportError_ as exc:
            raise HTTPException(413 if "bigger" in str(exc) else 422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"Couldn't save the file: {exc.strerror or exc}") from exc
        with lock:
            waiting[token] = rf.Staged(rel, file, ext)

        def compare() -> dict:
            was, now = rf.describe(engine, library.resolve(rel)), rf.describe(engine, file)
            warnings = rf.warnings(was, now)
            if "same" not in warnings and shared.upload_quality(file, now["track"]):
                warnings.append("lossy")
            return {"token": token, "was": was, "now": now, "warnings": warnings}
        try:
            return await run_in_threadpool(compare)
        except (MetadataError, FileNotFoundError) as exc:
            drop(token)
            raise HTTPException(422, "Codetta can't read that file as music, so nothing was changed.") from exc

    @app.delete("/api/files/replacement/{token}")
    def cancel_replacement(token: str) -> dict:
        if _TOKEN.match(token):
            drop(token)
        return {"ok": True}

    @app.post("/api/files/replace")
    def replace_file(body: FileReplaceIn) -> dict:
        """Put the uploaded file in this song's place. The old one waits in Recently deleted; Activity undoes it."""
        rel = song(body.path)
        with lock:
            staged = waiting.get(body.token)
            if staged is None or staged.path != rel or not staged.file.is_file():
                raise HTTPException(410, "That upload is gone. Choose the file again.")
            waiting.pop(body.token)  # once only
        try:
            old = library.resolve(rel)
            was, now = rf.describe(engine, old), rf.describe(engine, staged.file)
            left = rf.carry_tags(engine, old, staged.file) if body.tags == "yours" else []
            new_rel = os.path.splitext(rel)[0] + staged.ext if os.path.splitext(rel)[1].lower() != staged.ext else rel
            undo = rf.swap(library.resolve, rel, new_rel, staged.file)
        except MetadataError as exc:
            raise HTTPException(422, f"Nothing was changed: {exc}") from exc
        except FileExistsError as exc:
            raise HTTPException(409, exc.strerror or str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"Nothing was changed: {exc.strerror or exc}") from exc
        finally:
            staged.file.unlink(missing_ok=True)
        activity.add("replace", f"Replaced the file of “{was['title'] or rel.rsplit('/', 1)[-1]}”", files=[new_rel],
                     changes=[{"key": "quality", "old": was["detail"] or was["quality"], "new": now["detail"] or now["quality"]}], undo=undo)
        lib_index.mark_dirty([rel, new_rel])
        shared.art_cache.clear()
        return {"path": new_rel, "left": left}
