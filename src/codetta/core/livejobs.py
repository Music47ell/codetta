"""What Codetta is working on right now, for the bell: every background job in one list.

Each job keeps its own progress (routes/lyricsfind.py, core/damage.py, …) and registers a way to read
it here, plus what can be done to it: ``stop`` (it ends; starting it again carries on) or ``pause`` and
``resume``. Nothing is measured or kept twice.

``quiet`` jobs are the slow checks that look after the library by themselves (damaged audio, updates on
MusicBrainz): listed last, and they never make the bell itself show progress. The ones that can be
paused stay paused after a restart (``paused-jobs.json``).
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from codetta.core.atomicwrite import atomic_write

log = logging.getLogger("codetta")


@dataclass
class Job:
    title: str
    read: Callable[[], dict | list[dict] | None]  # None: not running
    stop: Callable[[], object] | None = None
    pause: Callable[[], object] | None = None
    resume: Callable[[], object] | None = None
    open: dict | None = None  # where tapping it goes, like a notification's action
    quiet: bool = False


class LiveJobs:
    def __init__(self, file: Path) -> None:
        self.file = file
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        try:
            data = json.loads(file.read_text("utf-8"))
            self._paused = {p for p in data if isinstance(p, str)} if isinstance(data, list) else set()
        except (OSError, ValueError):
            self._paused = set()

    def add(self, id: str, title: str, read: Callable[[], dict | list[dict] | None], **more) -> None:
        self.jobs[id] = Job(title, read, **more)

    def add_check(self, id: str, title: str, read: Callable[[], dict | None], nudge: Callable[[], object], **more) -> None:
        """A quiet check, paused and resumed here: its own "may I run?" asks ``paused(id)``."""
        def set_paused(on: bool) -> None:
            with self.lock:
                (self._paused.add if on else self._paused.discard)(id)
                atomic_write(self.file, json.dumps(sorted(self._paused)))
            nudge()

        def with_pause() -> dict | None:
            now = read()
            return now and {**now, "paused": self.paused(id)}

        self.add(id, title, with_pause, pause=lambda: set_paused(True), resume=lambda: set_paused(False), quiet=True, **more)

    def paused(self, id: str) -> bool:
        return id in self._paused

    def live(self) -> list[dict]:
        """The jobs under way: ``done`` of ``total`` (either may be unknown), and what it's on now."""
        out = []
        for id, job in self.jobs.items():
            try:
                now = job.read()
            except Exception as exc:  # noqa: BLE001 - one job that can't say never hides the others
                log.warning("Couldn't read how %s is getting on: %s", id, exc)
                continue
            for n in now if isinstance(now, list) else [now] if now else []:
                done, total, paused = n.get("done"), n.get("total"), bool(n.get("paused"))
                share = n.get("share")
                if share is None and total and done is not None:
                    share = done / total
                out.append({
                    "id": id, "title": job.title, "done": done, "total": total, "unit": n.get("unit", "song"),
                    # Never 100 while it's still at it.
                    "percent": None if share is None else max(0, min(99, int(share * 100))),
                    "now": n.get("now") or "", "eta": n.get("eta"), "paused": paused,
                    "can": "resume" if paused and job.resume else "pause" if job.pause and not paused else "stop" if job.stop else None,
                    "open": n.get("open") or job.open, "quiet": job.quiet or paused,
                })
        return sorted(out, key=lambda j: j["quiet"])

    def do(self, id: str, what: str) -> bool:
        """Stop, pause or resume one. False when that job can't."""
        job = self.jobs.get(id)
        act = getattr(job, what, None) if job and what in ("stop", "pause", "resume") else None
        if act is None:
            return False
        act()
        return True
