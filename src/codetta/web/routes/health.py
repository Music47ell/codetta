"""Library health: what's worth fixing across the library."""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import HTTPException, Query

from codetta.core.engine import SUPPORTED_EXTENSIONS as AUDIO_EXTENSIONS
from codetta.core.library import INBOX, LibraryPathError, TooManyFilesError, audio_files, is_special
from codetta.core.atomicwrite import atomic_write
from codetta.core.damage import DamageChecker, DamageStore
from codetta.core.health import (
    CATEGORIES as HEALTH_CATEGORIES,
)
from codetta.core.health import (
    CHECKS as HEALTH_CHECKS,
)
from codetta.core.health import (
    MAX_DETAIL,
    MB_RELEASE_KEYS,
    HealthStore,
    folder_has_cue,
    folder_rip_logs,
    folder_has_image,
    issue_id,
)
from codetta.core.musicbrainz import ID_LABELS as MB_ID_LABELS
from codetta.core.sourcecheck import judge, suspicious
from codetta.core.tagmap import FIELDS
from codetta.core.health import (
    build_state as health_build_state,
    materialize as health_materialize,
    update_folders as health_update_folders,
)
from codetta.core.health import BY_ID as HEALTH_BY_ID
from codetta.core.health import _album_folder
from codetta.web.common import DamageTestIn, HealthFixAllIn, HealthFixIn, HealthIgnoreAllIn, HealthIssueIn, HealthSettingsIn, MAX_ORGANIZE, _unique, log


WATCH_EVERY = 120  # s between looks at whether there's something new to tell
TELL_AGAIN = 6 * 3600  # s at least between two notifications (an unread one is brought up to date instead)
NEWS = "health:found"


