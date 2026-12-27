"""Hide from listeners (core/hidden.py). The owner's alone: not in LISTENER_ROUTES or MANAGER_ROUTES."""
from __future__ import annotations

from fastapi import HTTPException

from codetta.core.library import is_special
from codetta.web.common import HiddenIn


def register(app, shared) -> None:
    hidden = shared.hidden

    def of_album(album_id: str) -> list[str]:
        """The places an album is in: its folders, or just its songs where a folder holds others' too."""
        cat = shared.music_catalog.get()
        album = cat.albums.get(album_id)
        if album is None:
            raise HTTPException(404, "That album isn't in the library any more.")
        mine = {cat.songs[i].path for i in album.songs if i in cat.songs}
        out: list[str] = []
        for folder in sorted({p.rpartition("/")[0] for p in mine}):
            songs = [p for p in mine if p.rpartition("/")[0] == folder]
            shared_with = not folder or any(s.path.startswith(folder + "/") and s.path not in mine for s in cat.songs.values())
            out += songs if shared_with else [folder]
        return out

    def listing() -> dict:
        cat = shared.music_catalog.get()
        places = hidden.paths()
        albums = [a for a in cat.albums.values() if a.songs and all(hidden.covers(cat.songs[i].path) for i in a.songs)]
        # Artists with nothing left to see: the page marks them by their name instead of on each album.
        everyone: set[str] = set()
        seen: set[str] = set()
        for s in cat.songs.values():
            album = cat.albums.get(s.album_id)
            theirs = {s.artist_id, *(album.artist_ids if album else [])}
            everyone |= theirs
            if places and not hidden.covers(s.path):
                seen |= theirs
        gone = everyone - seen if places else set()
        items = []
        for p in places:
            inside = [a for a in albums if any((s := cat.songs[i].path) == p or s.startswith(p + "/") for i in a.songs)]
            items.append({"path": p, "name": inside[0].name if len(inside) == 1 else p.rpartition("/")[2],
                          "artist": inside[0].artist if len(inside) == 1 else "", "albums": len(inside),
                          "songs": sum(1 for s in cat.songs.values() if s.path == p or s.path.startswith(p + "/"))})
        return {"paths": places, "albums": sorted(a.id for a in albums), "items": items,
                "artists": sorted(gone), "by_artist": sorted(a.id for a in albums if a.artist_ids and gone.issuperset(a.artist_ids)),
                "listeners": sum(not p.manager for p in shared.people.list()), "damaged": hidden.damaged}

    @app.get("/api/hidden")
    def get_hidden() -> dict:
        """What listeners don't see: the places, and the albums that are hidden whole."""
        return listing()

    @app.post("/api/hidden")
    def set_hidden(body: HiddenIn) -> dict:
        """Hide an album or folder from listeners, or show it to them again."""
        shared.require_library()
        places = [p.strip("/") for p in body.paths] + (of_album(body.album) if body.album else [])
        if not places or any(not p or is_special(p) for p in places):
            raise HTTPException(422, "Choose an album or a folder in your library.")
        for p in places:
            shared.library.resolve(p)
        if not body.hidden and body.album:  # hidden along with a folder it's in: that folder is what to show
            cat = shared.music_catalog.get()
            around = {q for q in hidden.paths() for i in cat.albums[body.album].songs
                      if (s := cat.songs[i].path) == q or s.startswith(q + "/")}
            if any(s.album_id != body.album and s.path.startswith(tuple(q + "/" for q in around)) for s in cat.songs.values()):
                raise HTTPException(409, "This album is in a folder that's hidden whole. Show that folder in Settings → People.")
            places = sorted(around)
        try:
            (hidden.hide if body.hidden else hidden.show)(places)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"Could not save to the config folder: {exc}") from exc
        return listing()
