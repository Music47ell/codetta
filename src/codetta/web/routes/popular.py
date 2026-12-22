"""Popular songs: the star beside an album's most played songs in Home (core/popularity.py)."""

from __future__ import annotations

from fastapi import HTTPException, Query

from codetta.core.popularity import Popularity, song_of


def register(app, shared) -> None:
    connections = shared.connections
    store = Popularity(shared.settings.config_dir / "popularity.json", shared.post_json,
                       shared.fetch_catalog or shared.catalog_fetch)  # (tests hand in their own Deezer)

    @app.get("/api/popular")
    def popular_songs(album: str = Query(..., max_length=200, description="An album's ID in Home")) -> dict:
        """An album's popular songs (paths, most popular first). Looked up the first time an album is
        opened with Popular songs on (Settings → Connections), then kept for a month."""
        shared.require_library()
        lb, dz = connections.enabled("popular"), connections.enabled("popular") and connections.enabled("deezer")
        if not lb:
            return {"on": False, "paths": []}
        try:
            cat = shared.music_catalog.get()
        except Exception:  # noqa: BLE001 - no catalogue yet
            return {"on": True, "paths": []}
        a = cat.albums.get(album)
        if a is None:
            raise HTTPException(404, "No such album")
        songs = [song_of(s.path, s.track.get("tags") or {}) for sid in a.songs if (s := cat.songs.get(sid))]
        return {"on": True, "paths": store.album(album, songs, listenbrainz=lb, deezer=dz)}

    @app.get("/api/popular/artist")
    def popular_by_artist(id: str = Query(..., max_length=2000, description="An artist's page ID in Home")) -> dict:
        """An artist's most popular songs among those you have, the most popular first, for Top songs on
        their page. Looked up the first time the page is opened with Popular songs on, then kept for a month."""
        shared.require_library()
        if not connections.enabled("popular"):
            return {"on": False, "tracks": []}
        pg = shared.artist_pages().get(id)
        if pg is None:
            raise HTTPException(404, "No songs by that artist in your library")
        cat = shared.music_catalog.get()
        by_path = {s.path: s for s in cat.songs.values()}
        songs = [song_of(p, s.track.get("tags") or {}) for p in pg.songs if (s := by_path.get(p))]
        top = store.artist(id, pg.name, songs, listenbrainz=True, deezer=connections.enabled("deezer"))
        return {"on": True, "tracks": [t.model_dump() for t in shared.tracks_out(top) if not t.error]}
