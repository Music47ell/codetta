"""Playlists shared with the people on this Codetta, and which lists music apps show.

Every list starts private and in music apps, as before there was a choice. Its owner can:

- **share** a playlist or a smart playlist: everyone here finds it under "Shared with you", in Home and in
  their music apps, plays it, or saves a copy. Only its owner changes it.
- keep a list **only in Codetta**: it's left out of music apps, theirs and everyone else's.

Mixes are never shared as they are: they would show, day by day, what someone has been listening to.
"Share today's songs" makes an ordinary shared playlist of a mix instead. A music app can't share anything
either: some mark every playlist they make as public, which nobody chose.

What's shared is looked up as its owner sees it (``as_person``); what the reader has played, starred or
rated is their own.
"""

from __future__ import annotations

import contextlib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException, Query, Response

from codetta.core import playlistcovers
from codetta.core.people import current_person
from codetta.web.common import ListSharingIn

SETTINGS = "lists"  # each person's choices: {list: {"shared": bool, "apps": bool}}; what isn't there is private, and in apps
OWNER = "owner"  # how the owner is named in addresses (everyone else by their ID)
MOST = 10_000  # songs a page or a copy gets
_KEY = re.compile(r"^(?:\d{1,18}|[a-z0-9-]{1,60})$")


@dataclass
class SharedList:
    who: str  # its owner: "owner", or a person's ID
    by: str  # their name
    key: str  # the playlist's number, or a smart playlist's ID
    name: str
    comment: str
    paths: list[str]
    changed: float
    created: float
    apps: bool  # in music apps too
    smart: bool
    cover_key: str
    cover: Callable[[int | None], bytes | None]


@contextlib.contextmanager
def as_person(who: str):
    """Look things up as this person sees them, on this thread."""
    token = current_person.set(None if who == OWNER else who)
    try:
        yield
    finally:
        current_person.reset(token)


