"""The page inside the iPhone app: songs go to the phone's own player (js/nativeaudio.js).

A stand-in for the app's ``window.codettaNative`` keeps a queue the way the app does (version 1: a whole new
queue at a time; version 2: the next songs by themselves too), and the page must follow it. Without it, in a
browser, the page plays through <audio> as always. Runs with the layout tests (``CODETTA_LAYOUT_TESTS=1``).
"""

from __future__ import annotations

import base64
import json
import os
import time

import pytest

if not (os.environ.get("CI") or os.environ.get("CODETTA_LAYOUT_TESTS")):
    pytest.skip("browser tests: CI runs them, or set CODETTA_LAYOUT_TESTS=1", allow_module_level=True)
sync_api = pytest.importorskip("playwright.sync_api")

from tests.test_layout import ALBUM, server  # noqa: E402, F401

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
FAKE = """(version) => {
  const fns = {}, calls = [];
  const emit = (ev, d) => { for (const f of [...(fns[ev] || [])]) f(d); };
  const app = { queue: [], i: 0, pos: 0, playing: false, calls,
    tick(s) { app.pos += s; emit("position", { index: app.i, position: app.pos, duration: 200 }); },
    to(i) { app.i = i; app.pos = 0; emit("track", { index: i, path: app.queue[i].path }); app.tick(0); },
    end() { app.playing = false; emit("state", { playing: false, waiting: false }); emit("ended", { index: app.i }); },
    state(playing) { app.playing = playing; emit("state", { playing, waiting: false }); }, emit };
  const later = (f) => setTimeout(f, 5);
  const n = { version, on(ev, f) { (fns[ev] ||= new Set()).add(f); return () => fns[ev].delete(f); },
    setQueue(q, i, pos, play) { calls.push(["setQueue", q.length, i, pos]); app.queue = q; app.i = i; app.pos = pos; app.playing = play;
      later(() => { emit("track", { index: i, path: q[i].path }); app.state(play); app.tick(0); }); },
    play() { calls.push(["play"]); later(() => app.state(true)); },
    pause() { calls.push(["pause"]); later(() => app.state(false)); },
    seek(s) { calls.push(["seek", s]); app.pos = s; later(() => app.tick(0)); },
    next() { calls.push(["next"]); later(() => app.to(app.i + 1)); }, previous() {}, jump(i) { later(() => app.to(i)); } };
  if (version > 1) {
    n.setNext = (q, after) => { calls.push(["setNext", q.length, after]); app.queue = [...app.queue.slice(0, after + 1), ...q]; };
    n.setLiked = (path, on) => calls.push(["setLiked", path, on]);
    n.setVolume = (k) => calls.push(["setVolume", k]);
    n.setSleep = (at) => calls.push(["setSleep", at]);
    n.stop = () => calls.push(["stop"]);
    n.status = () => later(() => emit("status", window.__status || {}));
  }
  if (version > 2) {
    const stored = (songs, all = false) => later(() => emit("stored", { songs, all }));
    n.stored = () => stored(window.__stored || {}, true);
    n.keep = (list) => { calls.push(["keep", list.length, list[0]]); stored(Object.fromEntries(list.map((t) => [t.path, 2]))); };
    n.remove = (paths) => { calls.push(["remove", paths.length]); stored(Object.fromEntries(paths.map((p) => [p, 0]))); };
    n.openPhone = () => calls.push(["openPhone"]);
    n.setLevelling = (on) => calls.push(["setLevelling", on]);
    n.adopted = () => calls.push(["adopted"]);
  }
  window.codettaNative = n; window.app = app;
}"""


@pytest.fixture(scope="module", params=["webkit", "chromium"])
def browser(request):
    with sync_api.sync_playwright() as p:
        try:
            b = getattr(p, request.param).launch()
        except Exception as exc:  # noqa: BLE001 - that browser isn't installed here
            pytest.skip(f"{request.param} isn't available: {str(exc).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture
def open_page(browser, server):  # noqa: F811
    opened = []

    def go(version=0, init="", touch=True):
        from codetta import __version__
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=touch)
        ctx.set_default_timeout(10000)
        ctx.add_init_script(f"try {{ localStorage.setItem('codetta-seen-version', '{__version__}'); localStorage.setItem('codetta-autoplay', '0') }} catch {{}}")
        ctx.add_init_script("delete Document.prototype.startViewTransition")
        # The page's own copy of a module: its address carries a version, and another address is another copy.
        ctx.add_init_script("window.mod = (n) => import(document.querySelector(`link[href$='/js/${n}.js']`).href)")
        if version:
            ctx.add_init_script(f"({FAKE})({version})")
        if init:
            ctx.add_init_script(init)
        ctx.route("**/api/account/prefs", lambda r: r.fulfill(json={"prefs": {}}))
        pg = ctx.new_page()
        pg.errors, pg.counted, pg.streams = [], [], []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.on("request", lambda r: pg.counted.append(r.post_data_json["path"][-11:-5]) if r.url.endswith("/api/played") else None)
        pg.on("request", lambda r: pg.streams.append(r.url) if "/api/stream" in r.url else None)
        pg.goto(f"{server}/#/{ALBUM.replace(' ', '%20')}")
        pg.locator(".track-row:not(.head)").nth(5).wait_for()
        pg.wait_for_timeout(600)
        opened.append((ctx, pg))
        return pg
    yield go
    for ctx, pg in opened:
        assert pg.errors == []
        ctx.close()


# The page's own player, as it is now (through mod(), above).
NOW = """async () => { const { player } = await mod('player'); const a = player.audio;
  return { song: player.track?.tags.title[0], pos: player.pos, paused: a.paused, at: Math.round(a.currentTime), kind: a.constructor.name,
    next: player.queue[player.order[player.pos + 1]]?.path ?? null }; }"""


def play(pg, n=0):
    pg.locator(".track-row:not(.head) .play-btn").nth(n).click()
    pg.wait_for_timeout(150)


def calls(pg, name=None):
    got = pg.evaluate("app.calls")
    return [c for c in got if name in (None, c[0])]


def test_a_browser_plays_as_it_always_did(open_page):
    pg = open_page()
    play(pg)
    assert pg.evaluate(NOW)["kind"] == "HTMLAudioElement"
    assert pg.streams


@pytest.mark.parametrize("version", [1, 2])
def test_the_phone_plays_and_the_page_follows(open_page, version):
    pg = open_page(version)
    play(pg, 2)
    now = pg.evaluate(NOW)
    assert now["kind"] == "NativeAudio" and now["song"] == "Song 3" and not now["paused"]
    assert calls(pg, "setQueue") == [["setQueue", 14, 2, 0]]
    assert pg.streams == []  # the page itself loads no sound
    # It counts once half of it has played, then the phone goes on by itself: no new queue, nothing interrupted.
    pg.evaluate("for (let k = 0; k < 13; k++) app.tick(15)")
    pg.evaluate("app.tick(4); app.to(3)")
    pg.wait_for_timeout(150)
    now = pg.evaluate(NOW)
    assert now["song"] == "Song 4" and not now["paused"]
    assert pg.counted == ["Song 3"]
    assert len(calls(pg, "setQueue")) == 1
    # Paused on the lock screen, and played again there.
    pg.evaluate("app.state(false)")
    pg.wait_for_timeout(2000)
    assert pg.evaluate(NOW)["paused"]
    pg.evaluate("app.state(true)")
    pg.wait_for_timeout(50)
    assert not pg.evaluate(NOW)["paused"]
    # Next in the page uses the song the phone has ready; the lock screen can go back.
    pg.evaluate("mod('player').then((m) => m.playNext?.() ?? document.querySelector('.np-next')?.click())")
    pg.wait_for_timeout(200)
    assert pg.evaluate(NOW)["song"] == "Song 5"
    assert len(calls(pg, "setQueue")) == 1 and calls(pg, "next")
    pg.evaluate("app.to(3)")
    pg.wait_for_timeout(100)
    assert pg.evaluate(NOW)["song"] == "Song 4"


def test_pause_play_and_seek(open_page):
    pg = open_page(2)
    play(pg)
    play(pg)  # the same button pauses
    assert pg.evaluate(NOW)["paused"] and calls(pg)[-1] == ["pause"]
    pg.wait_for_timeout(1700)
    assert pg.evaluate(NOW)["paused"]
    play(pg)
    assert not pg.evaluate(NOW)["paused"] and calls(pg)[-1] == ["play"]
    pg.evaluate("mod('player').then((m) => { m.player.audio.currentTime = 90; })")
    pg.wait_for_timeout(100)
    assert pg.evaluate(NOW)["at"] == 90 and ["seek", 90] in calls(pg)


@pytest.mark.parametrize("version", [1, 2])
def test_a_changed_queue_plays_what_you_chose(open_page, version):
    pg = open_page(version)
    play(pg)
    pg.evaluate("""mod('player').then((m) => m.queueTracks([m.player.queue[9]], true))""")
    pg.wait_for_timeout(100)
    assert len(calls(pg, "setQueue")) == 1  # the song playing isn't interrupted
    assert bool(calls(pg, "setNext")) == (version == 2)
    pg.evaluate("app.tick(199); app.to(1)")
    pg.wait_for_timeout(200)
    now = pg.evaluate(NOW)
    assert now["song"] == "Song 10" and not now["paused"]
    assert pg.evaluate("app.queue[app.i].title") == "Song 10"


def test_songs_that_played_while_the_page_slept_are_counted(open_page):
    pg = open_page(2)
    play(pg)
    # Eight minutes with no word from the phone (songs of 200 s here), then it's on the third song.
    pg.evaluate("""mod('player').then((m) => { const a = m.player.audio;
      for (const t of m.player.queue) t.duration = 200;
      a.at -= 450000; app.to(2); })""")
    pg.wait_for_timeout(200)
    assert pg.evaluate(NOW)["song"] == "Song 3"
    assert pg.counted == ["Song 1", "Song 2"]


def test_the_sleep_timer_stops_at_the_end_of_the_song(open_page):
    pg = open_page(2)
    play(pg)
    pg.evaluate("mod('player').then((m) => m.setSleepTimer('song'))")
    pg.wait_for_timeout(100)
    assert calls(pg, "setNext")[-1] == ["setNext", 0, 0]
    pg.evaluate("app.tick(200); app.end()")
    pg.wait_for_timeout(200)
    now = pg.evaluate(NOW)
    assert now["song"] == "Song 2" and now["paused"]


def test_the_app_keeps_the_sleep_timer_too(open_page):
    pg = open_page(2)
    play(pg)
    pg.evaluate("mod('player').then((m) => m.setSleepTimer(15))")
    pg.wait_for_timeout(100)
    left = calls(pg, "setSleep")[-1][1] - pg.evaluate("Date.now()")
    assert 14 * 60_000 < left <= 15 * 60_000
    pg.evaluate("mod('player').then((m) => m.setSleepTimer(0))")
    pg.wait_for_timeout(100)
    assert calls(pg, "setSleep")[-1] == ["setSleep", 0]


def test_a_file_the_phone_cant_read_plays_in_the_page(open_page):
    pg = open_page(2)
    play(pg)
    pg.evaluate("""mod('player').then((m) => { m.player.audio.src = "/api/stream?path=a.opus"; })""")
    pg.wait_for_timeout(200)
    assert ["pause"] in calls(pg)
    assert any("a.opus" in u for u in pg.streams)


def test_hearts_go_both_ways(open_page):
    pg = open_page(2)
    play(pg)
    pg.evaluate("app.emit('like', { path: app.queue[0].path, on: true })")
    pg.wait_for_timeout(100)
    path = pg.evaluate("app.queue[0].path")
    assert pg.evaluate("(p) => mod('hearts').then((m) => m.songHearted(p))", path)
    pg.evaluate("(p) => mod('hearts').then((m) => m.markSongs([p], false))", path)
    pg.wait_for_timeout(500)
    assert calls(pg, "setLiked")[-1] == ["setLiked", path, False]


def test_a_reloaded_page_carries_on_with_what_the_phone_is_playing(open_page):
    pg = open_page(2)
    play(pg, 3)
    pg.wait_for_timeout(1800)  # the queue is saved
    paths = pg.evaluate("app.queue.map((x) => x.path)")
    again = open_page(2, f"window.__status = {json.dumps({'path': paths[4], 'index': 4, 'position': 61, 'duration': 200, 'playing': True, 'paths': paths})}")
    again.wait_for_timeout(1500)
    now = again.evaluate(NOW)
    assert now["song"] == "Song 5" and not now["paused"] and now["at"] >= 61
    assert calls(again, "setQueue") == []


