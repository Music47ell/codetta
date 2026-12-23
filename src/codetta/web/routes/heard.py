"""Song recognition (beta, core/heard.py): a song you heard, recognised on your phone, comes to Codetta.

- ``POST /api/heard``: from Codetta's own page (signed in as usual): what Android shares to the
  installed app from the Shazam app lands here through the page.
- ``POST /hooks/heard``: from a Shortcut on an iPhone. It never uses the browser's sign-in: every
  request carries the person's app password (``Authorization: Bearer …``, the one music apps use,
  Settings → Music apps), checked as ``/rest/`` checks it, wrong ones counted against the address.

In your library: the song goes in "Shazamed". If not: the album it's from, from MusicBrainz; with
Soulseek on (and you allowed to use it), the whole album is fetched into the Inbox, and the song joins
"Shazamed" once the Inbox has filed it (routes/inbox.py).
"""

from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from fastapi.responses import JSONResponse

from codetta.core.auth import LoginRateLimiter
from codetta.core.heard import PLAYLIST, parse
from codetta.core.library import music_only
from codetta.core.musicbrainz import song_releases, summarize
from codetta.core.people import current_person
from codetta.core.playlistfiles import SongMatcher
from codetta.core.providers import ProviderError
from codetta.core.slskd import SlskdError
from codetta.web.common import HeardIn


def register(app, shared) -> None:
    settings = shared.settings
    connections = shared.connections
    lib_index = shared.lib_index
    limiter = LoginRateLimiter()

    def playlist_id(listening, create: list[str] | None = None) -> int | None:
        pl = next((p for p in listening.playlists() if p.name.casefold() == PLAYLIST.casefold()), None)
        if pl is not None:
            if create:
                listening.update_playlist(pl.id, add=[p for p in create if p not in pl.paths])
            return pl.id
        return listening.create_playlist(PLAYLIST, create) if create is not None else None

    def heard(body: HeardIn, role: str) -> dict:
        song = parse(body.text, body.title, body.artist)
        if song is None:
            raise HTTPException(422, "Nothing to go on: send the song's title and artist, or Shazam's share text.")
        title, artist = song
        listening = shared.listening  # the person this request is for (current_person)
        path = SongMatcher(lib_index.iter_tracks()).find(title, artist) if artist else None
        if path:
            pid = playlist_id(listening, [path])
            track = shared.tracks_out([path])[0].model_dump()
            return {"status": "have", "title": title, "artist": artist, "track": track, "playlist": pid,
                    "message": f"“{title}” is in your library: it's in {PLAYLIST}."}
        if not connections.enabled("musicbrainz"):
            return {"status": "unknown", "title": title, "artist": artist,
                    "message": f"“{title}” isn't in your library. With MusicBrainz on (Settings → Connections), Codetta can find the album it's from."}
        try:
            hits = song_releases(shared.mb.search_recordings(title, artist), title, artist, None)
        except ProviderError as exc:
            return {"status": "error", "title": title, "artist": artist, "message": f"MusicBrainz didn't answer ({exc}). Try again in a moment."}
        if not hits:
            return {"status": "unknown", "title": title, "artist": artist, "message": f"“{title}” isn't in your library, and MusicBrainz doesn't know it."}
        rel = summarize(hits[0]["release"])
        album = {"title": rel["title"], "artist": rel["artist"], "date": rel["date"], "url": rel["url"]}
        can_fetch = (role in ("owner", "manager") and connections.enabled("slskd") and shared.soulseek_store.configured
                     and bool(shared.inbox.settings.folder))
        if can_fetch:
            try:
                job = shared.soulseek.search(f"{rel['artist']} {rel['title']}")
            except SlskdError as exc:
                return {"status": "found", "title": title, "artist": artist, "album": album,
                        "message": f"“{title}” is on {rel['title']} by {rel['artist']}, but Soulseek didn't answer ({exc})."}
            pid = playlist_id(listening, [])
            shared.soulseek_store.update(job, playlist=pid, person=current_person.get() or "",
                                         heard={"title": title, "artist": artist})
            shared.sk_start()
            return {"status": "fetching", "title": title, "artist": artist, "album": album, "playlist": pid,
                    "message": f"“{title}” isn't in your library yet: Soulseek is fetching {rel['title']} by {rel['artist']}. "
                               f"Once it's filed, the song is in {PLAYLIST}."}
        return {"status": "found", "title": title, "artist": artist, "album": album,
                "message": f"“{title}” isn't in your library. It's on {rel['title']} by {rel['artist']}."}

    @app.post("/api/heard")
    def heard_here(body: HeardIn, request: Request) -> dict:
        """A song recognised on your phone, sent through Codetta's page (Android's Share → Codetta)."""
        shared.require_library()
        return heard(body, getattr(request.state, "role", "owner"))

    @app.post("//hooks/heard", include_in_schema=False)  # the Shortcut's address typed with a slash at the end
    @app.post("/hooks/heard")
    async def heard_hook(request: Request):
        """A song recognised on your phone, from a Shortcut: signed in with the person's app password.
        The password is checked before the request's body is even read: a stranger learns nothing."""
        address = request.client.host if request.client else "unknown"
        if settings.auth:
            wait = limiter.retry_after(address)
            if wait:
                return JSONResponse(status_code=429, content={"detail": f"Too many wrong passwords. Try again in {wait} seconds.",
                                                              "message": "Too many wrong passwords: try again in a few minutes."},
                                    headers={"Retry-After": str(wait)})
            auth = request.headers.get("authorization", "")
            key = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
            who = shared.app_key_person(key)
            if who is None:
                limiter.failed(address)
                return JSONResponse(status_code=401, content={
                    "detail": "Use your app password (Settings → Music apps; music app access must be on).",
                    "message": "Codetta didn't accept that app password. Check it in Settings → Music apps."})
            limiter.succeeded(address)
            role, person = who
        else:
            role, person = "owner", None
        try:
            body = HeardIn.model_validate(await request.json())
        except (ValueError, ValidationError) as exc:
            raise HTTPException(422, "Send JSON with the song's title and artist (or a share's text).") from exc
        current_person.set(person.id if person is not None else None)  # then copied to the worker thread
        music_only.set(role == "listener")
        if person is not None:
            shared.people.touch(person.id)
        shared.require_library()
        return await run_in_threadpool(heard, body, role)  # MusicBrainz and Soulseek take a moment: not on the event loop
