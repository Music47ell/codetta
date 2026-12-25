"""Playlists, mixes and folders of them, exported: a list to read, a spreadsheet, or playlist files."""

from __future__ import annotations

import csv
import io
import posixpath
import zipfile

from codetta.core.export import _cell
from codetta.core.playlistfiles import file_name, m3u8_text

Lists = list[tuple[str, str, list[str]]]  # (its folder or "", its name, its songs)


def _song(path: str, track: dict | None) -> tuple[str, str, str, int]:
    tags = (track or {}).get("tags") or {}
    title, artist, album = ((tags.get(k) or [""])[0] for k in ("title", "artist", "album"))
    return title or posixpath.splitext(posixpath.basename(path))[0], artist, album, int(round((track or {}).get("duration") or 0))


def as_text(lists: Lists, songs: dict[str, dict]) -> str:
    """Folders, the playlists in them, and their songs: "Artist - Title"."""
    out, folder = [], ""
    for where, name, paths in lists:
        if where != folder:
            folder = where
            if where:
                out += [where.upper(), "=" * len(where), ""]
        out += [f"{name} ({len(paths)} song{'' if len(paths) == 1 else 's'})", "-" * len(name)]
        for path in paths:
            title, artist, _album, _length = _song(path, songs.get(path))
            out.append(f"{artist} - {title}" if artist else title)
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def as_csv(lists: Lists, songs: dict[str, dict]) -> str:
    buf = io.StringIO()
    rows = csv.writer(buf)
    rows.writerow(["folder", "playlist", "position", "title", "artist", "album", "seconds", "path"])
    for where, name, paths in lists:
        for n, path in enumerate(paths, 1):
            title, artist, album, length = _song(path, songs.get(path))
            rows.writerow([_cell(where), _cell(name), n, _cell(title), _cell(artist), _cell(album), length or "", _cell(path)])
    return "\ufeff" + buf.getvalue()  # so Excel reads it as UTF-8


def _m3u(name: str, paths: list[str], songs: dict[str, dict]) -> str:
    def info(path: str) -> tuple[int, str]:
        title, artist, _album, length = _song(path, songs.get(path))
        return length or -1, f"{artist} - {title}" if artist else title
    return m3u8_text(name, paths, "", info)


def as_zip(lists: Lists, songs: dict[str, dict]) -> bytes:
    buf, taken = io.BytesIO(), {}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for where, name, paths in lists:
            folder = file_name(where, set())[:-len(".m3u8")] if where else ""
            z.writestr(posixpath.join(folder, file_name(name, taken.setdefault(folder.casefold(), set()))), _m3u(name, paths, songs))
    return buf.getvalue()


def export(form: str, lists: Lists, songs: dict[str, dict]) -> tuple[bytes, str, str]:
    """(the file, its extension, its media type)."""
    if form == "csv":
        return as_csv(lists, songs).encode(), "csv", "text/csv; charset=utf-8"
    if form == "txt":
        return as_text(lists, songs).encode(), "txt", "text/plain; charset=utf-8"
    if len(lists) == 1:
        _where, name, paths = lists[0]
        return _m3u(name, paths, songs).encode(), "m3u8", "audio/x-mpegurl; charset=utf-8"
    return as_zip(lists, songs), "zip", "application/zip"