def test_a_song_brought_back_isnt_counted_again(open_page):
    pg = open_page(2)
    play(pg, 5)
    pg.wait_for_timeout(1800)  # the queue is saved
    again = open_page(2)

    def far_in(route):  # as if it had been playing a while: the place is saved every 20 seconds
        route.fulfill(json={**route.fetch().json(), "position": 150, "changed": time.time() + 5})
    again.route("**/api/queue", far_in)
    again.reload()
    again.locator(".track-row:not(.head)").nth(5).wait_for()
    again.wait_for_timeout(1500)
    now = again.evaluate(NOW)
    assert now["song"] == "Song 6" and now["paused"]
    assert again.counted == []
    play(again, 5)  # and it starts from there
    again.wait_for_timeout(300)
    assert calls(again, "setQueue")[0][2:] == [5, 150]
    assert again.counted == []


INSET = 59  # as tall as the clock and battery on an iPhone with a Dynamic Island


def test_settings_stays_clear_of_the_clock_and_battery(open_page):
    pg = open_page()
    # No browser here has a notch: put the numbers in where the styles ask for them.
    css = pg.evaluate("(async () => (await fetch(document.querySelector('link[href*=\"app.css\"]').href)).text())()")
    pg.add_style_tag(content=css.replace("env(safe-area-inset-top)", f"{INSET}px").replace("env(safe-area-inset-top, 0px)", f"{INSET}px"))
    pg.evaluate("mod('settings').then((m) => m.openSettings())")
    pg.locator(".set-nav-head").wait_for()
    pg.wait_for_timeout(500)
    assert pg.locator(".set-nav-head").bounding_box()["y"] >= INSET
    pg.locator(".set-nav [data-section=general]").first.click()
    pg.wait_for_timeout(600)
    assert pg.locator(".set-main button:visible").first.bounding_box()["y"] >= INSET


def test_songs_on_the_phone_are_marked_and_kept(open_page):
    pg = open_page(3, f"window.__stored = {json.dumps({f'{ALBUM}/02 Song 2.flac': 1, f'{ALBUM}/03 Song 3.flac': 2})}")
    marks = pg.locator(".track-row:not(.head) .phone-mark")
    shown = lambda: marks.evaluate_all("(els) => els.map((e) => (e.hidden ? '' : e.dataset.shows))")  # noqa: E731
    assert shown()[:4] == ["", "shelf", "shelfFull", ""]
    icon = "document.querySelector('.now-playing .np-fmt .ps-fmt-ico, .ps-fmt .ps-fmt-ico')?.title"
    play(pg)
    assert pg.evaluate(icon).startswith("Streaming")
    play(pg, 2)
    assert pg.evaluate(icon) == "Downloaded"
    # From a song's own menu, and off again.
    pg.locator(".track-row:not(.head)").nth(4).click(button="right")
    pg.get_by_role("menuitem", name="Download song").click()
    pg.wait_for_timeout(500)
    assert shown()[4] == "shelfFull"
    kept = calls(pg, "keep")[0]
    assert kept[1] == 1 and kept[2]["title"] == "Song 5" and kept[2]["number"] == 5 and kept[2]["album"] == "Quiet Harbour"
    pg.locator(".track-row:not(.head)").nth(4).click(button="right")
    pg.get_by_role("menuitem", name="Remove download").click()
    pg.wait_for_timeout(150)
    assert shown()[4] == ""


def test_an_older_app_and_a_browser_offer_nothing_to_keep(open_page):
    for version in (0, 2):
        pg = open_page(version)
        assert pg.locator(".phone-mark").count() == 0
        pg.locator(".track-row:not(.head)").nth(4).click(button="right")
        pg.get_by_role("menuitem", name="Play next").wait_for()
        assert pg.get_by_role("menuitem", name="Download song").count() == 0


APP = "Object.defineProperty(Navigator.prototype, 'standalone', { get: () => true, configurable: true });"


def test_notification_pop_up_stays_below_the_clock_when_the_bell_is_hidden(open_page):
    pg = open_page(3, APP)
    css = pg.evaluate("(async () => (await fetch(document.querySelector('link[href*=\"app.css\"]').href)).text())()")
    pg.add_style_tag(content=css.replace("env(safe-area-inset-top)", f"{INSET}px").replace("env(safe-area-inset-top, 0px)", f"{INSET}px"))
    items = []
    pg.route("**/api/notifications?after_id=*", lambda r: r.fulfill(json={
        "items": items, "last_id": len(items), "unread": len(items), "live": [],
    }))
    pg.evaluate("mod('notifications').then((m) => m.pollNotifications())")
    assert pg.locator("#notif-btn").is_hidden()

    items.append({"id": 1, "kind": "update", "title": "Codetta update", "time": time.time(), "read": False})
    pg.evaluate("mod('notifications').then((m) => m.pollNotifications())")
    pg.locator(".notif-pop").wait_for()
    assert pg.locator("#notif-pops").bounding_box()["y"] >= INSET + 8


def test_the_app_opens_home_on_a_mix_and_has_the_switch(open_page):
    pg = open_page(3, APP)
    pg.locator("#tab-yours").click()
    pg.locator(".look-hero h1").wait_for()
    assert pg.evaluate("document.documentElement.classList.contains('look-home')")
    edge = pg.evaluate("(() => { const r = document.querySelector('.look-hero').getBoundingClientRect(); return [r.left, r.top, r.right]; })()")
    assert edge == [0, 0, 390]
    pg.locator(".look-play").click()
    pg.wait_for_timeout(500)
    assert calls(pg, "setQueue")
    pg.locator("#lib-toggle").click()
    assert calls(pg, "openPhone")
    # The switch is in the corner, and nothing in the bar runs into anything else.
    boxes = pg.evaluate("[...document.querySelectorAll('.topbar .brand-icon, .topbar .icon-btn, #lib-toggle')].filter((e) => e.offsetWidth).map((e) => e.getBoundingClientRect()).map((r) => [r.left, r.right])")
    assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:])) and boxes[-1][1] == 374


def test_the_topbar_icons_sit_on_one_visual_line(open_page):
    """Inbox, bell, account and the library switch have different shapes but share one visual centre."""
    pg = open_page(3, APP)
    pg.locator("#tab-library").click()
    pg.wait_for_function("document.documentElement.classList.contains('look-root')")
    pg.wait_for_timeout(400)
    centers = pg.evaluate("""() => [...document.querySelectorAll('.topbar .icon-btn, #lib-toggle')]
      .filter((e) => e.offsetWidth).flatMap((e) => {
        const img = e.querySelector('img.avatar-img');
        if (img) { const r = img.getBoundingClientRect(); return [[e.id, r.top + r.height / 2]]; }
        return [...e.querySelectorAll('svg')].map((s) => {
          const b = s.getBBox(), m = s.getScreenCTM(), pt = s.createSVGPoint();
          pt.x = b.x + b.width / 2; pt.y = b.y + b.height / 2;
          return [e.id, pt.matrixTransform(m).y];
        });
      })""")
    assert len(centers) >= 5, centers
    ys = [y for _, y in centers]
    assert max(ys) - min(ys) <= 0.8, centers


@pytest.mark.parametrize("installed", [False, True], ids=["tab", "home-screen"])
def test_a_phones_browser_has_the_look_without_the_apps_parts(open_page, installed):
    pg = open_page(0, APP if installed else "")
    pg.locator("#tab-yours").click()
    pg.locator(".look-hero h1").wait_for()
    assert not pg.locator("#lib-toggle").is_visible() and pg.locator(".look-get").count() == 0
    pg.locator(".look-play").click()
    pg.wait_for_timeout(400)
    assert not pg.evaluate("document.querySelector('.now-playing').hidden")
    # Classic puts the old pages back at once, and New brings these back.
    pg.evaluate("mod('appmode').then((m) => m.setDesign('classic'))")
    pg.locator(".look-hero").wait_for(state="detached")
    assert not pg.evaluate("document.documentElement.classList.contains('look')")
    pg.evaluate("mod('appmode').then((m) => m.setDesign('new'))")
    pg.locator(".look-hero h1").wait_for()


@pytest.mark.parametrize("width", [320, 390, 430])
def test_the_big_mixs_name_never_breaks_inside_a_word(open_page, width):
    pg = open_page(3, APP)
    pg.set_viewport_size({"width": width, "height": 844})
    pg.locator("#tab-yours").click()
    pg.locator(".look-hero h1").wait_for()
    for word in ("Morning", "Afternoon", "Evening", "Night"):
        rows = pg.evaluate("""(word) => mod('applook').then((m) => { const e = m.homeHero({ id: 'x', lines: [word, 'Mix'], art: [], ink: 'dark', note: 'x' });
          document.querySelector('.look-hero').replaceWith(e); const a = e.querySelector('h1 a').firstChild, r = document.createRange(); r.selectNodeContents(a); return r.getClientRects().length; })""", word)
        assert rows == 1, word


BOX = "(q) => { const r = document.querySelector(q).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"


def desk(open_page, width=1440, height=900, n=0):
    pg = open_page(n)
    pg.set_viewport_size({"width": width, "height": height})
    pg.locator('.side-link[data-place="home"]').click()
    pg.locator(".look-hero h1").wait_for()
    return pg


def test_the_holiday_lights_go_around_the_whole_bar_on_a_computer(open_page):
    pg = desk(open_page)
    pg.evaluate("async () => (await mod('festive')).setFestive(true)")
    lights = """(q) => { const el = document.querySelector(q), css = getComputedStyle(el, '::before'); return [css.content, parseFloat(css.width), el.clientWidth]; }"""
    content, wide, bar = pg.evaluate(lights, ".topbar-actions")
    assert content != "none" and bar - 50 < wide < bar and wide % 16 == 0  # no bulb is cut
    assert pg.evaluate(lights, ".search")[0] == "none"
    pg.set_viewport_size({"width": 390, "height": 844})  # a phone: around the search, as it was
    pg.wait_for_function("() => !document.documentElement.classList.contains('desk')")
    assert pg.evaluate(lights, ".topbar-actions")[0] == "none" and pg.evaluate(lights, ".search")[0] != "none"


@pytest.mark.parametrize("width", [1100, 1440, 1920, 2560, 3440, 3840])
def test_the_big_mix_fills_a_window_however_wide(open_page, width):
    """It stopped at 1878 pixels on a 3440 screen, with its name far left of the rows under it."""
    pg = desk(open_page, width)

    def with_covers(route):  # the test's songs have none
        r = route.fetch()
        d = r.json()
        for m in d.get("mixes") or []:
            m["art"] = [{"path": f"{i}.flac", "hash": ""} for i in range(4)]
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/api/yours" in u, with_covers)
    pg.route(lambda u: "/api/art?" in u, lambda r: r.fulfill(content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>'))
    pg.reload()
    pg.locator(".look-tiles img").nth(31).wait_for(state="attached")
    pg.wait_for_timeout(500)
    hero, name, rows, tiles = (pg.evaluate(BOX, q) for q in (".look-hero", ".look-hero h1", ".yours-quick", ".look-tiles"))
    assert hero[0] == 0 and hero[2] >= width - 1  # a scrollbar aside
    assert abs(name[0] - rows[0]) <= 3  # its big letters are set 2px out
    assert pg.evaluate("document.querySelector('#browser').scrollWidth <= document.querySelector('#browser').clientWidth")
    left = pg.evaluate("document.querySelector('.look-tiles').offsetLeft")
    assert tiles[2] > width and name[2] <= left - 30  # the covers go on past the edge, and the name stays off them
    src = pg.evaluate("[...document.querySelectorAll('.look-tiles img')].map((i) => i.src)")
    assert all(src[i] != src[i + 1] for i in range(31) if i % 4 != 3)  # none right under itself


@pytest.mark.parametrize("width", [1100, 1440, 1920])
def test_a_computer_has_the_look_as_floating_glass(open_page, width):
    pg = desk(open_page, width)
    side, top = pg.evaluate(BOX, "#side"), pg.evaluate(BOX, ".topbar-actions")
    assert side[0] > 0 and side[1] > 0 and side[3] < 900  # floats clear of the window's edges
    assert pg.evaluate(BOX, ".look-hero")[0] == 0 and pg.evaluate(BOX, ".look-hero h1")[0] > side[2]  # the mix runs under it, its name beside it
    pg.locator("#filter").click()
    pg.wait_for_timeout(400)
    assert pg.evaluate(BOX, ".topbar-actions")[1:3] == top[1:3]  # the search doesn't jump
    pg.keyboard.press("Escape")
    pg.locator(".look-play").first.click()
    pg.wait_for_timeout(500)
    bar = pg.evaluate(BOX, ".now-playing")
    assert bar[0] > side[2] and bar[2] < width and bar[3] < 900
    rows = pg.evaluate("[...document.querySelectorAll('.np-left, .np-mid, .np-right')].map((e) => e.getBoundingClientRect()).map((r) => [r.left, r.right])")
    assert all(a[1] <= b[0] + 1 for a, b in zip(rows, rows[1:])) and rows[-1][1] <= bar[2]
    if pg.evaluate("!document.querySelector('#rpanel').hidden"):
        panel = pg.evaluate(BOX, "#rpanel")
        assert panel[3] <= bar[1] and pg.evaluate(BOX, ".topbar-actions")[2] <= panel[0]
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1100, 1600])
def test_an_albums_bio_is_over_play_on_a_computer(open_page, width):
    """The bio, then Play and Shuffle as wide as each other, then the songs, and Show in Library under them."""
    pg = desk(open_page, width)

    def with_cover(route):  # the test's songs have none
        r = route.fetch()
        d = r.json()
        d["album"]["cover"] = {"path": d["tracks"][0]["path"], "hash": ""}
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/api/yours" in u and "view=album&" in u, with_cover)
    pg.route("**/api/albums/info**", lambda r: r.fulfill(json={"bio": {"text": "An album about a harbour. " * 12, "url": "https://en.wikipedia.org/wiki/X", "lang": "en"}}))
    pg.locator('.yours-shelf a[href*="/album/"]').first.click()
    pg.locator("#look-top .bio-card").wait_for()
    pg.wait_for_timeout(500)
    if os.environ.get("CODETTA_SHOTS"):
        pg.screenshot(path=f"{os.environ['CODETTA_SHOTS']}/album-{width}-{pg.context.browser.browser_type.name}.png")
    bio, play, shuffle, songs, lib, top = (pg.evaluate(BOX, q) for q in ("#look-top .bio-card", "#look-bar .look-main", "#look-bar .look-shuffle", "#tracks", "#look-foot .look-lib", ".topbar-actions"))
    assert top[3] <= bio[1] and bio[3] <= play[1] and play[3] <= songs[1] and songs[3] <= lib[1]
    assert abs((play[2] - play[0]) - (shuffle[2] - shuffle[0])) <= 1 and play[1] == shuffle[1]
    assert pg.locator("#look-bar .look-shuffle").inner_text() == "Shuffle"
    assert pg.locator(".album-extra").count() == 1
    pg.locator('.side-link[data-place="home"]').click()
    pg.locator(".look-hero h1").wait_for()
    assert pg.locator("#look-top").count() == 0


