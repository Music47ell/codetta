"""Export the library's tags as CSV (for a spreadsheet) or JSON (for scripts), like beets' ``export``.

Read from the search index, so no file is opened, and written a row at a time, so a library of
100,000 songs streams out without being held in memory.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable, Iterable, Iterator

from codetta.core.engine import COVER_ART_KEYS
from codetta.core.tagmap import FIELDS

# What each song has besides its tags, in this order.
FILE_COLUMNS = ("path", "format", "duration", "bitrate", "sample_rate", "bits", "channels", "codec")
# Never in a cell (lyrics aren't in the search index anyway, and pictures aren't text).
CSV_SKIPPED = frozenset({"lyrics"}) | COVER_ART_KEYS
SEPARATOR = "; "  # between a tag's values in one CSV cell ("Rock; Pop")
_FORMULA = ("=", "+", "-", "@", "\t", "\r")  # what a spreadsheet would run as a formula


def _cell(text: str) -> str:
    """A spreadsheet must never run a tag as a formula (=HYPERLINK(…) in a title)."""
    return "'" + text if text.startswith(_FORMULA) else text


def tag_columns(tracks: Iterable[tuple[str, dict]]) -> list[str]:
    """Every tag any song has: the editor's fields in their order, then the rest A-Z."""
    seen: set[str] = set()
    for _, t in tracks:
        seen.update(k.lower() for k in (t.get("tags") or {}))
    seen -= CSV_SKIPPED
    known = [f.key for f in FIELDS if f.key in seen]
    return known + sorted(seen - set(known))


def csv_rows(tracks: Callable[[], Iterable[tuple[str, dict]]]) -> Iterator[str]:
    """The CSV, a line at a time. ``tracks`` is called twice: once for the columns, once for the rows."""
    columns = tag_columns(tracks())
    buf = io.StringIO()
    out = csv.writer(buf)

    def flush() -> str:
        text = buf.getvalue()
        buf.seek(0)
        buf.truncate()
        return text

    yield "﻿"  # so Excel reads it as UTF-8 (accents, Japanese…)
    out.writerow([*FILE_COLUMNS, *columns])
    yield flush()
    for path, t in tracks():
        tags = {k.lower(): v for k, v in (t.get("tags") or {}).items()}
        out.writerow([_cell(path), t.get("format") or "", *("" if t.get(c) is None else t.get(c) for c in FILE_COLUMNS[2:]),
                      *(_cell(SEPARATOR.join(tags.get(c) or [])) for c in columns)])
        yield flush()


def json_rows(tracks: Iterable[tuple[str, dict]]) -> Iterator[str]:
    """A JSON list of songs, one at a time: the file details, then every tag with all its values."""
    yield "[\n"
    first = True
    for path, t in tracks:
        song = {"path": path, **{c: t.get(c) for c in FILE_COLUMNS[1:]},
                "tags": {k: v for k, v in (t.get("tags") or {}).items() if k.lower() not in COVER_ART_KEYS}}
        yield ("" if first else ",\n") + json.dumps(song, ensure_ascii=False)
        first = False
    yield "\n]\n"
