"""Rip logs: what the program that copied a CD wrote down about it.

EAC (Exact Audio Copy), XLD and whipper leave a ``.log`` beside the files. From it Codetta takes:

- the CD's table of contents, which gives the MusicBrainz **Disc ID**: the exact CD this was
  copied from, so Match finds that very release instead of guessing from the tags;
- how each track went: checked against **AccurateRip** (other people's copies of the same CD),
  and any read errors or suspicious spots the ripper reported.

The table of contents is read from its numbers, so it works in any language the log is written
in; the results are read in English (other languages say "unknown", never "bad"). Nothing here
judges the log's own checksum: that's EAC's private format, and a missing one isn't a fault.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

MAX_LOG_BYTES = 2 * 1024 * 1024  # a rip log is a few KB; anything this big isn't one
DATA_GAP = 11400  # sectors between the audio and a data session on an enhanced CD
LEAD_IN = 150  # the two seconds before track 1, which MusicBrainz offsets count from

# Per track. Order matters: the first that matches decides.
GOOD, UNVERIFIED, MISMATCH, ERRORS, UNKNOWN = "accurate", "unverified", "mismatch", "errors", "unknown"


@dataclass
class TrackResult:
    number: int
    status: str = UNKNOWN  # GOOD: AccurateRip agrees; UNVERIFIED: not in its database; MISMATCH; ERRORS (read errors)
    confidence: int = 0
    problems: list[str] = field(default_factory=list)  # "Suspicious position 0:02:20", "3 read errors"


@dataclass
class RipLog:
    name: str  # the log file's name
    ripper: str  # "EAC 1.6", "XLD 20230627", "whipper 0.10.0"
    toc: list[tuple[int, int, int]] = field(default_factory=list)  # (track, start sector, end sector)
    tracks: dict[int, TrackResult] = field(default_factory=dict)
    errors_reported: bool = False  # the ripper's own summary says there were errors

    @property
    def audio_toc(self) -> list[tuple[int, int, int]]:
        """The audio tracks: an enhanced CD's data session (after the long gap) left off."""
        out = []
        for i, t in enumerate(self.toc):
            if i and t[1] - out[-1][2] - 1 == DATA_GAP:
                break
            out.append(t)
        return out

    @property
    def disc_id(self) -> str | None:
        toc = self.audio_toc
        return disc_id(toc) if toc else None

    @property
    def mb_toc(self) -> str | None:
        """The table of contents as MusicBrainz's ``toc`` parameter: first, last, lead-out, offsets."""
        toc = self.audio_toc
        if not toc:
            return None
        return " ".join(str(n) for n in [toc[0][0], toc[-1][0], toc[-1][2] + 1 + LEAD_IN, *(s + LEAD_IN for _, s, _ in toc)])

    @property
    def verdict(self) -> str:
        """The whole rip: GOOD (every track AccurateRip-verified, no errors), ERRORS (read errors or a
        track that doesn't match AccurateRip), UNVERIFIED (clean, but not all in AccurateRip), UNKNOWN."""
        results = [t.status for t in self.tracks.values()]
        if self.errors_reported or any(s in (ERRORS, MISMATCH) for s in results):
            return ERRORS
        if results and all(s == GOOD for s in results):
            return GOOD
        if results and all(s in (GOOD, UNVERIFIED) for s in results):
            return UNVERIFIED
        return UNKNOWN

    def summary(self) -> dict:
        bad = sorted(n for n, t in self.tracks.items() if t.status in (ERRORS, MISMATCH))
        good = sum(1 for t in self.tracks.values() if t.status == GOOD)
        return {"log": self.name, "ripper": self.ripper, "verdict": self.verdict, "disc_id": self.disc_id,
                "tracks": len(self.audio_toc) or len(self.tracks), "accurate": good, "bad_tracks": bad,
                "problems": {str(n): t.problems for n, t in sorted(self.tracks.items()) if t.problems},
                "confidence": min((t.confidence for t in self.tracks.values() if t.status == GOOD), default=0)}


def disc_id(toc: list[tuple[int, int, int]]) -> str:
    """The MusicBrainz Disc ID of a table of contents (track, start sector, end sector)."""
    first, last = toc[0][0], toc[-1][0]
    offsets = {n: s + LEAD_IN for n, s, _ in toc}
    text = f"{first:02X}{last:02X}{toc[-1][2] + 1 + LEAD_IN:08X}" + "".join(f"{offsets.get(i, 0):08X}" for i in range(1, 100))
    digest = base64.b64encode(hashlib.sha1(text.encode("ascii")).digest()).decode("ascii")
    return digest.translate(str.maketrans("+/=", "._-"))


# ---- Reading ---------------------------------------------------------------------------------------