def register(app, shared) -> None:
    connections = shared.connections
    inbox = shared.inbox
    lib_index = shared.lib_index
    library = shared.library
    require_library = shared.require_library
    settings = shared.settings
    apply_per_file = shared.later("apply_per_file")  # defined in routes/activity.py
    delete_paths = shared.later("delete_paths")  # routes/files.py
    media_server = shared.media_server

    def checks_here() -> list:
        """The checks for this setup: a music server's own only when that's the server set up."""
        kind = media_server.store.kind if media_server.active else None
        return [c for c in HEALTH_CHECKS if not c.servers or kind in c.servers]

    health_store = HealthStore(settings.config_dir / "health.json")
    shared.share(health_store=health_store)
    refresh_store = shared.refresh_store  # Updates on MusicBrainz (routes/musicbrainz.py)
    field_labels = {f.key: f.label for f in FIELDS} | MB_ID_LABELS

    # ---- Damaged audio (core/damage.py): songs played through once in the background ----------------
    damage_store = DamageStore(settings.config_dir / "damage.sqlite3")
    damage_songs: dict = {"version": None, "songs": []}

    def songs_for_damage() -> list[tuple[str, int, int, float]]:
        """(path, size, mtime, length) of every song, worked out again only when the library changes."""
        v = lib_index.version
        if damage_songs["version"] != v:
            damage_songs["songs"] = lib_index.song_stats()
            damage_songs["version"] = v
        return damage_songs["songs"]

    def damage_wanted() -> bool:
        return health_store.enabled and "damaged_audio" not in health_store.disabled and lib_index.status().ready

    damage_checker = DamageChecker(
        damage_store, songs_for_damage, library.resolve, lambda: damage_wanted() and not shared.live_jobs.paused("damage"))
    shared.live_jobs.add_check("damage", "Listening for damaged audio", lambda: damage_checker.live() if damage_wanted() else None,
                               damage_checker.nudge, open={"open": "health"})
    app.state.damage_start, app.state.damage_stop = damage_checker.start, damage_checker.stop  # with the app (web/app.py)
    shared.share(damage_checker=damage_checker)
    app.state.damage_checker = damage_checker  # tests check a song directly

    def good_copies(found: list[tuple[str, str, str]]) -> dict[str, str]:
        """For damaged songs, another copy of the same recording elsewhere that isn't known to be damaged."""
        damaged = {p for p, _, _ in found}
        stored = lib_index.stored(list(damaged))
        out: dict[str, str] = {}
        for path in damaged:
            track = stored.get(path, (0, 0, {}))[2]
            tags = track.get("tags") or {}
            folder = path.rsplit("/", 1)[0] if "/" in path else ""
            candidates: set[str] = set()
            mbid = next((v for v in tags.get("musicbrainz_trackid") or [] if v.strip()), "")
            if mbid:
                candidates |= lib_index.paths_where("musicbrainz_trackid", mbid, limit=200)
            if not candidates:
                title = next((v for v in tags.get("title") or [] if v.strip()), "")
                artist = next((v for v in tags.get("artist") or [] if v.strip()), "")
                if title and artist:
                    candidates = (lib_index.paths_where("title", title, limit=500)
                                  & (lib_index.paths_where("artist", artist, limit=500)
                                     | lib_index.paths_where("albumartist", artist, limit=500)))
            good = sorted(c for c in candidates
                          if c != path and c not in damaged
                          and (c.rsplit("/", 1)[0] if "/" in c else "") != folder)
            if good:
                out[path] = good[0]
        return out

    def damage_issues() -> list[dict]:
        """One issue per album folder with damaged songs: which ones, and what's wrong with each."""
        found = damage_store.damaged()
        if not found:
            return []
        stored = lib_index.stored([p for p, _, _ in found])
        copies = good_copies(found)
        by_folder: dict[str, list] = {}
        for path, problem, detail in found:
            if path in stored:
                by_folder.setdefault(path.rsplit("/", 1)[0] if "/" in path else "", []).append((path, problem, detail, stored[path][2]))
        out = []
        for folder, songs in by_folder.items():
            tags = [t.get("tags") or {} for *_, t in songs]
            first_of = lambda key: next((v[0] for t in tags if (v := t.get(key))), "")  # noqa: E731

            def what(problem: str, detail: str) -> str:
                if problem == "ends":
                    return f"ends early, at {detail}"
                if problem == "checksum":
                    return "the sound doesn't match the file's checksum"
                return f"a damaged spot ({detail})" if detail else "a damaged spot"

            lines = [f"{(t.get('tags') or {}).get('title', [path.rsplit('/', 1)[-1]])[0]}: {what(problem, detail)}"
                     for path, problem, detail, t in songs]
            n = len(songs)
            out.append({
                "id": issue_id("damaged_audio", folder + "|" + ",".join(p for p, *_ in songs)), "check": "damaged_audio",
                "category": "tags", "folder": folder, "album": first_of("album") or folder.rsplit("/", 1)[-1],
                "artist": first_of("albumartist") or first_of("artist"), "tracks": n,
                "message": "1 song with damaged audio" if n == 1 else f"{n} songs with damaged audio",
                "detail": lines[:MAX_DETAIL], "more": max(0, n - MAX_DETAIL), "fix": None,
                "actions": ["open", "audio", "slskd"],
                "copies": {p: copies[p] for p, *_ in songs if p in copies},
            })
        return out

    def source_issues() -> list[dict]:
        """One issue per album folder with songs that look made from a lossy copy (core/sourcecheck.py)."""
        if "lossy_source" in health_store.disabled:
            return []
        by_folder: dict[str, list[tuple[str, str]]] = {}
        for path, (_, measured, fine) in shared.source_store.all().items():
            by_folder.setdefault(path.rsplit("/", 1)[0] if "/" in path else "", []).append(
                (path, "clean" if fine else judge(measured)["verdict"]))
        odd = {f: [p for p, v in songs if v in ("likely", "maybe")] for f, songs in by_folder.items()
               if suspicious([v for _, v in songs])}
        stored = lib_index.stored([p for songs in odd.values() for p in songs])
        out = []
        for folder, paths in odd.items():
            songs = sorted(p for p in paths if p in stored)
            if not songs:
                continue
            tags = [stored[p][2].get("tags") or {} for p in songs]
            first_of = lambda key: next((v[0] for t in tags if (v := t.get(key))), "")  # noqa: E731
            n = len(songs)
            out.append({
                "id": issue_id("lossy_source", folder + "|" + ",".join(songs)), "check": "lossy_source",
                "category": "tags", "folder": folder, "album": first_of("album") or folder.rsplit("/", 1)[-1],
                "artist": first_of("albumartist") or first_of("artist"), "tracks": n,
                "message": "1 song looks made from a lossy copy" if n == 1 else f"{n} songs look made from a lossy copy",
                "detail": [(t.get("title") or [p.rsplit("/", 1)[-1]])[0] for p, t in zip(songs, tags)][:MAX_DETAIL],
                "more": max(0, n - MAX_DETAIL), "fix": None, "actions": ["open", "quality", "slskd"],
            })
        return out

    def update_issues() -> list[dict]:
        """Albums the background check found updates for on MusicBrainz."""
        if not connections.enabled("musicbrainz"):
            return []
        out = []
        for u in refresh_store.updates():
            n = u["changes"]
            labels = list(dict.fromkeys(field_labels.get(k, k) for k in u["keys"]))
            out.append({
                # A new kind of change shows again even after the last one was ignored.
                "id": issue_id("mb_updates", u["folder"] + "|" + ",".join(u["keys"])), "check": "mb_updates",
                "category": "tags", "folder": u["folder"],
                "album": u["album"] or u["folder"].rsplit("/", 1)[-1], "artist": u["artist"], "tracks": u["tracks"],
                "message": "Updates for 1 song" if n == 1 else f"Updates for {n} songs",
                "detail": labels[:MAX_DETAIL], "more": max(0, len(labels) - MAX_DETAIL),
                "fix": None, "actions": ["open", "refresh"],
            })
        return out
    health_cache: dict = {
        "key": None, "index_version": 0, "matches_version": 0, "skip": None,
        "state": None, "data": None, "at": 0.0, "full_at": 0.0, "fixed": {}, "complete": False,
    }
    health_lock = threading.Lock()

    health_compute_lock = threading.Lock()
    health_worker: dict = {"thread": None}

    def health_key() -> tuple[int, int]:
        return (lib_index.version, refresh_store.matches_version)

    def health_compute() -> None:
        with health_compute_lock:
            lib_index.flush_dirty()
            idx_ver = lib_index.version
            m_ver = refresh_store.matches_version
            key = (idx_ver, m_ver)
            complete = lib_index.status().ready  # made from the whole library, not mid-way through the first scan
            inbox_folder = inbox.settings.folder
            skip = tuple([inbox_folder] if inbox_folder and not is_special(inbox_folder) else [])
            now = time.time()
            with health_lock:
                prev_state = health_cache["state"]
                prev_idx = health_cache["index_version"]
                prev_m = health_cache["matches_version"]
                prev_skip = health_cache["skip"]
                prev_complete = health_cache["complete"]
                full_age = now - health_cache["full_at"]
            can_incremental = (
                prev_state is not None and prev_complete and complete and prev_skip == skip and full_age <= 600
            )
            dirty_folders: set[str] | None = None
            if can_incremental:
                idx_changed = lib_index.changed_paths_since(prev_idx)
                m_changed = refresh_store.changed_catalog_paths_since(prev_m)
                if idx_changed is not None and m_changed is not None:
                    dirty_folders = {_album_folder(p) for p in (idx_changed | m_changed) if not is_special(p)}
                    if len(dirty_folders) > 50:
                        dirty_folders = None
            has_img = folder_has_image(library.resolve)
            has_cue = folder_has_cue(library.resolve)
            has_rip = folder_rip_logs(library.resolve)
            if dirty_folders is not None and prev_state is not None:
                if dirty_folders:
                    dirty_tracks = lib_index.tracks_in_folders(dirty_folders, include_folder_art=False)
                    dirty_matched = {
                        p for p, t in dirty_tracks
                        if any(
                            isinstance(v, str) and v.strip()
                            for k in MB_RELEASE_KEYS
                            for v in ((t.get("tags") or {}).get(k) or ())
                        )
                    } | refresh_store.matched_catalog_paths()
                    health_update_folders(prev_state, dirty_folders, dirty_tracks, has_img, dirty_matched, skip, has_cue, has_rip)
                data = health_materialize(prev_state)
                with health_lock:
                    health_cache.update(
                        data=data, key=key, index_version=idx_ver, matches_version=m_ver,
                        at=now, complete=complete,
                    )
                return
            matched = lib_index.paths_with_any(MB_RELEASE_KEYS) | refresh_store.matched_catalog_paths()
            state = health_build_state(
                lib_index.iter_tracks(include_folder_art=False), has_img, matched, skip, has_cue, has_rip,
            )
            data = health_materialize(state)
            with health_lock:
                health_cache.update(
                    state=state, data=data, key=key, index_version=idx_ver, matches_version=m_ver,
                    skip=skip, at=now, full_at=now, complete=complete,
                )

    def health_refreshing() -> bool:
        t = health_worker["thread"]
        return bool(t and t.is_alive())

    def health_data(wait: float = 0.0) -> dict:
        """Every issue. The first check waits for the answer; after that, a change to the library
        (or 10 minutes, for cover files) re-checks incrementally in milliseconds (or in the background
        for a full rescan, waiting briefly when Library health opens)."""
        lib_index.flush_dirty()
        want = health_key()
        with health_lock:
            data = health_cache["data"]
            stale = health_cache["key"] != want or time.time() - health_cache["full_at"] > 600
            partial = not health_cache["complete"] and lib_index.status().ready
        if data is None or partial:  # never show an answer from half a library once the whole one is read
            health_compute()
        elif stale and not health_refreshing():
            t = threading.Thread(target=health_compute, name="codetta-health", daemon=True)
            health_worker["thread"] = t
            t.start()
        if wait > 0:
            t = health_worker["thread"]
            if t and t.is_alive():
                t.join(timeout=wait)
                # If another change landed while that pass ran, kick off one follow-up pass.
                with health_lock:
                    still_stale = health_cache["key"] != health_key()
                if still_stale and not health_refreshing():
                    t2 = threading.Thread(target=health_compute, name="codetta-health", daemon=True)
                    health_worker["thread"] = t2
                    t2.start()
                    t2.join(timeout=max(0.1, wait / 2))
        return health_cache["data"]

    def health_public(issue: dict) -> dict:
        """What the page needs: never the file lists or the planned changes themselves."""
        fix = issue.get("fix")
        return {k: v for k, v in issue.items() if k not in ("paths", "fix")} | {
            "fix": {"label": fix["label"], "summary": fix["summary"], "kind": fix.get("kind", "tags")} if fix else None}

    def readonly_libraries() -> set[str]:
        """Mounted/linked libraries Codetta can't write to (e.g. Docker :ro mounts)."""
        return {f["name"] for f in library.own_folders() if not f["writable"]}

    def in_readonly(rel: str, ro: set[str]) -> bool:
        return bool(ro) and bool(rel) and rel.split("/", 1)[0] in ro

    def touches_readonly(issue: dict, ro: set[str]) -> bool:
        if not ro:
            return False
        if in_readonly(issue["folder"], ro) or any(in_readonly(f, ro) for f in (issue.get("folders") or ())):
            return True
        fix = issue.get("fix") or {}
        targets = ([p for g in fix.get("groups", []) for p in g] if fix.get("kind") == "keep"
                   else list((fix.get("per_file") or {}).keys()))
        return any(in_readonly(p, ro) for p in targets)

    def keep_choices(issue: dict, damaged: frozenset[str]) -> dict:
        """If one copy of a duplicate has damaged audio, prefer another and say which is damaged."""
        if not damaged or issue.get("check") not in ("duplicate_album", "duplicate_track") or not issue.get("choices"):
            return issue
        if not issue.get("fix") or issue["fix"].get("kind") != "keep":
            return issue
        groups, marked = [], False
        for group in issue["choices"]:
            g = [dict(c) for c in group]
            for c in g:
                c["damaged"] = (any(p.startswith(c["path"] + "/") for p in damaged) if issue["check"] == "duplicate_album"
                                else c["path"] in damaged)
                marked = marked or c["damaged"]
            if any(c["damaged"] for c in g) and any(not c["damaged"] for c in g):
                g.sort(key=lambda c: c["damaged"])  # a good copy first; the rest keep their order
            for i, c in enumerate(g):
                c["best"] = i == 0
            groups.append(g)
        if not marked:
            return issue
        fix = {**issue["fix"], "keep": [g[0]["path"] for g in groups],
               "groups": [[c["path"] for c in g] for g in groups]}
        return {**issue, "choices": groups, "fix": fix}

    def health_visible(wait: float = 0.0) -> tuple[dict, list[dict], list[dict]]:
        data = health_data(wait=wait)
        ro = readonly_libraries()
        # A fixed issue stays hidden until a check made after the fix confirms it's gone.
        fixed = {i for i, v in health_cache["fixed"].items() if (health_cache["index_version"] or 0) <= v}
        shown, ignored = [], []
        order = list(HEALTH_CATEGORIES)
        damaged = damage_store.damaged_paths()
        issues = sorted(data["issues"] + update_issues() + damage_issues() + source_issues(),
                        key=lambda i: (order.index(i["category"]), i["folder"].casefold(), i["check"]))
        here = {c.id for c in checks_here()}
        for issue in issues:
            if issue["check"] in health_store.disabled or issue["check"] not in here or issue["id"] in fixed:
                continue
            if issue.get("fix") and touches_readonly(issue, ro):
                issue = {**issue, "fix": None}
            issue = keep_choices(issue, damaged)
            (ignored if issue["id"] in health_store.ignored else shown).append(issue)
        return data, shown, ignored

    # ---- Telling you what it finds (the bell) --------------------------------------------------------
    #
    # Everything found the first time is one notification; after that, only what's new. While it's
    # unread it's brought up to date where it is; once you've read or closed it, those are told.
    told_file = settings.config_dir / "health-told.json"
    try:
        told = json.loads(told_file.read_text("utf-8"))
        told = {"told": [str(x) for x in told["told"]], "open": [str(x) for x in told["open"]], "at": float(told["at"])}
    except (OSError, ValueError, KeyError, TypeError):
        told = {"told": [], "open": [], "at": 0.0}
    told_lock = threading.Lock()
    watch: dict = {"stop": threading.Event(), "thread": None, "seen": None, "told": None}

    def one_tap(issue: dict) -> bool:
        """Can it be fixed without choosing anything? (Which copy to keep is yours to pick.)"""
        return bool(issue.get("fix")) and issue["fix"].get("kind") != "keep"

    def health_tell() -> None:
        """Bring the bell's notification in line with what Library health lists now."""
        if not health_store.enabled or not library.exists() or not lib_index.status().ready:
            return
        _, shown, _ = health_visible()
        # By check and folder: an issue's own ID changes as more songs of the album turn up.
        now = {f"{i['check']}|{i['folder']}": i for i in shown}
        with told_lock:
            last = shared.notices.find(NEWS)
            unread = bool(last and not last["read"])
            before = json.dumps(told)
            if not unread:
                told["told"], told["open"] = list(dict.fromkeys(told["told"] + told["open"])), []
            told["told"] = [k for k in told["told"] if k in now]  # gone from the list: news if it ever comes back
            new = [k for k in now if k not in told["told"]]
            if unread or (new and time.time() - told["at"] >= TELL_AGAIN):
                if new:
                    told["open"] = new
                    say([now[k] for k in new], silent=unread)
                    if not unread:
                        told["at"] = time.time()
                else:  # fixed or gone meanwhile
                    told["open"] = []
                    shared.notices.remove(last["id"])
            if json.dumps(told) != before:
                try:
                    atomic_write(told_file, json.dumps(told))
                except OSError:
                    pass  # a read-only config folder: it's told again after a restart

    def say(issues: list[dict], silent: bool) -> None:
        n, fixable = len(issues), [i for i in issues if one_tap(i)]
        kinds: dict[str, int] = {}
        for i in issues:
            kinds[i["check"]] = kinds.get(i["check"], 0) + 1
        counts = [{"label": HEALTH_BY_ID[c].label, "n": k} for c, k in sorted(kinds.items(), key=lambda x: -x[1])]
        items = [{"id": i["id"], "title": i["album"] or i["folder"].rsplit("/", 1)[-1], "folder": i["folder"], "note": i["fix"]["summary"] if one_tap(i) else i["message"],
                  "buttons": ([{"label": "Fix", "do": "health-fix", "issue": i["id"]}] if one_tap(i) else [{"label": "Open", "do": "folder", "path": i["folder"]}])
                  + [{"label": "Ignore", "do": "health-ignore", "issue": i["id"]}]
                  + ([{"label": "Open the album", "do": "folder", "path": i["folder"]}] if one_tap(i) else [])} for i in (fixable + [i for i in issues if not one_tap(i)])[:3]]
        buttons = [{"label": f"Fix {min(len(fixable), 500)}", "do": "health-fix-all"}] if len(fixable) > 1 else []
        if n > 1:
            buttons.append({"label": "See all", "do": "health"})
        shared.notices.put("health", NEWS, f"Library health found {n} thing{'s' if n != 1 else ''}",
                           ", ".join(f"{c['label']} ({c['n']})" for c in counts[:3]) + (f" and {len(counts) - 3} more" if len(counts) > 3 else ""),
                           {"open": "health"}, silent=silent, counts=counts, items=items, buttons=buttons,
                           about=[i["id"] for i in issues], of={i["id"]: HEALTH_BY_ID[i["check"]].label for i in issues}, fixable=[i["id"] for i in fixable][:500])

    def health_watch() -> None:
        while not watch["stop"].wait(WATCH_EVERY):
            try:
                if "health" in shared.notices.off or lib_index.status().scanning:
                    continue
                # Only once the library has kept still for a round (not in the middle of your edits).
                sig = (lib_index.version, refresh_store.version, len(damage_store.damaged()), tuple(sorted(health_store.disabled)), len(health_store.ignored))
                if sig == watch["seen"] and sig != watch["told"]:
                    health_tell()
                    watch["told"] = sig
                watch["seen"] = sig
            except Exception as exc:  # noqa: BLE001 - tried again next round
                log.warning("Couldn't tell what Library health found: %s", exc)

    def health_watch_start() -> None:
        if not (watch["thread"] and watch["thread"].is_alive()):
            watch["stop"].clear()
            watch["thread"] = threading.Thread(target=health_watch, name="codetta-health-watch", daemon=True)
            watch["thread"].start()

    def health_watch_stop() -> None:
        watch["stop"].set()
        fixer["stop"].set()

    app.state.health_watch_start, app.state.health_watch_stop = health_watch_start, health_watch_stop
    app.state.health_tell = health_tell  # tests don't wait for the round

    # ---- Fixing several at once, from that notification --------------------------------------------------
    fixer: dict = {"thread": None, "stop": threading.Event(), "done": 0, "total": 0, "album": ""}
    fixer_lock = threading.Lock()

    def fixing() -> bool:
        return bool(fixer["thread"] and fixer["thread"].is_alive())

    shared.live_jobs.add("health-fix", "Fixing what Library health found",
                         lambda: {"done": fixer["done"], "total": fixer["total"], "unit": "fix", "now": fixer["album"]} if fixing() else None,
                         stop=fixer["stop"].set, open={"open": "health"})

    def fix_run(issues: list[dict]) -> None:
        made: list[int] = []
        written: dict[tuple[str, str], object] = {}
        fixed = left = 0
        for issue in issues:
            if fixer["stop"].is_set():
                break
            fixer["album"] = issue["album"]
            per_file = issue["fix"]["per_file"]
            # Two fixes that disagree about the same tag: the first stands, the other waits for a look.
            if any(written.get((p, k), v) != v for p, tags in per_file.items() for k, v in tags.items()):
                left += 1
            else:
                try:
                    version = lib_index.version
                    _, failed = apply_per_file(per_file, f"Library health: {issue['fix']['summary']}", made=made)
                    written.update({(p, k): v for p, tags in per_file.items() for k, v in tags.items()})
                    if failed:
                        left += 1
                    else:
                        fixed += 1
                        health_cache["fixed"][issue["id"]] = version
                        shared.notices.item_done(NEWS, issue["id"])
                except Exception as exc:  # noqa: BLE001 - one album never stops the rest
                    log.warning("Library health, fixing %s: %s", issue["folder"], exc)
                    left += 1
            fixer["done"] += 1
        fixer["album"] = ""
        if fixed or left:
            shared.notices.put("done", "done:health-fix", f"Library health fixed {fixed} thing{'s' if fixed != 1 else ''}",
                               f"{left} couldn't be fixed and {'is' if left == 1 else 'are'} still on the list." if left else "Everything you asked for is done.",
                               {"open": "health"}, undo=made)

    @app.post("/api/library-health/fix-all")
    def health_fix_all(body: HealthFixAllIn) -> dict:
        """Apply several one-tap fixes in the background, each an undoable Activity entry; the bell shows how
        far it is, and one Undo there takes them all back. Never one that needs a choice (which copy to keep)."""
        require_library()
        if not health_store.enabled:
            raise HTTPException(409, "Library health is switched off.")
        with fixer_lock:
            if fixing():
                raise HTTPException(409, "Codetta is already fixing things. Try again when it's done.")
            with health_lock:
                stale = health_cache["key"] != health_key()
            if stale:
                health_compute()
            wanted = set(body.ids)
            issues = [i for i in health_visible()[1] if i["id"] in wanted and one_tap(i)]
            if not issues:
                raise HTTPException(409, "There's nothing left to fix there.")
            fixer["stop"].clear()
            fixer.update(done=0, total=len(issues), album="")
            fixer["thread"] = threading.Thread(target=fix_run, args=(issues,), name="codetta-health-fix", daemon=True)
            fixer["thread"].start()
        return {"fixing": len(issues)}

    HEALTH_PAGE = 200  # issues per answer; "Show more" asks for the next ones

    @app.get("/api/library-health")
    def get_health_route(category: str = Query("all", max_length=20), offset: int = Query(0, ge=0, le=1_000_000),
                         limit: int = Query(HEALTH_PAGE, ge=1, le=1000)) -> dict:
        """Library health: things worth fixing, found from the search index. Issues come a page
        at a time (a big library can have thousands); ``count`` and the category counts are totals."""
        return get_health(category, offset, limit)

    def get_health(category: str = "all", offset: int = 0, limit: int = HEALTH_PAGE) -> dict:
        require_library()
        if not health_store.enabled:  # switched off: nothing is checked at all
            return {"enabled": False, "indexing": False, "refreshing": False, "albums": 0, "tracks": 0,
                    "unmatched": None, "count": 0, "categories": [], "checks": [], "issues": [], "ignored": []}
        data, shown, ignored = health_visible(wait=1.5)
        return {
            "enabled": True,
            "indexing": not lib_index.status().ready,
            # Songs still to be played through for damaged audio (the first time, a while on a big library).
            "audio_left": damage_checker.left if damage_checker.binary and "damaged_audio" not in health_store.disabled else 0,
            "source_left": shared.source_checker.left if shared.source_checker.binary and "lossy_source" not in health_store.disabled else 0,
            "refreshing": health_refreshing(),
            "albums": data["albums"], "tracks": data["tracks"],
            "unmatched": data["unmatched"] if connections.enabled("musicbrainz") else None,
            "count": len(shown),
            "categories": [{"id": c, "label": label, "count": sum(i["category"] == c for i in shown)}
                           for c, label in HEALTH_CATEGORIES.items()],
            "checks": [{"id": c.id, "category": c.category, "label": c.label, "about": c.about,
                        "enabled": c.id not in health_store.disabled} for c in checks_here()],
            "category": category, "offset": offset,
            "issues": [health_public(i) for i in (shown if category == "all" else [x for x in shown if x["category"] == category])[offset:offset + limit]],
            "shown_total": len(shown) if category == "all" else sum(x["category"] == category for x in shown),
            "ignored": [health_public(i) for i in ignored[:limit]],
            "ignored_total": len(ignored),
        }

    shared.share(health_count=lambda: len(health_visible()[1]) if health_store.enabled else 0)  # for a dashboard

    @app.get("/api/library-health/summary")
    def get_health_summary() -> dict:
        """Just the count (for the card on the Library page)."""
        require_library()
        if not health_store.enabled:
            return {"enabled": False, "count": 0, "indexing": False}
        _, shown, _ = health_visible(wait=0.5)
        return {"enabled": True, "count": len(shown), "indexing": not lib_index.status().ready}

    @app.post("/api/damage/test")
    def damage_test(body: DamageTestIn) -> dict:
        """Test audio now: chosen songs, a folder, or every song again in the background."""
        require_library()
        if not damage_checker.binary:
            raise HTTPException(409, "Testing audio needs ffmpeg, which isn't installed on this server.")
        if body.all:
            if not damage_wanted():
                raise HTTPException(409, "Turn on Library health's Damaged audio check first.")
            total = len(songs_for_damage())
            damage_store.clear()
            damage_checker.nudge()
            return {"background": True, "total": total}
        if body.folder is not None:
            folder = body.folder.strip().strip("/")
            if is_special(folder):
                raise HTTPException(422, "Choose songs inside your music folder.")
            try:
                rels = audio_files(library, folder, body.recursive, MAX_ORGANIZE)
            except TooManyFilesError as exc:
                raise HTTPException(422, str(exc)) from exc
            except LibraryPathError as exc:
                raise HTTPException(400, str(exc)) from exc
        else:
            rels = []
            for rel in _unique(body.paths):
                try:
                    if is_special(rel) and not rel.startswith(INBOX + "/"):
                        continue
                    if library.resolve(rel).is_file():
                        rels.append(rel)
                except (LibraryPathError, OSError, ValueError):
                    continue
        if not rels:
            raise HTTPException(422, "There are no songs here to test.")
        if len(rels) > 40:
            if not damage_wanted():
                raise HTTPException(409, "Turn on Library health's Damaged audio check to test this many songs.")
            damage_store.forget(rels)
            damage_checker.nudge()
            return {"background": True, "total": len(rels)}
        durations = {p: d for p, _, _, d in songs_for_damage()}
        with ThreadPoolExecutor(max_workers=min(4, len(rels)), thread_name_prefix="codetta-damage-test") as pool:
            found = [r for r in pool.map(lambda rel: damage_checker.check_now([rel], durations), rels) if r]
        checked = [r[0] for r in found]
        return {"background": False, "tested": len(checked), "damaged": [r for r in checked if r["kind"]]}

    @app.put("/api/library-health/settings")
    def put_health_settings(body: HealthSettingsIn) -> dict:
        known = {c.id for c in HEALTH_CHECKS}
        with health_store.lock:
            if body.enabled is not None:
                health_store.enabled = body.enabled
            if body.disabled is not None:
                health_store.disabled = {c for c in body.disabled if c in known}
        try:
            health_store.save()
        except OSError as exc:
            raise HTTPException(500, f"Could not save to the config folder: {exc}") from exc
        shared.refresh_checker.nudge()  # Updates on MusicBrainz may have just been switched on
        shared.source_checker.nudge()  # and so may this one
        return get_health()

    @app.post("/api/library-health/ignore")
    def health_ignore(body: HealthIssueIn) -> dict:
        with health_store.lock:
            (health_store.ignored.add if body.ignore else health_store.ignored.discard)(body.id)
        if body.ignore:
            shared.notices.item_done(NEWS, body.id)
        try:
            health_store.save()
        except OSError as exc:
            raise HTTPException(500, f"Could not save to the config folder: {exc}") from exc
        return get_health()

    @app.post("/api/library-health/ignore-all")
    def health_ignore_all(body: HealthIgnoreAllIn) -> dict:
        """Ignore every issue on the list you're looking at (all of them, or one kind)."""
        require_library()
        _, shown, _ = health_visible()
        ids = [i["id"] for i in shown if body.category == "all" or i["category"] == body.category]
        with health_store.lock:
            health_store.ignored.update(ids)
        shared.notices.item_done(NEWS, *ids)
        try:
            health_store.save()
        except OSError as exc:
            raise HTTPException(500, f"Could not save to the config folder: {exc}") from exc
        return get_health(body.category)

    @app.post("/api/library-health/fix")
    def health_fix(body: HealthFixIn) -> dict:
        """Apply an issue's one-tap fix: ordinary safe tag writes, or (duplicates) the other copies moved
        to Recently deleted. Either way one undoable activity entry."""
        require_library()
        if not health_store.enabled:
            raise HTTPException(409, "Library health is switched off.")
        lib_index.flush_dirty()
        with health_lock:
            stale = health_cache["key"] != health_key()
        if stale:  # the library changed since this list was made: check again before writing anything
            health_compute()
        issue = next((i for i in health_data()["issues"] if i["id"] == body.id), None)
        if issue is None:
            raise HTTPException(404, "That issue is gone (fixed already?)")
        issue = keep_choices(issue, damage_store.damaged_paths())
        fix = issue.get("fix")
        if not fix:
            raise HTTPException(409, "This one needs a look by hand.")
        if touches_readonly(issue, readonly_libraries()):
            raise HTTPException(409, "That folder is read-only.")
        version = lib_index.version
        if fix.get("kind") == "keep":
            return keep_copies(issue, fix, body.keep, version)
        done, failed = apply_per_file(fix["per_file"], f"Library health: {fix['summary']}")
        if not failed:
            health_cache["fixed"][issue["id"]] = version  # hidden until the index has the new tags
            shared.notices.item_done(NEWS, issue["id"])
        return {"fixed": len(done), "failed": len(failed), "errors": failed[:20], "health": get_health()}

    def keep_copies(issue: dict, fix: dict, chosen: list[str] | None, version: int) -> dict:
        """Keep one copy of each group (Codetta's pick, or the one chosen) and move the rest to Recently
        deleted, as one entry in Activity that Undo puts back."""
        chosen = set(chosen or [])
        if chosen - {p for g in fix["groups"] for p in g}:
            raise HTTPException(422, "Choose a copy from this issue's list.")
        remove, kept_paths = [], []
        for group, best in zip(fix["groups"], fix["keep"]):
            picked = [p for p in group if p in chosen]
            if len(picked) > 1:
                raise HTTPException(422, "Keep one copy of each.")
            keep = picked[0] if picked else best
            kept_paths.append(keep)
            remove += [p for p in group if p != keep]
        if issue["check"] == "duplicate_album":
            for folder in remove:  # a whole folder goes only if all the music in it is this album
                root = library.resolve(folder)
                for dirpath, _, names in os.walk(root):
                    for n in names:
                        rel = library.relative(Path(dirpath) / n)
                        if Path(n).suffix.lower() in AUDIO_EXTENSIONS and _album_folder(rel) != folder:
                            raise HTTPException(409, f"“{folder.rsplit('/', 1)[-1]}” has other music in it too. "
                                                     "Open it and delete what you don't want by hand.")
        remove = [p for p in remove if library.resolve(p).exists()]
        if not remove:
            raise HTTPException(409, "Those copies aren't there any more.")
        out = delete_paths(remove, f"Library health: {fix['summary']} (“{issue['album']}”)", keep=kept_paths)
        if not out["failed"]:
            health_cache["fixed"][issue["id"]] = version
            shared.notices.item_done(NEWS, issue["id"])
        return {"fixed": out["moved"], "failed": out["failed"], "errors": out["errors"], "health": get_health()}