@pytest.mark.parametrize("width", [800, 1100, 1600, 2560])
def test_an_albums_cover_can_sit_beside_its_title(open_page, width):
    """Settings → Cover → Beside the title: cover, words and buttons in one row, the songs under them across the page."""
    from io import BytesIO

    from PIL import Image
    pic = BytesIO()
    Image.linear_gradient("L").convert("RGB").resize((600, 600)).point(lambda v: v // 2 + 20).save(pic, "JPEG")
    pg = desk(open_page, width)

    def with_cover(route):  # the test's songs have none
        r = route.fetch()
        d = r.json()
        d["album"]["cover"] = {"path": d["tracks"][0]["path"], "hash": ""}
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/api/yours" in u and "view=album&" in u, with_cover)
    pg.route("**/api/art?**", lambda r: r.fulfill(body=pic.getvalue(), content_type="image/jpeg"))
    pg.route("**/api/albums/info**", lambda r: r.fulfill(json={"bio": {"text": "An album about a harbour. " * 20, "url": "https://en.wikipedia.org/wiki/X", "lang": "en"}}))
    pg.locator('.yours-shelf a[href*="/album/"]').first.click()
    pg.locator("#look-top .bio-card").wait_for()
    shots = os.environ.get("CODETTA_SHOTS")
    name = f"{width}-{pg.context.browser.browser_type.name}.png"
    if shots:
        pg.wait_for_timeout(500)
        pg.screenshot(path=f"{shots}/real-{name}")
    choose = "async (v) => (await mod('shown')).setAlbumCover(v)"
    pg.evaluate(choose, "beside")
    pg.locator("html.look-beside:not(.look-split) .yours-album-text .bio-card").wait_for()
    pg.wait_for_timeout(500)
    if shots:
        pg.screenshot(path=f"{shots}/beside-{name}")
    side, top, cover, title, play, shuffle, songs, lib = (pg.evaluate(BOX, q) for q in ("#side", ".topbar-actions", ".yours-album-cover", ".yours-album-text h1",
                                                                                       "#look-bar .look-main", "#look-bar .look-shuffle", "#tracks", "#look-foot .look-lib"))
    assert side[2] < cover[0] and top[3] <= cover[1] and abs((cover[2] - cover[0]) - (cover[3] - cover[1])) <= 1
    assert cover[2] < title[0] and cover[2] < play[0] and play[2] <= shuffle[0] and pg.evaluate(BOX, '#look-bar .tool-more')[1] == play[1]
    assert songs[1] >= max(cover[3], play[3]) and songs[0] <= cover[0] + 12 and songs[3] <= lib[1]
    assert pg.locator("#look-top").count() == 0 and pg.locator(".album-extra").count() == 1
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    pg.locator(".artist-bio-more").click()  # all of it: still clear of the songs
    assert pg.evaluate(BOX, ".yours-album-text")[3] <= pg.evaluate(BOX, "#tracks")[1]
    pg.evaluate(choose, "wide")
    pg.locator("html:not(.look-center):not(.look-beside) #look-top .bio-card").wait_for()
    assert pg.evaluate("document.documentElement.classList.contains('look-split')") == (width >= 1600)


@pytest.mark.parametrize("cover", ["wide", "center"])
def test_an_albums_footer_is_in_the_bottom_right_corner(open_page, cover):
    """Beside the cover, not under it: a short album fits the window, with nothing to scroll."""
    pg = desk(open_page, 1600, 900)

    def two_songs(route):
        r = route.fetch()
        d = r.json()
        d["album"]["cover"] = {"path": d["tracks"][0]["path"], "hash": ""}
        d["tracks"] = d["tracks"][:2]
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/api/yours" in u and "view=album&" in u, two_songs)
    pg.evaluate("async (v) => (await mod('shown')).setAlbumCover(v)", cover)
    pg.locator('.yours-shelf a[href*="/album/"]').first.click()
    pg.locator("html.look-split #look-bar .look-main").wait_for()
    pg.wait_for_timeout(500)
    if os.environ.get("CODETTA_SHOTS"):
        pg.screenshot(path=f"{os.environ['CODETTA_SHOTS']}/foot-{cover}-{pg.context.browser.browser_type.name}.png")
    foot, news, songs = (pg.evaluate(BOX, q) for q in ("#browser > .credit", "#browser .credit-news", "#tracks"))
    assert foot[0] >= songs[0] - 1 and abs(news[2] - songs[2]) <= 1 and 850 < news[3] <= 900
    assert pg.evaluate("(() => { const b = document.querySelector('#browser'); return b.scrollHeight - b.clientHeight; })()") <= 1
    # Something playing: the footer ends above the player.
    pg.locator("#look-bar .look-main").click()
    pg.locator(".now-playing:not([hidden])").wait_for()
    pg.wait_for_timeout(500)
    pg.evaluate("document.querySelector('#browser').scrollTo(0, 1e6)")
    assert pg.evaluate(BOX, "#browser .credit-news")[3] <= pg.evaluate(BOX, ".now-playing")[1]


def test_typing_in_the_search_leaves_an_album_as_it_is(open_page):
    """The results show in the menu; the album behind keeps its songs. A list still narrows down to what you type."""
    pg = desk(open_page)
    pg.locator('.yours-shelf a[href*="/album/"]').first.click()
    rows = pg.locator("#tracks .track-row:not(.head)")
    rows.first.wait_for()
    n = rows.count()
    pg.locator("#filter").fill("zzz")
    pg.wait_for_timeout(600)
    assert rows.count() == n and "No matches" not in pg.locator("#browser").inner_text()
    pg.locator("#filter").fill("")
    pg.locator('.side-link[data-place="albums"]').click()
    pg.locator("#folders").get_by_text("Quiet Harbour").first.wait_for()
    pg.locator("#filter").fill("zzz")
    pg.wait_for_timeout(600)
    assert "Quiet Harbour" not in pg.locator("#folders").inner_text()


@pytest.mark.parametrize("size", [(1600, 900), (1440, 700), (1100, 760), (2560, 1300)])
def test_a_long_title_never_lies_on_a_centered_cover(open_page, size):
    pg = desk(open_page, *size)
    names = ["Quiet", "Quiet Harbour", "Quiet Harbour of Lanterns", "The Quiet Harbour of Paper Lanterns, Volume Two: Songs for a Very Long Winter"]
    pg.evaluate("async () => (await mod('shown')).setAlbumCover('center')")

    def with_cover(route):  # the test's songs have none
        r = route.fetch()
        d = r.json()
        d["album"]["cover"] = {"path": d["tracks"][0]["path"], "hash": ""}
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/api/yours" in u and "view=album&" in u, with_cover)
    pg.locator('.yours-shelf a[href*="/album/"]').first.click()
    pg.locator("html.look-center .yours-album-text h1").wait_for()
    pg.wait_for_timeout(500)
    for name in names:
        pg.evaluate("""(name) => { const t = document.querySelector('.yours-album-text h1');
          t.firstChild.data = name; t.className = name.length > 24 ? 'long' : ''; }""", name)
        pg.wait_for_timeout(100)
        if os.environ.get("CODETTA_SHOTS"):
            pg.screenshot(path=f"{os.environ['CODETTA_SHOTS']}/center-{size[0]}-{len(name)}-{pg.context.browser.browser_type.name}.png")
        side, top, cover, text = (pg.evaluate(BOX, q) for q in ("#side", ".topbar-actions", ".yours-album-cover", ".yours-album-text"))
        wide, high = cover[2] - cover[0], cover[3] - cover[1]
        assert cover[3] <= text[1], name
        assert abs(wide - high) <= 1 and wide >= 150, (name, wide, high)
        assert cover[0] > side[2] and cover[1] >= top[3]
        assert abs((cover[0] + cover[2]) - (text[0] + text[2])) <= 2  # the title in the middle under it
        if size[0] != 1100:  # beside the songs: all of it in the window
            assert text[3] <= size[1]
        else:
            assert text[3] <= pg.evaluate(BOX, "#look-top")[1]


@pytest.mark.parametrize("names", [True, False])
def test_a_changed_fields_label_is_one_line(open_page, names):
    """"Changed" and "Will be removed" read as words, with the file's own tag names shown or not."""
    pg = open_page(0, f"try {{ localStorage.setItem('codetta-advanced', '{int(names)}') }} catch {{}}")
    pg.set_viewport_size({"width": 1440, "height": 900})
    pg.evaluate("location.hash = '#/' + encodeURI('" + ALBUM + "')")
    pg.locator(".track-row:not(.head)").first.click()
    field = pg.locator('#editor .field[data-key="title"]')
    field.wait_for()
    if names:  # asked for as the editor opens
        field.locator(".native-name").wait_for()
    else:
        assert field.locator(".native-name").count() == 0
    lines = """(q) => { const e = document.querySelector('#editor .field[data-key="title"] ' + q); const r = document.createRange(); r.selectNodeContents(e);
      return [new Set([...r.getClientRects()].map((b) => Math.round(b.top))).size, e.scrollWidth - e.clientWidth, e.textContent]; }"""
    assert pg.evaluate("document.querySelector('#editor .field[data-key=\"title\"] .flag').offsetHeight") == 0  # nothing changed: no room taken
    field.locator("input").fill("Another name")
    pg.wait_for_timeout(200)
    if os.environ.get("CODETTA_SHOTS"):
        pg.screenshot(path=f"{os.environ['CODETTA_SHOTS']}/changed-{names}-{pg.context.browser.browser_type.name}.png")
    assert pg.evaluate(lines, ".flag") == [1, 0, "Changed"]
    if names:  # under the label's name, the file's name under that
        flag, tag = (pg.evaluate(BOX, f'#editor .field[data-key="title"] {q}') for q in (".flag", ".native-name"))
        assert flag[3] <= tag[1] and tag[1] - flag[3] < 10
    field.locator("input").fill("")
    pg.wait_for_timeout(200)
    assert pg.evaluate(lines, ".flag")[0] == 1


def test_an_albums_songs_are_beside_its_cover_when_theres_room(open_page):
    pg = desk(open_page, 1600)

    def with_cover(route):  # the test's songs have none
        r = route.fetch()
        d = r.json()
        d["album"]["cover"] = {"path": d["tracks"][0]["path"], "hash": ""}
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/api/yours" in u and "view=album&" in u, with_cover)
    pg.locator('.yours-shelf a[href*="/album/"]').first.click()
    pg.locator("#look-bar .look-main").wait_for()
    pg.wait_for_timeout(500)
    text, songs = pg.evaluate(BOX, ".yours-album-text"), pg.evaluate(BOX, "#tracks")
    assert text[2] <= songs[0] and pg.evaluate(BOX, "#look-bar")[3] <= songs[1] + 1
    pg.set_viewport_size({"width": 1100, "height": 800})
    pg.wait_for_timeout(500)
    text, songs = pg.evaluate(BOX, ".yours-album-text"), pg.evaluate(BOX, "#tracks")
    assert text[3] <= songs[1]  # a smaller window: under it
    # Another page has no leftover buttons, and no picture cards from the Library.
    pg.locator('.side-link[data-place="home"]').click()
    pg.locator(".look-hero h1").wait_for()
    assert pg.locator("#look-bar").count() == 0 and pg.locator(".look-people").count() == 0


def test_the_library_on_a_computer_has_picture_cards_and_room_to_edit(open_page):
    pg = desk(open_page, 1100, 760)

    def artists_only(route):  # the test's library also has loose folders
        r = route.fetch()
        d = r.json()
        if not d.get("path"):
            d["folders"] = [f for f in d["folders"] if f.get("folders")]
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/api/browse" in u, artists_only)
    pg.locator('.side-link[data-place="library"]').click()
    pg.locator("#folders.look-people .folder").first.wait_for()
    pg.evaluate("(p) => { location.hash = '#' + encodeURI(p); }", ALBUM)
    pg.locator(".track-row:not(.head) .col-title").first.click()
    pg.locator("#editor:not([hidden])").wait_for()
    pg.wait_for_timeout(700)
    side, songs, editor = (pg.evaluate(BOX, q) for q in ("#side", "#tracks", "#editor"))
    assert side[2] <= songs[0] and songs[2] <= editor[0] + 1 and songs[2] - songs[0] > 300
    assert pg.evaluate("[...document.querySelectorAll('.side-link')].every((e) => e.title || e.textContent)")


def test_classic_on_a_computer_is_the_old_pages(open_page):
    pg = desk(open_page)
    pg.evaluate("mod('appmode').then((m) => m.setDesign('classic'))")
    pg.locator(".look-hero").wait_for(state="detached")
    assert not pg.evaluate("document.documentElement.classList.contains('look')")
    assert pg.evaluate(BOX, "#side")[:2] == [0, 0] and pg.locator(".yours-tiles").count() == 1
    pg.evaluate("mod('appmode').then((m) => m.setDesign('new'))")
    pg.locator(".look-hero h1").wait_for()


@pytest.mark.parametrize("size", [(768, 1024), (1024, 768), (844, 390)])
def test_a_tablet_has_the_look_with_the_sidebar_as_icons(open_page, size):
    pg = desk(open_page, *size)
    side = pg.evaluate(BOX, "#side")
    assert side[2] - side[0] == 74 and pg.locator("#side .side-link span").first.is_hidden()
    assert pg.evaluate(BOX, ".look-hero h1")[0] > side[2]
    assert pg.evaluate("document.documentElement.scrollWidth") == size[0]
    pg.evaluate(f"location.hash = '#/{ALBUM.replace(' ', '%20')}'")
    play(pg)
    bar = pg.evaluate(BOX, ".now-playing")
    assert bar[0] > side[2] and bar[2] <= size[0]
    assert pg.locator("#rpanel").is_hidden()  # over the page here, so it waits to be asked
    pg.locator(".np-panel-btn").click()
    pg.locator("#rpanel").wait_for()
    assert pg.evaluate(BOX, "#rpanel")[2] <= size[0]
    pg.locator(".np-panel-btn").click()
    pg.locator("#rpanel").wait_for(state="hidden")


def test_turning_a_tablet_or_choosing_classic_changes_the_page_at_once(open_page):
    pg = desk(open_page)
    has = "(c) => document.documentElement.classList.contains(c)"
    pg.set_viewport_size({"width": 900, "height": 800})
    pg.wait_for_function("document.querySelector('#side').offsetWidth === 74")
    pg.evaluate("mod('appmode').then((m) => m.setDesign('classic'))")
    pg.locator("#side").wait_for(state="hidden")
    assert not pg.evaluate(has, "look") and not pg.evaluate(has, "desk")
    pg.set_viewport_size({"width": 1300, "height": 800})  # Classic has its sidebar from a computer's width
    pg.locator("#side").wait_for()
    pg.evaluate("mod('appmode').then((m) => m.setDesign('new'))")
    pg.locator(".look-hero h1").wait_for()
    pg.set_viewport_size({"width": 390, "height": 844})
    pg.locator("#side").wait_for(state="hidden")
    pg.wait_for_function(has, arg="app-mode")  # the stylesheet notices the new width a moment before the page does
    assert not pg.evaluate(has, "desk")


def test_the_playlist_buttons_sit_beside_the_title(open_page):
    pg = open_page(3, APP)
    pg.locator("#tab-yours").click()
    pg.locator(".yours-pl-head").wait_for()
    title, first = pg.evaluate(BOX, ".yours-pl-head h2"), pg.evaluate(BOX, ".yours-pl-actions .btn")
    assert first[0] >= title[2] and first[1] < title[3]
    assert pg.evaluate("[...document.querySelectorAll('.yours-pl-actions .btn')].every((b) => parseFloat(getComputedStyle(b).paddingLeft) >= 10)")


def test_music_started_in_downloads_shows_in_the_page(open_page):
    pg = open_page(3)
    play(pg)
    status = {"path": f"{ALBUM}/05 Song 5.flac", "index": 1, "position": 30, "duration": 200, "playing": True,
              "paths": [f"{ALBUM}/09 Song 9.flac", f"{ALBUM}/05 Song 5.flac"],
              "tracks": [{"path": f"{ALBUM}/{n:02d} Song {n}.flac", "title": f"Song {n}", "artist": "Northern Lights", "album": "Quiet Harbour", "duration": 200} for n in (9, 5)]}
    pg.evaluate("(s) => { window.__status = s; app.queue = s.tracks; app.i = 1; app.emit('returned', {}); }", status)
    pg.wait_for_timeout(400)
    now = pg.evaluate(NOW)
    assert (now["song"], now["pos"], now["paused"], now["at"]) == ("Song 5", 1, False, 30)
    assert calls(pg, "adopted") and len(calls(pg, "setQueue")) == 1  # it wasn't started again


def test_a_long_library_leaves_the_top_bar_alone(open_page):
    pg = open_page(3, APP + ";localStorage.setItem('codetta-az', 'always')")

    def many(route):  # an artist for every letter
        r = route.fetch()
        d = r.json()
        d["folders"] = [{**d["folders"][0], "name": f"{c}{n} Band", "path": f"{c}{n} Band", "folders": 1} for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" for n in (1, 2)]
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/api/browse" in u, many)
    pg.locator("#tab-yours").click()
    pg.locator(".look-hero h1").wait_for()
    pg.locator(".topbar .brand").click()  # from Home, by the logo: with a way back
    pg.locator(".az-scrubber:not([hidden])").wait_for()
    pg.wait_for_timeout(500)
    left, top, right, bottom = pg.evaluate(BOX, ".crumb-back")
    assert (right - left, bottom - top) == (44, 44)  # round, not squeezed
    bar = pg.evaluate(BOX, ".topbar")
    assert pg.evaluate(BOX, ".az-scrubber")[1] >= bar[3]
    pg.locator('.az-scrubber button[data-letter="M"]').evaluate("(b) => b.click()")
    pg.wait_for_timeout(1700)  # rows above are measured a little later; it's put right again
    assert pg.evaluate(BOX, '[data-path="M1 Band"]')[1] >= bar[3]  # the letter's first is in sight


def test_an_artists_picture_is_clear_until_you_scroll(open_page):
    pg = open_page(3, APP)
    pg.evaluate("location.hash = '#yours/artists'")
    pg.locator("#browser a[href*='/artist/']").first.click()
    pg.locator(".artist-hero").wait_for()
    haze = "() => ['i', null].map((s) => getComputedStyle(s ? document.querySelector('.look-edge-top i') : document.querySelector('.look-edge-top'), s ? null : '::after').opacity)"
    pg.wait_for_timeout(500)
    assert pg.evaluate(haze) == ["0", "0.4"]
    pg.evaluate("document.querySelector('.artist-hero').style.marginBottom = '900px'; document.querySelector('#browser').scrollTop = 120")
    pg.wait_for_timeout(700)
    assert pg.evaluate(haze) == ["1", "0.86"]


def test_an_albums_details_say_when_its_hidden_or_not_scrobbled(open_page):
    pg = open_page(3, APP)
    hidden, quiet = {"paths": [], "albums": [], "items": [], "artists": [], "by_artist": [], "listeners": 1}, {"quiet": [], "lastfm_quiet": [], "uncounted": [], "untracked": []}
    services = {"services": {"listenbrainz": True, "lastfm": True}}
    pg.route("**/api/hidden", lambda r: r.fulfill(json=hidden))
    pg.route("**/api/yours/scrobble", lambda r: r.fulfill(json={**quiet, **services}))
    pg.evaluate("location.hash = '#yours/albums'")
    pg.locator("#browser a[href*='/album/']").first.click()
    pg.locator(".yours-album-meta .album-line").wait_for()
    pg.wait_for_timeout(500)
    album = pg.evaluate("mod('state').then((m) => m.state.folder.yours.album.id)")
    line, name = ".yours-album-meta .album-line", ".yours-album-artist"

    def marks():
        pg.evaluate("""async () => { const { state } = await mod('state'); state.auth = { ...state.auth, auth_enabled: true }; await (await mod('hidden')).loadHidden(); }""")
        pg.wait_for_timeout(200)
        return [pg.locator(f"{line} .flag-hidden").count(), pg.locator(f"{name} .flag-hidden").count(), pg.locator(f"{line} .flag-quiet").count()]
    assert marks() == [0, 0, 0] and not pg.locator(line).inner_text().rstrip().endswith("·")
    hidden.update(paths=["x"], albums=[album])
    assert marks() == [1, 0, 0]
    hidden.update(by_artist=[album])  # nothing by them shows: by the name instead
    assert marks() == [0, 1, 0]

    def scrobbles(**rules):
        quiet.update({"quiet": [], "lastfm_quiet": [], "untracked": [], **rules})
        pg.reload()
        pg.locator(line).wait_for()
        pg.wait_for_timeout(600)
        return pg.locator(f"{line} .flag-quiet").count()
    assert scrobbles(quiet=[album]) == 0  # still goes to Last.fm
    assert scrobbles(quiet=[album], lastfm_quiet=[album]) == 1
    assert scrobbles(untracked=[album]) == 1


def test_the_button_that_opens_something_closes_it(open_page):
    """One tap opens, the next one closes, and the one after opens again: menus, and the player's own."""
    pg = open_page(3, APP)

    def thrice(button, thing):
        for shown in (True, False, True, False):
            x0, y0, x1, y1 = button.evaluate("(b) => { const r = b.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }")
            pg.mouse.click((x0 + x1) / 2, (y0 + y1) / 2)  # on its picture, as a finger lands
            pg.wait_for_timeout(450)
            assert pg.locator(thing).count() == (1 if shown else 0), (thing, shown)
    thrice(pg.locator(".folder-actions [aria-label='More'] >> visible=true").first, ".tools-menu")
    play(pg)
    pg.locator(".np-info").click()
    pg.locator("dialog.player-sheet[open]").wait_for()
    pg.wait_for_timeout(600)
    thrice(pg.locator(".ps-more"), ".tools-menu")
    thrice(pg.locator("dialog .ps-sleep"), ".tools-menu")
    pg.locator(".ps-more").click()
    pg.locator("dialog .ps-sleep").click()  # another button: its own menu instead
    pg.wait_for_timeout(400)
    assert pg.locator(".tools-menu").count() == 1


def test_the_bars_stay_behind_the_notifications(open_page):
    """Blurred with the page, where they were: not gone under the fade at the screen's edges."""
    pg = open_page(3, APP)
    play(pg)
    pg.locator("#tab-yours").click()
    pg.locator(".look-hero h1").wait_for()
    pg.evaluate("document.querySelector('#browser').scrollTop = 200")
    pg.wait_for_timeout(500)
    # What's on top in the middle of each, passing over what only decorates and what lies over the whole page.
    top = """() => ['#tabbar', '.topbar'].map((q) => { const e = document.querySelector(q), r = e.getBoundingClientRect();
      const fades = [...document.querySelectorAll('.look-edge')]; fades.forEach((f) => { f.style.pointerEvents = 'auto'; });
      const at = document.elementsFromPoint(r.x + r.width / 2, r.y + r.height / 2).find((x) => !x.closest('#notif-backdrop, #notif-panel, .snow, canvas'));
      fades.forEach((f) => { f.style.pointerEvents = ''; });
      return [e.contains(at), Math.round(r.x), Math.round(r.y)]; })"""
    before = pg.evaluate(top)
    assert [b[0] for b in before] == [True, True]
    pg.evaluate("document.querySelector('#notif-btn').click()")
    pg.locator("#notif-panel").wait_for()
    pg.wait_for_timeout(500)
    assert pg.evaluate("getComputedStyle(document.querySelector('#app')).filter") != "none"
    assert pg.evaluate(top) == before
    card = pg.evaluate(BOX, "#notif-panel")
    assert abs(card[0] - (390 - card[2])) <= 1  # in the middle


def test_the_players_line_is_the_pills_own_edge(open_page):
    pg = open_page(3, APP)
    play(pg)
    pg.wait_for_timeout(500)
    pill, line = pg.evaluate(BOX, ".now-playing"), pg.evaluate(BOX, ".now-playing .np-seek")
    assert [line[0], line[2], line[3]] == [pill[0], pill[2], pill[3]]


LRC = "[00:01.00]First words\n[00:20.00]A much longer line that will not fit above a small player on any phone at all\n[00:40.00]\n[00:50.00]The last words"


def test_library_health_and_auto_match_move_to_home_while_they_need_you(open_page):
    pg = open_page(0, APP)
    now = {"count": 4, "review": 3}
    pg.route("**/api/library-health/summary", lambda r: r.fulfill(json={"enabled": True, "count": now["count"], "indexing": False}))
    pg.route("**/api/library-care", lambda r: r.fulfill(json={"enabled": True, "mode": "tags", "paused": False, "done": 9, "total": 9, "started": 1, "finished": 2, "current": "",
        "running": False, "counts": {"tagged": 9, "organized": 0, "skipped": 0, "review": now["review"], "error": 0, "ignored": 0}, "ignored": [], "review": []}))
    cards = lambda q: pg.evaluate("(q) => [...document.querySelectorAll(q)].filter((e) => e.offsetWidth).map((e) => e.querySelector('strong').textContent)", q)  # noqa: E731
    go = lambda place: (pg.evaluate("(p) => { location.hash = p; }", place), pg.wait_for_timeout(1200))  # noqa: E731
    both = ["Library health", "Auto-match"]
    # As it comes: in the Library.
    go("#yours")
    assert cards(".home-tasks .health-card") == []
    go("#/")
    assert cards(".health-slot .health-card") == both
    # Switched on: on Home, between the big mix and the four buttons, and not in the Library as well.
    pg.evaluate("async () => { (await mod('shown')).setTasksAtHome(true); (await mod('library')).updateHealthSlot(true); }")
    pg.wait_for_timeout(600)
    assert cards(".health-slot .health-card") == []
    go("#yours")
    assert cards(".home-tasks .health-card") == both
    hero, tasks, quick = (pg.evaluate(BOX, q) for q in (".look-hero", ".home-tasks", ".yours-quick"))
    assert hero[3] <= tasks[1] and tasks[3] <= quick[1]
    # One is done: it goes back to the Library, the other stays.
    now["review"] = 0
    go("#/")
    assert cards(".health-slot .health-card") == ["Auto-match"]
    go("#yours")
    assert cards(".home-tasks .health-card") == ["Library health"]


def test_dismissing_an_album_keeps_the_auto_match_window_open(open_page):
    pg = open_page(0, APP)
    waiting, gone = ["A/One", "B/Two", "C/Three"], []

    def said():
        return {"enabled": True, "mode": "tags", "paused": False, "done": 9, "total": 9, "started": 1, "finished": 2, "current": "", "running": False, "ignored": gone,
                "counts": {"tagged": 9, "organized": 0, "skipped": 0, "review": len(waiting), "error": 0, "ignored": len(gone)},
                "review": [{"folder": f, "status": "review", "note": "Couldn't find it online", "title": ""} for f in waiting]}

    def ignore(r):
        sent = r.request.post_data_json
        for f in list(waiting) if sent.get("all") else [sent["folder"]]:
            (waiting if sent.get("ignore", True) else gone).remove(f)
            (gone if sent.get("ignore", True) else waiting).append(f)
        r.fulfill(json=said())
    pg.route("**/api/library-care", lambda r: r.fulfill(json=said()))
    pg.route("**/api/library-care/ignore", ignore)
    pg.evaluate("async () => { (await mod('library')).openCare(); }")
    rows = pg.locator(".care-sheet .inbox-section .inbox-more")
    rows.nth(2).wait_for()
    pg.wait_for_timeout(500)
    pg.evaluate("""() => { const d = document.querySelector('#confirm-dialog'); window.shut = 0;
      new MutationObserver(() => { if (!d.open || d.classList.contains('closing')) window.shut++; }).observe(d, { attributes: true }); }""")
    rows.first.click()
    pg.get_by_role("menuitem", name="Dismiss").click()
    pg.wait_for_function("() => document.querySelectorAll('.care-sheet .inbox-section .inbox-more').length === 2")
    pg.wait_for_timeout(500)
    assert pg.evaluate("window.shut") == 0 and pg.locator(".care-stat.warn strong").inner_text() == "2"
    # And back again, with the list of dismissed ones still unfolded.
    pg.locator(".care-ignored summary").click()
    pg.get_by_role("button", name="Show again").click()
    pg.wait_for_function("() => document.querySelectorAll('.care-sheet .inbox-section .inbox-more').length === 3")
    assert pg.evaluate("window.shut") == 0
    # All of them: the question, then the same window.
    pg.get_by_role("button", name="Dismiss all").click()
    pg.locator("#confirm-ok", has_text="Dismiss all").click()
    pg.locator(".care-ignored summary", has_text="3").wait_for()
    pg.wait_for_timeout(500)
    assert pg.evaluate("document.querySelector('#confirm-dialog').open") and rows.count() == 0


def test_the_full_player_gives_a_phone_the_cover_first(open_page):
    pg = open_page(0, APP + HELD)
    pg.route("**/api/lyrics?**", lambda r: r.fulfill(json={"lyrics": LRC, "source": "tag", "synced": True, "words": False}))
    play(pg)
    pg.evaluate("document.querySelector('.np-info').click()")
    pg.locator(".ps-lyricline:visible").wait_for()
    pg.evaluate("document.querySelector('.ps-artist').querySelector('.artist-link-text').textContent = 'Somebody With A Long Name feat. Somebody Else & One More Of Them'")
    pg.wait_for_timeout(600)
    box = {q: pg.evaluate(BOX, q) for q in (".ps-cover", ".ps-meta", ".ps-artist", ".ps-lyricline", ".ps-seekrow", ".ps-controls", ".ps-foot")}
    assert box[".ps-cover"][2] - box[".ps-cover"][0] >= 330  # of 390
    assert box[".ps-artist"][3] - box[".ps-artist"][1] < 32  # one line, however many sing
    order = list(box.values())
    assert all(b[1] >= a[1] for a, b in zip(order, order[1:], strict=False)) and box[".ps-foot"][3] <= 844
    # The handle at the top is the close button, big enough for a thumb.
    x = pg.locator("#player-dialog [data-close]").bounding_box()
    assert x["height"] >= 44 and x["width"] >= 44 and abs(x["x"] + x["width"] / 2 - 195) <= 1
    pg.mouse.click(195, x["y"] + 22)
    pg.wait_for_function("() => !document.querySelector('#player-dialog').open")


def test_the_players_views_glide_into_each_other(open_page):
    pg = open_page(0, APP + HELD)
    play(pg)
    pg.evaluate("document.querySelector('.np-info').click()")
    pg.locator(".ps-queue").wait_for(state="attached")
    pg.wait_for_timeout(700)
    big = pg.evaluate(BOX, ".ps-cover")
    tap = "document.querySelector('#player-dialog .ps-tabbtn[aria-label=\"Up next\"]').click()"
    start = pg.evaluate("""() => { %s; const f = document.querySelector('.ps-fly'); f.getAnimations()[0].currentTime = 0;
      const r = f.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom, document.querySelector('.ps-queue').getAnimations().length]; }""" % tap)
    assert all(abs(a - b) < 2 for a, b in zip(start, big, strict=False)) and start[4] == 1  # from where the cover was
    assert pg.evaluate("(() => { const r = document.querySelector('.ps-fly').getBoundingClientRect(); return Math.abs(r.width - r.height) < 2; })()")
    pg.wait_for_timeout(120)
    pg.evaluate(tap)  # back again before it got there
    pg.evaluate(tap)
    settled = """() => !document.querySelector('.ps-fly, .ps-going') && !document.querySelector('.ps-cover').style.visibility"""
    pg.wait_for_function(settled)
    small = pg.evaluate(BOX, ".ps-cover")
    assert small[2] - small[0] < 80 and pg.locator(".ps-queue").is_visible()
    pg.evaluate(tap)
    pg.wait_for_function(settled)
    assert pg.evaluate(BOX, ".ps-cover") == big and pg.locator(".ps-queue").is_hidden()
    pg.emulate_media(reduced_motion="reduce")
    pg.evaluate(tap)
    assert pg.evaluate(settled.replace("() =>", "")) and pg.locator(".ps-queue").is_visible()  # at once


SWIPE = """([q, y, dy]) => { const el = document.querySelector(q);
  const go = (type, at) => { const t = { identifier: 1, target: el, clientX: 190, clientY: at }, e = new Event(type, { bubbles: true, cancelable: true });
    for (const k of ['touches', 'changedTouches', 'targetTouches']) Object.defineProperty(e, k, { value: k === 'touches' && type === 'touchend' ? [] : [t] }); el.dispatchEvent(e); };
  go('touchstart', y); go('touchmove', y + dy / 2); go('touchmove', y + dy); go('touchend', y + dy); }"""


@pytest.mark.parametrize("plays", [False, True])
def test_a_swipe_up_on_the_bar_brings_the_small_player_back(open_page, plays):
    pg = open_page(0, APP + HELD + (";localStorage.setItem('codetta-bring-back-play', '1');" if plays else ""))
    play(pg)
    song = pg.locator(".np-title").text_content()
    pg.evaluate("window.at = 0.5")
    pg.evaluate(SWIPE, [".now-playing", 700, 90])
    # It goes down behind the bar from where the finger let go, its words and its glass fading with it.
    went = pg.evaluate("""() => { const p = document.querySelector('.now-playing'), css = getComputedStyle(p), bar = getComputedStyle(document.querySelector('#tabbar'));
      return [+css.zIndex < +bar.zIndex, css.touchAction, parseFloat(p.style.getPropertyValue('--from')) > 40,
        p.getAnimations({ subtree: true }).map((a) => a.animationName).filter((n) => /^np-/.test(n || '')).sort()]; }""")
    assert went[:3] == [True, "none", True]
    assert {"np-sink", "np-sink-glass", "np-sink-in"} == set(went[3])
    pg.wait_for_function("() => document.querySelector('.now-playing').hidden")
    pg.locator(".toast", has_text="Swipe up on the bar").wait_for()
    pg.evaluate(SWIPE, ["#tabbar", 800, -10])  # hardly a swipe
    assert pg.evaluate("document.querySelector('.now-playing').hidden")
    pg.evaluate(SWIPE, ["#tabbar", 800, -60])
    pg.wait_for_function("() => !document.querySelector('.now-playing').hidden")
    assert pg.locator(".toast", has_text="Swipe up on the bar").count() == 0  # you know now
    pg.wait_for_timeout(700)
    assert pg.locator(".np-title").text_content() == song
    state = pg.evaluate("(async () => { const { player } = await mod('player'); return [player.audio.paused, player.resumeAt, localStorage.getItem('codetta-queue-closed')]; })()")
    assert state[0] is not plays and state[2] is None
    if not plays:
        assert state[1] == 0.5  # where it was
    # Put away and the page opened again: still there to bring back, and not before you ask.
    if not plays:
        pg.locator(".np-play").evaluate("(b) => b.click()")
    pg.wait_for_timeout(1600)  # the queue is kept a moment after it changes
    pg.evaluate(SWIPE, [".now-playing", 700, 90])
    pg.wait_for_function("() => document.querySelector('.now-playing').hidden && localStorage.getItem('codetta-queue-closed')")
    pg.reload()
    pg.locator("#tabbar button.active").wait_for()
    pg.wait_for_timeout(1200)
    assert pg.evaluate("document.querySelector('.now-playing').hidden")
    pg.evaluate(SWIPE, ["#tabbar", 800, -60])
    pg.wait_for_function("() => !document.querySelector('.now-playing').hidden")
    assert pg.locator(".np-title").text_content() == song


# Sound that stands still where it's put: the test songs last a second or two, and the next one would start.
HELD = """(() => { const P = HTMLMediaElement.prototype, get = (k, f) => Object.defineProperty(P, k, { get: f, set() {}, configurable: true });
  window.at = 0; get('currentTime', () => window.at); get('duration', () => 240); get('paused', function () { return !this.on; }); get('ended', () => false);
  P.play = async function () { this.on = true; this.dispatchEvent(new Event('play')); this.dispatchEvent(new Event('playing')); };
  P.pause = function () { this.on = false; this.dispatchEvent(new Event('pause')); }; })();"""


def sings(pg, at):
    """Move the song to ``at`` seconds: the strip's words, or None when it's down."""
    return pg.evaluate("""async (at) => { const { player } = await mod('player'); window.at = at;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      player.audio.dispatchEvent(new Event('timeupdate')); await wait(300); player.audio.dispatchEvent(new Event('timeupdate')); await wait(300);
      const strip = document.querySelector('.np-sing'); await Promise.allSettled(strip.getAnimations().map((a) => a.finished));
      return document.querySelector('.np-sings') ? strip.textContent : null; }""", at)


def test_the_line_being_sung_rises_out_of_the_small_player(open_page):
    pg = open_page(0, APP + HELD)
    pg.route("**/api/lyrics?**", lambda r: r.fulfill(json={"lyrics": LRC, "source": "tag", "synced": True, "words": False}))
    play(pg)
    assert sings(pg, 5) == "First words"
    pill, strip = pg.evaluate(BOX, ".now-playing"), pg.evaluate(BOX, ".np-sing")
    assert (strip[0], strip[2]) == (pill[0], pill[2]) and pill[1] - 40 < strip[1] < pill[1] - 30 and strip[3] > pill[1]  # its own top, no gap
    assert sings(pg, 21).startswith("A much longer")
    assert sings(pg, 41) == "• • •"
    assert sings(pg, 200) is None
    assert sings(pg, 51) == "The last words"
    # It's part of the player: a tap opens the lyrics. Switched off, it's gone.
    pg.locator(".np-sing").click(position={"x": 100, "y": 14})
    pg.locator("#player-dialog.lyrics-mode .ps-line").first.wait_for()
    pg.evaluate("document.querySelector('#player-dialog').close()")
    pg.evaluate("async () => (await mod('shown')).setShows('player:pill', false)")
    assert sings(pg, 6) is None


def test_reopened_small_player_lyrics_stay_in_time(open_page):
    """Swiping the player away and back keeps the strip's long-line glide where the song is, not restarting it."""
    long_line = "[00:00.00]A much longer line that will not fit above a small player on any phone at all\n[00:20.00]Next line"
    pg = open_page(0, APP + HELD)
    pg.route("**/api/lyrics?**", lambda r: r.fulfill(json={"lyrics": long_line, "source": "tag", "synced": True, "words": False}))
    play(pg)
    pg.evaluate("window.at = 5")
    pg.evaluate("""async () => (await mod('player')).player.audio.dispatchEvent(new Event('timeupdate'))""")
    pg.wait_for_timeout(200)

    def long_line_phase():
        return pg.evaluate("""() => {
          const line = document.querySelector('.np-sing-line.np-sing-long');
          if (!line) return null;
          const a = line.getAnimations().find((x) => (x.effect.getTiming().duration || 0) > 500);
          return a ? { text: line.textContent, ratio: a.currentTime / a.effect.getTiming().duration } : null;
        }""")

    before = long_line_phase()
    assert before and before["text"].startswith("A much longer"), before
    pg.evaluate(SWIPE, [".now-playing", 700, 90])
    pg.wait_for_function("() => document.querySelector('.now-playing').hidden")
    pg.wait_for_timeout(400)
    pg.evaluate(SWIPE, ["#tabbar", 800, -60])
    pg.wait_for_function("() => !document.querySelector('.now-playing').hidden")
    pg.wait_for_timeout(300)
    if pg.evaluate("document.querySelector('.np-play').getAttribute('aria-label')") == "Play":
        pg.locator(".np-play").click()
    pg.evaluate("""async () => (await mod('player')).player.audio.dispatchEvent(new Event('timeupdate'))""")
    pg.wait_for_timeout(200)
    after = long_line_phase()
    assert after and after["text"].startswith("A much longer") and 0.3 < after["ratio"] < 0.7, after


@pytest.mark.parametrize("exact", [True, False])
def test_lyrics_found_for_the_small_player_are_shown_but_not_saved(open_page, exact):
    """LRCLIB is asked as a song plays; only a sure match is shown, and nothing is written until you open the lyrics."""
    pg = open_page(0, APP + HELD)
    asked, saved = [], []
    pg.route("**/api/lyrics?**", lambda r: r.fulfill(json={"lyrics": "", "source": None, "synced": False, "words": False}))
    pg.route("**/api/lyrics/lookup?**", lambda r: (asked.append(1), r.fulfill(json={"found": True, "result": {"synced": LRC, "plain": "", "exact": exact}})))
    pg.route("**/api/lyrics/save", lambda r: (saved.append(1), r.fulfill(json={"ok": True, "source": "tag", "saved": []})))
    pg.evaluate("async () => { localStorage.setItem('codetta-lyrics-found', 'auto'); (await mod('state')).state.status.lyrics_lookup = true; }")
    play(pg)
    assert sings(pg, 5) == ("First words" if exact else None)
    assert (len(asked), saved) == (1, [])
    pg.evaluate("document.querySelector('.np-info').click()")
    pg.locator("#player-dialog .ps-tabbtn[aria-label=Lyrics]").click()
    pg.wait_for_timeout(500)
    assert len(saved) == (1 if exact else 0)


def test_the_bar_forgets_the_page_you_came_from(open_page):
    pg = open_page(3, APP)
    pg.locator("#tab-yours").click()
    pg.locator(".look-hero").wait_for()
    pg.evaluate("document.querySelector('#browser').scrollTop = 600")
    pg.locator("#bar-title.shown").wait_for()
    pg.evaluate("document.querySelector('a[data-album]').click()")
    pg.locator(".yours-album-head h1").wait_for()
    pg.wait_for_timeout(1200)
    assert not pg.evaluate("document.querySelector('#bar-title').classList.contains('shown')")


def test_every_part_of_the_apps_home_is_the_same_kind_of_row(open_page):
    pg = open_page(3, APP)
    pg.locator("#tab-yours").click()
    pg.locator(".look-hero").wait_for()
    parts = pg.evaluate("[...document.querySelectorAll('#folders > [data-part]')].map((e) => e.dataset.part)")
    assert parts[0] == "quick" and "songs" not in parts
    assert pg.locator(".yours-quick-name").first.inner_text() == "Favourites"
    assert pg.evaluate("[...document.querySelectorAll('#folders .yours-sec')].every((s) => s.querySelector('.yours-shelf') && !s.querySelector('.view-toggle, .order-toggle'))")
    # Scrolled a little, the big title blurs away before it reaches the clock.
    edge = "getComputedStyle(document.querySelector('.look-edge-top')).opacity"
    assert pg.evaluate(edge) == "0"
    pg.evaluate("document.querySelector('#browser').scrollTop = 40")
    pg.locator("html.look-scrolled").wait_for()
    pg.wait_for_timeout(900)
    assert pg.evaluate(edge) == "1"


def test_the_small_player_swipes_away_in_the_app(open_page):
    pg = open_page(3, APP)
    play(pg)
    pg.wait_for_timeout(700)
    swipe = """(dy) => { const bar = document.querySelector('#now-playing');
      const go = (type, y) => { const e = new Event(type, { bubbles: true }); e.touches = e.changedTouches = [{ clientY: y }]; bar.querySelector('.np-info').dispatchEvent(e); };
      go('touchstart', 700); go('touchmove', 700 + dy); go('touchend', 700 + dy); }"""
    pg.evaluate(swipe, 20)
    pg.wait_for_timeout(500)
    assert not pg.evaluate("document.querySelector('#now-playing').hidden") # a small slip isn't a swipe
    pg.evaluate(swipe, 90)
    pg.wait_for_timeout(700)
    assert pg.evaluate("document.querySelector('#now-playing').hidden")


def test_the_apps_other_pages_share_homes_look(open_page):
    pg = open_page(3, APP)
    pg.evaluate("location.hash = '#yours/artists'")
    pg.reload()  # an address of its own: it used to be taken for a folder
    pg.locator("html.look-page #folder-head h1", has_text="Artists").wait_for()
    assert pg.locator(".topbar .crumb-back").is_visible() and not pg.locator(".topbar .brand").is_visible()
    pg.wait_for_timeout(600)  # the page is drawn once more as the library answers
    head, bar = pg.locator("#folder-head h1").bounding_box(), pg.locator(".topbar").bounding_box()
    assert head["y"] >= bar["y"] + bar["height"] - 8  # the page starts under the bar that floats over it


def test_search_stays_when_the_keyboard_goes(open_page):
    pg = open_page(0, APP)
    pg.evaluate("""async () => { const { rememberSearch } = await mod('suggest');
      for (const q of ['one song', 'two songs', 'three songs']) rememberSearch({ kind: 'text', q }); }""")
    pg.locator("#tab-search").click()
    rows = pg.locator(".sg-recent")
    rows.first.wait_for()
    assert rows.count() == 3
    # An iPhone takes the keyboard away with the tap on ×.
    pg.evaluate("() => { const x = document.querySelector('.sg-forget'); document.activeElement.blur(); x.click(); }")
    pg.wait_for_timeout(700)
    assert rows.count() == 2 and pg.locator("#search-wrap.active").count() == 1 and pg.locator("#bang-suggest").is_visible()
    # Dragging the list puts the keyboard away, and nothing else.
    pg.locator("#filter").click()
    assert pg.evaluate("document.activeElement.id") == "filter"
    pg.evaluate(SWIPE, ["#bang-suggest", 500, -120])
    pg.wait_for_timeout(700)
    assert pg.evaluate("document.activeElement.id") != "filter" and rows.count() == 2 and rows.first.is_visible()
    # Something typed: what it found stays too.
    pg.locator("#filter").fill("song")
    pg.locator("#bang-suggest.live .sg-row").first.wait_for()
    pg.evaluate("document.activeElement.blur()")
    pg.wait_for_timeout(500)
    assert pg.locator("#bang-suggest.live .sg-row").first.is_visible()
    # Going to another page leaves it, words and all.
    pg.evaluate("location.hash = '#yours/albums'")
    pg.locator("#bang-suggest").wait_for(state="hidden")
    assert pg.locator("#filter").input_value() == ""
    pg.locator("#tab-yours").click()
    pg.wait_for_timeout(500)
    pg.locator("#tab-search").click()
    rows.first.wait_for()
    # Cancel closes it, and so does the tab you were on.
    pg.locator("#search-cancel").click()
    pg.locator("#bang-suggest").wait_for(state="hidden")
    assert pg.locator("#search-wrap.active").count() == 0
    pg.locator("#tab-search").click()
    rows.first.wait_for()
    pg.evaluate("document.activeElement.blur()")
    pg.locator("#tab-yours").click()
    pg.locator("#bang-suggest").wait_for(state="hidden")
    assert pg.locator("#search-wrap.active").count() == 0


def test_search_in_the_app_keeps_what_it_found(open_page):
    pg = open_page(3, APP)
    pg.locator("#tab-search").click()
    pg.locator("#bang-suggest").wait_for()
    pg.keyboard.type("so", delay=40)
    pg.locator("#bang-suggest.live .sg-row, #bang-suggest.live .sg-top").first.wait_for()
    pg.wait_for_timeout(900)  # closing the ideas used to hide the results that took their place
    assert pg.locator("#bang-suggest").is_visible()
    assert not pg.locator(".topbar .lib-toggle").is_visible()
    pg.locator("#search-cancel").click()
    pg.wait_for_timeout(600)
    assert not pg.locator("#bang-suggest").is_visible() and pg.locator(".topbar .lib-toggle").is_visible()


def test_an_albums_tags_sit_under_its_badge_and_its_stars_in_the_menu(open_page):
    pg = open_page(3, APP)
    pg.locator("#tab-yours").click()
    pg.locator(".look-hero").wait_for()
    def with_cover(route):  # the test's songs have none
        r = route.fetch()
        d = r.json()
        d["album"]["cover"] = {"path": d["tracks"][0]["path"], "hash": ""}
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/api/yours" in u and "view=album&" in u, with_cover)
    pg.evaluate("[...document.querySelectorAll('#folders a[href*=\"/album/\"]')][0].click()")
    head = pg.locator("html.look-album .yours-album-text")
    head.wait_for()
    assert not pg.locator("#browser .rate").count()  # not on the page any more
    pg.locator(".yours-album-actions .tool-more").click()
    stars = pg.locator(".tools-menu .rate-star")
    stars.first.wait_for()
    assert stars.count() == 5
    pg.keyboard.press("Escape")
    shown = "([what, on]) => import(new URL('js/shown.js', document.querySelector('script[type=module]').src).href).then((m) => m.setShows(what, on))"
    for what, where in (("facts", ".album-line"), ("shuffle", ".look-shuffle"), ("edit", ".look-edit"), ("heart", "h1 .heart-btn")):
        assert head.locator(where).is_visible(), what
        pg.evaluate(shown, [f"album:{what}", False])
        head.locator(where).wait_for(state="hidden")
    # The cover: from edge to edge, or in the middle with round corners.
    cover = "(() => { const e = document.querySelector('.yours-album-cover'), r = e.getBoundingClientRect(); return [r.left, r.right, parseFloat(getComputedStyle(e).borderRadius)]; })()"
    assert pg.evaluate(cover)[:2] == [0, 390]
    pg.evaluate("import(new URL('js/shown.js', document.querySelector('script[type=module]').src).href).then((m) => m.setAlbumCover('center'))")
    pg.locator("html.look-center").wait_for()
    left, right, corner = pg.evaluate(cover)
    assert left > 40 and abs(left + right - 390) < 1 and corner >= 10


@pytest.mark.parametrize("width", [1100, 1440])
def test_the_menus_stars_and_the_holiday_lights_line_up(open_page, width):
    """The stars in an album's ⋯ menu fill its width, in line with the icons under them, and the holiday
    lights go along the whole bar at the top, not only the search in it."""
    pg = desk(open_page, width)
    pg.evaluate("() => { document.documentElement.dataset.festive = ''; location.hash = '#/' + encodeURI('" + ALBUM + "'); }")
    pg.locator(".yours-album-head, .track-row:not(.head)").first.wait_for()
    pg.evaluate("""async () => { const at = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/');
      const [tools, ratings] = await Promise.all([import(at + 'tools.js'), import(at + 'ratings.js')]);
      tools.openToolsMenu(document.getElementById('notif-btn'), [{ node: ratings.albumStars({ id: 'x' }, 3, null) }, '-',
        { icon: 'folder', label: 'Show in Library', run: () => {} }]); }""")
    pg.wait_for_timeout(600)
    if os.environ.get("CODETTA_SHOTS"):
        pg.screenshot(path=f"{os.environ['CODETTA_SHOTS']}/menu-{width}-{pg.context.browser.browser_type.name}.png")
    first, last, ico, menu = pg.evaluate("""() => ['.rate-star:first-child svg', '.rate-star:last-child svg', '.tools-item svg', null]
      .map((s) => { const r = (s ? document.querySelector('.tools-menu ' + s) : document.querySelector('.tools-menu')).getBoundingClientRect(); return [r.left, r.right]; })""")
    assert abs(first[0] - ico[0]) <= 1.5
    assert abs((menu[1] - last[1]) - (first[0] - menu[0])) <= 1.5  # as far from the right edge as from the left
    lights = pg.evaluate("""() => { const bar = document.querySelector('.topbar-actions'), s = getComputedStyle(bar, '::before');
      return { gap: bar.offsetWidth - parseFloat(s.width), search: getComputedStyle(document.querySelector('.search'), '::before').content }; }""")
    assert 0 <= lights["gap"] <= 60 and lights["search"] == "none"


def test_the_big_mix_can_be_switched_off(open_page):
    pg = open_page(3, APP)
    pg.locator("#tab-yours").click()
    pg.locator(".look-hero").wait_for()
    shown = "(on) => import(new URL('js/shown.js', document.querySelector('script[type=module]').src).href).then((m) => m.setShows('home:hero', on))"
    pg.evaluate(shown, False)
    pg.locator(".look-hero").wait_for(state="detached")
    assert pg.locator("html.look-parts.look-page").count() and pg.locator(".topbar .brand").is_visible() and pg.locator(".yours-shelf").count()
    pg.evaluate(shown, True)
    pg.locator("html.look-home .look-hero").wait_for()


def files_page(pg):
    """The album's folder in the Library, its songs with a cover inside (the test's have none)."""
    def with_covers(route):
        r = route.fetch()
        d = r.json()
        for t in d.get("tracks") or ([d] if "tags" in d else []):
            t["art"] = {"hash": "abc", "width": 3000, "height": 3000}
        route.fulfill(response=r, json=d)
    pg.route("**/api/art?*", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    pg.route(lambda u: "/api/browse" in u or "/api/track?" in u, with_covers)
    pg.reload()
    pg.locator("html.look-page .look-files h1").wait_for()


def test_the_apps_library_is_made_like_home(open_page):
    pg = open_page(3, APP)
    files_page(pg)
    assert "null" not in pg.locator("#folder-head").inner_text()
    # The tools share one row, inside the page.
    boxes = pg.evaluate("[...document.querySelectorAll('#folder-head .folder-actions > *')].filter((e) => e.offsetWidth).map((e) => e.getBoundingClientRect()).map((r) => [r.left, r.right, r.top])")
    assert boxes and all(a[1] <= b[0] and a[2] == b[2] for a, b in zip(boxes, boxes[1:])) and boxes[-1][1] <= 390
    pg.locator("#folder-head .tool-more").click()
    pg.get_by_role("menuitem", name="Presets").wait_for()
    pg.keyboard.press("Escape")
    # A folder's row has a picture and what's in it under its name.
    pg.evaluate("location.hash = '#' + encodeURIComponent(%s)" % json.dumps(ALBUM.split("/")[0]))
    row = pg.locator("#folders .look-row").first
    row.wait_for()
    pg.wait_for_timeout(1000)  # the page has slid in
    assert row.locator(".look-row-pic").count() == 1
    name, meta = row.locator(".folder-name").bounding_box(), row.locator(".folder-meta").bounding_box()
    assert meta["y"] >= name["y"] + name["height"] - 1


def test_the_librarys_album_tags_open_genres_and_are_yours_to_choose(open_page):
    """The row under an album's folder: genres to click, the tags you switched on, and a hand only when it scrolls."""
    pg = open_page(touch=False)
    pg.set_viewport_size({"width": 1440, "height": 900})
    facts = {"labels": ["Quiet Records"], "types": ["ep"], "edition": "", "version": "Demo tape", "country": ["XW", "GB"], "explicit": "explicit", "discs": 0,
             "media": "Digital Media", "date": "", "original": "", "more": {"language": ["eng"], "mood": ["Calm"]}}

    def with_facts(route):
        r = route.fetch()
        d = r.json()
        if d.get("tracks"):
            assert "facts" in d
            d["facts"] = facts
            for t in d["tracks"]:
                t["art"] = {"hash": "abc", "width": 3000, "height": 3000}
        route.fulfill(response=r, json=d)
    pg.route("**/api/art?*", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    pg.route(lambda u: "/api/browse" in u, with_facts)
    pg.reload()
    row = pg.locator("#folder-head .album-tags")
    row.wait_for()
    tags = row.locator(".album-tag")
    usual = ["Test", "EP", "Demo tape", "Explicit", "Digital Media", "Worldwide", "United Kingdom"]
    assert [t.replace("EExplicit", "Explicit") for t in tags.all_text_contents()] == usual
    cursor = "document.querySelector('#folder-head .album-tags').matches('.more-before, .more-after')"
    assert not pg.evaluate(cursor) and row.evaluate("(e) => getComputedStyle(e).cursor") != "grab"
    set_ = "async ([what, on]) => (await mod('shown')).setShows(what, on)"
    for what, on in (("tag:label", True), ("tag:language", True), ("tag:country", False), ("tag:genre", False)):
        pg.evaluate(set_, [what, on])
    assert [t for t in tags.all_text_contents() if "Explicit" not in t] == ["EP", "Demo tape", "Digital Media", "Quiet Records", "English"]
    pg.evaluate("async () => { const { ALBUM_TAGS, setShows } = await mod('shown'); for (const [id] of ALBUM_TAGS) setShows(`tag:${id}`, false); }")
    assert row.count() == 0  # none on: no empty row
    pg.evaluate("localStorage.removeItem('codetta-album-tags'); document.dispatchEvent(new CustomEvent('codetta:shown-changed'))")
    if os.environ.get("CODETTA_SHOTS"):
        pg.screenshot(path=f"{os.environ['CODETTA_SHOTS']}/tags-{pg.context.browser.browser_type.name}.png")
    row.locator("a", has_text="Test").click()
    pg.wait_for_function("() => location.hash.includes('genre')")
    # The switches themselves.
    pg.evaluate("async () => (await mod('settings')).openSettings('shown')")
    fold = pg.locator("#set-shown-tags")
    assert "9 of 23 on" in fold.locator("summary").inner_text()
    fold.locator("summary").click()
    if os.environ.get("CODETTA_SHOTS"):
        pg.wait_for_timeout(400)
        pg.screenshot(path=f"{os.environ['CODETTA_SHOTS']}/tagset-{pg.context.browser.browser_type.name}.png")
    fold.locator("label.set-row", has_text="Catalog number").click()
    assert "catalog" in pg.evaluate("localStorage.getItem('codetta-album-tags')") and "10 of 23 on" in fold.locator("summary").inner_text()


def test_a_click_on_the_players_line_leaves_no_box(open_page):
    pg = desk(open_page)
    pg.locator(".look-play").first.click()
    seek = pg.locator("#now-playing .np-seek")
    seek.wait_for()
    pg.wait_for_timeout(500)
    pg.keyboard.press("Shift")  # the keyboard was the last thing used
    b = seek.bounding_box()
    pg.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] - 3)
    pg.wait_for_timeout(200)
    assert pg.evaluate("!document.activeElement.matches('.np-seek')")
    seek.focus()
    assert seek.evaluate("(e) => getComputedStyle(e).outlineStyle") == "none"


def test_the_album_tools_light_up_under_the_mouse(open_page):
    pg = open_page(touch=False)
    pg.set_viewport_size({"width": 1440, "height": 900})
    files_page(pg)
    tool = pg.locator("#folder-head .folder-actions .tool-labelled:visible").first
    ink = pg.evaluate("(() => { const p = document.createElement('i'); p.style.color = 'var(--text)'; document.body.append(p); const c = getComputedStyle(p).color; p.remove(); return c; })()")
    look = "(e) => getComputedStyle(e).backgroundColor"
    assert tool.evaluate(look) != ink
    tool.hover()
    pg.wait_for_timeout(500)
    assert tool.evaluate(look) == ink
    # slskd's own button: its blue (a stand-in here, with no slskd to connect to).
    pg.evaluate("""() => { const b = document.createElement('button'); b.className = 'mb-find sk-find in-actions'; b.id = 'sk-try';
      b.innerHTML = '<span class="mb-find-inner">Find in slskd</span>'; document.querySelector('#folder-head .folder-actions').append(b); }""")
    pg.locator("#sk-try").hover()
    pg.wait_for_timeout(500)
    assert pg.locator("#sk-try").evaluate(look) == "rgb(31, 122, 224)"


def test_the_tag_editor_asks_for_a_small_cover(open_page):
    pg = open_page(3, APP)
    files_page(pg)
    asked = []
    pg.on("request", lambda r: asked.append(r.url) if "/api/art?" in r.url else None)
    pg.evaluate("p => mod('editor').then((m) => m.openEditor([p]))", f"{ALBUM}/01 Song 1.flac")
    pg.locator(".art-square img.loaded").wait_for()
    assert "size=600" in pg.locator(".art-square img").get_attribute("src") and all("size=" in u for u in asked)
    # Full size: the small one at once, then the picture in the file.
    pg.locator(".art-square").click()
    pg.locator(".cover-view-img:not([src*='size='])").wait_for()
    assert any("size=" not in u for u in asked)


def test_an_album_shows_its_download_coming_in(open_page):
    pg = open_page(3, APP)
    pg.evaluate("""() => mod('onphone').then((m) => mod('state').then(({ state }) => { const b = m.downloadButton(state.folder.tracks); b.id = 'get'; document.querySelector('#folder-head').append(b); }))""")
    get = pg.locator("#get")
    n = pg.evaluate("mod('state').then(({ state }) => state.folder.tracks.length)")
    tell = "(done) => mod('state').then(({ state }) => app.emit('stored', { songs: Object.fromEntries(state.folder.tracks.map((t, i) => [t.path, i < done ? 2 : 3])), all: false }))"
    line = lambda: float(get.evaluate("(e) => e.style.getPropertyValue('--got')"))  # noqa: E731
    pg.evaluate(tell, 0)
    assert "coming" in get.get_attribute("class") and line() == 0 and get.get_attribute("aria-label") == "Stop downloading"
    assert get.locator(".get-line").is_visible() and get.locator(".get-ring").is_visible()
    assert pg.locator(".track-row:not(.head) .phone-mark .spinner").count() == n
    pg.evaluate(tell, 2)
    assert abs(line() - 2 / n) < 0.01
    pg.evaluate(tell, n)
    assert "coming" not in get.get_attribute("class") and get.get_attribute("aria-label") == "Remove download"
    assert get.locator("svg .tick").count() == 1 and not get.locator(".get-line").is_visible()


LYRIC = "a whisper in the harbour song"


def _with_lyrics(pg):
    track = pg.evaluate("fetch('/api/search?q=Song%201').then((r) => r.json()).then((d) => d.tracks[0])")
    pg.route("**/api/search/lyrics*", lambda r: r.fulfill(json={"results": [{"track": track, "line": LYRIC}] * 5}))


@pytest.mark.parametrize("wide", [False, True])
def test_a_search_has_categories(open_page, wide):
    pg = desk(open_page) if wide else open_page(3, APP)
    _with_lyrics(pg)
    pg.evaluate("location.hash = '#?q=song'")
    cats = pg.locator(".search-cat")
    cats.first.wait_for()
    names = cats.locator("span:first-child").all_text_contents()
    assert names[0] == "Top results" and [n for n in names if n in ("Songs", "Lyrics")] == ["Songs", "Lyrics"]
    songs = pg.locator("#tracks .track-row:not(.head)")
    assert cats.first.get_attribute("aria-pressed") == "true" and songs.first.is_visible()
    assert pg.locator(".lyric-hit").count() == 3 and pg.locator(".lyric-hit mark").first.text_content() == "song"
    if SHOTS := os.environ.get("CODETTA_SHOTS"):
        pg.wait_for_timeout(500)
        pg.screenshot(path=f"{SHOTS}/search-{'wide' if wide else 'phone'}-{pg.context.browser.browser_type.name}.png")
    # "Show more" opens the category: all of it, and only it.
    pg.locator(".search-part", has=pg.locator(".lyric-hit")).locator(".link-btn").click()
    assert pg.locator(".search-cat[aria-pressed=true]").get_attribute("data-cat") == "lyrics"
    assert pg.locator(".lyric-hit").count() == 5 and not songs.first.is_visible()
    pg.locator('.search-cat[data-cat="songs"]').click()
    assert songs.first.is_visible() and pg.locator(".lyric-hit").count() == 0
    # Drawn again (a heart, a selection), and left and come back to, it's still on Songs; a new search starts at the top.
    pg.evaluate("location.hash = '#yours/albums'")
    pg.wait_for_function("() => !document.querySelector('#browser').dataset.cat")
    pg.evaluate("history.back()")
    pg.locator('.search-cat[data-cat="songs"][aria-pressed=true]').wait_for()
    pg.evaluate("location.hash = '#?q=harbour'")
    pg.locator('.search-cat[data-cat="top"][aria-pressed=true]').wait_for()
    assert "Harbour" in pg.locator(".search-best").inner_text()
    # Nothing is wider than the screen.
    assert pg.evaluate("document.querySelector('#browser').scrollWidth <= document.querySelector('#browser').clientWidth")


def test_lyrics_are_found_while_typing(open_page):
    pg = open_page(3, APP)
    _with_lyrics(pg)
    pg.locator("#tab-search").click()
    pg.locator("#filter").fill("whisper")
    hit = pg.locator("#bang-suggest .lyric-hit")
    hit.first.wait_for()
    assert hit.count() == 3 and pg.locator("#bang-suggest .sg-none").count() == 0
    hit.first.click()
    pg.locator("#bang-suggest").wait_for(state="hidden")
    pg.wait_for_function("async () => !!(await mod('player')).player.track")


def test_coming_back_to_the_app_draws_the_page_afresh(open_page):
    """It could come back with the page black: it's drawn again, and stays where it was scrolled to."""
    pg = open_page(3, APP)
    pg.evaluate("""() => { const b = document.querySelector('#browser'); b.scrollTop = 200; window.was = b.scrollTop; window.drawn = [];
      new MutationObserver((m) => drawn.push(m.length)).observe(b, { attributeFilter: ['style'] });
      window.show = (on) => { Object.defineProperty(document, 'hidden', { value: !on, configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }; show(false); }""")
    pg.wait_for_timeout(100)
    assert pg.evaluate("[was > 0, drawn.length]") == [True, 0]
    pg.evaluate("show(true)")
    pg.wait_for_timeout(100)
    assert pg.evaluate("drawn.length") == 1
    assert pg.evaluate("document.querySelector('#browser').scrollTop === was")
    assert pg.locator("#browser .track-row:not(.head)").nth(5).is_visible()


@pytest.mark.parametrize("how", ["away", "stuck"])
def test_a_slide_that_never_ends_is_cut_short(open_page, how):
    pg = open_page(3, APP)
    pg.evaluate("""() => { document.startViewTransition = (draw) => { draw(); let end; const finished = new Promise((r) => { end = r; });
      return { finished, skipTransition() { window.cut = (window.cut || 0) + 1; end(); } }; }; location.hash = '#/Northern%20Lights'; }""")
    pg.locator("html.vt-nav").wait_for(state="attached")
    if how == "away":
        pg.evaluate("Object.defineProperty(document, 'hidden', { value: true, configurable: true }); document.dispatchEvent(new Event('visibilitychange'))")
    pg.wait_for_function("() => window.cut === 1 && !document.documentElement.classList.contains('vt-nav')")


@pytest.mark.parametrize("version", [0, 3])
def test_a_song_the_browser_cant_play_comes_as_flac(open_page, version):
    pg = open_page(version)
    got = pg.evaluate("""async () => { const p = await mod('player'); const { state } = await mod('state');
      const song = (format, codec = null) => ({ path: `A/x.${format}`, format, codec, tags: {} });
      const dsf = song('dsf'), out = {};
      out.on = [p.canPlay(dsf), p.streamUrl(dsf), p.streamUrl(song('mp3')), p.streamUrl({ path: 'A/y.dsf' }), p.canPlay(song('speex')), p.canPlay(song('wma', 'Windows Media Audio 9 Lossless'))];
      const was = state.status; state.status = { ...was, converts: false }; out.off = p.canPlay(dsf); state.status = was;
      return out; }""")
    assert got == {"on": [True, "/api/stream?path=A%2Fx.dsf&as=flac", "/api/stream?path=A%2Fx.mp3", "/api/stream?path=A%2Fy.dsf&as=flac", False, False], "off": False}


def test_bit_perfect_plays_the_original_and_locks_the_volume(open_page):
    pg = open_page(0, "try { localStorage.setItem('codetta-bit-perfect', '1'); localStorage.setItem('codetta-volume', '40') } catch {}")
    play(pg)
    assert any("original=1" in u for u in pg.streams) and not any("as=flac" in u for u in pg.streams)
    got = pg.evaluate("""async () => { const p = await mod('player'); const vol = () => document.querySelector('.np-vol');
      const fmt = document.querySelector('.np-fmt').textContent;
      const on = { volume: p.player.audio.volume, disabled: vol().disabled, value: vol().value, fmt };
      p.setBitPerfect(false);
      const off = { volume: p.player.audio.volume, disabled: vol().disabled, value: vol().value };
      p.setBitPerfect(true);
      return { on, off }; }""")
    assert got["on"]["volume"] == 1 and got["on"]["disabled"] and got["on"]["value"] == "100"
    assert "Bit-perfect" in got["on"]["fmt"] and "FLAC" in got["on"]["fmt"] and "kHz" in got["on"]["fmt"] and "-bit" in got["on"]["fmt"]
    assert got["off"]["volume"] == pytest.approx(0.4) and not got["off"]["disabled"] and got["off"]["value"] == "40"


def test_bit_perfect_wont_convert_songs(open_page):
    pg = open_page(0, "try { localStorage.setItem('codetta-bit-perfect', '1') } catch {}")
    got = pg.evaluate("""async () => { const p = await mod('player'); const { state } = await mod('state');
      const was = state.status; state.status = { ...was, converts: true };
      const dsf = { path: 'A/x.dsf', format: 'dsf', tags: {} };
      const can = p.canPlay(dsf), url = p.streamUrl({ path: 'A/x.flac', format: 'flac', tags: {} });
      await p.playAll([dsf]);
      const toasts = [...document.querySelectorAll('.toast')].map((e) => e.textContent);
      const real = state.folder.tracks[0];
      await p.playAll([real, dsf]);
      const queued = p.player.queue.map((x) => x.path);
      state.status = was;
      return { can, url, toasts, queued, real: real.path }; }""")
    assert got["can"] is False
    assert got["url"] == "/api/stream?path=A%2Fx.flac&original=1"
    assert any("Bit-perfect is on" in t and "won't be converted" in t for t in got["toasts"])
    assert got["queued"] == [got["real"]]


def test_bit_perfect_switch_in_settings(open_page):
    pg = open_page(0)
    pg.evaluate("async () => (await mod('settings')).openSettings('listening')")
    row = pg.locator("#set-listening .switch-row", has_text="Bit-perfect audio")
    row.wait_for()
    sw = row.locator("input[type=checkbox]")
    assert not sw.is_checked()
    sw.click()
    pg.wait_for_function("() => localStorage.getItem('codetta-bit-perfect') === '1'")
    row = pg.locator("#set-listening .switch-row", has_text="Bit-perfect audio")
    assert row.locator("input[type=checkbox]").is_checked()


def test_bit_perfect_turns_iphone_levelling_off(open_page):
    pg = open_page(3, "try { localStorage.setItem('codetta-bit-perfect', '1'); localStorage.setItem('codetta-levelling', '1') } catch {}")
    got = pg.evaluate("""async () => { const p = await mod('player');
      const last = () => app.calls.filter((c) => c[0] === 'setLevelling').at(-1)?.[1];
      const on = last();
      p.setBitPerfect(false); const off = last();
      p.setBitPerfect(true); const back = last();
      return { on, off, back }; }""")
    assert got == {"on": False, "off": True, "back": False}


def test_bit_perfect_sleep_timer_does_not_fade(open_page):
    pg = open_page(0, "try { localStorage.setItem('codetta-bit-perfect', '1'); localStorage.setItem('codetta-volume', '40') } catch {}")
    play(pg)
    got = pg.evaluate("""async () => { const p = await mod('player'); const real = Date.now, a = p.player.audio;
      a.loop = true; await a.play().catch(() => {}); const playing = !a.paused;
      p.setSleepTimer(15); Date.now = () => real() + 15 * 60_000 - 5000;
      await new Promise((done) => setTimeout(done, 1100));
      const volume = a.volume;
      Date.now = real; p.setSleepTimer(0); return { playing, volume }; }""")
    assert got["playing"] and got["volume"] == 1


# What covers the page, if anything does: the search screen's sheet, in the top bar.
COVERED = "getComputedStyle(document.querySelector('.topbar'), '::before').content !== 'none'"


@pytest.mark.parametrize("leave", ["home", "library", "cancel", "result", "back", "typing"])
def test_leaving_search_never_leaves_its_sheet_over_the_page(open_page, leave):
    """Searching and then going Home showed the bars with nothing between them."""
    pg = open_page(3, APP)
    pg.locator("#tab-yours").click()
    pg.locator("html.at-home").wait_for(state="attached")
    pg.locator("#tab-search").click()
    pg.locator("#filter").press_sequentially("Song", delay=30)
    if leave != "typing":  # "typing": gone while the answer is still on its way
        pg.locator("#bang-suggest .sg-row, #bang-suggest .sg-top").first.wait_for()
    if leave == "cancel":
        pg.locator("#search-cancel").click()
    elif leave == "result":
        pg.locator("#filter").press("Enter")
        pg.locator(".search-cat").first.wait_for()
        pg.locator("#tab-yours").click()
    elif leave == "back":
        pg.evaluate("document.activeElement.blur(); history.back()")  # the keyboard put away first
    else:
        pg.locator("#tab-library" if leave == "library" else "#tab-yours").click()
    pg.wait_for_timeout(1500)
    assert not pg.evaluate("document.querySelector('#search-wrap').classList.contains('active')")
    assert pg.evaluate("document.querySelector('#bang-suggest').hidden")
    assert not pg.evaluate(COVERED)




