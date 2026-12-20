"""Rules after every match: "albumartistsort = $swapprefix({albumartist})", "date = $left({date},4)".

Picard's tagger scripts and beets' import plugins, done with Fill a tag's patterns (core/patterns.py):
each rule fills one tag from the others, and the rules run in order after every match (Match on
MusicBrainz, the Inbox, Auto-match), so a later rule sees what an earlier one wrote. They're part of
the match's own preview, write and undo. Kept in ``match-rules.json`` in the config folder.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from codetta.core import patterns
from codetta.core.atomicwrite import atomic_write
from codetta.core.engine import COVER_ART_KEYS
from codetta.core.organize import ALIASES, Source

MAX_RULES = 20
MAX_PATTERN = 300
_KEY = re.compile(r"[a-z0-9][a-z0-9_ .:-]{0,63}")


def tag_key(tag: str) -> str:
    """The tag a rule (or Fill a tag) fills, as stored: "catno" -> "catalognumber". Raises ValueError."""
    key = tag.strip().lower()
    key = ALIASES.get(key, key)
    if not _KEY.fullmatch(key) or key in COVER_ART_KEYS:
        raise ValueError("Choose a tag to fill, like albumartistsort or comment.")
    return key


def fill(parts: list, key: str, src: Source, multi_disc: bool) -> list[str]:
    """The tag's new values from a parsed pattern ([] when it comes out empty). When the pattern uses
    the tag it fills and the song has several values (two artists), each is worked out on its own,
    so none of them is lost."""
    def one(s: Source) -> str:
        v = patterns.evaluate(parts, lambda expr: next((x for x in (s.value(a, multi_disc) for a in expr.split("|")) if x), ""),
                              None, lambda expr: next((x for x in (s.every(a, multi_disc) for a in expr.split("|")) if x), ""))
        return v if v.strip() else ""

    old = src.tags.get(key) or []
    per_value = key in {ALIASES.get(a.strip().lower(), a.strip().lower())
                        for expr in patterns.tags_in(parts) for a in expr.split("|")}
    if per_value and len(old) > 1:
        return [v for v in (one(Source(src.rel, {**src.tags, key: [x]}, src.format, src.library, src.info)) for x in old) if v]
    v = one(src)
    return [v] if v else []


@dataclass
class Rule:
    tag: str
    pattern: str
    on: bool = True


class RuleStore:
    def __init__(self, file: Path) -> None:
        self.file = file
        self._lock = threading.Lock()
        self.rules: list[Rule] = []
        try:
            data = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        for r in (data.get("rules") if isinstance(data, dict) else None) or []:
            try:  # one at a time: a rule this version can't read is skipped, never stops Codetta
                self.rules.append(self._check(r))
            except (ValueError, TypeError, AttributeError, patterns.PatternError):
                pass
        self.rules = self.rules[:MAX_RULES]

    @staticmethod
    def _check(r: dict) -> Rule:
        pattern = str(r.get("pattern") or "").strip()
        if not pattern:
            raise ValueError("Write a pattern for each rule.")
        if len(pattern) > MAX_PATTERN:
            raise ValueError(f"A rule's pattern can be up to {MAX_PATTERN} characters.")
        patterns.parse(pattern)
        return Rule(tag_key(str(r.get("tag") or "")), pattern, bool(r.get("on", True)))

    def set(self, rules: list[dict]) -> list[Rule]:
        """Replace every rule (all checked before any is kept). Raises ValueError or PatternError."""
        if len(rules) > MAX_RULES:
            raise ValueError(f"Up to {MAX_RULES} rules.")
        checked = [self._check(r) for r in rules]
        with self._lock:
            atomic_write(self.file, json.dumps({"rules": [asdict(r) for r in checked]}, ensure_ascii=False))
            self.rules = checked
        return self.rules

    def active(self) -> list[tuple[Rule, list]]:
        """The rules that are on, each with its parsed pattern."""
        return [(r, patterns.parse(r.pattern)) for r in list(self.rules) if r.on]


def run(rules: list[tuple[Rule, list]], rel: str, tags: dict[str, list[str]], fmt: str,
        multi_disc: bool, library: str = "") -> dict[str, list[str]]:
    """Every tag the rules change, in order (a later rule sees what an earlier one wrote). A rule
    that comes out empty leaves its tag alone."""
    now = dict(tags)
    out: dict[str, list[str]] = {}
    for rule, parts in rules:
        new = fill(parts, rule.tag, Source(rel, now, fmt, library), multi_disc)
        if new and new != (now.get(rule.tag) or []):
            now[rule.tag] = out[rule.tag] = new
    return out