def register(app, shared) -> None:
    listening = shared.listening
    people = shared.people

    def everyone() -> list[tuple[str, str]]:
        """(who, name) for the owner and everyone added."""
        account = shared.accounts.get() if shared.settings.auth else None
        return [(OWNER, account.username if account else "codetta"), *((p.id, p.username) for p in people.list())]

    def me() -> str:
        return current_person.get() or OWNER

    def choices() -> dict:
        return dict(listening.pref(SETTINGS, {}) or {})

    def choice(key: str) -> dict:
        c = choices().get(str(key)) or {}
        return {"shared": bool(c.get("shared", False)), "apps": bool(c.get("apps", True))}

    def in_apps(key: str) -> bool:
        return choice(key)["apps"]

    def own_kind(key: str) -> str | None:
        """What this person's own list is: "playlist", "smart" or "mix" (None: not theirs, or gone)."""
        if key.isdigit():
            return "playlist" if listening.playlist(int(key)) else None
        if any(m.id == key for m in shared.smart_mixes()):
            return "smart"
        return "mix" if any(m.id == key for m in shared.mixes()) else None

    def look_up(who: str, by: str, key: str, c: dict) -> SharedList | None:
        """The list as its owner has it now."""
        with as_person(who):
            if key.isdigit():
                pl = listening.playlist(int(key))
                if pl is None:
                    return None

                def cover(size: int | None) -> bytes | None:
                    with as_person(who):
                        return shared.playlist_cover(pl, size)
                return SharedList(who, by, key, pl.name, pl.comment, pl.paths, pl.changed, pl.created, c.get("apps", True), False,
                                  shared.playlist_cover_key(pl), cover)
            m = next((m for m in shared.smart_mixes() if m.id == key), None)
            if m is None:
                return None
            cat = shared.music_catalog.get()
            now = time.time()
            return SharedList(who, by, key, m.name, m.description, m.paths, now, now, c.get("apps", True), True,
                              shared.mix_cover_key(m, cat), lambda size: shared.mix_cover(m, cat, size))

    def shared_with_me(apps_only: bool = False) -> list[SharedList]:
        """What the others here share, by name."""
        out, mine = [], me()
        for who, by in everyone():
            if who == mine:
                continue
            with as_person(who):
                theirs = choices()
            for key, c in theirs.items():
                if isinstance(c, dict) and c.get("shared") and (c.get("apps", True) or not apps_only) and (found := look_up(who, by, key, c)):
                    out.append(found)
        return sorted(out, key=lambda x: (x.name.casefold(), x.by.casefold()))

    def shared_list(who: str, key: str) -> SharedList | None:
        """One list someone else shares. None when it isn't shared (any more), or isn't there: no telling which."""
        by = dict(everyone()).get(who)
        if by is None or who == me() or not _KEY.match(key):
            return None
        with as_person(who):
            c = choices().get(key)
        return look_up(who, by, key, c) if isinstance(c, dict) and c.get("shared") else None

    def need(who: str, key: str) -> SharedList:
        found = shared_list(who, key)
        if found is None:
            raise HTTPException(404, "That playlist isn't shared with you any more")
        return found

    def card(x: SharedList) -> dict:
        return {"who": x.who, "key": x.key, "name": x.name, "by": x.by, "tracks": len(x.paths), "cover": x.cover_key}

    shared.share(shared_with_me=shared_with_me, shared_list=shared_list, list_in_apps=in_apps, list_shared=lambda key: choice(key)["shared"],
                 shared_cards=lambda: [card(x) for x in shared_with_me()])

    # ---- One's own lists: private or shared, in music apps or not ------------------------------------

    def sharing_out(key: str, kind: str) -> dict:
        return {**choice(key), "can_share": kind != "mix", "others": len(everyone()) > 1}

    def mine(key: str) -> str:
        kind = own_kind(key) if _KEY.match(key) else None
        if kind is None:
            raise HTTPException(404, "That playlist is gone")
        return kind

    @app.get("/api/lists/{key}/sharing")
    def get_sharing(key: str) -> dict:
        """Who sees this list of yours, and whether music apps show it. ``others``: whether there's anyone to share with."""
        shared.require_library()
        return sharing_out(key, mine(key))

    @app.put("/api/lists/{key}/sharing")
    def put_sharing(key: str, body: ListSharingIn) -> dict:
        """Share this list with the people here, or keep it private; show it in music apps, or only in Codetta."""
        shared.require_library()
        kind = mine(key)
        if body.shared and kind == "mix":
            raise HTTPException(422, "Mixes stay private. Share today's songs instead: that makes a playlist of them.")
        now = choice(key)
        if body.shared is not None:
            now["shared"] = body.shared
        if body.apps is not None:
            now["apps"] = body.apps
        every = choices()
        every.pop(key, None)
        if now["shared"] or not now["apps"]:  # as it starts out: nothing to remember
            every[key] = now
        listening.set_pref(SETTINGS, every)
        return sharing_out(key, kind)

    @app.post("/api/mixes/{mix_id}/share")
    def share_mix(mix_id: str) -> dict:
        """Today's songs of a mix, as a playlist everyone here can see. The mix itself stays private."""
        shared.require_library()
        m = shared.mix_by_id(mix_id) if _KEY.match(mix_id) else None
        if m is None or not m.paths:
            raise HTTPException(404, "That mix isn't there today")
        day = time.strftime("%Y-%m-%d", time.localtime())
        pid = listening.create_playlist(f"{m.subject or m.name} · {day}", m.paths)
        with contextlib.suppress(playlistcovers.CoverError):
            if (art := shared.mix_cover(m, shared.music_catalog.get(), None)):
                listening.set_playlist_cover(pid, playlistcovers.own(art))
        every = choices()
        every[str(pid)] = {"shared": True, "apps": True}
        listening.set_pref(SETTINGS, every)
        return {"id": pid}

    # ---- What others share ---------------------------------------------------------------------------

    @app.get("/api/shared/{who}/{key}")
    def get_shared(who: str, key: str) -> dict:
        """A playlist someone here shares, as a page: its songs, with your own plays and favourites."""
        shared.require_library()
        x = need(who, key)
        tracks = [t for t in shared.tracks_out(x.paths[:MOST]) if not t.error]
        marks = listening.marks().get("s", {})
        return {**card(x), "comment": x.comment, "changed": x.changed, "smart": x.smart, "total": len(x.paths),
                "tracks": [t.model_dump() for t in tracks],
                "plays": {t.path: marks[t.path].plays for t in tracks if t.path in marks},
                "starred": [t.path for t in tracks if t.path in marks and marks[t.path].starred]}

    @app.get("/api/shared/{who}/{key}/cover")
    def get_shared_cover(who: str, key: str, size: int = Query(600, ge=16, le=2000), v: str = Query("", max_length=40)) -> Response:
        data = need(who, key).cover(size)
        if data is None:
            raise HTTPException(404, "That playlist has no cover")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800" if v else "private, no-cache"})

    @app.post("/api/shared/{who}/{key}/copy")
    def copy_shared(who: str, key: str) -> dict:
        """Save a shared playlist as your own: private, yours to change, and no longer following theirs."""
        shared.require_library()
        x = need(who, key)
        pid = listening.create_playlist(x.name, x.paths[:MOST])
        if x.comment and not x.smart:
            listening.update_playlist(pid, comment=x.comment)
        if (x.smart or x.cover_key.startswith(("pw", "pf"))) and (art := x.cover(None)):  # a picture of its own; a mosaic draws itself again
            with contextlib.suppress(playlistcovers.CoverError):
                listening.set_playlist_cover(pid, playlistcovers.own(art))
        return {"id": pid}