def decode(raw: bytes) -> str:
    """EAC writes UTF-16 (with a byte-order mark), XLD and whipper UTF-8; old EAC, the Windows code page."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    if len(raw) > 3 and raw[1:2] == b"\x00" and raw[3:4] == b"\x00":  # UTF-16 LE without the mark
        return raw.decode("utf-16-le", errors="replace")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


_TOC_ROW = re.compile(r"^\s*(\d{1,2})\s*\|\s*[\d:.]+\s*\|\s*[\d:.]+\s*\|\s*(\d+)\s*\|\s*(\d+)\s*$", re.M)
_EAC = re.compile(r"Exact Audio Copy V?([\d.]+(?: (?:prebeta|beta) \d+)?)", re.I)
_XLD = re.compile(r"X Lossless Decoder version (\S+)")
_WHIPPER = re.compile(r"Log created by: (whipper|morituri) ([\w.\-]+)", re.I)


def parse(text: str, name: str = "") -> RipLog | None:
    """A rip log, or None when the text isn't one Codetta knows (any other .log file)."""
    if m := _WHIPPER.search(text):
        log = RipLog(name, f"{m.group(1).lower()} {m.group(2)}")
        _whipper(text, log)
        return log
    if m := _XLD.search(text):
        log = RipLog(name, f"XLD {m.group(1)}")
        log.toc = _toc(text)
        _xld(text, log)
        return log
    m = _EAC.search(text)
    toc = _toc(text)
    if m or (toc and re.search(r"\bEAC\b", text)):
        log = RipLog(name, f"EAC {m.group(1)}" if m else "EAC")
        log.toc = toc
        _eac(text, log)
        return log
    return None


def _toc(text: str) -> list[tuple[int, int, int]]:
    rows, seen = [], set()
    for m in _TOC_ROW.finditer(text):
        n, start, end = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if n in seen:  # a second table (a log of two discs, or repeated): the first is this one
            break
        seen.add(n)
        rows.append((n, start, end))
    ok = rows and all(b[1] > a[1] and b[0] == a[0] + 1 for a, b in zip(rows, rows[1:]))
    return rows if ok else []


def _blocks(text: str, head: str) -> dict[int, str]:
    """Each track's part of the log: from its heading ("Track  3", "Track 03") to the next."""
    marks = [(int(m.group(1)), m.start()) for m in re.finditer(rf"^{head}\s+(\d{{1,2}})\s*$", text, re.M)]
    return {n: text[start:(marks[i + 1][1] if i + 1 < len(marks) else len(text))] for i, (n, start) in enumerate(marks)}


def _ar(t: TrackResult, line: str) -> None:
    low = line.lower()
    conf = re.search(r"confidence (\d+)", low)
    if "not present in accuraterip" in low or "not found" in low:
        t.status = UNVERIFIED if t.status == UNKNOWN else t.status
    elif "accurately ripped" in low and "not" not in low.split("accurately")[0][-12:]:
        if t.status != ERRORS:
            t.status = GOOD
        t.confidence = int(conf.group(1)) if conf else t.confidence
    elif "cannot be verified" in low or "may not be accurate" in low or "not ripped accurately" in low:
        if t.status != ERRORS:
            t.status = MISMATCH


def _eac(text: str, log: RipLog) -> None:
    blocks = _blocks(text, r"Track")
    for n, block in blocks.items():
        t = log.tracks.setdefault(n, TrackResult(n))
        for line in block.splitlines():
            s = line.strip()
            low = s.lower()
            if low.startswith(("suspicious position", "missing samples", "timing problem", "too many samples")):
                t.problems.append(s)
                t.status = ERRORS
            elif low.startswith("copy finished"):  # EAC says "Copy OK" for a clean read
                t.status = ERRORS
                t.problems.append("Copy finished with errors")
            elif "accurate" in low and ("accuraterip" in low or "confidence" in low or low.startswith(("accurately", "cannot be verified"))):
                _ar(t, s)
    # A range rip (one image file): AccurateRip's answers are in a summary, "Track  3  accurately ripped (…)".
    for m in re.finditer(r"^\s*Track\s+(\d{1,2})\s+(accurately ripped.*|cannot be verified.*|not present in accuraterip.*)$", text, re.M | re.I):
        t = log.tracks.setdefault(int(m.group(1)), TrackResult(int(m.group(1))))
        _ar(t, m.group(2))
    if range_errors := re.search(r"Range status and errors(.*?)(?:\n\s*\n\s*\n|AccurateRip summary|$)", text, re.S | re.I):
        for s in (x.strip() for x in range_errors.group(1).splitlines()):
            if s.lower().startswith(("suspicious position", "missing samples", "timing problem")):
                log.errors_reported = True
    if re.search(r"^\s*There were errors\s*$", text, re.M | re.I):
        log.errors_reported = True


