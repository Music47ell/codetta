"""``codetta tag``: Codetta's tag editing in the terminal, on the same core as the app.

    codetta tag show song.flac Album/                 # the tags of songs, or every song in folders
    codetta tag set Album/ -s genre="Rap; Trap" -s date=2024
    codetta tag set *.mp3 -r comment                  # remove a tag
    codetta tag preset list
    codetta tag preset apply Single song.flac         # fill empty tags from a preset (--overwrite to replace)
    codetta tag organize Downloads/Album              # where Organize would put them (nothing moves)
    codetta tag organize Downloads/Album --apply      # and move them
    codetta tag undo                                  # put back the last change made here

Every write is the app's own safe write (a copy is checked before it replaces the file), presets and
Organize patterns (Picard scripts too) are the app's, read from the same config folder, and every
change is logged so ``codetta tag undo`` can reverse it. ``--dry-run`` shows what would change.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

LOG_NAME = "cli-activity.jsonl"  # apart from the app's activity.jsonl: a running app keeps its own in memory


def _config() -> Path:
    from codetta.cli.run import default_config_dir
    return Path(os.environ.get("CODETTA_CONFIG_DIR") or default_config_dir()).expanduser()


def _music(arg: str | None) -> Path:
    from codetta.cli.run import default_music_dir
    return Path(arg or os.environ.get("CODETTA_MUSIC_DIR") or default_music_dir()).expanduser().resolve()


def _songs(paths: list[str]) -> list[Path]:
    """The songs named, and every song inside the folders named (natural name order), once each."""
    from codetta.core.engine import SUPPORTED_EXTENSIONS
    from codetta.core.library import is_skipped, natural_key

    out: list[Path] = []
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        if p.is_dir():
            found = [Path(r) / f for r, dirs, files in os.walk(p) for f in files
                     if not is_skipped(f) and Path(f).suffix.lower() in SUPPORTED_EXTENSIONS
                     and not any(is_skipped(part) for part in Path(r).relative_to(p).parts)]
            out.extend(sorted(found, key=lambda x: natural_key(str(x.relative_to(p)))))
        elif p.is_file():
            out.append(p)
        else:
            raise SystemExit(f"codetta tag: there's nothing at {raw}")
    seen: set[Path] = set()
    return [p for p in out if not (p in seen or seen.add(p))]


def _value(key: str, text: str) -> list[str] | None:
    """"a; b" is two values for tags that often hold several (artist, genre…); lyrics are never split."""
    from codetta.core.tagmap import FIELDS

    text = text.strip()
    if not text:
        return None
    multi = any(f.key == key and f.multi for f in FIELDS)
    return [v.strip() for v in text.split(";") if v.strip()] if multi and key != "lyrics" else [text]


def _show(p: str | Path) -> str:
    """A path as you'd type it: from where you are, when it's under there."""
    try:
        return Path(p).resolve().relative_to(Path.cwd()).as_posix()
    except ValueError:
        return str(p)


def _log(message: str, undo: dict | None, files: list[str]) -> None:
    from codetta.core.activity import ActivityLog
    if undo:
        ActivityLog(_config() / LOG_NAME).add("edit", message, files=files, undo=undo)


def cmd_show(args) -> int:
    from codetta.core.engine import MetadataEngine, MetadataError

    engine = MetadataEngine()
    keys = [k.strip().lower() for k in args.keys.split(",")] if args.keys else None
    out = []
    for p in _songs(args.paths):
        try:
            meta = engine.load_metadata(p)
        except (MetadataError, OSError) as exc:
            print(f"{_show(p)}: {exc}", file=sys.stderr)
            continue
        tags = {k: v for k, v in sorted(meta.tags.items()) if (keys is None or k in keys) and (args.all or k not in ("lyrics",))}
        if args.json:
            out.append({"path": str(p), "format": meta.format, "duration": meta.duration, "tags": tags})
            continue
        print(f"\n{_show(p)}")
        for k, v in tags.items():
            print(f"  {k:<22} {'; '.join(v)}")
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_set(args) -> int:
    from codetta.core.engine import MetadataEngine, MetadataError

    changes: dict[str, list[str] | None] = {}
    for item in args.set or []:
        if "=" not in item:
            raise SystemExit(f"codetta tag: -s needs KEY=VALUE (got {item!r})")
        k, v = item.split("=", 1)
        changes[k.strip().lower()] = _value(k.strip().lower(), v)
    for k in args.remove or []:
        changes[k.strip().lower()] = None
    if not changes:
        raise SystemExit("codetta tag: nothing to change. Use -s KEY=VALUE or -r KEY")
    engine = MetadataEngine()
    undo: dict[str, dict] = {}
    done = failed = 0
    with engine.batch() as wb:
        for p in _songs(args.paths):
            try:
                if args.dry_run:
                    tags = engine.load_metadata(p).tags
                    diff = {k: v for k, v in changes.items() if tags.get(k, []) != (v or [])}
                    if diff:
                        print(f"{_show(p)}: " + ", ".join(f"{k} → {'; '.join(v) if v else '(removed)'}" for k, v in diff.items()))
                    continue
                was: dict = {}
                meta = engine.update_tags(p, changes, before=was, batch=wb)  # safe write: copy, check, swap
                before = {k: was["tags"].get(k, []) for k in changes}
                after = {k: meta.tags.get(k, []) for k in changes}
                changed = [k for k in changes if before[k] != after[k]]
                if changed:
                    undo[str(p)] = {"before": {k: before[k] for k in changed}, "after": {k: after[k] for k in changed}}
                    done += 1
            except (MetadataError, OSError) as exc:
                failed += 1
                print(f"{_show(p)}: {exc}", file=sys.stderr)
    if args.dry_run:
        return 0
    _log(f"Changed {', '.join(changes)} in {done} song{'s' if done != 1 else ''}", {"type": "tags", "files": undo} if undo else None, list(undo))
    print(f"Changed {done} song{'s' if done != 1 else ''}" + (f", {failed} couldn't be changed" if failed else "") +
          (". Undo: codetta tag undo" if done else ""))
    return 1 if failed else 0


def cmd_preset(args) -> int:
    from codetta.core.engine import MetadataEngine
    from codetta.core.presets import PresetNotFoundError, PresetStore, apply_preset

    store = PresetStore(_config() / "presets")
    if not any(store.list()):
        store.install_defaults()
    if args.action == "list":
        for p in store.list():
            print(f"{p.name:<24} {p.description or ''}")
        return 0
    if not args.name or not args.paths:
        raise SystemExit("codetta tag: preset apply NAME FILES-OR-FOLDERS…")
    try:
        preset = store.get(args.name)
    except PresetNotFoundError:
        raise SystemExit(f"codetta tag: no preset called {args.name!r} (codetta tag preset list)") from None
    engine = MetadataEngine()
    undo: dict[str, dict] = {}
    results = apply_preset(engine, preset, _songs(args.paths), "overwrite" if args.overwrite else "fill", dry_run=args.dry_run)
    for r in results:
        if r.error:
            print(f"{_show(r.path)}: {r.error}", file=sys.stderr)
        elif r.applied:
            print(f"{_show(r.path)}: " + ", ".join(f"{k} → {'; '.join(v)}" for k, v in r.applied.items()))
            if not args.dry_run:
                keys = list(r.applied)
                undo[str(r.path)] = {"before": {k: r.previous.get(k, []) for k in keys}, "after": {k: list(r.applied[k]) for k in keys}}
    if not args.dry_run:
        _log(f"Used preset {preset.name} on {len(undo)} songs", {"type": "tags", "files": undo} if undo else None, list(undo))
        if undo:
            print("Undo: codetta tag undo")
    return 1 if any(r.error for r in results) else 0


def cmd_organize(args) -> int:
    from codetta.core.engine import MetadataEngine, MetadataError
    from codetta.core.organize import PatternError, Source, apply_moves, check_pattern, load_pattern, plan_moves, sound_of

    root = _music(args.music)
    try:
        pattern = check_pattern(args.pattern) if args.pattern else load_pattern(_config() / "organize.json")
    except PatternError as exc:
        raise SystemExit(f"codetta tag: {exc}") from None
    engine = MetadataEngine()
    sources = []
    for p in _songs(args.paths):
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            raise SystemExit(f"codetta tag: {p} isn't in your music folder ({root}). Say which: --music DIR") from None
        try:
            meta = engine.load_metadata(p)
            sources.append(Source(rel, meta.tags, meta.format or "", "", sound_of(meta)))
        except (MetadataError, OSError) as exc:
            print(f"{_show(p)}: {exc}", file=sys.stderr)
    from codetta.core import artistfolders
    from codetta.core.organize import enabled_scripts
    moves = plan_moves(root, sources, pattern, scripts=enabled_scripts(_config() / "tagger-scripts.json"),
                       artist_folders=artistfolders.load(_config() / "artist-folders.json"))  # as the app: tagger scripts first
    for m in moves:
        mark = {"move": "→", "same": "=", "conflict": "!", "error": "!", "keep": "·"}.get(m.status, "?")
        print(f"{mark} {m.src}" + (f"\n    {m.dst}" if m.status == "move" else f"  ({m.reason or m.status})" if m.status != "same" else ""))
    planned = [m for m in moves if m.status == "move"]
    if not args.apply:
        print(f"\n{len(planned)} to move. Nothing was moved: add --apply to move them.")
        return 0
    results = apply_moves(root, moves)
    moved = [pair for r in results if r.ok for pair in r.moved]
    failed = [r for r in results if not r.ok]
    for r in failed:
        print(f"{r.src}: {r.error}", file=sys.stderr)
    _log(f"Organized {sum(1 for r in results if r.ok)} songs",
         {"type": "moves", "moves": [[str(root / a), str(root / b)] for a, b in moved]} if moved else None,
         [str(root / b) for _a, b in moved])
    print(f"Moved {sum(1 for r in results if r.ok)} songs" + (f", {len(failed)} couldn't be moved" if failed else "") +
          (". Undo: codetta tag undo" if moved else ""))
    return 1 if failed else 0


def cmd_undo(args) -> int:
    from codetta.core.activity import ActivityLog
    from codetta.core.engine import MetadataEngine
    from codetta.core.undo import ArtStore, undo_change

    log = ActivityLog(_config() / LOG_NAME)
    # The newest change that can still be undone (one that's undone already is skipped, as in the app).
    latest = next((e for e in log.recent(1000) if e["can_undo"] and not e["undone"] and e["kind"] != "undo"), None)
    entry = log.get(latest["id"]) if latest else None
    if entry is None:
        print("Nothing to undo.")
        return 0
    outcome = undo_change(MetadataEngine(), Path, ArtStore(_config() / "undo-art"), entry["undo"])
    ok = [r for r in outcome.results if r.ok]
    for r in outcome.results:
        if not r.ok:
            print(f"{_show(r.path)}: {r.error}", file=sys.stderr)
    log.add("undo", f"Undid: {entry['message']}", files=[r.path for r in ok], undo=outcome.reverse, undoes=entry["id"])
    print(f"Undid “{entry['message']}”: {len(ok)} of {len(outcome.results)} put back.")
    return 0 if len(ok) == len(outcome.results) else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="codetta tag", description="Codetta's tag editing in the terminal: the app's own core, "
                                     "safe writes and undo. Files or folders (every song inside).")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("show", help="show the tags")
    p.add_argument("paths", nargs="+")
    p.add_argument("--keys", help="only these tags, comma-separated (e.g. artist,title,genre)")
    p.add_argument("--all", action="store_true", help="lyrics too")
    p.add_argument("--json", action="store_true", help="as JSON, for scripts")
    p.set_defaults(func=cmd_show)
    p = sub.add_parser("set", help="set or remove tags")
    p.add_argument("paths", nargs="+")
    p.add_argument("-s", "--set", action="append", metavar="KEY=VALUE", help='e.g. -s genre="Rap; Trap" (";" separates values)')
    p.add_argument("-r", "--remove", action="append", metavar="KEY", help="remove this tag")
    p.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    p.set_defaults(func=cmd_set)
    p = sub.add_parser("preset", help="list presets, or fill tags from one")
    p.add_argument("action", choices=["list", "apply"])
    p.add_argument("name", nargs="?")
    p.add_argument("paths", nargs="*")
    p.add_argument("--overwrite", action="store_true", help="replace tags that are already set (default: fill empty ones)")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_preset)
    p = sub.add_parser("organize", help="rename and move files with your Organize pattern (or Picard script)")
    p.add_argument("paths", nargs="+")
    p.add_argument("--pattern", help="this pattern instead of the one saved in Codetta")
    p.add_argument("--music", help="your music folder (default: $CODETTA_MUSIC_DIR or ~/Music)")
    p.add_argument("--apply", action="store_true", help="move them (without it, only show where they'd go)")
    p.set_defaults(func=cmd_organize)
    p = sub.add_parser("undo", help="put back the last change made with codetta tag")
    p.set_defaults(func=cmd_undo)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