def _xld(text: str, log: RipLog) -> None:
    for m in re.finditer(r"^\s*Track (\d{1,2})\s*:\s*(OK|NG|Not Found)\b(.*)$", text, re.M | re.I):  # AccurateRip Summary
        t = log.tracks.setdefault(int(m.group(1)), TrackResult(int(m.group(1))))
        word = m.group(2).lower()
        conf = re.search(r"confidence (\d+)", m.group(3))
        if word == "ok":
            t.status, t.confidence = GOOD, int(conf.group(1)) if conf else 0
        elif word == "not found" or "not found" in m.group(3).lower():
            t.status = UNVERIFIED
        else:
            t.status = MISMATCH
    for n, block in _blocks(text, r"Track").items():
        t = log.tracks.setdefault(n, TrackResult(n))
        for line in block.splitlines():
            s = line.strip().lstrip("->").strip()
            low = s.lower()
            if count := re.match(r"(read error|skipped \(treated as error\)|inconsistency in error sectors|damaged sector count)\s*:\s*(\d+)", low):
                if int(count.group(2)):
                    t.status = ERRORS
                    t.problems.append(f"{s.split(':')[0].strip()}: {count.group(2)}")
            elif t.status == UNKNOWN and ("accurately ripped" in low or "not present in accuraterip" in low or "may not be accurate" in low):
                _ar(t, s)
    if re.search(r"^\s*Some inconsistencies found\s*$", text, re.M | re.I):
        log.errors_reported = True


def _whipper(text: str, log: RipLog) -> None:
    """whipper's log is YAML; read just as text (no YAML library), by its fixed layout."""
    toc = re.search(r"^TOC:\s*$(.*?)^\S", text, re.M | re.S)
    if toc:
        rows = re.findall(r"^\s+(\d+):\s*$\s+Start:.*$\s+Length:.*$\s+Start sector:\s*(\d+)\s*$\s+End sector:\s*(\d+)", toc.group(1), re.M)
        log.toc = [(int(n), int(s), int(e)) for n, s, e in rows]
    tracks = re.search(r"^Tracks:\s*$(.*?)^\S", text + "\nEnd:", re.M | re.S)
    if tracks:
        parts = re.split(r"^  (\d+):\s*$", tracks.group(1), flags=re.M)
        for n, body in zip(parts[1::2], parts[2::2]):
            t = log.tracks.setdefault(int(n), TrackResult(int(n)))
            results = re.findall(r"Result:\s*(.+)", body)
            confs = [int(c) for c in re.findall(r"Confidence:\s*(\d+)", body)]
            if any("exact match" in r.lower() for r in results):
                t.status, t.confidence = GOOD, max(confs, default=0)
            elif any("not found" in r.lower() for r in results):
                t.status = UNVERIFIED
            elif results:
                t.status = MISMATCH
            status = re.search(r"Status:\s*(.+)", body)
            if status and "ok" not in status.group(1).lower():
                t.status = ERRORS
                t.problems.append(status.group(1).strip())
    if (health := re.search(r"Health status:\s*(.+)", text)) and "no errors" not in health.group(1).lower():
        log.errors_reported = True


# ---- Finding ---------------------------------------------------------------------------------------

def read(path: Path) -> RipLog | None:
    try:
        if path.stat().st_size > MAX_LOG_BYTES:
            return None
        return parse(decode(path.read_bytes()), path.name)
    except OSError:
        return None


_cache: dict[str, tuple[int, int, RipLog | None]] = {}


def in_folder(folder: Path) -> list[RipLog]:
    """The rip logs in an album folder (one per disc, often), read once until they change."""
    out = []
    try:
        with os.scandir(folder) as entries:
            logs = sorted((e for e in entries if e.name.lower().endswith(".log") and not e.name.startswith(".") and e.is_file()),
                          key=lambda e: e.name.casefold())
            for e in logs:
                st = e.stat()
                hit = _cache.get(e.path)
                if hit is None or hit[:2] != (st.st_mtime_ns, st.st_size):
                    hit = _cache[e.path] = (st.st_mtime_ns, st.st_size, read(Path(e.path)))
                if hit[2] is not None:
                    out.append(hit[2])
    except OSError:
        return []
    if len(_cache) > 20000:  # a huge library browsed for weeks: start again rather than grow
        _cache.clear()
    seen, unique = set(), []  # the same log saved twice (renamed, or by two runs): once
    for lg in out:
        key = (lg.disc_id, lg.ripper, repr(lg.toc), repr(sorted((n, t.status, t.problems) for n, t in lg.tracks.items())))
        if key not in seen:
            seen.add(key)
            unique.append(lg)
    return unique
