"""The player bar against everything else on screen, in real browsers (#21).

Fixed bars, menus and panels pile up at the bottom of the window: the player, the selection bar,
the phone's tab bar, right-click and ⋯ menus, the editor. A CSS rule meant for one layout can win
in another (that's how #21 happened), and nothing but a browser can tell. So this opens an album,
plays a song, and checks at phone, tablet and desktop sizes, in Chromium, WebKit (every iPhone
browser) and Firefox, that each of them can be seen and clicked: nothing covers anything else,
and the desktop player sits flush with the bottom of the window.

They take a few minutes, so they run in CI (their own job) or with ``CODETTA_LAYOUT_TESTS=1``, and
need Playwright and its browsers (``pip install playwright && playwright install chromium webkit
firefox``). ``LAYOUT_SHOTS=<folder>`` also saves a screenshot of each layout with songs selected.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import socket
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest

if not (os.environ.get("CI") or os.environ.get("CODETTA_LAYOUT_TESTS")):
    pytest.skip("browser layout tests: CI runs them, or set CODETTA_LAYOUT_TESTS=1", allow_module_level=True)
sync_api = pytest.importorskip("playwright.sync_api")

from codetta.core.engine import MetadataEngine  # noqa: E402
from tests.conftest import FIXTURES_DIR  # noqa: E402

ALBUM = "Northern Lights/Quiet Harbour (2019)"
SONGS = 14  # more than fit on a phone, so the list scrolls under the player

LAYOUTS = {
    # name: (viewport, touch, the Home Screen app's listening layout)
    "phone": ({"width": 390, "height": 844}, True, False),
    "phone-app": ({"width": 390, "height": 844}, True, True),
    "tablet": ({"width": 820, "height": 1180}, True, False),
    "desktop-small": ({"width": 1100, "height": 700}, False, False),
    "desktop": ({"width": 1440, "height": 900}, False, False),
}
DESK = {"desktop-small", "desktop"}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import uvicorn

    from codetta.web.app import Settings, create_app

    root = tmp_path_factory.mktemp("layout")
    album = root / "music" / ALBUM
    album.mkdir(parents=True)
    engine = MetadataEngine()
    for n in range(1, SONGS + 1):
        dest = album / f"{n:02d} Song {n}.flac"
        shutil.copy2(FIXTURES_DIR / "sample.flac", dest)
        engine.update_tags(dest, {"title": f"Song {n}", "tracknumber": str(n), "artist": "Northern Lights",
                                  "albumartist": "Northern Lights", "album": "Quiet Harbour", "date": "2019"})
    for n in range(45):  # enough artists at the top for the A–Z scrubber
        artist = root / "music" / f"{'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[n % 26]}rtist {n:02d}"
        artist.mkdir()
        shutil.copy2(FIXTURES_DIR / "sample.flac", artist / "01.flac")
    app = create_app(Settings(music_dir=root / "music", config_dir=root / "config", auth=False))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    end = time.time() + 20
    while not srv.started:
        assert time.time() < end, "the test server didn't start"
        time.sleep(0.05)
    app.state.health_watch_stop()  # its notification would pop up over whatever is being looked at
    url = f"http://127.0.0.1:{port}"
    # First-run setup done, as on any library in use: its screens would cover everything here.
    import json
    import urllib.request

    from codetta.core.onboarding import STEPS

    def send(method, path, body):
        req = urllib.request.Request(url + path, data=json.dumps(body).encode(), method=method,
                                     headers={"Content-Type": "application/json", "Origin": url})
        urllib.request.urlopen(req, timeout=10).read()
    send("PUT", "/api/connections", {"enabled": {"musicbrainz": False}})
    for step in STEPS:
        send("POST", f"/api/onboarding/{step}", {})
    yield url
    srv.should_exit = True
    thread.join(10)


@pytest.fixture(scope="module", params=["chromium", "webkit", "firefox"])
def browser(request):
    with sync_api.sync_playwright() as p:
        try:
            b = getattr(p, request.param).launch()
        except Exception as exc:  # that browser isn't installed here
            pytest.skip(f"{request.param} isn't available: {str(exc).splitlines()[0]}")
        yield b
        b.close()


def settle(pg, waiting):
    """Until everything the page asked for has been answered, and nothing new for half a second.
    Counted here, not with "networkidle": WebKit now and then never reports the page itself as finished,
    though it is (its scripts, which wait for all of it, have drawn the songs)."""
    quiet, end = 0, time.time() + 20
    while quiet < 5:
        left = [url for r, url in waiting.items() if not r.is_navigation_request()]
        quiet = 0 if left else quiet + 1
        if time.time() > end:
            pytest.fail(f"the page never settled; still waiting for {left}")
        pg.wait_for_timeout(100)


def _open_layout_page(browser, server, name, *, lang=None, locale=None, design="classic"):
    viewport, touch, app_mode = LAYOUTS[name]
    context_args = {"viewport": viewport, "has_touch": touch}
    if locale:
        context_args["locale"] = locale
    ctx = browser.new_context(**context_args)
    from codetta import __version__  # What's new already seen: it would open over everything
    setup = f"try {{ localStorage.setItem('codetta-seen-version', '{__version__}'); "
    setup += "localStorage.setItem('codetta-design', 'classic');" if design == "classic" else "localStorage.removeItem('codetta-design');"
    ctx.add_init_script(setup + " } catch {}")
    if lang:
        ctx.add_init_script(f"try {{ if (!localStorage.getItem('codetta-lang')) localStorage.setItem('codetta-lang', '{lang}') }} catch {{}}")
    if app_mode:
        ctx.add_init_script("try { localStorage.setItem('codetta-layout', 'app') } catch {}")
    # Where things sit, not how they slide: pages switch at once here (no view transitions, whose overlay
    # takes taps for the 340 ms of a slide). test_screens_slide_in_and_back_on_a_phone covers the slide.
    ctx.add_init_script("delete Document.prototype.startViewTransition")
    if browser.browser_type.name == "firefox":
        # Firefox can't play without a sound device (servers and CI have none), and the player
        # closes on that error. What's on screen is the point here, not the sound.
        ctx.add_init_script("""
          addEventListener("error", (e) => { if (e.target instanceof HTMLMediaElement) e.stopImmediatePropagation(); }, true);
          // Playing as far as the page can tell: "paused" says so too (the page checks it).
          const pause = HTMLMediaElement.prototype.pause;
          Object.defineProperty(HTMLMediaElement.prototype, "paused", { configurable: true, get() { return !this.__playing; } });
          HTMLMediaElement.prototype.play = function () { this.__playing = true; this.dispatchEvent(new Event("play")); this.dispatchEvent(new Event("playing")); return Promise.resolve(); };
          HTMLMediaElement.prototype.pause = function () { const was = this.__playing; this.__playing = false; pause.call(this); if (was) this.dispatchEvent(new Event("pause")); };
        """)
    ctx.set_default_timeout(8000)
    # Settings follow the account (js/prefsync.js); the tests share one server, so each page starts
    # with none, and what one test chooses never carries into the next.
    ctx.route("**/api/account/prefs", lambda route: route.fulfill(json={"prefs": {}}))
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    waiting = {}  # requests with no answer yet: named if the page never settles
    pg.on("request", lambda r: waiting.setdefault(r, r.url))
    pg.on("requestfinished", lambda r: waiting.pop(r, None))
    pg.on("requestfailed", lambda r: waiting.pop(r, None))
    trouble = []  # requests that failed, and what the browser itself complained of
    pg.on("requestfailed", lambda r: trouble.append(f"{r.url}: {r.failure}"))
    pg.on("response", lambda r: trouble.append(f"{r.url}: {r.status}") if r.status >= 400 else None)
    pg.on("console", lambda m: trouble.append(m.text) if m.type == "error" else None)
    pg.goto(f"{server}/#/{ALBUM.replace(' ', '%20')}")
    try:
        pg.locator(".track-row:not(.head)").first.wait_for()
    except sync_api.Error as exc:  # say what it was doing, not only that it didn't
        raise AssertionError(f"The album never showed. Unanswered: {list(waiting.values())}. Page errors: {errors}. Trouble: {trouble}. On screen: {pg.locator('body').inner_text()[:600]!r}") from exc
    if lang:
        # The catalog loads after the page; wait until the language is on screen.
        pg.locator(f"html[lang='{lang}']").wait_for(state="attached")
        if lang == "ar":
            pg.locator("html[dir='rtl']").wait_for(state="attached")
    # First-run screens (welcome, what's new) aren't what this is about.
    pg.evaluate("document.querySelectorAll('dialog[open]').forEach((d) => d.close()); const w = document.getElementById('welcome'); if (w) w.hidden = true")
    # Play the first song, and let the bar finish arriving. The page settles first (its covers and
    # lookups loaded): the first page of a browser just started on a slow CI machine (WebKit, mostly)
    # can still be laying out the album when the click comes, and a click waits for a still button.
    pg.settle = lambda: settle(pg, waiting)
    pg.settle()
    pg.locator(".track-row:not(.head) .play-btn").first.click(timeout=20000)
    pg.locator(".now-playing:not([hidden])").wait_for()
    pg.wait_for_timeout(900)
    pg.layout = name
    return ctx, pg, errors


@pytest.fixture(params=list(LAYOUTS))
def page(request, browser, server):
    ctx, pg, errors = _open_layout_page(browser, server, request.param)
    yield pg
    assert not errors, errors
    ctx.close()


@pytest.fixture
def rtl_page(request, browser, server):
    """The same album page in Arabic, with the layout direction right to left."""
    ctx, pg, errors = _open_layout_page(browser, server, request.param, lang="ar")
    yield pg
    assert not errors, errors
    ctx.close()


@pytest.fixture
def rtl_locale_page(request, browser, server):
    """Arabic picked from the browser's own language, with nothing saved in localStorage."""
    ctx, pg, errors = _open_layout_page(browser, server, request.param, locale="ar")
    yield pg
    assert not errors, errors
    ctx.close()


@pytest.fixture
def rtl_look_page(request, browser, server):
    """Arabic with the new design: big mix, glass bars, sidebar on a tablet or computer."""
    ctx, pg, errors = _open_layout_page(browser, server, request.param, lang="ar", design="new")
    yield pg
    assert not errors, errors
    ctx.close()


@pytest.fixture
def look_page(request, browser, server):
    """The new design in English (testing the redesign itself)."""
    ctx, pg, errors = _open_layout_page(browser, server, request.param, design="new")
    yield pg
    assert not errors, errors
    ctx.close()


# Is the element reachable by a tap (its own bar, menu or row, not something on top)? Samples its middle, both ends and
# just above and below the middle. Returns what covers it instead, or "" when nothing does.
COVERED = """(el) => {
  // A hit on its own bar, menu or row counts (a round button's corners are the bar around it).
  const own = el.closest(".now-playing, .selection-bar, .ctx-menu, .tools-menu, .tabbar, .track-row, .editor") || el;
  const r = el.getBoundingClientRect();
  if (!r.width || !r.height) return "it has no size";
  // The middle, both ends (inside a pill's round ends) and a little above and below the middle.
  const mx = r.left + r.width / 2, my = r.top + r.height / 2, end = Math.min(r.height / 2, r.width / 2);
  const pts = [[mx, my], [r.left + end, my], [r.right - end, my], [mx, r.top + r.height * 0.2], [mx, r.bottom - r.height * 0.2]];
  for (const [x, y] of pts) {
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return `it's outside the window at ${x},${y}`;
    const hit = document.elementFromPoint(x, y);
    if (hit && !own.contains(hit)) {
      const who = hit.closest("[class]") || hit;
      return `${who.tagName.toLowerCase()}.${String(who.className).split(" ").join(".")} covers it at ${Math.round(x)},${Math.round(y)}`;
    }
  }
  return "";
}"""


def covered(locator) -> str:
    return locator.evaluate(COVERED)


def rect(locator) -> dict:
    """Where it is once it has stopped moving: on a slow machine a sheet can still be sliding in after any
    fixed wait. (One that never stops, like a spinner, isn't waited for, and nothing longer than 5 s.)"""
    return locator.evaluate("""async (el) => {
      const moving = [];
      for (let e = el; e; e = e.parentElement)
        moving.push(...e.getAnimations().filter((a) => a.playState !== "paused" && a.effect?.getComputedTiming().endTime < Infinity));
      await Promise.race([Promise.allSettled(moving.map((a) => a.finished)), new Promise((ok) => setTimeout(ok, 5000))]);
      const r = el.getBoundingClientRect();
      return {top: r.top, bottom: r.bottom, left: r.left, right: r.right, h: innerHeight};
    }""")


def overlap(a: dict, b: dict) -> bool:
    return a["top"] < b["bottom"] and b["top"] < a["bottom"] and a["left"] < b["right"] and b["left"] < a["right"]


def center_x(locator) -> float:
    box = locator.bounding_box()
    assert box, "it has no box on screen"
    return box["x"] + box["width"] / 2


def assert_inside_window(locator, pg, margin: float = 0.5) -> None:
    r = rect(locator)
    w = pg.viewport_size["width"]
    assert r["left"] >= -margin and r["right"] <= w + margin, r


def assert_no_horizontal_overflow(pg, where: str = "") -> None:
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), where
    assert pg.locator("#browser").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1"), where


def open_settings_section(pg, section=None):
    pg.evaluate("""async (section) => {
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js');
      await (await import(src)).openSettings(section);
    }""", section)
    pg.locator("#settings-dialog[open]").wait_for()


def player(pg):
    return pg.locator(".now-playing")


def check_player(pg):
    """The player is whole, on screen, and (on the desktop layout) flush with the bottom."""
    assert covered(player(pg).locator(".np-play")) == "", "the play button"
    r = rect(player(pg))
    assert r["top"] >= 0 and r["bottom"] <= r["h"] + 0.5, r
    if pg.layout in DESK:
        assert abs(r["bottom"] - r["h"]) < 1, f"a gap under the desktop player: {r}"


def select_a_song(pg):
    # A tap on its round box (phones hide the box until you start selecting: click it from the page).
    pg.locator(".track-row:not(.head)").nth(1).locator("input[type=checkbox]").evaluate("(el) => el.click()")
    pg.locator(".selection-bar:not([hidden])").wait_for()
    pg.wait_for_timeout(600)


def test_the_player_sits_in_the_window(page):
    check_player(page)
    if page.layout == "phone-app":
        tabbar = page.locator(".tabbar")
        assert covered(tabbar) == "" and not overlap(rect(tabbar), rect(player(page)))


def test_the_selection_bar_and_the_player_both_stay_usable(page):
    select_a_song(page)
    check_player(page)
    bar = page.locator(".selection-bar")
    if os.environ.get("LAYOUT_SHOTS"):  # a folder: see what it looked like
        page.screenshot(path=f"{os.environ['LAYOUT_SHOTS']}/selection-{page.layout}.png")
    assert not overlap(rect(bar), rect(player(page))), (rect(bar), rect(player(page)))
    for button in bar.locator("button:visible").all():
        assert covered(button) == "", button.inner_text()


def test_a_right_click_menu_opens_over_the_player(page):
    last = page.locator(".track-row:not(.head)").last
    last.scroll_into_view_if_needed()
    last.click(button="right")
    menu = page.locator(".ctx-menu:visible")
    menu.wait_for()
    for item in menu.locator("[role=menuitem]:visible, button:visible").all():
        assert covered(item) == "", item.inner_text()


def test_two_quick_taps_dont_zoom_the_page(page):
    """Only pinching does; and what you drag by a handle still keeps the page still."""
    assert page.evaluate("getComputedStyle(document.documentElement).touchAction") == "manipulation"
    assert page.evaluate("""() => { const g = document.body.appendChild(Object.assign(document.createElement("button"), { className: "reorder-grip" }));
      const is = getComputedStyle(g).touchAction; g.remove(); return is; }""") == "none"


def test_the_last_song_scrolls_clear_of_the_player(page):
    select_a_song(page)  # the most in the way it gets: player and selection bar
    last = page.locator(".track-row:not(.head)").last
    # Scroll every scrolling box to its very end, then the last song must be reachable.
    last.evaluate("""(el) => {
      for (let e = el; e; e = e.parentElement) e.scrollTop = e.scrollHeight;
      document.scrollingElement.scrollTop = document.scrollingElement.scrollHeight;
    }""")
    page.wait_for_timeout(300)
    assert covered(last.locator(".main-text")) == ""


def test_the_editor_and_the_player_share_the_screen(page):
    if page.layout.startswith("phone"):
        pytest.skip("on a phone the editor is a full sheet over everything")
    page.locator(".track-row:not(.head)").nth(2).locator(".main-text").click()
    editor = page.locator(".editor:not([hidden])")
    editor.wait_for()
    page.wait_for_timeout(500)
    save = editor.locator("button:visible", has_text="Save").last
    assert covered(save) == ""
    check_player(page)
    assert not overlap(rect(editor), rect(player(page))) or page.layout not in DESK, (rect(editor), rect(player(page)))


@pytest.mark.parametrize("order", ["press-first", "contextmenu-first", "closed-first"])
def test_a_long_press_menu_takes_the_next_tap(page, order):
    """A long press opens the song's menu, and the next tap runs what it lands on (AliRazaM, #18).

    Firefox on Android sends its own contextmenu around the same moment as our long-press timer,
    in either order, and sends no click when the finger lifts. Neither may leave the menu closing
    under the next tap, or that tap swallowed."""
    if not page.layout.startswith("phone") and page.layout != "tablet":
        pytest.skip("long presses are for touch screens")
    row = page.locator(".track-row:not(.head)").nth(3).locator(".main-text")
    box = row.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    press = """([x, y, type]) => {
      const el = document.elementFromPoint(x, y);
      const init = {bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, pointerId: 7, pointerType: "touch", isPrimary: true, button: type === "contextmenu" ? 2 : 0};
      el.dispatchEvent(type === "contextmenu" ? new MouseEvent(type, init) : new PointerEvent(type, init));
    }"""
    page.evaluate(press, [x, y, "pointerdown"])
    if order == "contextmenu-first":
        page.wait_for_timeout(450)
        page.evaluate(press, [x, y, "contextmenu"])
        page.wait_for_timeout(250)
    else:
        page.wait_for_timeout(600)
        page.evaluate(press, [x, y, "contextmenu"])
    page.evaluate(press, [x, y, "pointerup"])  # and no click: Firefox sends none after a long press
    page.wait_for_timeout(1000)
    menu = page.locator(".ctx-menu:visible")
    assert menu.count() == 1
    if order == "closed-first":
        # Put away without a choice: the next tap on a song must still count.
        page.keyboard.press("Escape")
        assert menu.count() == 0
        btn = page.locator(".track-row:not(.head) .play-btn").nth(5)
        btn.evaluate("(el) => el.addEventListener('click', () => { el.dataset.reached = '1'; })")
        btn.tap()
        assert btn.get_attribute("data-reached") == "1", "the tap after the menu was swallowed"
        return
    menu.locator("[role=menuitem]", has_text="Select").tap()
    page.locator(".selection-bar:not([hidden])").wait_for(timeout=3000)


def test_the_cover_expands_into_the_sidebar_and_back(page):
    """Expand on the bar's cover shows it big at the foot of the sidebar, clear of the player; Collapse puts it back."""
    if page.layout not in DESK:
        pytest.skip("the sidebar is the desktop layout's")
    page.locator(".np-art").hover()
    page.locator(".np-expand").click()
    big = page.locator(".side-art.open .side-art-cover")
    big.wait_for()
    page.wait_for_timeout(400)
    assert covered(big) == ""
    assert not overlap(rect(big), rect(player(page))), (rect(big), rect(player(page)))
    check_player(page)
    page.locator(".side-art").hover()
    page.locator(".side-art-collapse").click()
    page.wait_for_function("!document.querySelector('.side-art.open')")
    page.wait_for_timeout(300)
    assert covered(page.locator(".np-art")) == ""


def test_make_a_mix_fits_the_screen_with_its_buttons_in_reach(page):
    """Make a mix is a sheet over everything (the whole screen on a phone): it fits the window, its
    choices scroll, and Save and the mix's length stay in reach at the foot, over the player."""
    page.goto(page.url.split("#")[0] + "#%02")
    card = page.locator(".make-mix").first
    card.wait_for()
    card.scroll_into_view_if_needed()
    card.click()
    save = page.locator("#mm-foot .btn.primary")
    save.wait_for()
    page.locator("#mm-dialog .mm-chip").first.wait_for()
    page.wait_for_timeout(600)
    sheet = rect(page.locator("#mm-dialog"))
    assert sheet["top"] >= -0.5 and sheet["bottom"] <= sheet["h"] + 0.5, sheet
    assert covered(save) == "", "Save"
    assert covered(page.locator("#mm-dialog .sheet-head .icon-btn")) == "", "the close button"
    body = page.locator("#mm-body")
    assert body.evaluate("(el) => el.scrollHeight > el.clientHeight"), "the choices scroll inside the sheet"
    body.evaluate("(el) => { el.scrollTop = el.scrollHeight; }")
    page.wait_for_timeout(200)
    assert covered(save) == "", "Save, scrolled to the end"
    page.keyboard.press("Escape")


def test_page_tools_do_every_song_or_the_ticked_ones(page):
    """The tools in a page's menu work on the songs that are ticked, or else all of them, however many: a
    big job goes in parts with its albums whole, says how far it is, and is one answer in the end."""
    page.goto(page.url.split("#")[0] + "#yours/songs")
    page.locator("#folder-head h1", has_text="Songs").wait_for()
    head = page.locator(".folder-actions button:visible", has_text="More").or_(page.locator(".folder-actions .tool-more:visible")).first

    def lead():
        head.click()
        page.locator(".tools-menu .tools-item", has_text="Fill a tag").click()
        text = page.locator("#filltag-body .mb-lead").inner_text()
        page.locator("#filltag-dialog [data-close]").last.click()
        page.locator("#filltag-dialog[open]").wait_for(state="detached")
        return text

    count = page.evaluate("""async () => {
      const state = performance.getEntriesByType("resource").map((e) => e.name).find((n) => n.includes("/js/state.js"));
      window.stateOf = (await import(state)).state;
      return stateOf.folder.tracks.length;
    }""")
    assert f"{count} songs" in lead()
    page.evaluate("stateOf.folder.tracks.slice(0, 2).forEach((t) => stateOf.selected.add(t.path))")
    assert "2 selected songs" in lead()

    asked = []

    def answer(route):
        body = route.request.post_data_json
        asked.append(body["paths"])
        route.fulfill(json={"tracks": len(body["paths"]), "changing": len(body["paths"]), "empty": 0,
                            "preview": [{"path": p, "changes": [{"key": "title", "old": "a", "new": "b"}]} for p in body["paths"][:200]]})

    page.route("**/api/tracks/format", answer)
    page.evaluate("""() => { stateOf.selected.clear();
      for (let i = 0; i < 2500; i++) stateOf.selected.add(`Artist/Album ${Math.floor(i / 300)}/CD${1 + Math.floor((i % 300) / 150)}/${i}.flac`); }""")
    head.click()
    page.locator(".tools-menu .tools-item", has_text="Fill a tag").click()
    page.locator("#filltag-body .ft-tag").fill("title")
    page.locator("#filltag-body .ft-grid input").last.fill("$caps2({title})")
    page.locator("#filltag-apply", has_text="Fill 2500 songs").wait_for()
    assert sum(map(len, asked)) == 2500 and max(map(len, asked)) <= 1000
    albums = [{p.split("/")[1] for p in part} for part in asked]
    assert not any(a & b for i, a in enumerate(albums) for b in albums[i + 1:]), "an album was split over two parts"
    assert page.locator("#filltag-preview .rep-list li").count() == 200
    assert "2300 more" in page.locator("#filltag-preview").inner_text()


def test_the_strip_behind_the_clock_never_gets_in_the_way(page):
    """Installed on an iPhone, a strip in the page's colour sits under the clock (iOS blurs whatever
    scrolls there). Browsers here have no such inset, so give it an iPhone's height: the top bar's
    buttons under it must still take a tap, and it must stay below the player and the menus."""
    strip = page.locator(".status-strip")
    assert strip.evaluate("(el) => getComputedStyle(el).position") == "fixed"
    assert strip.evaluate("(el) => el.getBoundingClientRect().height") == 0  # no inset, no strip
    strip.evaluate("(el) => { el.style.height = '60px'; }")
    for button in page.locator(".topbar button:visible, .topbar a:visible").all():
        r = rect(button)
        if r["top"] < 60:
            assert covered(button) == "", button.get_attribute("aria-label") or button.inner_text()
    check_player(page)


WRAPPED = {
    "year": 2026, "preview": True, "open_until": "2027-01-31", "through": "2026-12-16", "complete": False, "since": "2026-01-01",
    "short": False, "sources": {"imported": 900, "here": 300}, "hidden": False,
    "totals": {"plays": 1200, "minutes": 4100, "songs": 300, "artists": 40, "albums": 30, "days": 200, "streak": 21,
               "new_songs": 120, "new_artists": 9, "favourites": 12},
    "top_artists": [{"name": f"Artist with a rather long name {i}", "folder": None, "plays": 100 - i, "minutes": 400} for i in range(5)],
    "top_new_artist": {"name": "Someone New", "folder": None, "plays": 30, "minutes": 90},
    "top_songs": [{"path": f"x/{i}.flac", "title": f"A song title that goes on and on {i}", "artist": "Artist", "album": "Album",
                   "plays": 50 - i, "cover": None, "track": {"path": f"x/{i}.flac"}} for i in range(5)],
    "top_albums": [{"id": f"a{i}", "name": f"Album {i}", "artist": "Artist", "plays": 40 - i, "cover": None, "folder": ""} for i in range(5)],
    "top_genres": [{"name": g, "plays": 500 - i * 80, "share": 0.5 - i * 0.08} for i, g in enumerate(["Hip-Hop", "Rap", "Soul", "Jazz", "Pop"])],
    "months": [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120], "hours": list(range(24)),
    "top_day": {"date": "2026-07-02", "plays": 70}, "night_share": 0.1,
    "session": {"start": 1789080604.0, "minutes": 300, "songs": 80},
    "loyal": {"path": "x/9.flac", "title": "Loyal", "artist": "Artist", "album": "Album", "plays": 20, "cover": None, "months": 9,
              "track": {"path": "x/9.flac"}},
    "repeat": {"path": "x/0.flac", "title": "Again", "artist": "Artist", "album": "Album", "plays": 30, "cover": None,
               "week": "2026-07-27", "week_plays": 12, "track": {"path": "x/0.flac"}},
    "last_year": {"plays": 400, "minutes": 1300, "artists": 20, "songs": 100, "top_artist": "Old Favourite", "top_genre": "Rap",
                  "top_song": "Last Year's Song", "kept_artists": 15},
    "top_tracks": [{"path": "x/0.flac", "format": "flac"}],
}


def test_wrapped_fills_the_screen_and_every_card_keeps_its_buttons_in_reach(page):
    """Codetta Wrapped is a story over everything (the whole screen on a phone, a phone-shaped story on a
    desktop): Close, Back and Next stay in reach on every card, nothing spills out of the window, and the
    last card's buttons can be tapped."""
    page.route("**/api/wrapped?*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(WRAPPED)))
    page.evaluate("""async () => {
      const app = [...document.querySelectorAll('script[type=module]')].find((s) => /app\\.js/.test(s.src));
      const m = await import(new URL('js/wrapped.js', app.src));
      await m.openWrapped();
    }""")
    page.locator("#wrapped-dialog .wr-slide.on").wait_for()
    page.wait_for_timeout(600)  # the sheet has finished coming up
    story = page.locator("#wrapped-dialog .wr-story")
    n = page.locator("#wrapped-dialog .wr-slide").count()
    assert n >= 15, n
    for i in range(n):
        page.wait_for_timeout(260)
        r = rect(story)
        assert r["top"] >= -0.5 and r["bottom"] <= r["h"] + 0.5, (i, r)
        assert covered(page.locator("#wrapped-dialog .wr-close")) == "", f"Close, card {i + 1}"
        if i < n - 1:
            nxt = page.locator("#wr-next")
            assert covered(nxt) == "", f"Next, card {i + 1}"
            card = page.locator("#wrapped-dialog .wr-slide.on")
            # The card's own words stay inside the story (a long name is cut, not spilling sideways).
            assert card.evaluate("(el) => el.scrollWidth <= el.clientWidth + 1"), f"card {i + 1} is wider than the story"
            nxt.click()
    for button in page.locator("#wrapped-dialog .wr-actions .btn").all():
        assert covered(button) == "", button.inner_text()
    assert covered(page.locator("#wr-prev")) == "", "Back, on the last card"
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)
    assert not page.locator("#wrapped-dialog").evaluate("(d) => d.open")


def test_long_music_is_told_in_hours_and_minutes(page):
    """99 minutes is "1 hr 39 min", and a whole hour has no "0 min" after it."""
    said = page.evaluate("""async () => {
      const app = document.querySelector('script[type=module]');
      const { fmtMinutes, runtime } = await import(new URL('js/state.js', app.src));
      return [...[0, 45, 59.4, 59.6, 60, 99, 120, 754].map(fmtMinutes), runtime([{ duration: 3000 }, { duration: 2940 }])];
    }""")
    assert said == ["0 min", "45 min", "59 min", "1 hr", "1 hr", "1 hr 39 min", "2 hr", "12 hr 34 min", ", 1 hr 39 min"]


def test_the_sleep_timer_opens_in_reach_and_shows_the_time_left(page):
    """The moon button (the desktop bar, or the big player on a touch screen) opens its menu clear of
    everything, and once set it shows the time left without pushing the player's controls out of reach."""
    if page.layout in DESK:
        moon = page.locator(".np-sleep")
    else:
        page.locator(".np-info").click()
        page.locator("#player-dialog[open] .ps-sleep").wait_for()
        page.wait_for_timeout(500)
        moon = page.locator("#player-dialog .ps-sleep")
    assert covered(moon) == ""
    moon.click()
    menu = page.locator(".tools-menu:visible")
    menu.wait_for()
    for item in menu.locator("[role=menuitem]:visible").all():
        assert covered(item) == "", item.inner_text()
    menu.locator("[role=menuitem]", has_text="30 minutes").click()
    page.wait_for_timeout(400)
    assert moon.locator(".sleep-left").inner_text() == "30 min"
    assert "on" in moon.get_attribute("class").split()
    assert covered(moon) == ""
    if page.layout in DESK:
        check_player(page)
        for b in player(page).locator(".np-right > :visible").all():
            assert covered(b) == "", b.get_attribute("class")
    else:
        for b in page.locator("#player-dialog .ps-foot .ps-btn, #player-dialog .ps-controls .ps-btn").all():
            assert covered(b) == "", b.get_attribute("class")


def test_album_colours_stay_behind_everything_and_go_when_you_leave(page):
    """Album colours (off by default) put a fixed layer of the cover's colours behind Home's album page,
    and borrow the dark or light theme for it. Nothing on the page may end up under the layer, the
    drifting stops with Reduce Motion, and leaving the album gives the page its own theme back."""
    page.evaluate("localStorage.setItem('codetta-album-bg', 'fluid')")
    folder = ALBUM
    aid = page.evaluate("(f) => fetch(`/api/yours/album-of?path=${encodeURIComponent(f)}`).then((r) => r.json()).then((d) => d.id)", folder)
    assert aid, "the album is in Home"
    page.evaluate("(id) => { location.hash = `#yours/album/${id}`; }", aid)
    page.locator(".yours-album-actions .btn.primary").wait_for()
    # This album has no cover: hand the page a purple one, the way an album with a cover would.
    page.evaluate("""async () => {
      const c = document.createElement("canvas"); c.width = c.height = 64;
      const x = c.getContext("2d"); x.fillStyle = "#2a1650"; x.fillRect(0, 0, 64, 64); x.fillStyle = "#b84f8a"; x.fillRect(0, 32, 32, 32);
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, "js/albumbg.js");
      const m = await import(src);
      await m.albumBackdrop(c.toDataURL());
    }""")
    page.wait_for_function("document.documentElement.classList.contains('album-bg')")
    layer = page.locator("#album-bg")
    assert layer.evaluate("(el) => [getComputedStyle(el).position, getComputedStyle(el).pointerEvents]") == ["fixed", "none"]
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"  # white text on a dark cover
    assert covered(page.locator(".yours-album-actions .btn.primary")) == "", "Play on the album page"
    for button in page.locator(".topbar button:visible").all():
        assert covered(button) == "", button.get_attribute("aria-label") or button.inner_text()
    check_player(page)
    page.evaluate(f"location.hash = '#/{folder.replace(' ', '%20')}'")
    page.locator(".track-row:not(.head)").first.wait_for()
    page.wait_for_timeout(300)
    assert page.evaluate("[document.documentElement.classList.contains('album-bg'), document.documentElement.dataset.theme || '']") == [False, ""]
    page.evaluate("localStorage.removeItem('codetta-album-bg')")


def test_a_song_picked_up_from_another_device_waits_in_one_small_pill(page):
    """Music picked up from another device (Narjo, say) waits paused: one slim pill, "Resume playing
    from Narjo", stands where the player sits (no toast as well), never on the tab bar or the songs'
    buttons. A tap plays, and the player is back in its place."""
    page.evaluate("""async () => {
      const a = document.querySelector('audio'); if (a) a.pause();
      const songs = [...document.querySelectorAll('.track-row:not(.head)')].map((r) => r.dataset.path).filter(Boolean);
      const orig = window.fetch;
      window.fetch = (url, opts) => String(url).endsWith('/api/queue') && (!opts || !opts.method || opts.method === 'GET')
        ? orig(String(url)).then(async (r) => { const d = await r.json(); return new Response(JSON.stringify({ ...d, device: 'Narjo', changed: Date.now() / 1000 }), { headers: { 'Content-Type': 'application/json' } }); })
        : orig(url, opts);
    }""")
    # Pause what's playing, so there is a queue saved to pick up. Straight to the player, not its button:
    # where the browser has no sound device (WebKit on CI) a song can sit "starting" forever, not paused
    # yet not showing Pause, and a tap on Play would only start it again.
    page.evaluate("""async () => {
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/player.js');
      (await import(src)).pausePlayback();
    }""")
    page.wait_for_timeout(1500)
    page.evaluate("""async () => {
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/player.js');
      localStorage.removeItem('codetta-queue-saved'); localStorage.removeItem('codetta-queue-closed');
      const m = await import(src); await m.resumeQueue();
    }""")
    pill = page.locator("#resume-pill")
    pill.wait_for(state="visible")
    page.wait_for_timeout(400)
    assert "Narjo" in pill.inner_text() and pill.locator(".resume-go").get_attribute("aria-label") == "Resume playing from Narjo"
    assert player(page).is_hidden() and page.locator(".toast", has_text="Picked up").count() == 0
    assert covered(pill.locator(".resume-go")) == "" and covered(pill.locator(".resume-close")) == ""
    if page.layout.startswith("phone"):
        tabbar = page.locator(".tabbar")
        if tabbar.is_visible():
            assert not overlap(rect(pill), rect(tabbar))
        assert rect(pill)["right"] - rect(pill)["left"] < 360  # it hugs its words
    # The holiday snow settles on it too, without getting in the way.
    page.evaluate("""async () => { window.fest = await import(document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/festive.js'));
      fest.setFestive(true); fest.setSnow(true); }""")
    page.locator("#resume-pill > .festive-bank path").wait_for(state="attached")
    assert covered(pill) == "" and rect(page.locator("#resume-pill > .festive-bank path"))["top"] < rect(pill)["top"]
    page.evaluate("fest.setSnow(false); fest.setFestive(false)")
    pill.locator(".resume-go").click()
    player(page).wait_for(state="visible")
    page.wait_for_timeout(400)
    assert pill.is_hidden()
    check_player(page)


def test_the_resume_pill_can_be_put_away(page):
    """× on the pill: it goes without playing anything, and doesn't come back for the same songs."""
    get = """async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/player.js'); return await import(src); }"""
    page.evaluate(f"""async () => {{ const m = await ({get})(); m.pausePlayback(); }}""")
    page.wait_for_timeout(1500)  # saved
    page.evaluate("""() => { window.__at = Date.now() / 1000; const orig = window.fetch; window.fetch = (url, opts) => String(url).endsWith('/api/queue') && (!opts?.method || opts.method === 'GET')
      ? orig(url, opts).then(async (r) => new Response(JSON.stringify({ ...await r.json(), device: 'Narjo', changed: window.__at }), { headers: { 'Content-Type': 'application/json' } }))
      : orig(url, opts); }""")
    page.locator(".now-playing [aria-label='Close player'], .now-playing .np-close").first.evaluate("(b) => b.click()")
    page.wait_for_timeout(800)
    page.evaluate(f"""async () => {{ localStorage.removeItem('codetta-queue-saved'); localStorage.removeItem('codetta-queue-closed'); await (await ({get})()).resumeQueue(); }}""")
    pill = page.locator("#resume-pill")
    pill.wait_for(state="visible")
    pill.locator(".resume-close").click()
    page.wait_for_timeout(800)
    assert pill.is_hidden() and player(page).is_hidden()
    page.evaluate(f"""async () => {{ await (await ({get})()).resumeQueue(); }}""")
    page.wait_for_timeout(500)
    assert pill.is_hidden()


def test_the_a_to_z_scrubber_comes_out_while_scrolling(page):
    """By default the letters keep out of the way: out while the list moves (or the mouse is at that edge), then gone,
    and the list never makes room for them."""
    page.evaluate("location.hash = '#/'")
    bar = page.locator(".az-scrubber")
    bar.wait_for(state="visible")
    gone, out = page.locator(".az-scrubber.az-away"), page.locator(".az-scrubber:not(.az-away)")
    gone.wait_for(state="attached")
    page.wait_for_timeout(400)
    m = bar.locator("button[data-letter='M']")
    assert covered(m) != ""  # nothing there to tap by accident
    width = rect(page.locator("#folders .folder").first)["right"]
    page.locator("#browser").evaluate("(b) => b.scrollBy(0, 120)")
    out.wait_for(state="attached")
    page.wait_for_timeout(350)
    assert covered(m) == "" and not overlap(rect(bar), rect(player(page)))
    assert rect(page.locator("#folders .folder").first)["right"] == width
    m.click()  # tapping one keeps it out a moment longer, and jumps
    page.mouse.move(rect(page.locator("#browser"))["left"] + 60, 450)  # the mouse leaves it
    gone.wait_for(state="attached")
    if page.layout == "desktop":
        box = rect(page.locator("#browser"))
        page.mouse.move(box["right"] - 20, 450)
        out.wait_for(state="attached")
        page.wait_for_timeout(1800)
        assert out.count()  # it stays while the mouse is there
        page.mouse.move(box["right"] - 400, 450)
        gone.wait_for(state="attached")
        # On a very wide screen the list is a column in the middle: the letters stand right beside it.
        page.set_viewport_size({"width": 2400, "height": 1000})
        page.wait_for_timeout(500)
        row = rect(page.locator("#folders .folder").first)
        page.mouse.move(row["right"] - 5, 450)
        out.wait_for(state="attached")
        page.wait_for_timeout(400)
        assert 0 < rect(bar)["left"] - row["right"] < 30, (rect(bar), row)
        m.click()  # the way there from the list never lets go of it
        assert out.count()


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_an_artists_picture_can_be_changed(page):
    """The pencil on an artist's picture: whole on the picture, and a photo becomes it."""
    name = "Northern Lights"
    page.evaluate("""async (name) => { const src = document.querySelector('script[type=module]').src;
      const a = (await (await fetch('/api/artists?credit=' + encodeURIComponent(name))).json()).artists[0];
      const m = await import(src.replace(/app\\.js.*/, 'js/browse.js')); m.navigate(`${m.YOURS}artist:${a.page}`); }""", name)
    edit = page.locator(".artist-hero-edit")
    edit.wait_for()
    page.wait_for_timeout(500)
    assert covered(edit) == ""
    sent = []
    page.route("**/api/artists/picture?name=*", lambda r: (sent.append(r.request.url), r.fulfill(json={"stamp": 7, "own": True}))
               if r.request.method == "PUT" else r.fulfill(status=404, body=""))
    edit.click()
    photo = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    with page.expect_file_chooser() as chooser:
        page.locator(".tools-menu [role=menuitem]", has_text="Choose a photo").click()
    chooser.value.set_files({"name": "me.png", "mimeType": "image/png", "buffer": photo})
    page.wait_for_timeout(500)
    assert len(sent) == 1
    edit.click()
    page.locator(".tools-menu [role=menuitem]", has_text="Back to the automatic one").wait_for()


def test_the_a_to_z_scrubber_stays_clear_of_the_player_and_jumps(page):
    page.evaluate("localStorage.setItem('codetta-az', 'always'); location.hash = '#/x'")
    page.wait_for_timeout(300)
    page.evaluate("location.hash = '#/'")
    bar = page.locator(".az-scrubber")
    bar.wait_for(state="visible")
    page.wait_for_timeout(400)
    for letter in ("#", "A", "M", "Z"):
        assert covered(bar.locator(f"button[data-letter='{letter}']")) == "", letter
    assert not overlap(rect(bar), rect(player(page))), (rect(bar), rect(player(page)))
    if page.layout == "phone-app":
        assert not overlap(rect(bar), rect(page.locator(".tabbar")))
    # The list doesn't run under it.
    row = page.locator("#folders .folder").first
    assert rect(row)["right"] <= rect(bar)["left"] + 0.5, (rect(row), rect(bar))
    bar.locator("button[data-letter='Q']").click()
    page.wait_for_timeout(300)
    seen = page.locator("#browser").evaluate("""(el) => { const b = el.getBoundingClientRect();
      const q = [...document.querySelectorAll('#folders .folder')].find((e) => e.querySelector('.folder-name').textContent.startsWith('Q'));
      const r = q.getBoundingClientRect(); return r.top >= b.top - 1 && r.bottom <= b.bottom + 1; }""")
    assert seen, "the first Q artist isn't on screen after tapping Q"


def test_pure_black_is_black_whenever_its_dark_and_never_when_its_light(page):
    bg = "() => getComputedStyle(document.body).backgroundColor"
    page.evaluate("""async () => { const src = document.querySelector('script[type=module][src*="app.js"]').src;
      const m = await import(src.replace(/app\\.js.*/, 'js/theme.js')); m.setTheme('system'); m.setPureBlack(true); }""")
    for scheme, want in (("dark", "rgb(0, 0, 0)"), ("light", "rgb(247, 248, 248)")):
        page.emulate_media(color_scheme=scheme)
        page.wait_for_timeout(500)
        assert page.evaluate(bg) == want, scheme
    page.evaluate("""async () => { const src = document.querySelector('script[type=module][src*="app.js"]').src;
      const m = await import(src.replace(/app\\.js.*/, 'js/theme.js')); m.setTheme('dark'); }""")
    page.wait_for_timeout(500)
    assert page.evaluate(bg) == "rgb(0, 0, 0)"
    page.reload()  # kept, and there before the first thing is drawn
    page.wait_for_timeout(500)
    assert page.evaluate(bg) == "rgb(0, 0, 0)"


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_check_quality_fits_and_says_why(page):
    songs = [{"path": f"a/{n}.flac", "title": f"A fairly long song title, number {n}", "artist": "Band", "quality": "FLAC · 16-bit · 44.1 kHz", "rate": 44100,
              "lossless": True, "fine": False, "result": None} for n in range(12)]
    said = {"verdict": "likely", "why": "cliff", "at": 16.6}
    page.route("**/api/quality/songs", lambda r: r.fulfill(json={"songs": songs}))
    page.route("**/api/quality/check", lambda r: r.fulfill(json={**next(s for s in songs if s["path"] == r.request.post_data_json["path"]), "result": said}))
    page.route("**/api/quality/fine", lambda r: r.fulfill(json={**songs[0], "result": said, "fine": True}))
    page.route("**/api/quality/picture?*", lambda r: r.fulfill(status=404, body=""))
    page.evaluate("""async () => { const src = document.querySelector('script[type=module][src*="app.js"]').src;
      const m = await import(src.replace(/app\\.js.*/, 'js/quality.js')); m.openQuality({ folder: 'a' }); }""")
    page.locator(".cq-summary", has_text="All 12 songs").wait_for()
    page.wait_for_timeout(400)
    sheet, first = page.locator("#cq-dialog"), page.locator(".cq-row").first
    assert covered(first) == "" and covered(page.locator("#cq-foot .btn")) == ""
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert rect(first)["right"] <= rect(sheet)["right"] and rect(first)["bottom"] - rect(first)["top"] >= 44
    first.click()
    page.locator(".cq-details p", has_text="16.6 kHz").wait_for()
    page.locator(".cq-details .btn").click()
    page.locator(".cq-chip", has_text="You said it").wait_for()


def test_back_from_an_album_goes_up_and_never_loops(page):
    """An album opened straight away (a link, Home's "Show in Library"): its back link goes up to the
    artist, and the artist's goes up to the Library, not back down to the album and round again."""
    if not page.layout.startswith("phone"):
        pytest.skip("a phone shows the back link alone; a computer shows the whole trail")
    page.evaluate("location.hash = '#/Northern%20Lights/Quiet%20Harbour%20(2019)'")
    back = page.locator("#crumbs .crumb-back")
    page.wait_for_function("decodeURIComponent(location.hash).endsWith('Quiet Harbour (2019)')")
    back.wait_for(state="visible")
    seen = []
    for _ in range(3):
        if not back.count() or not back.is_visible():
            break
        seen.append(back.inner_text())
        back.click()
        page.wait_for_timeout(500)
    assert seen == ["Northern Lights", "Library"], seen
    assert page.evaluate("location.hash") in ("#/", "")


def test_words_found_only_in_lyrics_never_say_nothing_found(page):
    """A search whose words are only in a song's lyrics shows those lyrics, not "Nothing found" above them."""
    track = page.evaluate("fetch('/api/search?q=Song%201').then((r) => r.json()).then((d) => d.tracks[0])")
    page.route("**/api/search/lyrics*", lambda route: route.fulfill(json={"results": [{"track": track, "line": "a whisper in the harbour"}]}))
    page.goto(page.url.split("#")[0] + "#?q=whisper%20harbour")
    page.locator(".lyric-hit").first.wait_for()
    page.wait_for_timeout(500)
    assert page.locator(".search-empty").count() == 0
    assert "Nothing found" not in page.locator("main").inner_text()


def test_a_tap_outside_a_dialog_is_neither_of_its_buttons(page):
    """Import music asks "Quick import" or "Import and match": a tap outside the sheet (or Escape) closes
    it and does neither, instead of counting as the second button (which opened the file picker)."""
    page.evaluate("""() => {
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/dom.js');
      window.__asked = import(src).then((m) => m.ask({ title: "Import music", confirmLabel: "Quick import", cancelLabel: "Import and match" }));
    }""")
    page.locator("#confirm-dialog[open]").wait_for()
    page.mouse.click(5, 5)  # the backdrop, outside the sheet
    assert page.evaluate("window.__asked") is None
    page.evaluate("""() => {
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/dom.js');
      window.__asked = import(src).then((m) => m.ask({ title: "Import music", confirmLabel: "Quick import", cancelLabel: "Import and match" }));
    }""")
    page.locator("#confirm-dialog[open]").wait_for()
    page.locator("#confirm-cancel").click()
    assert page.evaluate("window.__asked") is False  # the button itself still answers


SWIPE = """async ([x0, y0, x1, y1, steps, ms]) => {
  // Plain events carrying the touches: WebKit's test browser won't build Touch objects, and the page only
  // reads where each finger is (and when), so this is the same gesture in all three engines.
  const el = document.elementFromPoint(x0, y0) || document.body;
  const fire = (type, x, y) => {
    const t = { identifier: 7, target: el, clientX: x, clientY: y };
    const e = new Event(type, { bubbles: true, cancelable: true });
    Object.defineProperty(e, "touches", { value: type === "touchend" ? [] : [t] });
    Object.defineProperty(e, "changedTouches", { value: [t] });
    el.dispatchEvent(e);
  };
  fire("touchstart", x0, y0);
  for (let i = 1; i <= steps; i++) {
    await new Promise((r) => setTimeout(r, ms / steps));
    fire("touchmove", x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps);
  }
  fire("touchend", x1, y1);
}"""


@pytest.mark.parametrize("where", ["phone", "desktop", "reduced"])
def test_screens_slide_in_and_back_on_a_phone(browser, server, where):
    """Opening an album slides it in from the right; going back slides the other way. Not on a desktop,
    nor with Reduce Motion; and the slide's class never outlives it."""
    vp = {"width": 1440, "height": 900} if where == "desktop" else {"width": 390, "height": 844}
    ctx = browser.new_context(viewport=vp, has_touch=where != "desktop", reduced_motion="reduce" if where == "reduced" else "no-preference")
    from codetta import __version__
    ctx.add_init_script(f"""try {{ localStorage.setItem('codetta-seen-version', '{__version__}'); localStorage.setItem('codetta-design', 'classic');
      localStorage.setItem('codetta-festive', '1'); localStorage.setItem('codetta-festive-snow', '1'); }} catch {{}}""")
    ctx.route("**/api/account/prefs", lambda route: route.fulfill(json={"prefs": {}}))
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(f"{server}/#/Northern%20Lights")
    pg.locator(".folder").first.wait_for()
    pg.evaluate("""() => { document.querySelectorAll('dialog[open]').forEach((d) => d.close()); const w = document.getElementById('welcome'); if (w) w.hidden = true;
      window.__slides = []; new MutationObserver(() => { const s = document.documentElement.dataset.slide; if (s && window.__slides.at(-1) !== s) window.__slides.push(s); })
        .observe(document.documentElement, { attributes: true, attributeFilter: ['data-slide'] }); }""")
    if where == "phone":
        pg.locator(".festive-snow").wait_for()
        pg.evaluate("""() => {
          window.snow = document.querySelector('.festive-snow');
          window.flake = snow.firstElementChild.getAnimations()[0];
          window.snowLayers = [];
          const start = document.startViewTransition.bind(document);
          document.startViewTransition = (draw) => {
            const slide = start(draw);
            slide.ready.then(() => {
              const group = (name) => getComputedStyle(document.documentElement, `::view-transition-group(${name})`);
              snowLayers.push(getComputedStyle(snow).viewTransitionName === 'snow' && Number(group('snow').zIndex) > 2);
            }, () => snowLayers.push(false));
            return slide;
          };
        }""")
    pg.locator(f'.folder[data-path="{ALBUM}"]').first.click()
    pg.locator(".track-row:not(.head)").first.wait_for()
    pg.wait_for_timeout(600)
    pg.go_back()  # the browser's back (a desktop shows the whole trail, not the back link)
    pg.locator(".folder").first.wait_for()
    pg.wait_for_timeout(600)
    slides = pg.evaluate("window.__slides")
    assert slides == (["forward", "back"] if where == "phone" else []), slides
    assert not pg.evaluate("document.documentElement.classList.contains('vt-nav')")
    if where == "phone":
        assert pg.evaluate("snowLayers") == [True, True]
        assert pg.evaluate("snow === document.querySelector('.festive-snow') && snow.firstElementChild.getAnimations()[0] === flake")
    assert not errors, errors
    ctx.close()


@pytest.mark.parametrize("where", ["phone", "desktop"])
def test_sheets_drag_down_to_close_on_a_phone(browser, server, where):
    """On a phone a sheet can be dragged down to close: far enough (or flicked) it goes, as Escape would
    (a choice of two answers "dismissed", never either button); a short slow drag springs back; inside a
    list that's scrolled down, a drag scrolls instead. A desktop's dialogs don't move."""
    vp = {"width": 1440, "height": 900} if where == "desktop" else {"width": 390, "height": 844}
    ctx = browser.new_context(viewport=vp, has_touch=where == "phone")
    from codetta import __version__
    ctx.add_init_script(f"try {{ localStorage.setItem('codetta-seen-version', '{__version__}'); localStorage.setItem('codetta-design', 'classic') }} catch {{}}")  # the new design: test_native_player.py
    ctx.route("**/api/account/prefs", lambda route: route.fulfill(json={"prefs": {}}))
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(f"{server}/#/Northern%20Lights")
    pg.locator(".folder").first.wait_for()
    pg.evaluate("document.querySelectorAll('dialog[open]').forEach((d) => d.close()); const w = document.getElementById('welcome'); if (w) w.hidden = true")
    ask = """() => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/dom.js');
      window.__answer = 'waiting'; import(src).then((m) => m.ask({ title: 'Import music', confirmLabel: 'Quick import', cancelLabel: 'Import and match' })
        .then((v) => { window.__answer = v; })); }"""
    pg.evaluate(ask)
    sheet = pg.locator("#confirm-dialog[open]")
    sheet.wait_for()
    pg.wait_for_timeout(500)  # risen
    top = sheet.bounding_box()["y"]
    pg.evaluate(SWIPE, [195, top + 20, 195, top + 60, 8, 500])  # short and slow: back where it was
    pg.wait_for_timeout(400)
    assert pg.evaluate("document.getElementById('confirm-dialog').open")
    pg.evaluate(SWIPE, [195, top + 20, 195, top + 300, 8, 200])  # down and away
    pg.wait_for_timeout(700)
    if where == "phone":
        assert not pg.evaluate("document.getElementById('confirm-dialog').open")
        assert pg.evaluate("window.__answer") is None  # dismissed: neither button
        # What's new: a long list. Scrolled down, a drag inside it scrolls; it doesn't close the sheet.
        pg.locator("#browser .credit-news").click()
        news = pg.locator("#news-dialog[open]")
        news.wait_for()
        pg.wait_for_timeout(500)
        moved = pg.evaluate("""() => { const d = document.getElementById('news-dialog'); const box = [...d.querySelectorAll('*')]
          .find((el) => el.scrollHeight > el.clientHeight + 50 && /auto|scroll/.test(getComputedStyle(el).overflowY)) || d;
          box.scrollTop = 200; return box.scrollTop; }""")
        assert moved > 0
        pg.evaluate(SWIPE, [195, 600, 195, 820, 8, 200])
        pg.wait_for_timeout(600)
        assert pg.evaluate("document.getElementById('news-dialog').open")
    else:
        assert pg.evaluate("document.getElementById('confirm-dialog').open")  # a desktop's dialog stays put
    assert not errors, errors
    ctx.close()


def _waiting(pg):
    """The songs waiting in the player's queue (by file name; not in playing order)."""
    return pg.evaluate("""() => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/player.js');
      return import(src).then((m) => Array.from({ length: 300 }, (_, i) => m.queueSong(i)).filter(Boolean).map((t) => t.path.split('/').pop())); }""")


@pytest.mark.parametrize("page", ["phone"], indirect=True)
def test_swiping_a_song_queues_it(page):
    """In Home a song swiped right plays next and swiped left goes to the end of the queue. A short swipe
    springs back, dragging back changes your mind, and the edges stay the system's."""
    page.evaluate("location.hash = '#yours/songs'")
    row = page.locator('.track-row[data-path*="Song 9.flac"], .yours-song[data-path*="Song 9.flac"]').first
    row.wait_for()
    page.wait_for_timeout(600)
    row.evaluate("(r) => r.scrollIntoView({ block: 'center' })")  # clear of the player and the tabs
    page.wait_for_timeout(200)

    def swipe(x0, x1):
        b = row.bounding_box()
        y = b["y"] + b["height"] / 2
        page.evaluate("""() => { window.__moved = false; new MutationObserver((l, o) => { if (document.querySelector('.swipe-act')) { window.__moved = true; o.disconnect(); } })
          .observe(document.getElementById('browser'), { childList: true, subtree: true }); }""")
        page.evaluate(SWIPE, [x0, y, x1, y, 8, 200])
        page.wait_for_timeout(500)
        assert not page.locator(".swipe-act, .swiping").count()  # the row is as it was
        return _waiting(page)

    # Paused, so the queue only changes when a swipe changes it (these songs are a second long).
    page.evaluate("""async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/player.js');
      (await import(src)).pausePlayback(); }""")
    page.wait_for_timeout(400)
    before = _waiting(page)
    assert before  # the album the fixture started
    assert swipe(120, 165) == before and page.evaluate("window.__moved")  # it followed, but not far enough
    assert swipe(20, 220) == before and not page.evaluate("window.__moved")  # from the edge: swiping back's
    after = swipe(120, 260)
    assert sorted(after) == sorted([*before, "09 Song 9.flac"])
    assert page.locator(".toast", has_text="Playing next").count()
    last = swipe(260, 120)
    assert sorted(last) == sorted([*after, "09 Song 9.flac"])
    assert page.locator(".toast", has_text="Added to the queue").count()
    # Out past the line and back again: changed your mind.
    b = row.bounding_box()
    y = b["y"] + b["height"] / 2
    page.evaluate("""([y]) => { const el = document.elementFromPoint(120, y);
      const fire = (type, x) => { const t = { identifier: 7, target: el, clientX: x, clientY: y }; const e = new Event(type, { bubbles: true, cancelable: true });
        Object.defineProperty(e, 'touches', { value: type === 'touchend' ? [] : [t] }); el.dispatchEvent(e); };
      fire('touchstart', 120); fire('touchmove', 260); fire('touchmove', 140); fire('touchend', 140); }""", [y])
    page.wait_for_timeout(500)
    assert _waiting(page) == last
    # The Library's rows are for tagging: no swipes there.
    page.evaluate(f"location.hash = '#/{ALBUM.replace(' ', '%20')}'")
    row = page.locator('.track-row[data-path*="Song 3.flac"]').first
    row.wait_for()
    page.wait_for_timeout(600)
    row.evaluate("(r) => r.scrollIntoView({ block: 'center' })")  # clear of the player and the tabs
    assert swipe(120, 260) == last and not page.evaluate("window.__moved")


@pytest.mark.parametrize("page", ["phone", "phone-app", "desktop"], indirect=True)
def test_the_big_title_shrinks_into_the_bar_on_a_phone(page):
    """Scrolled past, a page's title shows small in the bar, clear of the icons, and a tap on it goes back
    to the top. The bar keeps its height, so nothing jumps. A desktop shows the trail instead."""
    small, bar = page.locator("#bar-title"), page.locator(".topbar")
    if page.layout == "desktop":
        page.evaluate("document.getElementById('browser').scrollTop = 600")
        page.wait_for_timeout(400)
        assert not small.is_visible()
        return
    assert not small.is_visible()  # the big one is there to read
    height = rect(bar)["bottom"]
    page.evaluate("document.getElementById('browser').scrollTop = 500")
    page.wait_for_timeout(500)
    assert small.is_visible() and small.inner_text() == "Quiet Harbour (2019)"
    assert covered(small) == ""
    assert rect(bar)["bottom"] == height
    for icon in page.locator(".topbar .icon-btn:visible, .topbar .brand, .topbar .search:visible, .crumb-back:visible").all():
        assert not overlap(rect(small), rect(icon)), icon.evaluate("(e) => e.id || e.className")
    small.click()
    page.wait_for_timeout(900)
    assert page.evaluate("document.getElementById('browser').scrollTop") == 0
    assert not small.is_visible()
    # Another page starts without it, and has its own.
    page.evaluate("document.getElementById('browser').scrollTop = 500")
    page.wait_for_timeout(400)
    page.evaluate("location.hash = '#yours/songs'")
    page.locator('.track-row[data-path*="Song 9.flac"], .yours-song[data-path*="Song 9.flac"]').first.wait_for()
    page.wait_for_timeout(500)
    assert not small.is_visible()
    page.evaluate("document.getElementById('browser').scrollTop = 500")
    page.wait_for_timeout(400)
    assert small.inner_text() == page.locator("#folder-head h1").inner_text().strip()


@pytest.mark.parametrize("page", ["phone-app"], indirect=True)
def test_the_phones_own_swipe_back_isnt_animated_again(page):
    """The phone's swipe back has already moved the page (hasUAVisualTransition): Codetta shows the page at
    once, without its own slide or any fade on top, with every row as far along as it was left."""
    page.evaluate("location.hash = '#yours'")
    page.locator(".yours-shelf").first.wait_for()
    page.wait_for_timeout(800)
    page.add_style_tag(content=".yours-shelf { grid-auto-columns: 320px !important; }")  # a small library: rows long enough to scroll
    left = page.evaluate("""() => { const s = [...document.querySelectorAll('.yours-shelf')].find((e) => e.scrollWidth > e.clientWidth + 150);
      s.scrollLeft = 140; return s.scrollLeft; }""")
    assert left > 100
    page.evaluate(f"location.hash = '#/{ALBUM.replace(' ', '%20')}'")
    page.locator(".track-row:not(.head)").first.wait_for()
    page.wait_for_timeout(400)
    page.evaluate("""() => { window.__seen = [];
      Object.defineProperty(PopStateEvent.prototype, 'hasUAVisualTransition', { configurable: true, get: () => true });
      new MutationObserver(() => window.__seen.push(document.documentElement.className)).observe(document.documentElement, { attributes: true, attributeFilter: ['class'] }); }""")
    page.go_back()
    page.locator(".yours-shelf").first.wait_for()
    page.wait_for_timeout(500)
    seen = page.evaluate("window.__seen")
    assert any("nav-cut" in c for c in seen) and not any("vt-nav" in c for c in seen)
    assert "nav-cut" not in page.evaluate("document.documentElement.className")
    assert not page.locator("#browser .nav-back, #browser .nav-forward, #browser .nav-fade").count()
    along = page.evaluate("Math.max(...[...document.querySelectorAll('.yours-shelf')].map((e) => e.scrollLeft))")
    assert abs(along - left) <= 1


@pytest.mark.parametrize("page", ["phone"], indirect=True)
def test_a_row_gives_under_a_finger_but_not_while_scrolling(page):
    """Held, a row presses in, and springs back when let go. A finger that moves on (a scroll), one on the
    row's own play button, and a mouse don't press it; a quick tap shows for a moment."""
    row = page.locator(".track-row:not(.head)").nth(2)
    row.evaluate("(r) => r.scrollIntoView({ block: 'center' })")
    fire = """(el, [type, dx, kind]) => { const r = el.getBoundingClientRect();
      el.dispatchEvent(new PointerEvent(type, { bubbles: true, isPrimary: true, pointerId: 5, pointerType: kind || 'touch', clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 + dx })); }"""
    title, pressed = row.locator(".col-title"), page.locator(".pressed")
    title.evaluate(fire, ["pointerdown", 0, "touch"])
    page.wait_for_timeout(300)
    assert pressed.count() == 1 and "pressed" in row.get_attribute("class")
    title.evaluate(fire, ["pointerup", 0, "touch"])
    assert pressed.count() == 0
    title.evaluate(fire, ["pointerdown", 0, "touch"])
    title.evaluate(fire, ["pointermove", 30, "touch"])
    page.wait_for_timeout(200)
    assert pressed.count() == 0  # scrolling
    row.locator(".play-btn").evaluate(fire, ["pointerdown", 0, "touch"])
    page.wait_for_timeout(200)
    assert pressed.count() == 0  # the button's press, not the row's
    title.evaluate(fire, ["pointerdown", 0, "mouse"])
    page.wait_for_timeout(200)
    assert pressed.count() == 0
    # Down, up and look, all in the page: it only shows for a tenth of a second.
    assert title.evaluate("(el) => { const fire = " + fire + "; fire(el, ['pointerdown', 0]); fire(el, ['pointerup', 0]); return document.querySelectorAll('.pressed').length; }") == 1
    page.wait_for_timeout(300)
    assert pressed.count() == 0


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_the_dashboard_setup_scrolls_inside_its_card(page):
    """Settings → Music apps → Dashboard shows a setup with long lines: they scroll in their own box, and
    the card stays as wide as the others."""
    page.evaluate("""async () => { await fetch('/api/dashboard', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on: true }) });
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js'); (await import(src)).openSettings('apps'); }""")
    card = page.locator("#set-dashboard")
    card.locator(".dash-yaml").wait_for()
    page.wait_for_timeout(500)
    wide = card.evaluate("(c) => ({ card: c.getBoundingClientRect().right, inner: c.scrollWidth - c.clientWidth, window: innerWidth })")
    assert wide["card"] <= wide["window"] and wide["inner"] <= 0, wide
    assert "••••••" in card.locator(".dash-yaml").inner_text()  # the key itself isn't on screen


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_rating_an_album_and_a_song(page):
    """Five stars on an album's page and at the top of a song's menu: a tap rates, the same tap takes it
    away, they're easy to hit on a phone, and Albums can be sorted by them."""
    page.evaluate("location.hash = '#yours/albums'")
    card = page.locator('#browser [data-name="Quiet Harbour"]').first
    card.wait_for()
    card.click()
    stars = page.locator(".yours-album-text .rate .rate-star")
    stars.first.wait_for()
    page.wait_for_timeout(500)
    assert stars.count() == 5 and page.locator(".yours-album-text .rate-star.on").count() == 0
    if page.layout == "phone":
        assert all(s.bounding_box()["height"] >= 44 and s.bounding_box()["width"] >= 44 for s in stars.all())
    stars.nth(3).click()
    page.wait_for_timeout(400)
    assert page.locator(".yours-album-text .rate-star.on").count() == 4
    # A song, from its menu.
    row = page.locator('.track-row[data-path*="Song 3.flac"]').first
    row.evaluate("(r) => r.scrollIntoView({ block: 'center' })")
    menu = page.locator(".ctx-menu")

    def open_menu():
        row.evaluate("(r) => { const b = r.getBoundingClientRect(); r.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: b.left + 90, clientY: b.top + 20 })); }")
        menu.wait_for()
        page.wait_for_timeout(900)  # past the moment a long press's own click is ignored

    open_menu()
    assert menu.locator(".rate-star").count() == 5
    box, m = menu.locator(".rate").bounding_box(), menu.bounding_box()
    assert box["x"] >= m["x"] and box["x"] + box["width"] <= m["x"] + m["width"] + 0.5
    menu.locator(".rate-star").nth(4).click()
    page.wait_for_timeout(400)
    page.keyboard.press("Escape")
    open_menu()
    assert menu.locator(".rate-star.on").count() == 5  # kept
    menu.locator(".rate-star").nth(4).click()  # the same star: taken away
    page.wait_for_timeout(400)
    assert menu.locator(".rate-star.on").count() == 0
    page.keyboard.press("Escape")
    # Albums, highest rated first.
    page.evaluate("location.hash = '#yours/albums'")
    page.locator(".sort-chip").click()
    page.locator(".sort-menu .tools-item", has_text="Highest rated").click()
    page.wait_for_timeout(400)
    first = page.locator("#folders > *").first
    assert "Quiet Harbour" in first.inner_text() and "★★★★" in first.inner_text()
    page.evaluate("fetch('/api/yours').then(() => localStorage.removeItem('codetta-sort-albums'))")
    card = page.locator('#browser [data-name="Quiet Harbour"]').first
    card.click()
    stars.first.wait_for()
    page.wait_for_timeout(500)
    stars.nth(3).click()  # as it was, for the tests after this one
    page.wait_for_timeout(300)


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_top_songs_switch_between_popular_and_yours(page):
    """An artist's Top songs: Popular first, your own plays a tap away and remembered, See all lays them out;
    with the connection off (or offline) it's your plays alone, with nothing to switch."""
    from codetta.core.subsonic import make_id
    on = {"is": True}
    paths = [f"{ALBUM}/{n:02d} Song {n}.flac" for n in range(1, SONGS + 1)]
    song = lambda p: {"path": p, "name": p.rsplit("/", 1)[1], "tags": {"title": [p.rsplit(" ", 1)[1][:-5].join(["Song ", ""])], "album": ["Quiet Harbour"]}, "duration": 1}  # noqa: E731
    page.route("**/api/popular/artist*", lambda r: r.fulfill(json={"on": True, "tracks": [song(p) for p in reversed(paths)]} if on["is"] else {"on": False, "tracks": []}))
    page.evaluate("async (ps) => { for (const path of ps) await fetch('/api/played', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path }) }); }", paths[:4])
    page.evaluate(f"location.hash = '#yours/artist/{make_id('r', 'northern lights')}'")
    top = page.locator(".artist-top")
    top.locator(".yours-song").first.wait_for()
    page.wait_for_timeout(500)
    first = lambda: top.locator(".yours-song").first.get_attribute("data-path")  # noqa: E731
    assert first() == paths[-1] and top.locator(".order-toggle button").count() == 2
    strip = top.locator(".yours-strip")
    assert strip.evaluate("(s) => s.scrollWidth > s.clientWidth")  # swiped sideways
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    top.locator("button", has_text="See all").click()
    assert strip.count() == 0 and top.locator(".yours-song").count() == SONGS
    top.locator(".order-toggle button", has_text="Your plays").click()
    assert first() in paths[:4]
    page.evaluate("location.hash = '#yours'")
    page.locator(".yours-shelf, .yours-rows").first.wait_for()
    page.evaluate("history.back()")
    top.locator(".yours-song").first.wait_for()
    page.wait_for_timeout(500)
    assert first() in paths[:4]  # remembered
    page.evaluate("localStorage.removeItem('codetta-artist-top')")
    on["is"] = False
    page.reload()
    top.locator(".yours-song").first.wait_for()
    page.wait_for_timeout(500)
    assert first() in paths[:4] and top.locator(".order-toggle").count() == 0


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_the_households_average_and_the_choice_to_share(page):
    """The average of the people here sits under your stars, and only when there is one; sharing yours is a
    switch in Settings, off to begin with, and only there when there's someone to share with."""
    page.route("**/api/yours?view=album&*", lambda r: r.fulfill(json={**r.fetch().json(), "household": {"average": 4.3, "people": 3}}))
    page.evaluate("location.hash = '#yours/albums'")
    page.locator('#browser [data-name="Quiet Harbour"]').first.click()
    line = page.locator(".rate-here")
    line.wait_for()
    page.wait_for_timeout(500)
    assert line.inner_text().replace("\u00a0", " ") == "★ 4.3 · 3 people here"
    stars = rect(page.locator(".yours-album-text .rate"))
    assert rect(line)["top"] >= stars["bottom"] - 1
    others = {"yes": False}
    page.route("**/api/yours/rating/sharing", lambda r: r.fulfill(json={"on": False, "others": others["yes"]}))
    settings = """async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js'); (await import(src)).openSettings('shown'); }"""
    page.evaluate(settings)
    page.wait_for_timeout(1200)
    row = page.locator("#set-share-ratings")
    assert row.locator(".set-row").count() == 0 and row.evaluate("(e) => e.offsetHeight") <= 1  # alone here: nothing, not even a gap
    page.evaluate("document.querySelectorAll('dialog[open]').forEach((d) => d.close())")
    others["yes"] = True
    page.wait_for_timeout(400)
    page.evaluate(settings)
    page.locator("#set-shown-albums > summary").click()
    row.locator(".set-row").wait_for()
    assert not row.locator("input[role=switch]").is_checked()
    row.evaluate("(e) => e.scrollIntoView({ block: 'center' })")
    if os.environ.get("LAYOUT_SHOTS"):
        page.wait_for_timeout(300)
        page.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"share-{page.layout}.png"))


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_the_iphone_shortcuts_setup_is_two_copies_and_a_button(page):
    """Song recognition on an iPhone: the address, the app password (or a button that turns it on) and the
    Shortcut's link, all in reach; how to build it by hand stays folded, with its picture."""
    page.evaluate("async () => { await fetch('/api/subsonic', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: false }) }); localStorage.removeItem('codetta-heard-card'); location.hash = '#yours'; }")
    page.locator(".heard-card:visible button", has_text="iPhone").first.click()
    sheet = page.locator("dialog[open]")
    sheet.locator("button", has_text="Turn on music app access").click()
    sheet.locator(".heard-copy").nth(1).wait_for()
    page.wait_for_timeout(400)
    copies = sheet.locator(".heard-copy code").all_inner_texts()
    assert not copies[0].endswith("/") and copies[0].startswith("http") and copies[1] == "••••••••••••"  # the password isn't on screen
    get = sheet.locator(".heard-get")
    assert get.get_attribute("href").startswith("https://www.icloud.com/shortcuts/")
    assert rect(get)["bottom"] <= rect(get)["h"]  # no scrolling to reach it
    assert sheet.evaluate("(d) => d.scrollWidth <= d.clientWidth")
    assert not sheet.locator(".heard-shot").is_visible()
    arrow = sheet.locator("summary svg")
    turned = "(s) => new DOMMatrix(getComputedStyle(s).transform).b"
    assert rect(sheet.locator("summary"))["right"] - rect(arrow)["right"] < 2 and arrow.evaluate(turned) == 0
    sheet.locator("summary").click()
    page.wait_for_timeout(500)
    assert arrow.evaluate(turned) > 0.99  # pointing down: it's open
    shot = sheet.locator(".heard-shot")
    shot.evaluate("(i) => i.scrollIntoView()")
    page.wait_for_timeout(700)
    assert shot.evaluate("(i) => i.complete && i.naturalWidth === 640")
    if os.environ.get("LAYOUT_SHOTS"):
        sheet.locator("summary").click()
        page.wait_for_timeout(300)
        page.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"heard-{page.layout}.png"))


@pytest.mark.parametrize("page", ["phone"], indirect=True)
def test_settings_ask_again_when_an_answer_never_comes(page):
    """A request caught by the server restarting may never be answered, nor fail: settings ask once more."""
    asked = []

    def first_never(route):
        asked.append(1)
        if len(asked) > 1:
            route.continue_()
    page.route("**/api/mixes/settings", first_never)
    page.evaluate("""async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js'); (await import(src)).openSettings('listening'); }""")
    page.wait_for_timeout(1500)
    assert page.locator("#set-mixes .loading").count() == 1 and len(asked) == 1
    page.locator("#set-mixes .set-row").first.wait_for(timeout=9000)
    assert len(asked) == 2 and page.locator("#set-mixes .loading").count() == 0


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_four_choices_or_more_are_a_menu(page):
    """Settings: up to three choices sit side by side, on one line; four or more are a drop-down."""
    page.evaluate("""async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js'); (await import(src)).openSettings('general'); }""")
    menu = page.locator("#set-general select[aria-label='Album colours']")
    menu.wait_for()
    page.wait_for_timeout(500)
    for seg in page.locator("#settings-dialog .segmented:visible").all():
        tops = {round(b.bounding_box()["y"]) for b in seg.locator("button").all()}
        assert seg.locator("button").count() <= 3 and len(tops) == 1
    box, body = menu.bounding_box(), page.locator("#set-general").bounding_box()
    assert covered(menu) == "" and box["x"] >= body["x"] and box["x"] + box["width"] <= body["x"] + body["width"]
    assert box["height"] >= (44 if page.layout == "phone" else 30)
    menu.select_option("gradient")
    assert page.evaluate("() => localStorage.getItem('codetta-album-bg')") == "gradient"


@pytest.mark.parametrize("look_page", ["phone", "desktop"], indirect=True)
def test_colour_settings_are_drop_downs_in_the_new_design(look_page):
    """Album colours offers all four choices, Off included, in a drop-down beside Player colours;
    smaller choices stay segmented."""
    pg = look_page
    pg.evaluate("""async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js'); (await import(src)).openSettings('general'); }""")
    album = pg.locator("#set-general select[aria-label='Album colours']")
    album.wait_for()
    assert album.locator("option").all_text_contents() == ["Off", "Solid", "Gradient", "Fluid"]
    assert album.input_value() == "solid"  # the new design's cover colours until Off is chosen
    player = pg.locator("#set-general select[aria-label='Player colours']")
    assert player.locator("option").all_text_contents() == ["Off", "Solid", "Gradient", "Fluid"]
    for seg in pg.locator("#settings-dialog .segmented:visible").all():
        assert seg.locator("button").count() <= 3
    album.select_option("off")
    assert pg.evaluate("() => localStorage.getItem('codetta-album-bg')") == "off"
    album.select_option("fluid")
    assert pg.evaluate("() => localStorage.getItem('codetta-album-bg')") == "fluid"


@pytest.mark.parametrize("look_page", ["phone", "desktop"], indirect=True)
def test_album_colours_work_in_home_and_library_and_off_clears(look_page):
    """A mostly dark cover still brings its colour to Home and Library album pages in the new design;
    Off removes the colour and restores the theme; choosing a colour again brings it back at once."""
    pg = look_page
    from io import BytesIO
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (128, 128), (8, 8, 10))
    d = ImageDraw.Draw(img)
    d.rectangle((40, 20, 90, 70), fill=(55, 50, 50))
    for x in (45, 66):
        d.rectangle((x, 42, x + 10, 68), fill=(240, 70, 130))  # the cover's vivid pink windows sit above the foot
    d.rectangle((0, 79, 128, 128), fill=(18, 24, 16))  # dark grass across the bottom
    buf = BytesIO(); img.save(buf, format="PNG"); png = buf.getvalue()
    pg.route("**/api/art?*", lambda route: route.fulfill(body=png, content_type="image/png"))

    def colours():
        return pg.evaluate("""() => {
          const el = document.querySelector('#album-bg'), cs = getComputedStyle(el);
          const nums = (k) => el.style.getPropertyValue(k).match(/[\\d.]+/g).slice(0, 3).map(Number);
          return { base: nums('--abg-base'), one: nums('--abg-1'), page: cs.getPropertyValue('--abg-base') };
        }""")

    # The fixture opens a Library album folder.
    pg.evaluate("""async () => {
      const base = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, '');
      const { state } = await import(base + 'js/state.js');
      const tools = await import(base + 'js/tools.js');
      localStorage.setItem('codetta-album-bg', 'gradient');
      state.folder.tracks[0].art = { hash: 'probe' };
      tools.renderFolders();
    }""")
    pg.locator("html.album-bg.abg-gradient").wait_for(state="attached")
    c = colours()
    assert c["one"][0] > 180 and c["one"][1] < 120 and c["one"][2] > 80  # pink accent from the upper part
    assert c["base"][0] > c["base"][1] + 20  # tinted with it, not the dark grass at the foot
    assert pg.evaluate("getComputedStyle(document.body).backgroundColor") != "rgb(247, 248, 248)"

    pg.evaluate("""async () => {
      const m = await import(document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/albumbg.js'));
      m.setAlbumBg('off');
    }""")
    pg.locator("html.album-bg").wait_for(state="detached")
    assert pg.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(247, 248, 248)"
    pg.evaluate("""async () => {
      const m = await import(document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/albumbg.js'));
      m.setAlbumBg('solid');
    }""")
    pg.locator("html.album-bg.abg-solid").wait_for(state="attached")

    aid = pg.evaluate("(f) => fetch(`/api/yours/album-of?path=${encodeURIComponent(f)}`).then((r) => r.json()).then((d) => d.id)", ALBUM)
    pg.evaluate("(id) => { location.hash = `#yours/album/${id}`; }", aid)
    pg.locator(".yours-album-actions .btn.primary").wait_for()
    pg.evaluate("""async () => {
      const base = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, '');
      const { state } = await import(base + 'js/state.js');
      const tools = await import(base + 'js/tools.js');
      state.folder.yours.album.cover = { path: 'probe.flac', hash: 'probe' };
      localStorage.setItem('codetta-album-bg', 'fluid');
      tools.renderFolders();
    }""")
    pg.locator("html.album-bg.abg-fluid.abg-moving").wait_for(state="attached")
    c = colours()
    assert c["one"][0] > 180 and c["one"][1] < 120 and c["base"][0] > c["base"][1] + 20


@pytest.mark.parametrize("mode", ["standard", "smart"])
@pytest.mark.parametrize("page", ["phone"], indirect=True)
def test_play_next_can_replace_or_keep_the_order_chosen(page, mode):
    """Standard: a second Play next replaces the first as next. Smart: Play next keeps the order chosen,
    first one next; both also apply to moving waiting songs up with Play next."""
    page.evaluate("(mode) => localStorage.setItem('codetta-next-up', mode)", mode)
    res = page.evaluate("""async () => {
      const base = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, '');
      const { state } = await import(base + 'js/state.js');
      const m = await import(base + 'js/player.js');
      m.pausePlayback();
      const track = (name) => state.folder.tracks.find((t) => t.path.endsWith('/' + name));
      const waiting = () => m.player.order.slice(m.player.pos + 1).map((qi) => m.player.queue[qi].path.split('/').pop());
      m.queueTracks([track('09 Song 9.flac')], true);
      m.queueTracks([track('08 Song 8.flac')], true);
      const added = waiting();
      const qi = m.player.order.find((i, k) => k > m.player.pos && m.player.queue[i].path.endsWith('/07 Song 7.flac'));
      m.queueToNext([qi]);
      return [added, waiting()];
    }""")
    added, moved = res
    if mode == "standard":
        assert added[:2] == ["08 Song 8.flac", "09 Song 9.flac"]
        assert moved[:3] == ["07 Song 7.flac", "08 Song 8.flac", "09 Song 9.flac"]
    else:
        assert added[:2] == ["09 Song 9.flac", "08 Song 8.flac"]
        assert moved[:3] == ["09 Song 9.flac", "08 Song 8.flac", "07 Song 7.flac"]


@pytest.mark.parametrize("look_page", ["phone", "desktop"], indirect=True)
def test_new_design_album_page_keeps_a_widescreen_cover_shape(look_page):
    """A cover wider than square is shown whole on its Home album page in the new design,
    centered and edge to edge, not cropped to a square."""
    pg = look_page
    from io import BytesIO
    from PIL import Image
    buf = BytesIO(); Image.new("RGB", (160, 100), (120, 40, 160)).save(buf, format="PNG"); png = buf.getvalue()
    pg.route("**/api/art?*", lambda route: route.fulfill(body=png, content_type="image/png"))
    aid = pg.evaluate("(f) => fetch(`/api/yours/album-of?path=${encodeURIComponent(f)}`).then((r) => r.json()).then((d) => d.id)", ALBUM)
    pg.evaluate("(id) => { location.hash = `#yours/album/${id}`; }", aid)
    pg.locator(".yours-album-actions .btn.primary").wait_for()

    def cover_ratio():
        return pg.evaluate("""() => {
          const box = document.querySelector('.yours-album-cover'), r = box.getBoundingClientRect();
          return r.width / r.height;
        }""")

    for mode in ("center", "wide"):
        pg.evaluate("(mode) => localStorage.setItem('codetta-album-cover', mode)", mode)
        pg.evaluate("""async () => {
          const base = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, '');
          const { state } = await import(base + 'js/state.js');
          const tools = await import(base + 'js/tools.js');
          state.folder.yours.album.cover = { path: 'probe.flac', hash: 'probe' };
          tools.renderFolderHead();
        }""")
        pg.locator(".yours-album-cover.cover-shape img").wait_for()
        pg.wait_for_timeout(200)
        if mode == "wide" and pg.layout == "desktop":
            # Edge to edge on a computer, the cover fills a wide hero: contain keeps the whole
            # artwork at its own shape instead of cropping it.
            assert pg.locator(".yours-album-cover img").evaluate("(i) => getComputedStyle(i).objectFit") == "contain"
        else:
            assert abs(cover_ratio() - 1.6) < 0.06, mode


@pytest.mark.parametrize("page", ["phone"], indirect=True)
def test_the_music_server_you_pick_is_the_one_saved(page):
    """The kind of server is a drop-down: picking one asks for its own sign-in, and that kind is saved."""
    sent = []

    def saved(route):
        if route.request.method != "PUT":
            return route.continue_()
        sent.append(route.request.post_data_json)
        route.fulfill(json={"kind": "jellyfin", "url": "http://jellyfin:8096", "configured": True, "locked": {}})
    page.route("**/api/mediaserver/settings", saved)

    def on(route):
        d = route.fetch().json()
        next(c for c in d["connections"] if c["id"] == "mediaserver")["enabled"] = True
        route.fulfill(json=d)
    page.route("**/api/connections", on)
    page.reload()
    page.locator(".track-row:not(.head)").first.wait_for()
    page.settle()
    page.evaluate("document.querySelectorAll('dialog[open]').forEach((d) => d.close())")
    page.evaluate("""async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js'); (await import(src)).openSettings('apps'); }""")
    page.wait_for_timeout(1000)
    form = page.locator("#mediaserver-box")
    form.locator("select[name=ms-kind]").select_option("jellyfin")
    assert form.locator("[name=ms-user]").count() == 0
    form.locator("[name=ms-url]").fill("http://jellyfin:8096")
    form.locator("[name=ms-token]").fill("abc")
    form.locator("button[type=submit]").click()
    page.wait_for_timeout(500)
    assert sent and sent[0]["kind"] == "jellyfin" and sent[0]["token"] == "abc"


@pytest.mark.parametrize("page", ["phone"], indirect=True)
def test_a_settings_row_highlights_from_edge_to_edge(page):
    """The pressed row fills its card, side to side, instead of stopping short of its edges."""
    page.evaluate("""async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js'); (await import(src)).openSettings(); }""")
    page.locator(".set-nav-item").first.wait_for()
    page.wait_for_timeout(500)
    for card in page.locator(".set-nav-items").all():
        outer = card.bounding_box()
        for row in card.locator(".set-nav-item").all():
            inner = row.bounding_box()
            assert abs(inner["x"] - outer["x"]) <= 1.5 and abs(inner["width"] - outer["width"]) <= 3


@pytest.mark.parametrize("page", ["phone", "phone-app", "desktop"], indirect=True)
def test_a_playlists_page_is_laid_out_like_an_albums(page):
    """The cover up front, Play in reach above the player, and the rest in the ⋯ menu: reordering, a
    description, a photo of your own for the cover, and back to the mosaic."""
    import io

    from PIL import Image
    paths = [f"{ALBUM}/{n:02d} Song {n}.flac" for n in range(1, 6)]
    pid = page.evaluate("""async (paths) => { const r = await fetch('/api/playlists', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Road trip', paths }) }); return (await r.json()).id; }""", paths)
    try:
        page.evaluate(f"location.hash = '#yours/playlist/{pid}'")
        head = page.locator(".yours-pl-page")
        head.wait_for()
        page.wait_for_timeout(600)
        play = head.locator("button", has_text="Play")
        assert covered(play) == "" and "5 songs" in head.inner_text() and "Updated today" in head.inner_text()
        cover = head.locator(".pl-cover")
        assert rect(cover)["top"] < rect(head.locator("h1"))["top"] + 1
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        more = page.locator(".folder-actions button:visible", has_text="More").first
        if not more.count():
            more = page.locator(".folder-actions button[aria-label='More']:visible").first

        def menu(label):
            more.click()
            page.locator(".tools-menu .tools-item", has_text=label).click()
            page.wait_for_timeout(300)
        menu("Add a description")
        page.locator("dialog[open] textarea").fill("Windows down")
        page.locator("dialog[open] button", has_text="Save").click()
        head.get_by_text("Windows down").wait_for()
        # A photo: cropped here, sent, and shown.
        buf = io.BytesIO()
        Image.new("RGB", (900, 500), (200, 60, 30)).save(buf, "PNG")
        cover.click()
        with page.expect_file_chooser() as chooser:
            page.locator(".tools-menu .tools-item", has_text="Choose a photo").click()
        chooser.value.set_files({"name": "photo.png", "mimeType": "image/png", "buffer": buf.getvalue()})
        cover.locator("img").wait_for()
        page.wait_for_timeout(800)
        assert cover.locator("img").evaluate("(i) => i.complete && i.naturalWidth === 1000")
        if os.environ.get("LAYOUT_SHOTS"):
            page.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"pl-{page.layout}.png"))
        # Reordering has a way out in sight.
        menu("Reorder")
        assert page.locator(".reorder-grip").count() == 5
        page.locator(".folder-actions button", has_text="Done").click()
        assert page.locator(".reorder-grip").count() == 0
        cover.click()
        page.locator(".tools-menu .tools-item", has_text="Remove this cover").click()
        page.wait_for_timeout(600)
        assert cover.locator("img").count() == 0  # these songs have no covers: a note
    finally:
        page.evaluate("(id) => fetch(`/api/playlists/${id}`, { method: 'DELETE' })", pid)


@pytest.mark.parametrize("sound", ["Dolby Atmos", "5.1", "some"])
def test_surround_music_says_so_on_its_album_page(page, sound):
    """An Atmos album has one badge, a 5.1 one has two, and in a mixed album the songs that are have it. All fit."""
    def told(route):
        res = route.fetch()
        d = res.json()
        if d.get("album"):
            q = {"tier": "lossy" if sound != "5.1" else "hires", "label": "Dolby Digital Plus 768" if sound != "5.1" else "Hi-Res", "detail": "The details", "kbps": 768}
            for i, x in enumerate(d["tracks"]):
                if sound != "some" or i % 2 == 0:
                    x["quality"] = {**q, "sound": "5.1" if sound == "5.1" else "Dolby Atmos"}
            d["album"]["quality"] = d["tracks"][1]["quality"] | {"mixed": sound == "some"}
        route.fulfill(response=res, json=d)
    page.route("**/api/yours?*view=album&*", told)
    aid = page.evaluate("async () => (await (await fetch('/api/yours?view=albums')).json()).albums.find((a) => a.name === 'Quiet Harbour').id")
    page.evaluate("(id) => { location.hash = `#yours/album/${id}`; }", aid)
    top = page.locator(".yours-album-meta .q-badge")
    top.first.wait_for()
    page.wait_for_timeout(400)
    assert top.all_text_contents() == {"Dolby Atmos": ["Dolby Atmos"], "5.1": ["Hi-Res", "5.1"], "some": ["Lossless"]}[sound]
    for b in top.all():
        box = b.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= page.viewport_size["width"] and box["height"] <= 24
    rows = page.locator(".tracks .track-row:not(.head) .q-sound")
    if sound == "some":
        assert set(rows.all_text_contents()) == {"Atmos"}
        row = rows.first.locator("xpath=ancestor::div[contains(@class,'track-row')]")
        assert rows.first.is_visible() and row.evaluate("(r) => r.scrollWidth <= r.clientWidth + 1")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    shot(page, f"surround-{sound.replace(' ', '-')}")
    top.first.click()
    page.locator(".toast", has_text="The details" if sound != "some" else "FLAC").wait_for()
    page.unroute("**/api/yours?*view=album&*")


def test_what_you_see_is_yours_to_choose(page):
    """Settings, What you see: each badge, star, heart and name goes (and moves) at once on the album behind it,
    the sample song shows it, and everything comes back."""
    aid = page.evaluate("async () => (await (await fetch('/api/yours?view=albums')).json()).albums.find((a) => a.name === 'Quiet Harbour').id")
    page.route("**/api/popular?*", lambda r: r.fulfill(json={"on": True, "paths": page.evaluate("[...document.querySelectorAll('.track-row[data-path]')].slice(0, 2).map((x) => x.dataset.path)")}))
    page.evaluate("(id) => { location.hash = `#yours/album/${id}`; }", aid)
    page.locator(".tracks .pop-star").first.wait_for()
    assert page.locator(".yours-album-text .rate").count() == 1 and page.locator(".album-tags").count() == 1
    page.evaluate("() => import(new URL('js/settings.js', document.querySelector('script[type=module]').src).href).then((m) => m.openSettings('shown'))")
    box = page.locator("#set-shown")
    sample = box.locator(".sample-songs")
    for part in ("songs", "albums", "tags"):
        box.locator(f"#set-shown-{part} > summary").click()
    sample.wait_for()
    page.wait_for_timeout(500)
    shot(page, "shown-before")
    assert sample.locator(".q-badge").all_text_contents() == ["Hi-Res", "Atmos"]
    for seg in box.locator(".segmented").all():  # three choices, on one line, nothing cut
        assert len({round(b.bounding_box()["y"]) for b in seg.locator("button").all()}) == 1
        assert seg.evaluate("(s) => s.scrollWidth <= s.clientWidth + 1 && [...s.children].every((b) => b.scrollWidth <= b.clientWidth + 1)")
    behind = {"Audio quality badges": ".yours-album-meta .q-badge", "Your star ratings": ".yours-album-text .rate", "Show the row of tags": ".album-tags"}
    for name, what in behind.items():
        assert page.locator(what).count() == 1
        box.locator("label.set-row", has_text=name).click()
        assert page.locator(what).count() == 0
    assert sample.locator(".q-badge").all_text_contents() == ["Atmos"]
    box.locator("label.set-row", has_text="Dolby Atmos and surround").click()
    assert sample.locator(".q-badge").count() == 0
    assert not box.locator("[role=radiogroup][aria-label='Badges']").is_visible()  # no badges: nowhere to put them
    for name, what in {"Hearts": ".heart-btn", "Popular stars": ".pop-star"}.items():
        choice = box.locator(f"[role=radiogroup][aria-label='{name}']")
        choice.get_by_text("On the right", exact=True).click()
        assert sample.locator(f".row-marks {what}").count() >= 1 and page.locator(f".track-row .row-marks {what}").count() >= 2
        choice.get_by_text("Off", exact=True).click()
        assert sample.locator(what).count() == 0 and page.locator(f".track-row {what}").count() == 0
    page.wait_for_timeout(300)
    shot(page, "shown-off")
    page.evaluate("() => history.go(-2)") if page.layout.startswith("phone") else page.locator("#settings-dialog [data-close]:visible").first.click()
    page.wait_for_function("() => !document.querySelector('dialog[open]')")
    page.wait_for_timeout(900)
    shot(page, "shown-album-bare")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    row = page.locator(".track-row[data-path]").first
    row.evaluate("(r) => { const b = r.getBoundingClientRect(); r.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: b.left + 90, clientY: b.top + 20 })); }")
    menu = page.locator(".ctx-menu")
    menu.wait_for()
    assert menu.locator(".rate").count() == 0 and "Favourite" in menu.inner_text()
    page.keyboard.press("Escape")
    # And back: nothing was lost.
    page.evaluate("""async () => { const m = await import(new URL('js/shown.js', document.querySelector('script[type=module]').src).href);
      for (const x of ['quality', 'surround', 'ratings', 'tags']) m.setShows(x, true);
      for (const x of ['heart', 'star']) m.setMarkPlace(x, 'title'); }""")
    page.locator(".tracks .pop-star").first.wait_for()
    assert all(page.locator(x).count() == 1 for x in behind.values()) and page.locator(".track-row .heart-btn").count() >= 2
    # The Library's file names and formats.
    page.evaluate("async () => { const s = new URL('js/shown.js', document.querySelector('script[type=module]').src).href; (await import(s)).setShows('filenames', false); location.hash = '#yours/songs'; }")
    page.locator(".track-row[data-path]").first.wait_for()
    assert page.locator(".track-row .fname:visible").count() == 0
    page.evaluate("async () => { const s = new URL('js/shown.js', document.querySelector('script[type=module]').src).href; (await import(s)).setShows('filenames', true); }")
    page.locator(".track-row .fname:visible").first.wait_for()
    page.unroute("**/api/popular?*")


SHOWN_PAGE = "() => import(new URL('js/settings.js', document.querySelector('script[type=module]').src).href).then((m) => m.openSettings('shown'))"
SHOWN_RESET = """async () => { const m = await import(new URL('js/shown.js', document.querySelector('script[type=module]').src).href);
  m.setLook('everything'); m.setHomeOrder(m.HOME_PARTS.map(([id]) => id)); }"""


def close_settings(page):
    page.evaluate("() => history.go(-2)") if page.layout.startswith("phone") else page.locator("#settings-dialog [data-close]:visible").first.click()
    page.wait_for_function("() => !document.querySelector('dialog[open]')")


def test_a_look_sets_everything_and_undo_puts_it_back(page):
    """What you see: a look is one tap, says it's on until something is changed by hand, and Undo gives back what was there."""
    page.evaluate(SHOWN_PAGE)
    box = page.locator("#set-shown")
    look = lambda name: box.locator(".look-card", has=page.get_by_text(name, exact=True))
    look("Everything").wait_for()
    page.wait_for_timeout(400)
    shot(page, "looks")
    assert look("Everything").get_attribute("aria-pressed") == "true"
    cards = [c.bounding_box() for c in box.locator(".look-card").all()]
    assert all(c["height"] >= 44 and c["x"] + c["width"] <= page.viewport_size["width"] for c in cards)
    look("Library manager").click()
    assert look("Library manager").get_attribute("aria-pressed") == "true"
    assert "hidden" in box.locator("#set-shown-home summary").inner_text() and "All showing" in box.locator("#set-shown-library summary").inner_text()
    assert page.evaluate("localStorage.getItem('codetta-columns')") == "year,genre,bitrate"
    page.locator(".toast-act", has_text="Undo").click()
    assert look("Everything").get_attribute("aria-pressed") == "true" and page.evaluate("localStorage.getItem('codetta-columns')") is None
    look("Player").click()
    lib = box.locator("#set-shown-library")
    lib.locator("summary").click()
    page.wait_for_timeout(300)
    shot(page, "looks-library")
    lib.locator("label.set-row", has_text="File names").click()  # by hand now: no look is on
    assert box.locator(".look-card[aria-pressed=true]").count() == 0
    assert box.evaluate("(b) => b.scrollWidth <= b.clientWidth + 1")
    page.evaluate(SHOWN_RESET)


def test_home_in_your_own_order(page):
    """Home's parts: switched off, moved with the grip (dragged, or the arrow keys) in Settings, or from the menu of a part's title."""
    page.evaluate(SHOWN_RESET)
    page.evaluate("location.hash = '#yours'")
    parts = lambda: page.evaluate("[...document.querySelectorAll('#folders > [data-part]')].map((x) => x.dataset.part)")
    page.locator("#folders [data-part=songs]").wait_for()
    usual = parts()
    assert usual[0] == "quick" and usual.index("albums") < usual.index("songs")
    page.evaluate(SHOWN_PAGE)
    home = page.locator("#set-shown-home")
    home.locator("summary").click()
    page.wait_for_timeout(400)
    shot(page, "home-parts")
    home.locator("label.set-row", has=page.get_by_text("Genres", exact=True)).click()
    assert "genres" not in parts() and "1 hidden" in home.locator("summary").inner_text()
    grip = home.locator(".part-row[data-id=songs] .part-grip")
    grip.focus()
    page.keyboard.press("ArrowUp")
    assert parts().index("songs") < parts().index("albums")
    box = grip.bounding_box()
    assert box["width"] >= 44 and box["height"] >= 44
    rows = lambda: page.evaluate("[...document.querySelectorAll('.part-row')].map((x) => x.dataset.id)")
    grip.scroll_into_view_if_needed()
    box, high = grip.bounding_box(), home.locator(".part-row").first.bounding_box()["height"]
    x, y = box["x"] + 22, box["y"] + 22
    before = rows()
    page.mouse.move(x, y)
    page.mouse.down()
    for i in range(1, 9):
        page.mouse.move(x, y + high * i / 4)
    page.mouse.up()
    assert rows().index("songs") == before.index("songs") + 2 and rows() != before
    assert parts().index("songs") > parts().index("albums") and page.locator(".part-row.dragging").count() == 0
    close_settings(page)
    page.wait_for_timeout(700)
    # From Home itself: a title's own menu.
    title = page.locator("#folders [data-part=albums] h2")
    title.evaluate("(r) => { r.scrollIntoView({ block: 'center' }); const b = r.getBoundingClientRect(); r.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: b.left + 10, clientY: b.top + 10 })); }")
    menu = page.locator(".ctx-menu")
    menu.get_by_text("Hide from Home").wait_for()
    page.wait_for_timeout(900)
    shot(page, "home-title-menu")
    menu.get_by_text("Hide from Home").click()
    page.locator(".toast-act", has_text="Undo").wait_for()
    assert "albums" not in parts()
    page.locator(".toast-act", has_text="Undo").click()
    assert "albums" in parts()
    page.evaluate("async () => { const m = await import(new URL('js/shown.js', document.querySelector('script[type=module]').src).href); for (const [id] of m.HOME_PARTS) m.setShows(`home:${id}`, false); }")
    page.locator(".home-arrange .hint").wait_for()  # nothing left: it says so, with the way back
    page.locator(".home-arrange button").click()
    page.locator("#set-shown-home[open]").wait_for()
    page.evaluate(SHOWN_RESET)
    assert parts() == usual


def test_the_sidebar_and_the_player_with_less_in_them(page):
    """Places and buttons switched off are gone, the ones you need stay, and columns come where there's room."""
    page.evaluate(SHOWN_RESET)
    put = "async ([what, on]) => { const m = await import(new URL('js/shown.js', document.querySelector('script[type=module]').src).href); for (const x of what) m.setShows(x, on); }"
    page.evaluate("location.hash = '#yours/songs'")
    page.locator(".track-row[data-path]").first.wait_for()
    page.evaluate(put, [["side:genres", "side:inbox", "player:format", "player:sleep", "player:autoplay", "player:heart", "player:lyrics", "player:learn", "library:health"], False])
    assert page.locator("[data-place=genres]:visible, [data-place=inbox]:visible").count() == 0
    assert page.locator(".np-fmt:visible, .np-sleep:visible, .np-auto:visible, .np-heart:visible").count() == 0
    if page.layout.startswith("desktop"):
        assert all(page.locator(f".side-nav [data-place={x}]").is_visible() for x in ("home", "library", "albums")) and page.locator("[data-place=settings]").is_visible()
    page.locator(".np-info").click()
    page.locator("#player-dialog[open] .ps-play").wait_for()
    page.wait_for_timeout(900)
    shot(page, "player-less")
    assert page.locator(".ps-fmt:visible, .ps-sleep:visible, .ps-heart:visible, .ps-learn:visible, .ps-lyricline:visible").count() == 0
    play, seek = page.locator(".ps-play").bounding_box(), page.locator(".ps-controls").bounding_box()
    assert abs(play["x"] + play["width"] / 2 - seek["x"] - seek["width"] / 2) <= 2  # Play is still in the middle
    page.evaluate("() => { const d = document.querySelector('#player-dialog'); d.dispatchEvent(new Event('cancel')); d.close(); }")
    page.evaluate(put, [["column:year", "column:genre", "column:bitrate", "column:changed"], True])
    page.wait_for_timeout(300)
    wide = page.evaluate("innerWidth > 1180")
    assert (page.locator(".track-row.head .col-extra:visible").count() == 4) == wide
    if wide:
        head, row = (page.locator(f".track-row{x} .col-bitrate").first.bounding_box() for x in (".head", "[data-path]"))
        assert abs(head["x"] - row["x"]) < 1 and "kbps" in page.locator(".track-row[data-path] .col-bitrate").first.inner_text()
        shot(page, "columns")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.evaluate(SHOWN_RESET)


def test_a_browser_that_cant_play_dolby_says_so(page):
    said = page.evaluate("""async () => {
      const app = document.querySelector('script[type=module]');
      const { canPlay, playAll } = await import(new URL('js/player.js', app.src));
      const song = { path: 'x.m4a', name: 'x.m4a', format: 'm4a', codec: 'ec-3', tags: {} };
      const can = document.createElement('audio').canPlayType('audio/mp4; codecs="ec-3"') !== '';
      const same = canPlay(song) === can;
      if (!can) await playAll([song]);
      return { same, can, text: [...document.querySelectorAll('.toast')].map((t) => t.textContent).join(' ') };
    }""")
    assert said["same"] and (said["can"] or "can't play Dolby files" in said["text"])


def test_recreate_says_how_long_settings_makes_a_mix(page):
    """"As in Settings" names the length it stands for, and picking another one remakes the mix with it."""
    page.evaluate("location.hash = '#yours/mix/new'")
    rows = page.locator(".tracks .track-row:not(.head)")
    rows.first.wait_for()
    try:
        page.locator("[aria-label='Recreate']:visible").first.click()
        page.locator(".tools-menu [role=menuitem]", has_text="Recreate…").click()
        length = page.locator("dialog[open] .recreate-form select")
        length.wait_for()
        assert length.locator("option:checked").text_content() == "As in Settings (50 songs)"
        page.wait_for_timeout(500)
        assert covered(length) == "" and covered(page.locator("#confirm-ok")) == ""
        shot(page, "recreate")
        length.select_option("m60")
        with page.expect_response(lambda r: r.url.endswith("/api/mixes/new/recreate")) as got:
            page.locator("#confirm-ok").click()
        assert got.value.json()["recreate"]["length"] == {"minutes": 60}
    finally:
        page.evaluate("fetch('/api/mixes/new/recreate', { method: 'DELETE' })")


@pytest.mark.parametrize("page", ["phone-app", "phone", "desktop"], indirect=True)
def test_a_playlist_is_filled_sorted_and_copied_from_its_own_page(page):
    """An empty playlist starts with Add songs: tap to add, tap again to take it back. Its menu is about the playlist
    (the tag tools are a page further in), opens where there's room, and closes with Escape or when you move on."""
    make = """async ([name, paths]) => (await (await fetch('/api/playlists', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, paths }) })).json()).id"""
    pid = page.evaluate(make, ["Road trip", []])
    page.evaluate("document.querySelector('.now-playing .np-play').click()")
    titles = lambda: page.locator(".tracks .track-row:not(.head) .main-text").all_text_contents()  # noqa: E731
    more, menu = page.locator(".pl-more"), page.locator(".tools-menu")
    undo = page.locator(".toast .toast-act")
    try:
        page.evaluate(f"location.hash = '#yours/playlist/{pid}'")
        start = page.locator(".yours-pl-page .pl-start .primary")
        start.wait_for()
        page.wait_for_timeout(500)
        assert covered(start) == ""
        shot(page, "pl2-empty")
        start.click()
        sheet = page.locator("dialog.add-sheet[open]")
        sheet.locator("input[type=search]").fill("song")
        page.wait_for_function("() => document.querySelectorAll('.add-list .add-row').length >= 12 && !document.querySelector('.add-head')")
        page.wait_for_timeout(500)
        # What matters is the order they're tapped in.
        for n in (10, 3, 7, 1):
            sheet.locator(f'.add-row[data-path$="/{n:02d} Song {n}.flac"]').click()
        gone = sheet.locator('.add-row[data-path$="/07 Song 7.flac"]')
        assert gone.get_attribute("aria-pressed") == "true"
        gone.click()
        assert gone.get_attribute("aria-pressed") == "false"
        assert sheet.evaluate("(d) => d.scrollWidth <= d.clientWidth") and covered(page.locator("#confirm-ok")) == "" and covered(sheet.locator("input")) == ""
        shot(page, "pl2-add")
        page.locator("#confirm-ok").click()
        page.wait_for_function("() => document.querySelectorAll('.tracks .track-row:not(.head)').length === 3")
        page.wait_for_timeout(700)
        assert titles() == ["Song 10", "Song 3", "Song 1"]
        if page.layout != "desktop":
            assert "Northern Lights" in page.locator(".tracks .track-row:not(.head)").first.inner_text()  # who it's by, not the file
        assert ".flac" not in page.locator(".tracks").inner_text()
        row = [rect(b) for b in page.locator(".folder-actions > button:visible").all()]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth") and max(r["right"] for r in row) <= page.viewport_size["width"]
        more.scroll_into_view_if_needed()
        more.click()
        page.wait_for_timeout(400)
        shot(page, "pl2-menu")
        names = menu.locator("[role=menuitem]").evaluate_all("(els) => els.map((e) => e.dataset.item)")
        assert names == ["Play next", "Add to queue", "Sort songs", "Reorder", "Rename", "Add a description", "Change the cover…", "More", "Tags of these songs", "Delete playlist"]
        assert menu.bounding_box()["height"] > 300
        _on_screen(page, menu)
        page.keyboard.press("Escape")
        assert menu.count() == 0
        more.click()
        menu.get_by_role("menuitem", name="Tags of these songs").click()
        page.wait_for_timeout(300)
        assert menu.get_by_text("Find & replace").count() == 1 and menu.get_by_text("Refresh library").count() == 0
        menu.locator(".tools-back").click()
        menu.get_by_role("menuitem", name="Sort songs").click()
        menu.get_by_role("menuitem", name="Title").click()
        page.wait_for_function("() => document.querySelector('.tracks .track-row:not(.head) .main-text').textContent === 'Song 1'")
        assert titles() == ["Song 1", "Song 3", "Song 10"]
        undo.click()
        page.wait_for_function("() => document.querySelector('.tracks .track-row:not(.head) .main-text').textContent === 'Song 10'")
        # Put in a folder, from its own page.
        more.click()
        menu.get_by_role("menuitem", name="More").click()
        page.wait_for_timeout(300)
        shot(page, "pl2-more")
        menu.get_by_role("menuitem", name="Put in a folder").click()
        menu.get_by_role("menuitem", name="New folder…").wait_for()
        page.keyboard.press("Escape")
        more.click()
        menu.get_by_role("menuitem", name="More").click()
        menu.get_by_role("menuitem", name="Make a copy").click()
        page.locator(".yours-pl-page h1", has_text="Road trip (copy)").wait_for()
        page.wait_for_function("() => document.querySelectorAll('.tracks .track-row:not(.head)').length === 3")
        assert titles() == ["Song 10", "Song 3", "Song 1"]
        more.click()
        menu.wait_for()
        page.evaluate("location.hash = '#yours'")
        page.locator(".yours-pls").wait_for()
        assert menu.count() == 0  # it was about the other page
        # Adding what's already there says so, and one Undo takes back what was added.
        page.evaluate("location.hash = '#yours/songs'")
        page.locator(".track-row:not(.head)").nth(2).wait_for()
        page.wait_for_timeout(500)
        page.evaluate("""async (id) => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/addsongs.js');
          await (await import(src)).addToPlaylist({ id, name: 'Road trip' }, ['%s/03 Song 3.flac', '%s/05 Song 5.flac']); }""" % (ALBUM, ALBUM), pid)
        page.locator(".toast", has_text="1 already there").wait_for()
        count = lambda: page.evaluate("(id) => fetch(`/api/yours?view=playlist&id=${id}`).then((r) => r.json()).then((d) => d.tracks.length)", pid)  # noqa: E731
        assert count() == 4
        page.locator(".toast", has_text="1 already there").locator(".toast-act").click()
        page.wait_for_timeout(500)
        assert count() == 3
    finally:
        page.evaluate("""async () => { for (const p of (await (await fetch('/api/yours')).json()).playlists) if (p.name.startsWith('Road trip')) await fetch(`/api/playlists/${p.id}`, { method: 'DELETE' }); }""")


@pytest.mark.parametrize("page", ["phone-app", "phone"], indirect=True)
def test_the_song_recognition_card_greets_you_until_its_closed(page):
    """Right under Home's greeting, so it's seen; closed, it stays closed, and Settings always has it."""
    page.evaluate("localStorage.removeItem('codetta-heard-card'); location.hash = '#yours'")
    card = page.locator("#browser .heard-card")
    card.wait_for()
    page.wait_for_timeout(500)
    below = page.locator(".yours-quick, .yours-tiles").first
    assert rect(page.locator("#folder-head h1"))["bottom"] <= rect(card)["top"] and rect(card)["bottom"] <= rect(below)["top"]
    if os.environ.get("LAYOUT_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"card-{page.layout}.png"))
    card.locator(".heard-close").click()
    page.locator(".toast", has_text="Settings").wait_for()
    page.reload()
    page.locator(".yours-quick, .yours-tiles").first.wait_for()
    page.wait_for_timeout(500)
    assert card.count() == 0
    page.evaluate("""async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js'); (await import(src)).openSettings('apps'); }""")
    page.locator("#set-heard button", has_text="iPhone Shortcut").click()
    page.locator(".heard-get").wait_for()
    page.evaluate("localStorage.removeItem('codetta-heard-card')")


@pytest.mark.parametrize("page", ["phone", "phone-app", "desktop"], indirect=True)
def test_albums_and_songs_can_be_sorted(page):
    """A chip beside the title says how the page is sorted; its menu picks another way and turns it round,
    the page remembers, and it plays in the order shown. Songs and Albums each keep their own."""
    titles = lambda: page.evaluate("[...document.querySelectorAll('#tracks .track-row:not(.head), #folders .yours-song')].slice(0, 60).map((r) => r.dataset.path).filter((p) => p.includes('Quiet Harbour'))")  # noqa: E731
    chip = page.locator(".sort-chip")

    def pick(label):
        chip.click()
        page.locator(".sort-menu .tools-item", has_text=label).click()
        page.wait_for_timeout(700)
    page.evaluate("location.hash = '#yours/songs'")
    chip.wait_for()
    page.wait_for_timeout(500)
    assert chip.inner_text().split() == ["Artist", "↓"] and page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    pick("Title")
    assert [p.rsplit(" ", 1)[1] for p in titles()[:3]] == ["1.flac", "10.flac", "11.flac"]
    pick("Z to A")
    assert chip.inner_text().split() == ["Title", "↑"] and titles()[0].endswith("Song 9.flac")
    page.reload()
    chip.wait_for()
    page.wait_for_timeout(700)
    assert chip.inner_text().split() == ["Title", "↑"] and titles()[0].endswith("Song 9.flac")
    page.evaluate("location.hash = '#yours/albums'")
    page.locator('[data-name="Quiet Harbour"]').first.wait_for()
    page.wait_for_timeout(400)
    assert chip.inner_text().split() == ["Artist", "↓"]  # Albums has its own
    if os.environ.get("LAYOUT_SHOTS"):
        chip.click()
        page.wait_for_timeout(300)
        page.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"sort-{page.layout}.png"))
        page.keyboard.press("Escape")


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_a_playlists_page_can_be_played(page):
    """Play and Shuffle come first on a playlist's page, and its buttons never run off a phone's screen."""
    paths = [f"{ALBUM}/{n:02d} Song {n}.flac" for n in (4, 5, 6)]
    pid = page.evaluate("""async (paths) => { const r = await fetch('/api/playlists', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Road trip', paths }) }); return (await r.json()).id; }""", paths)
    try:
        page.evaluate(f"location.hash = '#yours/playlist/{pid}'")
        play = page.locator(".yours-pl-page button", has_text="Play")
        play.wait_for()
        page.wait_for_timeout(500)
        assert covered(play) == "" and page.locator(".yours-pl-page button", has_text="Shuffle").is_enabled()
        assert page.evaluate("[...document.querySelectorAll('.yours-pl-page .btn')].every((b) => b.getBoundingClientRect().right <= innerWidth)")
        play.click()
        page.wait_for_timeout(300)
        queued = page.evaluate("""() => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/player.js');
          return import(src).then((m) => Array.from({ length: 50 }, (_, i) => m.queueSong(i)).filter(Boolean).map((t) => t.path)); }""")
        assert paths[2] in queued and set(queued) <= set(paths)  # this playlist, and only it (the first is playing, not waiting)
    finally:
        page.evaluate("(id) => fetch(`/api/playlists/${id}`, { method: 'DELETE' })", pid)


@pytest.mark.parametrize("page", ["phone", "phone-app", "desktop"], indirect=True)
def test_sharing_a_playlist_and_opening_one_shared_with_you(page):
    """A playlist's page says Private; its Sharing sheet turns that round and keeps a list out of music apps.
    What someone else shares is on Home, with a page to play it and save a copy, and nothing to change it."""
    paths = [f"{ALBUM}/{n:02d} Song {n}.flac" for n in range(1, 6)]
    pid = page.evaluate("""async (paths) => { const r = await fetch('/api/playlists', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Road trip', paths }) }); return (await r.json()).id; }""", paths)
    page.route("**/api/lists/*/sharing", lambda r: r.fulfill(json={**r.fetch().json(), "others": True}))  # as if there were others here
    theirs = {"who": "0123456789abcdef", "key": "7", "name": "Sunday morning", "by": "Sam", "tracks": 5, "cover": ""}
    page.route("**/api/yours", lambda r: r.fulfill(json={**r.fetch().json(), "shared": [theirs]}))
    page.route(f"**/api/shared/{theirs['who']}/7", lambda r: r.fulfill(json={**theirs, "comment": "Slow ones", "changed": time.time(), "smart": False, "total": 5, "plays": {}, "starred": [],
               "tracks": page.request.get(f"{page.url.split('#')[0]}api/yours?view=playlist&id={pid}").json()["tracks"]}))
    try:
        page.evaluate(f"location.hash = '#yours/playlist/{pid}'")
        button = page.locator(".share-btn")
        button.wait_for()
        page.wait_for_timeout(500)
        assert button.inner_text().strip() == "Private" and covered(page.locator(".yours-pl-page button", has_text="Play")) == ""
        button.click()
        sheet = page.locator("dialog[open]")
        everyone = sheet.locator("button", has_text="Everyone here")
        everyone.click()
        page.wait_for_timeout(400)
        assert everyone.get_attribute("aria-checked") == "true" and sheet.evaluate("(d) => d.scrollWidth <= d.clientWidth")
        if os.environ.get("LAYOUT_SHOTS"):
            page.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"share-{page.layout}.png"))
        sheet.locator("button", has_text="Only in Codetta").click()
        page.wait_for_timeout(300)
        sheet.locator("button", has_text="Done").click()
        page.wait_for_timeout(800)
        assert button.inner_text().strip() == "Shared"
        assert page.evaluate(f"fetch('/api/lists/{pid}/sharing').then((r) => r.json()).then((d) => [d.shared, d.apps])") == [True, False]
        # Someone else's, from Home.
        page.evaluate("location.hash = '#yours'")
        card = page.locator(".yours-pl", has_text="Sunday morning")
        card.wait_for()
        assert "By Sam" in card.inner_text()
        card.click()
        head = page.locator(".yours-pl-page")
        head.locator("button", has_text="Save a copy").wait_for()
        page.wait_for_timeout(600)
        assert "By Sam" in head.inner_text() and "Slow ones" in head.inner_text() and covered(head.locator("button", has_text="Play")) == ""
        assert page.locator(".track-row:not(.head)").count() == 5 and page.locator(".share-btn, button.pl-cover").count() == 0
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if os.environ.get("LAYOUT_SHOTS"):
            page.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"theirs-{page.layout}.png"))
        page.reload()  # its address stands on its own
        head.locator("button", has_text="Save a copy").wait_for()
    finally:
        page.evaluate("(id) => fetch(`/api/playlists/${id}`, { method: 'DELETE' })", pid)


@pytest.mark.parametrize("page", ["desktop"], indirect=True)
def test_a_sideways_row_glides_with_a_mouse(page):
    """The wheel over a shelf moves it smoothly; a drag carries on a little when let go;
    at its end the page scrolls instead; a click on a card is still a click."""
    page.add_style_tag(content=".yours-shelf { grid-auto-columns: 640px !important; }")  # a small library: rows long enough to scroll
    page.evaluate("location.hash = '#yours'")
    page.locator(".yours-shelf").first.wait_for()
    page.wait_for_timeout(800)
    shelf = page.evaluate_handle("[...document.querySelectorAll('#browser .yours-shelf')].find((e) => e.scrollWidth > e.clientWidth + 100)").as_element()
    assert shelf, "no shelf long enough"
    shelf.evaluate("(s) => s.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(300)
    box = shelf.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + 60
    page.mouse.move(x, y)
    shelf.evaluate("(s) => { window.__at = [s.scrollLeft]; const see = () => { window.__at.push(s.scrollLeft); window.__see = requestAnimationFrame(see); }; see(); }")
    top = page.evaluate("document.getElementById('browser').scrollTop")
    page.mouse.wheel(0, 100)
    page.wait_for_timeout(1200)
    at = page.evaluate("cancelAnimationFrame(window.__see), window.__at")
    steps = [b - a for a, b in zip(at, at[1:], strict=False) if abs(b - a) > 0.01]
    assert at[-1] > 0 and len(steps) >= 5 and max(map(abs, steps)) < 90, (at[-1], steps[:12])  # many small moves, no jump
    assert all(s > 0 for s in steps)  # one way: never yanked back
    assert page.evaluate("document.getElementById('browser').scrollTop") == top
    assert shelf.evaluate("(s) => !s.classList.contains('gliding')")
    # A quick drag back, let go while moving.
    here = shelf.evaluate("(s) => s.scrollLeft")
    page.mouse.down()
    for i in range(1, 6):
        page.mouse.move(x + i * 14, y)
        page.wait_for_timeout(12)
    page.mouse.up()
    dragged = shelf.evaluate("(s) => s.scrollLeft")
    page.wait_for_timeout(1000)
    assert shelf.evaluate("(s) => s.scrollLeft") <= dragged < here and "#yours" in page.url and "album" not in page.url  # not a click
    # All the way to the end: then the wheel is the page's again.
    shelf.evaluate("(s) => { s.scrollLeft = s.scrollWidth; }")
    page.wait_for_timeout(300)
    page.mouse.wheel(0, 240)
    page.wait_for_timeout(600)
    moved = page.evaluate("(t) => { const b = document.getElementById('browser'); return b.scrollTop > t || b.scrollTop >= b.scrollHeight - b.clientHeight - 1; }", top)
    assert moved


@pytest.mark.parametrize("page", ["desktop"], indirect=True)
def test_an_artists_name_leads_to_them(page):
    """With a mouse: in the player bar, Up next and Home's rows and cards. Home opens their page, the Library
    their folder; anywhere else on the row still plays or opens it."""
    def went(js):  # (wait_for_function needs eval in Firefox, which the page's CSP forbids)
        for _ in range(60):
            if page.evaluate(js):
                return
            page.wait_for_timeout(100)
        raise AssertionError(page.url)
    bar = page.locator("#now-playing .np-artist")
    bar.click()  # in the Library
    went("decodeURIComponent(location.hash) === '#/Northern Lights'")
    page.evaluate("location.hash = '#yours'")
    page.locator(".yours-shelf, .yours-rows").first.wait_for()
    if page.locator('#now-playing .np-play[aria-label="Pause"]').count():
        page.locator("#now-playing .np-play").click()  # the test's songs last a second: hold it on this one
    page.wait_for_timeout(300)
    playing = page.locator("#now-playing .np-title").inner_text()
    bar.click()  # in Home
    went("location.hash.includes('artist')")
    assert page.locator("#player-dialog[open]").count() == 0
    page.evaluate("location.hash = '#yours/albums'")
    name = page.locator(".yours-card .name-link", has_text="Northern Lights").first
    name.click()
    went("location.hash.includes('artist')")
    assert page.locator("#now-playing .np-title").inner_text() == playing  # nothing started
    # Up next, in the panel beside the page.
    page.evaluate("location.hash = '#yours'")
    if not page.locator(".ps-item-artist:visible").count():
        page.locator("#now-playing .np-panel-btn").click()
        page.wait_for_timeout(500)
    link = page.locator(".ps-item-artist.name-link:visible").first
    link.click()
    went("location.hash.includes('artist')")
    assert page.locator("#now-playing .np-title").inner_text() == playing
    page.locator(".ps-item-title:visible").first.click()  # the rest of the row plays it
    page.wait_for_timeout(400)
    assert page.locator("#now-playing .np-title").inner_text() != playing


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_recent_searches_in_the_empty_box(page):
    """What you picked or typed is at the top of the empty search box's menu; each can be removed, or all."""
    box = page.locator(".topbar .search input")
    box.click()
    box.fill("quiet harbour")
    page.locator("#bang-suggest .sg-top, #bang-suggest .sg-row").first.click()  # the album
    page.wait_for_timeout(700)
    box.click()
    box.fill("artist: Northern")
    page.wait_for_timeout(200)
    box.press("Enter")
    page.wait_for_timeout(700)
    page.evaluate("location.hash = '#yours'")
    page.wait_for_timeout(700)
    box.fill("")
    box.click()
    rows = page.locator("#bang-suggest .sg-recent")
    rows.first.wait_for()
    assert [t.split("\n")[0] for t in rows.all_inner_texts()] == ["artist: Northern", "Quiet Harbour"]
    page.wait_for_timeout(350)
    menu, size = page.locator("#bang-suggest").bounding_box(), page.viewport_size
    assert menu["x"] >= 0 and menu["x"] + menu["width"] <= size["width"] + 1 and menu["y"] + menu["height"] <= size["height"]
    rows.first.locator(".sg-forget").click()
    page.wait_for_timeout(200)
    assert rows.count() == 1
    rows.first.locator(".sg-row").click()
    page.wait_for_timeout(700)
    assert "Quiet" in page.locator("#folder-head h1").first.inner_text()
    box.click()
    page.locator("#bang-suggest .sg-recent-head .link-btn").click()
    page.wait_for_timeout(200)
    assert rows.count() == 0 and page.locator("#bang-suggest .bang-suggest-item").count() > 0


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_replace_file_compares_first(page):
    """Replace file…: pick, see both, cancel. The window fits, and its buttons are on screen."""
    row = page.locator(".track-row:not(.head)").nth(2)
    row.evaluate("""(r) => { const b = r.getBoundingClientRect();
      r.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: b.x + 60, clientY: b.y + 20 })); }""")
    with page.expect_file_chooser() as chooser:
        page.get_by_role("menuitem", name="Replace file…").click()
    chooser.value.set_files(FIXTURES_DIR / "sample.mp3")
    page.locator("#confirm-dialog.swap-dialog[open]").wait_for()
    page.wait_for_timeout(400)
    assert page.locator(".swap-side").count() == 2 and page.locator(".swap-warning").count() >= 1  # an MP3 for a FLAC: said
    box = page.locator("#confirm-dialog").bounding_box()
    size = page.viewport_size
    assert box["x"] >= 0 and box["x"] + box["width"] <= size["width"] + 1 and box["y"] >= 0
    assert page.locator("#confirm-body").evaluate("(b) => b.scrollWidth <= b.clientWidth + 1")
    ok = page.locator("#confirm-ok").bounding_box()
    assert ok["y"] + ok["height"] <= size["height"]
    page.locator("#confirm-cancel").click()
    page.wait_for_timeout(400)
    assert page.locator("#confirm-dialog[open]").count() == 0


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_the_line_under_an_albums_title_is_level(page):
    """The artist (with their picture), the year and the length sit on one line of text."""
    feet = """[...document.querySelectorAll('.album-meta')].filter((p) => p.querySelector('.artist-link') && p.getClientRects().length).map((p) => {
      const base = (el) => { const m = document.createElement('span'); m.style.display = 'inline-block'; el.append(m); const y = m.getBoundingClientRect().bottom; m.remove(); return y; };
      const av = p.querySelector('.artist-av')?.getBoundingClientRect(), t = p.querySelector('.artist-link-text').getBoundingClientRect();
      const probe = document.createElement('span'); probe.textContent = 'x'; p.querySelector('.artist-link').closest('b, .album-meta > *').after(probe);
      const y = base(probe); probe.remove();
      return [base(p.querySelector('.artist-link-text')), y, av ? (av.top + av.bottom) / 2 - (t.top + t.bottom) / 2 : 0]; })"""
    def with_cover(route):  # that line is drawn for an album with a cover
        res = route.fetch()
        d = res.json()
        for t in d.get("tracks", []):
            t["art"] = {"hash": "x", "mime": "image/png", "size": 1}
        route.fulfill(response=res, json=d)
    page.route("**/api/browse*", with_cover)
    page.reload()
    page.locator(".album-meta .artist-av").first.wait_for()
    page.wait_for_timeout(900)
    got = page.evaluate(feet)
    assert got and all(abs(a - b) <= 0.6 and abs(c) <= 1.5 for a, b, c in got), got


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_a_long_row_of_genres_stays_on_the_page(page):
    """A genre family's genres: the row ends where the page does, scrolls, and fades only where there's more."""
    names = [f"Some Genre {n}" for n in range(30)]

    def family(route):
        res = route.fetch(url=route.request.url.split("?")[0] + "?view=genres")
        route.fulfill(response=res, json={"name": "Hip-Hop", "members": [{"name": n, "songs": 3} for n in names], "albums": [], "tracks": [], "plays": {}, "starred": [], "total": 0})
    page.route("**/api/yours?view=family*", family)
    page.evaluate("location.hash = '#yours/family/Hip-Hop'")
    row = page.locator(".family-genres")
    row.wait_for()
    page.wait_for_timeout(500)
    at = lambda: row.evaluate("(r) => ({ w: r.clientWidth, all: r.scrollWidth, x: r.scrollLeft, right: r.getBoundingClientRect().right, cls: r.className })")  # noqa: E731
    a = at()
    edge = page.locator("#browser").bounding_box()
    assert a["all"] > a["w"] + 200 and a["right"] <= edge["x"] + edge["width"] + 1 and a["w"] <= 1200
    assert "more-after" in a["cls"] and "more-before" not in a["cls"]
    if page.layout == "desktop":  # the wheel turns it
        box = row.bounding_box()
        page.mouse.move(box["x"] + 200, box["y"] + 15)
        page.mouse.wheel(0, 300)
        page.wait_for_timeout(900)
        assert at()["x"] > 200 and "more-before" in at()["cls"]
    row.evaluate("(r) => { r.scrollLeft = r.scrollWidth; }")
    page.wait_for_timeout(500)
    assert "more-after" not in at()["cls"] and "more-before" in at()["cls"]


@pytest.mark.parametrize("page", ["phone", "tablet", "desktop"], indirect=True)
def test_the_activity_page(page):
    """Activity: from the sidebar or the account menu; a change unfolds, is undone there, and searches keep the box."""
    path = page.evaluate("document.querySelectorAll('.track-row[data-path]')[4].dataset.path")
    page.evaluate("""(p) => fetch('/api/tracks', { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paths: [p], changes: { mood: ['Sleepy ' + Date.now()] } }) }).then((r) => r.ok)""", path)
    if page.layout == "desktop":
        page.locator(".side-link", has_text="Activity").click()
        page.locator('.side-link[aria-current="page"]', has_text="Activity").wait_for()
    else:
        page.evaluate("location.hash = '#/'")  # (signed in, it's in the account menu too)
        page.locator("#folder-head h1", has_text="Library").wait_for()
        page.locator(".folder-actions .tool-more:visible, .folder-actions .tool-desktop[aria-label='More']:visible").first.click()
        page.locator(".tools-menu button", has_text="Activity").click()
    page.locator(".al-entry").first.wait_for()
    page.wait_for_timeout(500)
    assert page.url.endswith("#activity")
    first = page.locator(".al-entry").first
    assert first.locator(".al-where").inner_text() == "Northern Lights / Quiet Harbour (2019)"
    first.locator(".al-main").click()
    assert "Sleepy" in first.locator(".al-details").inner_text()
    assert page.evaluate("document.getElementById('browser').scrollWidth <= document.getElementById('browser').clientWidth + 1")
    undo = first.locator(".al-undo").bounding_box()
    assert undo["x"] + undo["width"] <= page.viewport_size["width"] and undo["height"] >= (44 if page.layout == "phone" else 28)
    first.locator(".al-undo").click()
    page.locator(".al-entry:first-child .al-undo[aria-label^='Redo']").first.wait_for()
    box = page.locator(".al-search")
    box.click()
    box.type("sleepy", delay=60)
    page.wait_for_timeout(700)
    assert page.evaluate("document.activeElement.className") == "al-search" and page.locator(".al-entry").count() >= 1
    box.fill("zzz nothing")
    page.locator(".al .empty").wait_for()


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_favourites_in_sync_in_settings(page):
    """The card: linking, what a sync did, what's only on one side, and the question when many went at once."""
    linked = {"on": True, "username": "gav", "server": True, "url": "http://navidrome:4533", "running": False, "last": time.time(), "error": "",
              "together": 212, "result": {"here": 3, "there": 12, "gone_here": 0, "gone_there": 1}, "held": None, "unmatched": 2, "examples": ["Rain · Band", "Snow · Band"]}
    answers = {"GET": {"on": False, "username": "", "server": False, "url": "", "running": False, "last": 0, "error": "", "together": 0, "result": {}, "held": None, "unmatched": 0, "examples": []}}
    sent = []

    def answer(route):
        req = route.request
        if req.method != "GET":
            sent.append((req.method, req.url.rsplit("/api/", 1)[1], req.post_data_json))
            answers["GET"] = linked | ({"held": {"side": "here", "count": 140}} if req.method == "PUT" else {})
        route.fulfill(json=answers["GET"])
    page.route("**/api/navidrome/sync**", answer)
    page.locator("#account-btn").click()
    page.locator("#settings-dialog[open], dialog[open]").first.wait_for()
    tab = page.locator('[data-goto="listening"], [data-section-link="listening"], button:has-text("Listening")')
    tab.locator("visible=true").first.click()
    card = page.locator("#set-favsync")
    card.locator("form").wait_for()
    card.scroll_into_view_if_needed()
    fields = card.locator("input")
    assert fields.count() == 3
    if page.layout == "phone":
        assert fields.first.evaluate("(e) => parseFloat(getComputedStyle(e).fontSize)") >= 16
    for i, text in enumerate(("http://navidrome:4533", "gav", "pw")):
        fields.nth(i).fill(text)
    card.locator("button", has_text="Start syncing").click()
    card.locator(".fs-held").wait_for()
    assert sent[0] == ("PUT", "navidrome/sync", {"url": "http://navidrome:4533", "username": "gav", "password": "pw"})
    assert "140 of your favourites are gone from Navidrome" in card.inner_text()
    edge = card.evaluate("(c) => { const r = c.getBoundingClientRect().right; return [...c.querySelectorAll('p, button')].filter((e) => e.getBoundingClientRect().right > r).map((e) => e.textContent); }")
    assert edge == []
    if os.environ.get("LAYOUT_SHOTS"):
        card.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"favsync-{page.layout}.png"))
    card.locator("button", has_text="No, put them back").click()
    page.wait_for_timeout(500)
    text = card.inner_text()
    assert sent[1] == ("POST", "navidrome/sync/answer", {"remove": False}) and card.locator(".fs-held").count() == 0
    assert "212 favourites in both" in text and "3 added here, 12 added in Navidrome, 1 removed in Navidrome" in text
    card.locator("summary").click()
    assert "Snow · Band" in card.inner_text() and card.evaluate("(e) => e.scrollWidth <= e.clientWidth + 1")


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_every_settings_page_is_spaced_alike(page):
    """A group's name, the line under it and the text in its card share a left edge, and the gaps are the same everywhere."""
    page.locator("#account-btn").click()
    page.locator("#settings-dialog[open]").wait_for()
    pages = page.evaluate("[...document.querySelectorAll('#set-nav-list [data-section]')].map((b) => b.dataset.section)")
    assert len(pages) >= 9
    odd = []
    for name in pages:
        page.locator(f'#set-nav-list [data-section="{name}"]').click()
        page.wait_for_timeout(900)
        rows = page.evaluate("""() => {
          const sec = [...document.querySelectorAll('#settings-dialog .set-section')].find((s) => !s.hidden), left = sec.getBoundingClientRect().left;
          let end = null;
          return [...sec.querySelectorAll('.set-group, .set-lead, .set-card')].filter((e) => e.getClientRects().length && !e.parentElement.closest('.set-card')).map((e) => {
            const r = e.getBoundingClientRect(), card = e.classList.contains('set-card'), s = getComputedStyle(e);
            const gap = end === null ? null : Math.round(r.top - end);
            end = r.bottom;
            return { kind: card ? 'card' : e.classList.contains('set-lead') ? 'lead' : 'group', gap, what: (e.id || e.textContent).trim().slice(0, 30),
              text: Math.round(r.left - left + (card ? parseFloat(s.paddingLeft) + parseFloat(s.borderLeftWidth) : 0)) }; }); }""")
        for before, row in zip([None, *rows], rows, strict=False):
            want = None if before is None else 28 if row["kind"] == "group" else 6 if (before["kind"], row["kind"]) == ("group", "lead") else 10
            if row["text"] != 17 or (want is not None and abs(row["gap"] - want) > 1):
                odd.append((name, want, row))
        if page.layout == "phone":
            page.locator("#set-back").click()
            page.wait_for_timeout(450)
    assert odd == []


def test_a_search_for_a_match_can_be_stopped(page):
    """Match opens with a search. Listen and Stop both work while it's under way, on screen and not covered."""
    asked = []
    page.route("**/api/musicbrainz/search", lambda r: asked.append(("search", r)))  # never answered
    page.route("**/api/musicbrainz/identify", lambda r: asked.append(("identify", r)))
    page.route("**/api/musicbrainz/stop", lambda r: (asked.append(("stop", r)), r.fulfill(status=204)))
    page.evaluate("""async (folder) => {
        const at = (file) => new URL(file, document.querySelector('script[type=module]').src).href;
        const { state } = await import(at('js/state.js'));
        for (const c of state.connections.connections) if (['musicbrainz', 'acoustid'].includes(c.id)) c.enabled = true;
        const { openMusicBrainzFor } = await import(at('js/musicbrainz.js'));
        openMusicBrainzFor({ body: { folder }, label: 'this folder' });
    }""", ALBUM)
    stop, listen = page.locator(".mb-waiting .btn"), page.locator(".mb-sound .btn")
    stop.wait_for()
    listen.click()  # straight past the search
    page.get_by_text("Listening to your songs").wait_for()
    assert listen.is_disabled()
    if os.environ.get("LAYOUT_SHOTS"):
        page.screenshot(path=f"{os.environ['LAYOUT_SHOTS']}/stop-{page.context.browser.browser_type.name}-{page.layout}.png")
    stop.click()
    page.get_by_text("Stopped. Search again").wait_for()
    assert listen.is_enabled() and not stop.count()
    page.wait_for_timeout(100)
    assert sorted(a for a, _ in asked) == ["identify", "search", "stop", "stop"]
    tickets = {r.request.post_data_json["ticket"] for a, r in asked if a != "stop"}
    assert tickets == {t for a, r in asked if a == "stop" for t in r.request.post_data_json["tickets"]} and len(tickets) == 2


@pytest.mark.parametrize("quick", [True, False], ids=["quick", "match"])
def test_a_whole_folder_can_be_imported(page, tmp_path, quick):
    """Phones too (iOS 18.4 and later): the folder and the folders inside it arrive as they are."""
    for name in ("New Album/CD1/01 One.flac", "New Album/CD2/01 Two.flac"):
        (tmp_path / name).parent.mkdir(parents=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", tmp_path / name)
    sent = []
    page.route("**/api/import?*", lambda r: (sent.append(parse_qs(urlsplit(r.request.url).query)), r.fulfill(json={"path": "x", "audio": True})))
    page.route("**/api/import/done", lambda r: r.fulfill(json={"files": 2, "audio": 2, "where": "here", "folder": ALBUM}))
    page.evaluate("""async (quick) => {
        const { pickImport } = await import(new URL('js/files.js', document.querySelector('script[type=module]').src).href);
        pickImport({ quick });
    }""", quick)
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Choose a folder").click()
    with page.expect_response("**/api/import/done"):
        chooser.value.set_files(tmp_path / "New Album")
    assert sorted(q["path"][0] for q in sent) == ["New Album/CD1/01 One.flac", "New Album/CD2/01 Two.flac"]
    assert [q.get("to") for q in sent] == ([[ALBUM]] * 2 if quick else [None] * 2)


def test_the_inbox_reads_at_a_glance(page):
    """On the way, Needs you, Filed. While an album arrives only its bars move: nothing is redrawn under your finger."""
    song = f"{ALBUM}/01 Song 1.flac"
    base = {"files": 1, "paths": [song], "artist": "Northern Lights", "release": None, "score": None, "recordings": {}, "note": "",
            "dest": "", "owned": None, "transfer": None}
    songs = [{"name": "01 One.flac", "state": "done", "progress": 1}, {"name": "02 Two.flac", "state": "now", "progress": 0.2},
             {"name": "03 Three.flac", "state": "waiting", "progress": 0}]
    going = {"kind": "import", "paused": False, "files": 3, "finished": 1, "progress": 0.4, "eta": 200, "complete": False, "songs": songs}
    inbox = {"external": {"available": False, "path": None}, "downloading": 1, "folder_exists": True, "online": False, "running": False, "counts": {},
             "settings": {"folder": "Downloads", "auto": False, "organize": True, "watch": False},
             "groups": [{**base, "key": "Downloads/Import 20261223102957-f3ni", "status": "downloading", "title": "Quiet Harbour", "transfer": going},
                        {**base, "key": "Downloads/Import 20261222102957-ab12", "status": "nomatch", "title": "", "artist": "", "files": 2,
                         "paths": [song, song], "note": "Couldn't find this online."},
                        {**base, "key": "Downloads/B", "status": "review", "title": "A Rather Long Album Title That Goes On", "score": 72},
                        {**base, "key": "Downloads/C", "status": "filed", "title": "Done", "dest": "Artist/Done"}]}
    page.route("**/api/inbox", lambda r: r.fulfill(json=inbox))
    page.evaluate("""async () => (await import(new URL('js/inbox.js', document.querySelector('script[type=module]').src).href)).openInbox()""")
    page.locator(".inbox-section").first.wait_for()
    assert [t.split("\n")[0].rstrip("0123456789") for t in page.locator(".inbox-section h3").all_inner_texts()] == ["On the way", "Needs you", "Filed"]
    assert "20261222102957" not in page.locator("#inbox-body").inner_text()  # a time people can read
    first = page.locator(".inbox-item").first
    assert "40%" in first.inner_text() and "1 of 3 songs" in first.inner_text()
    first.locator(".inbox-toggle").click()
    assert first.locator(".inbox-song-state").all_inner_texts() == ["Done", "20%", "Waiting"]
    first.evaluate("(el) => { el.dataset.same = 'yes'; }")
    songs[1]["progress"], going["progress"] = 0.9, 0.7
    page.wait_for_function("() => document.querySelector('.inbox-item .dl-progress-text').textContent.includes('70%')")
    assert first.get_attribute("data-same") == "yes" and first.locator(".inbox-song-state").all_inner_texts()[1] == "90%"
    first.locator(".inbox-toggle").click()
    if os.environ.get("SHOTS"):
        page.screenshot(path=f"{os.environ['SHOTS']}/ibx-glance-{page.layout}.png")
    # Nothing sticks out of the sheet or runs into the buttons, and the menu is on screen.
    assert page.evaluate("""() => { const b = document.getElementById('inbox-body'); return b.scrollWidth <= b.clientWidth; }""")
    assert page.evaluate("""() => [...document.querySelectorAll('.inbox-item')].every((i) => {
        const m = i.querySelector('.inbox-main').getBoundingClientRect(), a = i.querySelector('.inbox-actions').getBoundingClientRect();
        return !a.width || [...i.querySelectorAll('.inbox-main *')].every((e) => e.getBoundingClientRect().right <= Math.max(m.right, 0) + 1) && m.right <= a.left; })""")
    assert not page.locator(".inbox-tabs").count() and not page.locator("#inbox-foot").is_visible()  # four albums need neither
    page.locator('[data-act="more:Downloads/B"]').click()
    page.get_by_role("menuitem", name="Use this match").click(trial=True)


def _menu(page, selector, nth=0):
    """Right-click (or press and hold) something, and wait until its menu takes a tap."""
    page.locator(selector).nth(nth).evaluate("""(r) => { r.scrollIntoView({ block: 'center' }); const b = r.getBoundingClientRect();
      r.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: b.x + 60, clientY: b.y + 20 })); }""")
    menu = page.locator(".ctx-menu")
    menu.wait_for()
    page.wait_for_timeout(900)
    return menu


def _on_screen(page, menu):
    m, v = menu.bounding_box(), page.viewport_size
    assert m["x"] >= 0 and m["y"] >= 0 and m["x"] + m["width"] <= v["width"] + 0.5 and m["y"] + m["height"] <= v["height"] + 0.5
    for item in menu.locator("[role=menuitem]").all():
        item.scroll_into_view_if_needed()
        assert covered(item) == "", item.inner_text()


def test_the_library_menu_has_pages(page):
    """The Library's menu: everything, with the rarer tools a page further in and a way back."""
    menu = _menu(page, ".track-row:not(.head)", 2)
    top = menu.locator("[role=menuitem]").evaluate_all("(els) => els.map((e) => e.dataset.item)")
    assert top[:3] == ["Play now", "Play next", "Add to queue"] and top[-1] == "Delete…"
    assert {"Edit tags", "Actions…", "Replace file…", "Rename…", "Move to…", "More tag tools", "More"} <= set(top)
    assert not {"Copy tags…", "Get info", "Open in Library"} & set(top)
    _on_screen(page, menu)
    menu.get_by_role("menuitem", name="More tag tools").click()
    menu.get_by_role("menuitem", name="Copy tags…").wait_for()
    page.wait_for_timeout(300)
    _on_screen(page, menu)
    menu.locator(".tools-back").click()
    assert menu.locator("[role=menuitem]").evaluate_all("(els) => els.map((e) => e.dataset.item)") == top
    menu.locator('[data-item="More"]').click()
    page.wait_for_timeout(300)
    menu.get_by_role("menuitem", name="Get info").click()
    page.locator("#confirm-dialog[open] .info-list").wait_for()
    assert page.locator(".ctx-menu").count() == 0


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_homes_menu_is_short_and_leads_to_the_library(page):
    """Home's menu plays and queues. Edit tags works from a card too, where the song isn't on the page yet."""
    page.evaluate("location.hash = '#yours/songs'")
    page.locator(".track-row:not(.head)").nth(2).wait_for()
    page.wait_for_timeout(500)
    menu = _menu(page, ".track-row:not(.head)", 2)
    items = menu.locator("[role=menuitem]").evaluate_all("(els) => els.map((e) => e.dataset.item)")
    assert items == ["Play now", "Play next", "Add to queue", "Add to favourites", "Add to…", "Go to album", "Go to artist", "Edit tags", "More"]
    tiles = menu.locator(".menu-tile")  # the first four side by side, so it's short
    assert tiles.count() == 4 and len({rect(t)["top"] for t in tiles.all()}) == 1
    assert menu.bounding_box()["height"] < 400
    _on_screen(page, menu)
    shot(page, "song-menu")
    menu.get_by_role("menuitem", name="More").click()
    page.wait_for_timeout(300)
    assert menu.locator("[role=menuitem]").evaluate_all("(els) => els.map((e) => e.dataset.item)")[1:] == ["Select", "Song credits", "Download", "Open in Library", "Lyrics & timing", "Get info"]
    shot(page, "song-menu-more")
    menu.locator(".tools-back").click()
    page.wait_for_timeout(300)
    menu.get_by_role("menuitem", name="Go to album").click()
    page.wait_for_function("() => location.hash.startsWith('#yours/album/')")  # its page in Home, not its folder
    page.locator(".yours-album-text").wait_for()
    page.wait_for_timeout(600)
    menu = _menu(page, ".track-row:not(.head)", 1)
    assert menu.get_by_role("menuitem", name="Go to album").count() == 0  # you're on it
    menu.get_by_role("menuitem", name="More").click()
    menu.get_by_role("menuitem", name="Open in Library").click()
    page.locator(".track-row.row-flash").wait_for()
    assert "yours" not in page.url
    # An album's card: its songs open in the editor from there.
    page.evaluate("location.hash = '#yours/albums'")
    page.locator(".folder.yours-card[data-album]").first.wait_for()
    page.wait_for_timeout(500)
    menu = _menu(page, ".folder.yours-card[data-album]")
    menu.get_by_role("menuitem", name="Edit tags").click()
    page.locator("html.st-editor, .editor:not([hidden])").first.wait_for()


@pytest.mark.parametrize("page", ["phone", "phone-app", "desktop"], indirect=True)
def test_a_playlists_songs_are_held_to_remove_or_move_them(page):
    """Hold a song in a playlist: Remove is right there, with an Undo; keep holding and move, and the song goes with
    the finger. A finger that just scrolls moves nothing. With a mouse, a song is simply dragged."""
    paths = [f"{ALBUM}/{n:02d} Song {n}.flac" for n in range(1, 6)]
    paths.append(paths[1])  # Song 2 is in it twice
    pid = page.evaluate("""async (paths) => (await (await fetch('/api/playlists', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: 'Road trip', paths }) })).json()).id""", paths)
    rows = page.locator(".tracks .track-row:not(.head)")
    order = lambda: [int(t.split()[-1]) for t in rows.locator(".main-text").all_text_contents()]  # noqa: E731
    saved = lambda: page.evaluate("""(id) => fetch(`/api/yours?view=playlist&id=${id}`).then((r) => r.json()).then((d) => d.tracks.map((t) => +t.tags.title[0].split(' ').pop()))""", pid)  # noqa: E731
    fire = """([nth, x, y, type, touch]) => (nth === null ? document : document.querySelectorAll('.tracks .track-row:not(.head)')[nth]).dispatchEvent(new PointerEvent(type,
      { bubbles: true, cancelable: true, pointerId: 7, pointerType: touch ? 'touch' : 'mouse', isPrimary: true, button: type === 'pointermove' ? -1 : 0, clientX: x, clientY: y }))"""
    touch = page.layout != "desktop"
    try:
        page.evaluate(f"location.hash = '#yours/playlist/{pid}'")
        page.locator(".yours-pl-page").wait_for()
        page.wait_for_timeout(500)
        assert order() == [1, 2, 3, 4, 5, 2]

        def drag(a, b, hold=True, drop="pointerup"):
            rows.nth(a).evaluate("(r) => r.scrollIntoView({ block: 'center' })")
            page.wait_for_timeout(200)
            r, to = rect(rows.nth(a)), rect(rows.nth(b))
            x, y, dy = r["left"] + 90, r["top"] + 20, (to["top"] - r["top"]) * 1.05  # just past its middle
            page.evaluate(fire, [a, x, y, "pointerdown", touch])
            if touch and hold:
                page.locator(".ctx-menu").wait_for()
                menu = rect(page.locator(".ctx-menu"))
                assert menu["top"] >= r["bottom"] or menu["bottom"] <= r["top"] or menu["bottom"] - menu["top"] > 300  # beside the song, where there's room
                shot(page, f"pl-held-{a}")
            for part in (0.3, 0.7, 1):
                page.evaluate(fire, [a, x, y + dy * part, "pointermove", touch])  # a finger stays on what it touched
            page.wait_for_timeout(250)
            if hold:
                assert page.locator(".track-row.dragging").count() == 1 and page.locator(".ctx-menu").count() == 0
                shot(page, f"pl-drag-{a}")
            else:
                assert page.locator(".track-row.dragging").count() == 0
            if drop == "Escape":
                page.keyboard.press("Escape")
            page.evaluate(fire, [a, x, y + dy, "pointerup", touch])
            page.wait_for_timeout(400)

        drag(0, 2)
        assert order() == saved() == [2, 3, 1, 4, 5, 2]
        assert rows.nth(2).locator(".col-num").text_content() == "3"
        drag(3, 1)
        assert order() == saved() == [2, 4, 3, 1, 5, 2]
        drag(0, 2, drop="Escape")
        assert order() == saved() == [2, 4, 3, 1, 5, 2]
        if touch:
            drag(1, 3, hold=False)  # a finger that didn't wait is scrolling
            assert order() == saved() == [2, 4, 3, 1, 5, 2]
        # Out, and back: only the copy that was held.
        menu = _menu(page, ".tracks .track-row:not(.head)", 5)
        assert menu.get_by_role("menuitem", name="Reorder").count() == 1
        _on_screen(page, menu)
        shot(page, "pl-menu")
        menu.get_by_role("menuitem", name="Remove from this playlist").click()
        undo = page.locator(".toast .toast-act")
        undo.wait_for()
        page.wait_for_timeout(400)
        assert covered(undo) == "" and order() == saved() == [2, 4, 3, 1, 5]
        shot(page, "pl-undo")
        undo.click()
        page.wait_for_timeout(500)
        assert order() == saved() == [2, 4, 3, 1, 5, 2]
        # Reorder, for anyone who'd rather have grips.
        _menu(page, ".tracks .track-row:not(.head)", 1).get_by_role("menuitem", name="Reorder").click()
        assert page.locator(".reorder-grip").count() == 6
        page.locator(".folder-actions button", has_text="Done").click()
        # Several: the bar has it too.
        if not touch:
            for n in (1, 2):
                rows.nth(n).locator("input[type=checkbox]").check()
            page.locator("#sel-remove").click()
            page.wait_for_timeout(500)
            assert order() == saved() == [2, 1, 5, 2] and not page.locator("#sel-remove").is_visible()
    finally:
        page.evaluate("(id) => fetch(`/api/playlists/${id}`, { method: 'DELETE' })", pid)


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_dragging_in_a_long_playlist_keeps_your_place(page):
    """Far down a long list, which is drawn in boxes: the song stays under the finger, and so does the page."""
    paths = [f"{ALBUM}/{n % 5 + 1:02d} Song {n % 5 + 1}.flac" for n in range(150)]
    pid = page.evaluate("""async (paths) => (await (await fetch('/api/playlists', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: 'Long', paths }) })).json()).id""", paths)
    touch = page.layout != "desktop"
    fire = """([nth, x, y, type, touch]) => (nth === null ? document : document.querySelectorAll('.tracks .track-row:not(.head)')[nth]).dispatchEvent(new PointerEvent(type,
      { bubbles: true, cancelable: true, pointerId: 7, pointerType: touch ? 'touch' : 'mouse', isPrimary: true, button: type === 'pointermove' ? -1 : 0, clientX: x, clientY: y }))"""
    try:
        page.evaluate(f"location.hash = '#yours/playlist/{pid}'")
        page.wait_for_function("() => document.querySelectorAll('.tracks .track-row:not(.head)').length === 150")
        row = page.locator(".tracks .track-row:not(.head)").nth(100)
        row.evaluate("(r) => r.scrollIntoView({ block: 'center' })")
        page.wait_for_timeout(500)
        r = rect(row)
        x, y, step = r["left"] + 90, r["top"] + 20, r["bottom"] - r["top"]
        page.evaluate(fire, [100, x, y, "pointerdown", touch])
        if touch:
            page.locator(".ctx-menu").wait_for()
        page.evaluate(fire, [None, x, y + step, "pointermove", touch])
        page.evaluate(fire, [None, x, y + step * 2 + 2, "pointermove", touch])
        page.wait_for_timeout(200)
        assert abs(rect(page.locator(".track-row.dragging"))["top"] - (r["top"] + step * 2)) < 3
        page.evaluate(fire, [None, x, y + step * 2, "pointerup", touch])
        page.wait_for_timeout(500)
        assert abs(rect(page.locator(".tracks .track-row:not(.head)").nth(102))["top"] - (r["top"] + step * 2)) < 3
        got = page.evaluate("(id) => fetch(`/api/yours?view=playlist&id=${id}`).then((r) => r.json()).then((d) => d.tracks.slice(99, 104).map((t) => +t.tags.title[0].split(' ').pop()))", pid)
        assert got == [5, 2, 3, 1, 4]
    finally:
        page.evaluate("(id) => fetch(`/api/playlists/${id}`, { method: 'DELETE' })", pid)


def shot(page, name):
    """See what it looked like, with LAYOUT_SHOTS=<folder>."""
    if os.environ.get("LAYOUT_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"{name}-{page.layout}.png"))


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_learn_more_under_the_player(page):
    """An arrow at the bottom of the player leads to the song's page: who made it, how it sounds, the release, the artist."""
    track = page.evaluate("(p) => fetch(`/api/browse?path=${encodeURIComponent(p)}`).then((r) => r.json()).then((d) => d.tracks[5])", ALBUM)
    people = [{"name": n, "roles": r, "songs": k, "page": None} for n, r, k in [("Kim Writer", ["writer", "producer"], 3), ("Pat Producer With Quite A Long Name Indeed", ["producer"], 1),
                                                                               ("Lee", ["lyricist"], 1), ("Mo", ["mixer"], 1), ("En", ["engineer"], 1)]]
    page.route("**/api/yours/credits?*", lambda r: r.fulfill(json={
        "people": people, "artist": {"id": "ar-x", "name": "Northern Lights"}, "artists": [{"name": "Northern Lights", "songs": 21, "page": "ar-x"}],
        "facts": {"album": "Ultimate Northern Lights", "released": "2005-04-04", "label": "Blackground Records", "genres": ["Pop", "R&B"], "bpm": 94, "key": "G#"},
        "more": [{"name": n, "role": "producer", "track": track} for n in ("Pat Producer With Quite A Long Name", "Lee")] * 3}))
    page.route("**/api/yours/credits/person?*", lambda r: r.fulfill(json={"name": "Kim Writer", "page": None, "total": 3, "songs": [{"track": track, "roles": ["producer"]}] * 3}))
    page.route("**/api/artists/about?*", lambda r: r.fulfill(json={"bio": {"text": "A band from up north. " * 30, "url": "https://en.wikipedia.org/wiki/X", "lang": "en"}, "similar": [], "can": {}}))
    heard = []
    page.route("**/api/yours/sounds?*", lambda r: (heard.append(r.request.url), r.fulfill(json={"energy": "high", "moods": ["party", "danceable"], "similar": [track] * 3})))
    if page.layout == "desktop":
        page.locator(".np-art").first.click()
    else:
        page.locator(".np-info").click()
    d = page.locator("#player-dialog[open]")
    learn = d.locator(".ps-learn")
    learn.wait_for()
    page.wait_for_timeout(600)
    shot(page, "learn-more-arrow")
    for b in d.locator(".ps-foot .ps-btn, .ps-controls .ps-btn, .ps-learn").all():
        assert covered(b) == "", b.get_attribute("class")
    assert learn.bounding_box()["height"] >= 44
    body = page.locator("#player-body").bounding_box()
    assert d.locator(".sc-part").first.bounding_box()["y"] >= body["y"] + body["height"] - 1  # nothing peeks
    assert not d.locator(".ps-mini").is_visible()
    # Watch the glide, frame by frame: it only ever goes down, and the page keeps its size as the bar comes in.
    page.wait_for_timeout(900)
    page.evaluate("""() => { const b = document.getElementById('player-body'); window.seen = [];
      const f = () => { window.seen.push([b.scrollTop, b.clientHeight, b.querySelector('.ps-cards').offsetTop]); if (window.seen.length < 90) requestAnimationFrame(f); }; f(); }""")
    learn.click()
    d.locator(".ps-mini").wait_for()
    d.locator(".sc-tile", has_text="Energy").wait_for()
    page.wait_for_timeout(900)
    shot(page, "learn-more-top")
    seen = page.evaluate("() => window.seen")
    tops = [x[0] for x in seen]
    assert all(b >= a - 1 for a, b in zip(tops, tops[1:], strict=False)), tops
    assert len({x[1] for x in seen}) == 1 and len({x[2] for x in seen}) == 1, seen
    assert learn.evaluate("(b) => getComputedStyle(b).opacity") == "0"  # faded away
    first = d.locator(".sc-part").first.bounding_box()
    assert abs(first["y"] - body["y"]) < 30  # it lands at the top of the page
    assert abs((first["x"] - body["x"]) - (body["x"] + body["width"] - first["x"] - first["width"])) < 2  # in the middle
    assert page.evaluate("() => { const b = document.getElementById('player-body'); return b.scrollWidth <= b.clientWidth; }")
    assert d.locator(".sc-part h3").all_inner_texts() == ["Who made it", "How it sounds", "Sounds like this", "More from these people", "The release", "About the artist"]
    assert "94" in d.locator(".sc-tiles").inner_text() and "April 4, 2005" in d.locator(".sc-facts").inner_text()
    d.locator(".ps-mini-main").click()  # and all the way back up
    page.wait_for_timeout(1200)
    assert page.locator("#player-body").evaluate("(b) => b.scrollTop") < 2
    page.locator("#player-body").evaluate("(b) => b.scrollTo(0, b.scrollHeight)")
    page.wait_for_timeout(400)
    shot(page, "learn-more-end")
    assert "up north" in d.locator(".sc-bio").inner_text() and len(heard) == len(set(heard))  # once for each song (the short test songs move on)
    for b in d.locator(".ps-mini button, .sheet-head [data-close]").all():
        assert covered(b) == ""
    d.locator(".sc-more", has_text="Show all 6").click()
    page.locator("#confirm-dialog[open] .sc-person").nth(5).wait_for()
    page.locator("#confirm-dialog .sc-person", has_text="Kim").click()
    page.locator("#confirm-dialog[open] .sc-song").first.wait_for()
    page.wait_for_timeout(400)
    assert covered(page.locator("#confirm-dialog .sc-song").first) == ""
    page.locator("#confirm-dialog .sc-song").first.click()
    page.wait_for_timeout(700)
    assert page.locator("#confirm-dialog[open]").count() == 0
    assert "Song 6" in d.locator(".ps-title").inner_text()  # it plays, in the player, back at the top
    assert page.locator("#player-body").evaluate("(b) => b.scrollTop") == 0
    # Lyrics takes the screen as before; Learn more steps aside.
    d.locator("[aria-label='Up next']").click()
    page.wait_for_timeout(300)
    assert not d.locator(".sc-part").first.is_visible() and not learn.is_visible() and covered(d.locator(".ps-play")) == ""


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_settings_pages_keep_inside_their_cards(page):
    """However long a folder's path is, nothing in Settings reaches past its card (the Inbox's switches and Save
    once did, on a phone); the advanced parts open from their rows, and what a connection sends is a tap away."""
    long = "/srv/" + "averylongfoldername" * 5 + "/music"

    def status(route):
        d = route.fetch().json()
        route.fulfill(json={**d, "music_dir": long})
    page.route("**/api/status", status)
    page.route("**/api/inbox", lambda r: r.fulfill(json={**r.fetch().json(), "external": {"available": True, "path": long}}) if r.request.method == "GET" else r.continue_())
    page.evaluate("""async () => { const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/settings.js'); window.__open = (await import(src)).openSettings; }""")
    for section in ("library", "inbox", "connections", "apps", "people", "backup"):
        page.evaluate("(s) => { window.__open(s); }", section)
        page.wait_for_timeout(1200)
        page.evaluate("(s) => document.querySelectorAll(`.set-section[data-section=${s}] details`).forEach((d) => { d.open = true; })", section)
        page.wait_for_timeout(200)
        out = page.evaluate("""(s) => { const over = [];
          for (const card of document.querySelectorAll(`.set-section[data-section=${s}] .set-card`)) {
            const c = card.getBoundingClientRect(); if (!c.width) continue;
            for (const el of card.querySelectorAll("input, select, button, p, label")) { const b = el.getBoundingClientRect();
              if (b.width && b.right > c.right + 1 && !el.closest(".mm-chips, pre")) over.push(el.className || el.tagName); } }
          return over; }""", section)
        assert not out, f"{section}: {out[:4]}"
    page.evaluate("() => { window.__open('connections'); }")
    more = page.locator("[data-conn=musicbrainz] .conn-more")
    assert "musicbrainz.org" in more.inner_text() and page.locator("#set-body [data-conn=push] .conn-row").count() == 1
    assert page.locator("#conn-list .conn-row").count() == 0  # every connection has a place of its own


def test_the_sidebars_menus_order_and_selection(page, server):
    """Right-click a playlist or a place, drag a playlist, sort, pick several; Quick actions off leaves places alone."""
    if page.layout != "desktop":
        pytest.skip("the sidebar is a computer's")
    ids = page.evaluate("""async () => { const out = []; const song = (await (await fetch("/api/yours?view=songs")).json()).tracks;
      for (const name of ["Alpha", "Bravo", "Charlie"]) out.push((await (await fetch("/api/playlists", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, paths: song.slice(0, 3).map((t) => t.path) }) })).json()).id); return out; }""")
    try:
        page.reload()
        rows = page.locator(".side-list")
        page.locator(f'.side-list[data-list="{ids[2]}"]').wait_for()
        page.wait_for_timeout(600)
        names = lambda: [n for n in page.locator(".side-list b").all_inner_texts() if n in ("Alpha", "Bravo", "Charlie")]  # noqa: E731
        first = names()
        # Its menu, ours and reachable
        row = lambda i: page.locator(f'.side-list[data-list="{ids[i]}"]')  # noqa: E731
        row(0).click(button="right")
        menu = page.locator(".ctx-menu")
        menu.wait_for()
        for label in ("Play now", "Play shuffled", "Rename", "Select", "Delete playlist"):
            assert menu.get_by_role("menuitem", name=label, exact=True).count() == 1, label
        assert covered(menu.locator(".tools-item.danger")) == ""
        # Select, and a second one with a click: they aren't opened
        at = page.evaluate("location.hash")
        menu.get_by_role("menuitem", name="Select", exact=True).click()
        row(1).click()
        assert page.locator(".side-list.picked").count() == 2 and page.evaluate("location.hash") == at
        assert page.locator("#pick-bar .pick-count").inner_text() == "2 selected"
        page.keyboard.press("Escape")
        assert page.locator(".side-list.picked, .side-tick").count() == 0
        # Drag the last of them to the top: held at the edge, the list scrolls to it
        moving = page.locator(".side-list", has_text=first[-1])
        moving.scroll_into_view_if_needed()
        last, lists = moving.bounding_box(), page.locator(".side-lists").bounding_box()
        page.mouse.move(last["x"] + 80, last["y"] + 20)
        page.mouse.down()
        page.mouse.move(last["x"] + 80, last["y"] - 20, steps=4)
        page.mouse.move(lists["x"] + 80, lists["y"] - 10, steps=6)
        page.wait_for_timeout(1500)
        page.mouse.up()
        page.wait_for_timeout(400)
        assert rows.first.locator("b").inner_text() == first[-1] and page.evaluate("location.hash") == at  # moved, not opened
        page.reload()
        rows.first.wait_for()
        page.wait_for_timeout(600)
        assert rows.first.locator("b").inner_text() == first[-1]  # kept
        page.locator(".side-head-row .side-tool").click()
        page.get_by_role("menuitem", name="Name", exact=True).click()
        assert names() == ["Alpha", "Bravo", "Charlie"]
        # A place's quick actions, until they're switched off
        page.locator('[data-place="songs"]').click(button="right")
        assert page.locator(".ctx-menu").get_by_role("menuitem").all_inner_texts() == ["Play all", "Play all shuffled", "Hide from the sidebar", "Choose places…"]
        page.wait_for_timeout(100)  # the menu starts listening for keys a moment after it opens
        page.keyboard.press("Escape")
        assert page.locator(".ctx-menu").count() == 0
        page.evaluate("localStorage.setItem('codetta-quick-actions', '0')")
        page.locator('[data-place="songs"]').click(button="right")
        page.wait_for_timeout(300)
        assert page.locator(".ctx-menu").count() == 0
    finally:
        page.evaluate("""async (ids) => { for (const id of ids) await fetch(`/api/playlists/${id}`, { method: "DELETE" });
          await fetch("/api/yours/lists", { method: "PUT", headers: { "Content-Type": "application/json" }, body: '{"order": []}' }); }""", ids)


def test_searching_settings_on_a_phone_keeps_the_box_in_sight(page):
    """The results come under the search box, best first; Back from one finds them again."""
    if page.layout not in {"phone", "phone-app"}:
        pytest.skip("a computer has the box beside the results")
    page.evaluate("document.querySelector('#open-settings').click()")
    box = page.locator("#set-search")
    box.wait_for()
    page.wait_for_timeout(500)
    box.tap()
    box.fill("album")
    first = page.locator(".set-result").first
    first.wait_for()
    page.wait_for_timeout(500)
    assert covered(page.locator(".set-search")) == "" and rect(first)["top"] >= rect(box)["bottom"]
    assert first.locator(".switch-title").inner_text().lower().startswith("album")
    box.fill("albmu")  # a slip of the finger
    page.wait_for_timeout(300)
    assert first.locator(".switch-title").inner_text().lower().startswith("album")
    first.tap()
    page.wait_for_timeout(700)
    assert covered(page.locator("#set-title")) == ""
    page.locator("#set-back").tap()
    page.wait_for_timeout(700)
    assert box.input_value() == "albmu" and covered(first) == ""
    page.locator("#set-clear").tap()
    page.wait_for_timeout(300)
    assert page.locator(".set-result").count() == 0 and covered(page.locator(".set-nav-item").first) == ""


def test_homes_playlists_are_held_and_dragged_into_your_order(page):
    """Hold a playlist for its menu; hold and move, and it goes where you put it. As covers or as a list."""
    if page.layout not in {"phone", "phone-app"}:
        pytest.skip("with a mouse it's the sidebar's test")
    ids = page.evaluate("""async () => { const out = []; for (const name of ["Alpha", "Bravo", "Charlie"]) out.push((await (await fetch("/api/playlists", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, paths: [] }) })).json()).id); return out; }""")
    fire = """([sel, x, y, type]) => (sel ? document.querySelector(sel) : document).dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true,
      pointerId: 7, pointerType: "touch", isPrimary: true, button: type === "pointermove" ? -1 : 0, clientX: x, clientY: y }))"""
    names = lambda: page.locator('[data-lists="home"] .folder-name, [data-lists="home"] .yours-row-name').all_inner_texts()  # noqa: E731
    try:
        page.reload()
        page.locator("#tab-yours").tap()
        rows = page.locator('[data-lists="home"] > [data-list]')
        rows.first.wait_for()
        for view in ("grid", "list"):
            page.locator(f'.yours-pls .view-toggle [aria-label="Show as a {view}"]').tap()
            page.wait_for_timeout(300)
            rows.last.evaluate("(el) => el.scrollIntoView({ block: 'center' })")
            page.wait_for_timeout(300)
            before = names()
            row, to = rect(rows.last), rect(rows.nth(rows.count() - 2))
            sel = f'[data-lists="home"] [data-list="{rows.last.get_attribute("data-list")}"]'
            x, y = row["left"] + 40, row["top"] + 20
            page.evaluate(fire, [sel, x, y, "pointerdown"])
            page.locator(".ctx-menu").wait_for()
            for part in (0.5, 1):
                page.evaluate(fire, [sel, x + (to["left"] - row["left"]) * part, y + (to["top"] - row["top"]) * part, "pointermove"])
            assert page.locator(".ctx-menu").count() == 0, "the menu makes way for the drag"
            page.evaluate(fire, [sel, x + to["left"] - row["left"], y + to["top"] - row["top"], "pointerup"])
            page.wait_for_timeout(400)
            assert names() == [*before[:-2], before[-1], before[-2]], view
    finally:
        page.evaluate("""async (ids) => { for (const id of ids) await fetch(`/api/playlists/${id}`, { method: "DELETE" });
          await fetch("/api/yours/lists", { method: "PUT", headers: { "Content-Type": "application/json" }, body: '{"order": []}' }); }""", ids)


def test_every_cover_has_a_hairline(page):
    """A black cover on a black page still has an edge, wherever it's shown, and it follows the rounded corners."""
    if page.layout not in {"phone", "desktop"}:
        pytest.skip("the same everywhere")
    line = """(theme) => { document.documentElement.dataset.theme = theme;
      const box = document.createElement('div'); box.style.setProperty('border-radius', '12px'); document.body.append(box);
      const found = ['/api/art?path=x&size=250', '/api/playlists/1/cover?size=300'].map((src) => { const i = new Image(); i.src = src; box.append(i);
        const c = getComputedStyle(i); return [c.outlineStyle, c.outlineColor, c.borderTopLeftRadius]; });
      box.remove(); return found; }"""
    assert page.evaluate(line, "dark") == [["solid", "rgba(255, 255, 255, 0.16)", "12px"]] * 2
    assert page.evaluate(line, "light") == [["solid", "rgba(0, 0, 0, 0.1)", "12px"]] * 2


def test_what_the_play_modes_are_is_always_said(page):
    """Shuffle and Autoplay: a pill for what it just switched to, over the player too, and a line in Up next that's never behind."""
    if page.layout in DESK:
        page.locator(".np-toggle[aria-label='Up next and lyrics']").evaluate("(b) => { if (!b.classList.contains('on')) b.click(); }")
        box, shuffle, auto = page.locator("#rpanel-queue"), page.locator(".np-mid .np-toggle").nth(0), page.locator(".np-mid .np-toggle").nth(1)
    else:
        page.locator(".np-info").click()
        box = page.locator("#player-dialog[open]")
        box.locator(".ps-tabbtn[aria-label='Up next']").click()
        shuffle, auto = box.locator(".ps-shuffle"), box.locator(".ps-autoplay")
    line, pill = box.locator(".ps-modes"), page.locator(".toast.mode:not(.leaving)")
    line.wait_for()
    assert "Normal" in line.inner_text() and "Autoplay" in line.inner_text()
    for name in ("Shuffle", "Smart shuffle", "Normal"):
        shuffle.click()
        page.wait_for_timeout(700)
        assert pill.count() == 1 and pill.inner_text().startswith(f"{name} enabled:")
        r = rect(pill)
        assert abs((r["left"] + r["right"]) / 2 - page.viewport_size["width"] / 2) < 2 and r["bottom"] <= r["h"], r
        assert r["bottom"] - r["top"] < 48, "it wraps"
        # Nothing on top of it (it lets taps through, so ask with that off).
        assert pill.evaluate("""(el) => { const box = el.parentElement; box.style.pointerEvents = 'auto'; const r = el.getBoundingClientRect();
            const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); box.style.pointerEvents = ''; return el.contains(top) || !!document.querySelector('dialog:modal') && box.matches(':popover-open'); }""")
        assert line.inner_text().startswith(name)
        assert shuffle.locator(".smart-spark").is_visible() == (name == "Smart shuffle")
        if os.environ.get("SHOT_MODES"):
            page.screenshot(path=f"{os.environ['SHOT_MODES']}/{page.layout}-{name}.png".replace(" ", "-"))
    was = "Autoplay off" in line.inner_text()
    auto.click()
    page.wait_for_timeout(200)
    assert ("Autoplay off" in line.inner_text()) != was
    page.wait_for_timeout(3200)
    assert pill.count() == 0


def test_up_next_names_autoplay_once(page):
    """With only Autoplay's songs waiting, their heading says so; the line under Up next doesn't say it again."""
    if page.layout != "desktop":
        pytest.skip("the same list everywhere")
    songs = page.evaluate("(p) => fetch('/api/browse?path=' + encodeURIComponent(p)).then((r) => r.json()).then((d) => d.tracks.slice(3, 8))", ALBUM)
    page.route("**/api/autoplay/next", lambda r: r.fulfill(json={"tracks": songs, "because": "Northern Lights", "source_name": "your library", "mode": "mix"}))
    page.locator(".track-row:not(.head)").first.click(button="right")
    page.locator(".ctx-menu").get_by_role("menuitem", name="Play now", exact=True).click()
    page.locator("#rpanel-queue .ps-auto-head").wait_for()
    assert page.locator("#rpanel-queue .ps-modes").inner_text().strip() == "Normal"
    assert page.locator("#rpanel-queue").inner_text().count("Codetta Mix") == 1


@pytest.mark.parametrize("page", ["phone-app", "desktop"], indirect=True)
def test_up_next_is_held_swiped_cleared_and_undone(page):
    """A song in Up next goes with the finger that holds it; swiped left it's out, right it plays next; whatever leaves
    can come back with one Undo; and the whole list can be kept as a playlist or cleared."""
    touch = page.layout != "desktop"
    page.evaluate("() => document.querySelector('.now-playing .np-play').click()")  # paused: the songs are a second long
    page.wait_for_timeout(400)
    if touch:
        page.locator(".np-info").click()
        page.locator(".ps-tabbtn[aria-label='Up next']").click()
    rows = page.locator(".ps-queue .ps-item")
    rows.nth(5).wait_for()
    page.wait_for_timeout(700)
    names = lambda: rows.locator(".ps-item-title").all_text_contents()  # noqa: E731
    toast = page.locator(".toast", has=page.locator(".toast-act"))
    fire = """([nth, x, y, type, touch]) => document.querySelectorAll('.ps-queue .ps-item')[nth].querySelector('.ps-item-main').dispatchEvent(new PointerEvent(type,
      { bubbles: true, cancelable: true, pointerId: 7, pointerType: touch ? 'touch' : 'mouse', isPrimary: true, button: type === 'pointermove' ? -1 : 0, clientX: x, clientY: y }))"""
    was = names()
    r = rect(rows.nth(0))
    x, y, step = r["left"] + 60, r["top"] + 20, r["bottom"] - r["top"]
    page.evaluate(fire, [0, x, y, "pointerdown", touch])
    if touch:
        page.locator(".ctx-menu").wait_for()
        shot(page, "q-held")
    page.evaluate(fire, [0, x, y + step, "pointermove", touch])
    page.evaluate(fire, [0, x, y + step * 2.1, "pointermove", touch])
    page.wait_for_timeout(250)
    assert page.locator(".ctx-menu").count() == 0 and page.locator(".ps-item.dragging").count() == 1
    shot(page, "q-drag")
    page.evaluate(fire, [0, x, y + step * 2.1, "pointerup", touch])
    page.wait_for_timeout(300)
    assert names() == [was[1], was[2], was[0], *was[3:]]
    was = names()
    if touch:
        swipe = """([nth, dx]) => { const el = document.querySelectorAll('.ps-queue .ps-item')[nth].querySelector('.ps-item-main'), b = el.getBoundingClientRect();
          const go = (type, x) => { const e = new Event(type, { bubbles: true, cancelable: true });
            Object.defineProperty(e, 'touches', { value: type === 'touchend' ? [] : [{ clientX: x, clientY: b.top + 20 }] });
            Object.defineProperty(e, 'changedTouches', { value: [{ clientX: x, clientY: b.top + 20 }] }); el.dispatchEvent(e); };
          go('touchstart', 180); go('touchmove', 180 + dx / 2); go('touchmove', 180 + dx); window.lift = () => go('touchend', 180 + dx); }"""
        page.evaluate(swipe, [1, -120])
        page.wait_for_timeout(200)
        shot(page, "q-swipe")
        page.evaluate("window.lift()")
        page.wait_for_timeout(400)
        assert names() == [was[0], *was[2:]]
        page.evaluate(swipe, [3, 120])
        page.evaluate("window.lift()")
        page.wait_for_timeout(400)
        assert names() == [was[4], was[0], was[2], was[3], *was[5:]]
        toast.locator(".toast-act").click()
        page.wait_for_timeout(300)
        assert names() == [was[4], was[0], was[1], was[2], was[3], *was[5:]]
        was = names()
    # × twice in a row: one Undo brings back both, where they were.
    for _ in range(2):
        rows.nth(1).locator(".ps-remove").click()
        page.wait_for_timeout(200)
    assert names() == [was[0], *was[3:]] and toast.count() == 1 and "2 songs" in toast.inner_text()
    page.wait_for_timeout(300)
    shot(page, "q-undo")
    if touch:  # over the end of the list, not over the buttons
        assert rect(toast)["bottom"] <= rect(page.locator(".ps-seekrow"))["top"] + 1
    assert covered(toast.locator(".toast-act")) == ""
    toast.locator(".toast-act").click()
    page.wait_for_timeout(300)
    assert names() == was
    more = page.locator(".ps-qmore")
    assert covered(more) == ""
    more.click()
    page.wait_for_timeout(300)
    shot(page, "q-more")
    page.get_by_role("menuitem", name="Clear Up next").click()
    page.wait_for_timeout(300)
    assert rows.count() == 0
    if touch:  # the player closed: the message, and its Undo, are still there
        page.evaluate("document.querySelector('#player-dialog').close()")
        page.wait_for_timeout(200)
        assert covered(toast.locator(".toast-act")) == ""
    toast.locator(".toast-act").click()
    page.wait_for_timeout(300)
    if touch:
        page.locator(".np-info").click()
        page.wait_for_timeout(700)
        if page.locator(".ps-tabbtn[aria-label='Up next']:not(.on)").count():
            page.locator(".ps-tabbtn[aria-label='Up next']").click()
        page.wait_for_timeout(400)
    assert names() == was
    more.click()
    page.get_by_role("menuitem", name="Save as a playlist…").click()
    page.locator("dialog[open] input[type=text]").last.fill("From the queue")
    page.locator("#confirm-ok").click()
    page.locator(".toast", has_text="From the queue").wait_for()
    pl = page.evaluate("fetch('/api/yours').then((r) => r.json()).then((d) => d.playlists.find((p) => p.name === 'From the queue'))")
    page.evaluate("(id) => fetch(`/api/playlists/${id}`, { method: 'DELETE' })", pl["id"])
    assert pl["tracks"] == len(was) + 1


@pytest.mark.parametrize("page", ["phone", "phone-app", "desktop"], indirect=True)
def test_the_song_playing_has_a_menu(page):
    """The player's ⋯, or a hold on its cover or on the bar: playlists, album, artist, tags, stars and credits."""
    page.evaluate("() => document.querySelector('.now-playing .np-play').click()")
    page.wait_for_timeout(400)
    items = lambda: page.locator(".ctx-menu [role=menuitem]").evaluate_all("(els) => els.map((e) => e.dataset.item)")  # noqa: E731
    want = ["Add to…", "Go to album", "Go to artist", "Edit tags", "More"]
    menu = _menu(page, ".np-info")
    assert items() == want
    _on_screen(page, menu)
    page.keyboard.press("Escape")
    page.locator(".np-info").click()
    page.locator(".ps-more").wait_for()
    page.wait_for_timeout(700)
    foot = [rect(b) for b in page.locator(".ps-foot .ps-btn").all()]
    assert len(foot) == 4 and len({round(b["top"]) for b in foot}) == 1 and all(a["right"] < b["left"] for a, b in zip(foot, foot[1:], strict=False))
    assert covered(page.locator(".ps-more")) == ""
    page.locator(".ps-more").click()
    menu = page.locator(".ctx-menu")
    menu.wait_for()
    page.wait_for_timeout(500)
    assert items() == want
    _on_screen(page, menu)
    shot(page, "now-menu")
    menu.get_by_role("menuitem", name="Go to album").click()
    page.wait_for_function("() => location.hash.startsWith('#yours/album/') && !document.querySelector('#player-dialog').open")


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_player_names_open_their_home_pages(page):
    """The artist name and album name in the player lead to their pages in Home, not the Library folder."""
    def to_library():
        page.evaluate("(h) => { location.hash = h; }", "#/" + ALBUM.replace(" ", "%20"))
        page.locator(".track-row:not(.head)").first.wait_for()

    def wait_hash(prefix):
        end = time.time() + 6
        while time.time() < end:
            if page.evaluate("location.hash").startswith(prefix):
                return
            page.wait_for_timeout(50)
        raise AssertionError(page.evaluate("location.hash"))

    to_library()
    page.locator(".now-playing .np-info").click()
    page.locator("#player-dialog .ps-artist .artist-link").wait_for()
    page.locator("#player-dialog .ps-artist .artist-link").click()
    wait_hash("#yours/artist/")

    to_library()
    page.locator(".now-playing .np-info").click()
    page.locator("#player-dialog .ps-from").wait_for()
    page.locator("#player-dialog .ps-from").click()
    wait_hash("#yours/album/")

    if page.layout == "desktop":
        to_library()
        if page.evaluate("matchMedia('(hover: hover) and (pointer: fine)').matches"):
            page.locator(".now-playing .np-artist.name-link").click()
            wait_hash("#yours/artist/")


def test_every_window_blurs_the_page_the_same(page):
    """One light blur behind all of them, notifications and the account panel too, made by blurring the page:
    a blurred backdrop is worked out again for every frame that scrolls over it (#15)."""
    blur = "() => getComputedStyle(document.querySelector('.app')).filter"
    page.add_style_tag(content=".app { transition: none !important; }")
    assert page.evaluate(blur) == "none"
    page.evaluate("""async () => { const at = document.querySelector('script[type=module]').src;
      (await import(new URL('js/coverview.js', at).href)).openCoverView('/api/art?path=x', { title: 'x' }); }""")
    page.evaluate("() => document.querySelectorAll('dialog[open]').forEach((d) => d.close())")
    seen = page.evaluate("""() => [...document.querySelectorAll('dialog')].map((d) => { d.showModal();
      const got = [d.id || d.className, getComputedStyle(document.querySelector('.app')).filter, getComputedStyle(d, '::backdrop').backdropFilter || 'none'];
      d.close(); return got; })""")
    assert len(seen) > 20
    for name, behind, backdrop in seen:
        assert (behind, backdrop) == ("none" if name == "player-dialog" else "blur(3px)", "none"), name
    page.evaluate("document.querySelector('#notif-btn').click()")
    page.locator("#notif-panel").wait_for()
    assert page.evaluate(blur) == "blur(3px)"
    page.keyboard.press("Escape")
    page.wait_for_function("() => getComputedStyle(document.querySelector('.app')).filter === 'none'")
    # A question over a window: the window goes back a step too, and comes forward again after.
    page.evaluate("""async () => { const at = document.querySelector('script[type=module]').src, dom = await import(new URL('js/dom.js', at).href);
      dom.openDialog(document.querySelector('#settings-dialog')); dom.openDialog(document.querySelector('#confirm-dialog')); }""")
    window = "() => getComputedStyle(document.querySelector('#settings-dialog')).filter"
    assert page.evaluate(window) == "blur(3px)"
    page.evaluate("document.querySelector('#confirm-dialog').close()")
    page.wait_for_function("() => getComputedStyle(document.querySelector('#settings-dialog')).filter === 'none'")


def test_find_in_slskd_waits_for_you(page):
    """The words go in the search box, to change them first: nothing is sent before Enter."""
    if page.layout not in {"phone", "desktop"}:
        pytest.skip("the same everywhere")
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "/api/slskd/search" in r.url else None)
    page.evaluate("""async () => { (await import(new URL('js/search.js', document.querySelector('script[type=module]').src).href)).findOnSlskd(' Infinity Song ', 'A/B'); }""")
    page.wait_for_timeout(400)
    assert page.locator("#filter").input_value() == "Infinity Song" and page.locator("#bang-chip").is_visible() and not asked


def test_ctrl_click_chooses_several_and_a_pill_says_what_to_do(page):
    """Ctrl-click on covers, songs, lists and Up next: one pill at a time, with everything in reach."""
    small = page.viewport_size["width"] <= 760
    pill = page.locator("#pick-bar")
    count = pill.locator(".pick-count")
    page.evaluate("() => { location.hash = '#yours/albums'; }")
    cards = page.locator(".folders a.yours-card")
    cards.nth(1).wait_for()
    page.wait_for_timeout(400)
    at = page.evaluate("location.hash")
    if small:  # no Ctrl there: Select, in the menu
        cards.nth(0).click(button="right")
        page.locator(".ctx-menu").get_by_role("menuitem", name="Select", exact=True).click()
    else:
        cards.nth(0).click(modifiers=["ControlOrMeta"])
    cards.nth(1).click()  # a plain click adds the next, and opens nothing
    assert count.inner_text() == "2 selected" and page.locator(".is-picked").count() == 2 and page.evaluate("location.hash") == at
    page.wait_for_timeout(500)
    bar, view = rect(pill), page.viewport_size
    assert bar["left"] >= 0 and bar["right"] <= view["width"] and not overlap(bar, rect(player(page)))
    for b in pill.locator("button:visible").all():
        assert covered(b) == "", b.get_attribute("aria-label")
    shot(page, "pick-albums")
    pill.get_by_role("button", name="Add to queue").click()
    page.locator(".toast", has_text="to the queue").first.wait_for()
    cards.nth(1).click()
    assert count.inner_text() == "1 selected"
    page.keyboard.press("Escape")
    assert pill.count() == 0 and page.locator(".is-picked").count() == 0
    # Songs in a table have their own boxes; Shift takes what's in between, and the pill of the covers goes
    cards.nth(0).click(button="right")
    page.locator(".ctx-menu").get_by_role("menuitem", name="Select", exact=True).click()
    page.evaluate("() => { location.hash = '#yours/songs'; }")
    rows = page.locator(".track-row:not(.head)")
    rows.nth(4).wait_for()
    page.wait_for_function("() => !document.querySelector('#pick-bar')")
    page.wait_for_timeout(300)
    if not small:
        rows.nth(0).locator(".col-title").click(modifiers=["ControlOrMeta"])
        rows.nth(3).locator(".col-title").click(modifiers=["Shift"])
        assert page.locator("#selection-count").inner_text() == "4 selected"
        page.wait_for_timeout(500)
        tools = page.locator("#selection-bar button:visible")
        assert rect(page.locator("#selection-bar"))["right"] <= view["width"] and "Play" in tools.all_inner_texts()
        shot(page, "pick-songs")
        page.keyboard.press("Escape")
        assert page.locator(".track-row.selected").count() == 0
    waiting = page.locator(".rpanel .ps-item[data-qi]")
    if page.layout == "desktop" and waiting.count() > 9:  # Up next, beside the page (further down: the test's songs last a second)
        waiting.nth(7).locator(".ps-item-main").click(modifiers=["ControlOrMeta"])
        waiting.nth(8).locator(".ps-item-main").click()
        assert count.inner_text() == "2 selected" and page.locator(".rpanel .ps-qacts").count() == 0
        gone = page.locator(".rpanel .ps-item.picked").evaluate_all("(all) => all.map((x) => x.dataset.qi)")
        shot(page, "pick-queue")
        pill.get_by_role("button", name="Remove from the queue").click()
        assert pill.count() == 0 and not any(page.locator(f'.rpanel .ps-item[data-qi="{qi}"]').count() for qi in gone)


def test_a_genres_description_links_to_other_genres(page):
    """The way down to a genre, links in its text, and picking a genre while writing one's own."""
    page.route("**/api/genres/info*", lambda r: r.fulfill(json={"own": "", "wiki": False, "bio": {
        "text": "Dark plugg is a subgenre of Plugg.", "url": "https://en.wikipedia.org", "lang": "en",
        "parts": [{"t": "Dark plugg is a subgenre of "}, {"t": "Plugg", "genre": "Plugg"}, {"t": "."}]}}))
    page.route("**/api/tags/genres", lambda r: r.fulfill(json={"genres": ["Hip-Hop", "Dark Plugg", "Plugg", "Jazz"]}))

    def genre(route):
        res = route.fetch(url=route.request.url.split("?")[0] + "?view=genre&genre=test")
        node = {"songs": 1, "covers": []}
        here = {**node, "name": "Dark Plugg", "here": True, "kids": []}
        tree = {**node, "name": "Hip-Hop", "root": True, "rest": [], "kids": [{**node, "name": "Trap", "via": True, "kids": [
            {**node, "name": "Plugg", "kids": [here]}]}]}
        route.fulfill(response=res, json={**res.json(), "name": "Dark Plugg", "part_of": "Hip-Hop", "tree": tree})
    page.route("**/api/yours?view=genre&*", genre)
    page.evaluate("() => { location.hash = '#yours/genre/Dark%20Plugg'; }")
    path = page.locator(".genre-part-of")
    path.wait_for()
    assert "".join(path.inner_text().split()) == "Hip-Hop›Trap›Plugg"
    assert path.locator("a").all_inner_texts() == ["Hip-Hop", "Plugg"]  # no songs of Trap here: only its name
    link = page.locator(".artist-bio-text a.genre-link")
    link.wait_for()
    assert link.get_attribute("href") == path.locator("a").last.get_attribute("href")
    shot(page, "genre-links")
    page.get_by_role("button", name="Write your own text for this genre").click()
    box = page.locator(".genre-own-input")
    box.fill("A child of ")
    page.get_by_role("button", name="Link a genre").click()
    page.keyboard.type("pl")
    picks = page.locator(".genre-link-picks .album-tag")
    picks.first.wait_for()
    page.wait_for_function("() => document.querySelectorAll('.genre-link-picks .album-tag').length === 2")
    assert picks.all_inner_texts() == ["Plugg", "Dark Plugg"]
    small = page.viewport_size["width"] <= 760
    area = rect(page.locator(".genre-own-edit"))
    for b in picks.all():
        r = rect(b)
        assert r["left"] >= area["left"] - 1 and r["right"] <= area["right"] + 1 and (not small or r["bottom"] - r["top"] >= 43.5)
    shot(page, "genre-link-picks")
    page.keyboard.press("Enter")
    assert box.input_value() == "A child of [[Plugg]]" and not picks.count()


@pytest.mark.parametrize("view", ["genre/test", "family/Hip-Hop"])
def test_a_genres_buttons_are_one_tidy_group(page, view):
    """Play, Shuffle and the page's tools together under the counts, with room above and below, then the bio."""
    page.route("**/api/genres/info*", lambda r: r.fulfill(json={"own": "", "wiki": False, "bio": {
        "text": "Sustained sounds, notes and tone clusters. " * 20, "url": "https://en.wikipedia.org", "lang": "en"}}))

    def family(route):
        res = route.fetch(url=route.request.url.split("?")[0] + "?view=genre&genre=test")
        route.fulfill(response=res, json={**res.json(), "name": "Hip-Hop", "members": [{"name": "Trap", "songs": 3}]})
    page.route("**/api/yours?view=family*", family)
    page.evaluate("(v) => { location.hash = '#yours/' + v; }", view)
    row = page.locator(".genre-actions")
    row.wait_for()
    page.wait_for_timeout(700)
    head = rect(page.locator(".folder-head"))
    box = rect(row)
    counts = rect(page.locator(".yours-head > p").first)
    buttons = [rect(b) for b in page.locator(".folder-head .btn:visible, .folder-head .icon-btn:visible").all()
               if not b.evaluate("(b) => !!b.closest('.bio-card')")]
    assert len(buttons) >= 4
    small = page.viewport_size["width"] <= 760
    if small:  # Play and Shuffle are the only row; the tools end the line under the bio, beside your own text's link
        foot, link = rect(page.locator(".genre-foot")), rect(page.locator(".genre-own-link .link-btn").first)
        tools, buttons = [b for b in buttons if b["top"] > box["bottom"]], [b for b in buttons if b["top"] < box["bottom"]]
        assert len(buttons) == 2 and len(tools) == 2 and foot["top"] >= rect(page.locator(".bio-card"))["bottom"]
        assert abs(max(b["right"] for b in tools) - box["right"]) <= 2 and link["right"] < min(b["left"] for b in tools)
        assert all(b["top"] < link["bottom"] and b["bottom"] > link["top"] for b in tools)
        page.locator(".genre-foot .tool-more").click()
        assert page.get_by_role("menuitem", name="Rename", exact=True).count() == (1 if view.startswith("genre") else 0)
        page.keyboard.press("Escape")
        if os.environ.get("SHOTS"):
            page.evaluate("document.querySelector('.tools-menu')?.remove()")
            page.screenshot(path=f"{os.environ['SHOTS']}/genre-{page.layout}-{view.split('/')[0]}.png")
    for b in buttons:  # every one of them in the row, inside the page
        assert b["top"] >= box["top"] - 1 and b["bottom"] <= box["bottom"] + 1, (b, box)
        assert b["left"] >= head["left"] - 1 and b["right"] <= head["right"] + 1, (b, head)
    assert not any(overlap(a, b) for i, a in enumerate(buttons) for b in buttons[i + 1:])
    assert box["top"] - counts["bottom"] >= 12
    if page.layout == "desktop":
        assert max(b["top"] for b in buttons) - min(b["top"] for b in buttons) <= 4
    if page.layout.startswith("phone"):  # the last line ends at the edge, never halfway
        assert abs(max(b["right"] for b in buttons if b["bottom"] > box["bottom"] - 10) - box["right"]) <= 2
    if view.startswith("genre"):
        assert rect(page.locator(".bio-card"))["top"] - box["bottom"] >= 16


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_genres_ends_with_one_tree_of_everything(page):
    """All genres > each family > its genres: the biggest is open, the others open and close, and it all fits."""
    kid = lambda name, *kids, **more: {"name": name, "songs": 5, "covers": [], "kids": list(kids), **more}  # noqa: E731
    genre = lambda name, fam=None: {"name": name, "key": name.lower(), "songs": 5, "albums": 1, "covers": [], "plays": 0, "spellings": [], "family": fam}  # noqa: E731
    family = lambda name, songs, *members: {"name": name, "key": name.lower(), "songs": songs, "albums": 2, "covers": [], "plays": 0,  # noqa: E731
                                            "members": [{"name": m, "songs": 5} for m in members]}
    page.route("**/api/yours?view=genres*", lambda r: r.fulfill(json={"name": "Genres", "tracks": [],
        "genres": [genre("Trap", "Hip-Hop"), genre("Plugg", "Hip-Hop"), genre("Shoegaze", "Rock"), genre("Blues", "Blues"), genre("Experimental")],
        "families": [family("Hip-Hop", 4029, "Trap", "Plugg"), family("Rock", 40, "Shoegaze"), family("Blues", 3, "Blues")],
        "trees": {"Hip-Hop": [kid("Trap", kid("Plugg", kid("A Very Long Genre Name That Has To Wrap Somewhere")))], "Rock": [kid("Shoegaze")], "Blues": []}}))
    asked = []
    page.route("**/api/genres/lines", lambda r: (asked.append(r.request.post_data_json["names"]), r.fulfill(json={"lines": {
        "Trap": {"text": "Trap is a subgenre of hip-hop music. " * 14, "url": "https://en.wikipedia.org/wiki/Trap"}}})))
    page.evaluate("location.hash = '#yours/genres'")
    tree = page.locator("#genre-tree")
    tree.locator(".gt-text").first.wait_for()
    names = lambda: [n.inner_text() for n in tree.locator(".gt-name:visible").all()]  # noqa: E731
    assert names() == ["All genres", "Hip-Hop", "Trap", "Plugg", "A Very Long Genre Name That Has To Wrap Somewhere", "Rock", "Blues", "Other genres"]
    assert len(asked) == 1 and "Shoegaze" not in asked[0]  # a closed branch asks for nothing
    assert rect(tree)["top"] >= rect(page.locator("#folders > *").last)["bottom"] + 20
    folds = tree.locator(".gt-fold")
    assert rect(folds.first)["left"] - rect(tree.locator(".gt-link").first.locator(".gt-name"))["right"] >= 8
    assert folds.count() == 3  # Blues holds nothing but itself
    if page.layout == "phone":
        assert all(rect(b)["bottom"] - rect(b)["top"] >= 43.5 for b in folds.all())
    folds.nth(1).evaluate("(b) => b.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(400)
    folds.nth(1).click()
    assert "Shoegaze" in names() and page.evaluate("location.hash") == "#yours/genres"
    edge = rect(page.locator("#browser"))
    for n in tree.locator(".gt-node:visible, .gt-root").all():
        assert rect(n)["right"] <= edge["right"] + 1
    if os.environ.get("SHOTS"):
        tree.evaluate("(b) => b.scrollIntoView({ block: 'start' })")
        page.wait_for_timeout(400)
        page.screenshot(path=f"{os.environ['SHOTS']}/whole-tree-{page.layout}.png")
    tree.get_by_role("button", name="Open all").evaluate("(b) => b.click()")
    assert "Experimental" in names()
    tree.get_by_role("button", name="Close all").evaluate("(b) => b.click()")
    assert names() == ["All genres", "Hip-Hop", "Rock", "Blues", "Other genres"]
    tree.locator(".gt-link", has_text="Rock").evaluate("(a) => a.click()")
    page.wait_for_timeout(300)
    assert page.evaluate("location.hash").startswith("#yours/family/Rock")


def test_odd_shaped_covers_stay_small_in_the_tree(page):
    """A cover that isn't square keeps its own shape inside its own little spot: it used to blow up the whole row."""
    import io

    from PIL import Image

    def art(route):
        size = {"wide": (640, 420), "tall": (420, 640)}.get(next((n for n in ("wide", "tall") if f"path={n}" in route.request.url), ""), (500, 500))
        out = io.BytesIO()
        Image.new("RGB", size, (190, 60, 60)).save(out, "PNG")
        route.fulfill(body=out.getvalue(), content_type="image/png")
    page.route("**/api/art?**", art)
    covers = [{"path": n, "hash": n} for n in ("square", "wide", "tall")]  # the last one to load decided for the row
    page.route("**/api/yours?view=genres*", lambda r: r.fulfill(json={"name": "Genres", "tracks": [],
        "genres": [{"name": "Trap", "key": "trap", "songs": 5, "albums": 1, "covers": covers, "plays": 0, "spellings": [], "family": "Hip-Hop"}],
        "families": [{"name": "Hip-Hop", "key": "hip-hop", "songs": 5, "albums": 2, "covers": covers, "plays": 0, "members": [{"name": "Trap", "songs": 5}]}],
        "trees": {"Hip-Hop": [{"name": "Trap", "songs": 5, "covers": covers, "kids": []}]}}))
    page.route("**/api/genres/lines", lambda r: r.fulfill(json={"lines": {}}))
    page.evaluate("location.hash = '#yours/genres'")
    tree = page.locator("#genre-tree")
    tree.locator(".gt-family").first.wait_for()
    tree.evaluate("(b) => b.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(900)
    for row in tree.locator(".gt-node").all():
        assert rect(row)["bottom"] - rect(row)["top"] < 110
    if page.layout.startswith("phone"):
        assert tree.locator(".gt-covers img:visible").count() == 0  # no room for them there
        return
    assert tree.locator(".cover-shaped").count() == 4
    for img in tree.locator(".gt-covers img").all():
        r = rect(img)
        assert r["right"] - r["left"] <= 34.5 and r["bottom"] - r["top"] <= 34.5
    shot(page, "tree-covers")



@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_a_genres_page_starts_small_and_ends_with_its_tree(page):
    """Whole rows of albums, ten songs that fade out, Show more and Show all, then the family tree under them."""
    song = page.evaluate("fetch('/api/yours?view=genre&genre=test').then((r) => r.json())")["tracks"][0]
    album = {"id": "", "name": "An Album", "artist": "Someone", "year": 2020, "folder": "x", "songs": 3, "cover": None}
    kid = lambda name, *kids, **more: {"name": name, "songs": 5, "covers": [], "kids": list(kids), **more}  # noqa: E731
    tree = {**kid("Hip-Hop", kid("Trap", kid("Plugg", kid("A Very Long Genre Name That Has To Wrap Somewhere"))), kid("Drill", kid("UK Drill"), via=True)), "root": True, "here": True, "rest": ["Boom Bap"]}
    page.route("**/api/yours?view=family*", lambda r: r.fulfill(json={"name": "Hip-Hop", "members": [{"name": "Trap", "songs": 5}], "tree": tree,
        "albums": [{**album, "name": f"Album {i}"} for i in range(60)], "tracks": [{**song, "path": f"x/{i}.flac"} for i in range(90)], "plays": {}, "starred": [], "total": 90}))
    page.route("**/api/genres/lines", lambda r: r.fulfill(json={"lines": {"Trap": {"text": "Trap is a subgenre of hip-hop music. " * 14, "url": "https://en.wikipedia.org/wiki/Trap"},
        "Plugg": {"text": "My own words.\n" * 40, "own": True}, "UK Drill": {"text": "Short.", "own": True}}}))
    page.evaluate("location.hash = '#yours/family/Hip-Hop'")
    page.locator(".gt-text").first.wait_for()
    cards, rows = page.locator(".genre-grid > *"), page.locator("#tracks .track-row:not(.head)")
    across = page.locator(".genre-grid").evaluate("(g) => getComputedStyle(g).gridTemplateColumns.split(' ').length")
    assert cards.count() in (across * 2, across * 3) and rows.count() == 10

    less = lambda where: page.locator(f"{where} .genre-more").get_by_role("button", name="Show less")  # noqa: E731
    assert less("#folders").count() == less("#tracks").count() == 0  # only once something is opened

    def press(button):
        button.evaluate("(b) => b.scrollIntoView({ block: 'center' })")
        page.wait_for_timeout(400)  # a phone's header folds away after a jump, and the page moves up with it
        button.click()
        page.wait_for_timeout(300)  # Show less holds the page still for a few frames: not while the next jump runs
    first = cards.count()
    press(page.locator("#folders .genre-more button").first)
    assert cards.count() % across == 0 and across * 5 < cards.count() < 60
    second = cards.count()
    press(page.locator("#folders .genre-more button").last)
    assert cards.count() == 60 and page.locator("#folders .genre-more button").all_inner_texts() == ["Show less"]
    press(less("#folders"))
    assert cards.count() == second
    press(less("#folders"))
    assert cards.count() == first and less("#folders").count() == 0
    press(page.locator("#tracks .genre-more button").first)
    assert rows.count() == 60
    press(page.locator("#tracks .genre-more button").last)
    assert rows.count() == 90 and page.locator("#tracks .genre-more button").all_inner_texts() == ["Show less"]
    assert page.locator(".fades-out").count() == 0
    less("#tracks").evaluate("(b) => b.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(400)
    was = rect(less("#tracks"))["top"]
    less("#tracks").click()
    page.wait_for_timeout(500)
    assert rows.count() == 60 and abs(rect(less("#tracks"))["top"] - was) <= 3  # still under the finger
    press(page.locator("#tracks .genre-more button").last)
    box, last = rect(page.locator("#genre-tree")), rect(rows.last)
    assert box["top"] >= last["bottom"] + 20
    edge = rect(page.locator("#browser"))
    for n in page.locator(".gt-node, .gt-root").all():
        assert rect(n)["right"] <= edge["right"] + 1
    assert page.locator(".gt-node.via a").count() == 0 and page.get_by_role("button", name="Add a description").count() == 2
    # A long description never stretches the page: More opens one, Expand all every long one
    texts = page.locator(".gt-text")
    high = lambda: [round(rect(t)["bottom"] - rect(t)["top"]) for t in texts.all()]  # noqa: E731
    small = high()
    assert max(small) <= 65 and page.locator(".gt-more:visible").count() == 2  # not on the short one
    press(page.locator(".gt-more").first)
    assert high()[0] > small[0] + 20 and high()[1:] == small[1:]
    press(page.locator(".gt-all"))
    assert high()[1] > 400 and page.locator(".gt-all").inner_text() == "Collapse all"
    press(page.locator(".gt-all"))
    assert high() == small
    page.locator(".gt-link", has_text="Trap").click()
    page.locator("#genre-tree").wait_for(state="hidden")  # this library has no Trap: nothing of the last page stays
    assert page.evaluate("location.hash") == "#yours/genre/Trap"


INBOX = [("Arriving", "downloading"), ("Unsure", "review"), ("Ready one", "ready"), ("Ready two", "ready"), ("Broken", "error"), ("Done", "filed")]


def _inbox(statuses):
    groups = [{"key": f"@inbox/{name}", "title": name, "artist": "Someone", "status": status, "files": 9, "paths": [], "note": "",
               "score": 90, "release": {"id": f"itunes:{i}", "source": "itunes", "title": name}, "dest": "A/B"} for i, (name, status) in enumerate(statuses)]
    return {"external": {"available": True, "path": "/inbox"}, "downloading": 0, "running": False, "folder_exists": True, "online": True, "counts": {},
            "settings": {"folder": "@inbox", "auto": False, "organize": True, "watch": False, "genres": False}, "groups": groups}


def test_the_inbox_shows_one_group_at_a_time(page):
    """#61: a tab for each group that has something in it, with how many, and the button that goes with it."""
    now = {"d": _inbox(INBOX)}
    page.route("**/api/inbox", lambda route: route.fulfill(json=now["d"]))
    page.route("**/api/inbox/retry-problems", lambda route: route.fulfill(json=now["d"]))
    page.evaluate("""async () => {
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/inbox.js');
      await (await import(src)).openInbox();
    }""")
    tabs = page.locator(".inbox-tabs button")
    assert tabs.all_inner_texts() == ["All 6", "On the way 1", "Ready to file 2", "Check match 1", "Problem 1", "Filed 1"]
    assert page.locator(".inbox-item").count() == 6
    foot = page.locator("#inbox-foot .btn.primary")
    assert page.locator(".inbox-section h3").count() == 3  # together: On the way, Needs you, Filed
    tabs.nth(2).click()
    assert page.locator(".inbox-section h3").count() == 0
    assert page.locator(".inbox-item").count() == 2 and foot.inner_text() == "File 2 confident matches"
    tabs.nth(4).click()
    assert page.locator(".inbox-title").all_inner_texts() == ["Broken"] and foot.inner_text() == "Try again on 1 problem"
    page.wait_for_timeout(400)
    assert covered(tabs.nth(4)) == ""  # swiped into sight on a phone
    now["d"] = _inbox([g for g in INBOX if g[1] != "error"])
    foot.click()
    page.locator(".inbox-tab-empty").wait_for()  # it stays on the tab, and says it's empty
    assert page.locator(".inbox-tabs [aria-pressed=true]").inner_text() == "Problem 0"
    assert page.evaluate("document.querySelector('#inbox-body').scrollWidth <= document.querySelector('#inbox-body').clientWidth")


def test_an_inbox_row_says_one_thing_and_the_rest_is_a_tap_away(page):
    """A worse copy of an album you have filled a phone's screen with four labels. Now: one line, and your choices."""
    d = _inbox([("Slime Season 2", "review")])
    note = "It matched, but it looks made from a lossy copy, so it wasn't filed by itself."
    d["groups"][0].update(artist="Young Thug", score=100, files=22, lossy=True, note=note, paths=[f"{ALBUM}/{i:02} Song {i}.flac" for i in range(1, 23)],
        release={"id": "itunes:9", "source": "itunes", "title": "Slime Season 2", "date": "2024", "country": "XW", "formats": "Digital Media", "track_count": 22,
                 "labels": ["YSL Records"], "type": "Album"},
        owned={"folder": "A/B", "tracks": 21, "same": 21, "only_old": 0, "quality": {"old": "Hi-Res FLAC", "new": "FLAC", "verdict": "worse"}})
    page.route("**/api/inbox", lambda route: route.fulfill(json=d))
    sent = []
    page.route("**/api/inbox/accept", lambda route: (sent.append(route.request.post_data_json), route.fulfill(json={
        "status": "filed", "moved_to": "A/B", "note": "", "inbox": d})))
    page.evaluate("""async () => (await import(new URL('js/inbox.js', document.querySelector('script[type=module]').src).href)).openInbox()""")
    row = page.locator(".inbox-item")
    row.wait_for()
    page.wait_for_timeout(500)
    if os.environ.get("SHOTS"):
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
    shot = lambda n: os.environ.get("SHOTS") and page.screenshot(path=f"{os.environ['SHOTS']}/ibx-{page.layout}-{n}.png")  # noqa: E731
    shot("row")
    assert row.locator(".ibx-says").inner_text() == "Your copy is better" and row.bounding_box()["height"] < 100
    row.locator(".inbox-actions .btn").click()
    more = row.locator(".ibx-more")
    more.wait_for()
    page.wait_for_timeout(300)
    shot("open")
    text = more.inner_text()
    for part in ("100%", "YSL Records", "21 songs", "Hi-Res FLAC", "22 songs", "Looks made from an MP3", "Show all 22"):
        assert part in text, part
    assert note not in text and more.locator("li").count() == 5
    assert page.evaluate("document.querySelector('#inbox-body').scrollWidth <= document.querySelector('#inbox-body').clientWidth")
    more.get_by_role("button", name="Show all 22").click()
    assert more.locator("li").count() == 22
    assert [b.strip() for b in more.locator(".ibx-choice .btn").all_inner_texts()] == ["Keep mine", "Keep both", "Replace…"]
    more.get_by_role("button", name="Keep mine").click()
    page.get_by_text("Recently deleted for 30 days").wait_for()  # it asks first
    page.locator("#confirm-dialog").get_by_role("button", name="Cancel").click()
    page.wait_for_timeout(400)
    more.get_by_role("button", name="Keep both").click()
    page.wait_for_function("() => document.querySelector('.toast')")
    assert sent == [{"key": "@inbox/Slime Season 2"}]
    assert row.locator(".ibx-more").is_visible()  # still open after the redraw
    row.locator(".inbox-toggle").click()
    assert not row.locator(".ibx-more").is_visible()


def test_a_copy_you_have_asks_which_one_stays(page):
    """#62: better, and Replace is the button; worse, and it's behind the dots with a warning."""
    d = _inbox([("Better", "review"), ("Worse", "review")])
    note = "You already have this one. Replace it, or keep both."
    for g, verdict, old, new in zip(d["groups"], ("better", "worse"), ("MP3 320", "FLAC"), ("FLAC", "MP3 192"), strict=True):
        g.update(note=note, owned={"folder": "A/B", "tracks": 9, "same": 8, "only_old": 1, "quality": {"old": old, "new": new, "verdict": verdict}})
    sent = []
    page.route("**/api/inbox", lambda route: route.fulfill(json=d))
    page.route("**/api/inbox/accept", lambda route: (sent.append(route.request.post_data_json), route.fulfill(json={
        "status": "filed", "moved_to": "A/B", "note": "", "replaced": True, "inbox": d})))
    page.evaluate("""async () => (await import(new URL('js/inbox.js', document.querySelector('script[type=module]').src).href)).openInbox()""")
    better, worse = page.locator(".inbox-item").all()
    assert "MP3 320 → FLAC" in better.inner_text() and note not in better.inner_text() and "check match" not in better.inner_text().lower()
    assert better.locator(".inbox-actions .btn").inner_text() == "Replace…" and worse.locator(".inbox-actions .btn").inner_text() == "Choose"
    assert page.evaluate("document.querySelector('#inbox-body').scrollWidth <= document.querySelector('#inbox-body').clientWidth")
    better.locator(".btn").click()
    box = page.locator(".copy-ask")
    box.wait_for()
    assert "1 song you have isn't in the new copy" in box.inner_text()
    page.get_by_role("button", name="Replace", exact=True).click()
    box.wait_for(state="hidden")
    assert sent == [{"key": "@inbox/Better", "replace": True}]
    worse.locator(".inbox-more").click()
    menu = page.get_by_role("menuitem")
    assert [x.split("\n")[0] for x in menu.all_inner_texts()][:2] == ["Keep both", "Replace…"]
    menu.nth(1).click()
    page.get_by_text("Replace it with a lower quality?").wait_for()


def test_a_long_list_is_drawn_in_boxes(page):
    """Thousands of rows side by side made a phone stutter. After the first screenful they come in boxes,
    each song once and in order, and choosing them all still counts every one."""
    page.evaluate("""async () => {
      const js = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/');
      const { state } = await import(js + 'state.js'), { renderTracks } = await import(js + 'tools.js');
      const one = state.folder.tracks[0];
      state.folder.tracks = Array.from({ length: 500 }, (_, i) => ({ ...one, path: `x/${i}.flac`, name: `${i}.flac` }));
      renderTracks();
    }""")
    page.locator('.track-row[data-path="x/499.flac"]').wait_for(state="attached")
    assert page.locator(".row-group").count() == 23  # 40 on their own, then 20 to a box
    assert page.evaluate("[...document.querySelectorAll('.track-row:not(.head)')].every((r, i) => r.dataset.path === `x/${i}.flac`)")
    page.evaluate("document.querySelector('.track-row.head input').click()")
    assert page.locator(".track-row.selected").count() == 500


def test_the_tag_filters_buttons_fit(page):
    page.set_viewport_size({"width": 320, "height": 640})
    page.evaluate("document.querySelector('#filter-dialog').showModal()")
    page.wait_for_timeout(500)
    for button in page.locator("#filter-dialog .sheet-foot .btn").all():
        r = button.bounding_box()
        assert r["x"] >= 0 and r["x"] + r["width"] <= 320, r


def test_a_soulseek_download_can_be_looked_at_first(page):
    """#64: "Have a look" opens the songs that came, and stays open when the window redraws."""
    cand = {"username": "seller", "folder": "f", "name": "Quiet Harbour", "tracks": 2, "size": 5e7, "quality": "FLAC", "lossless": True, "free_slot": True,
            "speed": 1, "queue": 0, "score": 1, "index": 0, "tried": True}
    job = {"id": "j1", "query": "q", "status": "arrived", "note": "Downloaded: have a look", "progress": 1, "eta": None, "created": 1, "updated": 1, "upgrade": "A/B",
           "current": {**cand, "files": ["1.flac", "2.flac"]}, "candidates": [cand],
           "inbox": {"key": "@inbox/x", "status": "ready", "title": "Quiet Harbour", "artist": "Someone", "release": None, "score": 97, "note": "",
                     "paths": ["@inbox/x/1.flac", "@inbox/x/2.flac"], "recordings": {}, "dest": ""}}
    page.route("**/api/slskd", lambda r: r.fulfill(json={"enabled": True, "configured": True, "url": "", "has_key": True, "locked": {}, "settings": {}, "inbox": {"folder": "@inbox"},
        "blocked": 0, "check": None, "jobs": [job]}))
    page.route("**/api/slskd/jobs/j1/look", lambda r: r.fulfill(json={"songs": [
        {"name": "1.flac", "title": "A Rather Long Title That Has To Wrap On A Phone (Remastered)", "length": 201, "size": 3e7, "quality": "Hi-Res FLAC", "broken": False},
        {"name": "2.flac", "title": "", "length": None, "size": 10, "quality": "", "broken": True}],
        "have": {"songs": 3, "quality": {"old": "MP3 192", "new": "FLAC", "verdict": "better"}, "missing": ["Lost Song"]}}))
    page.evaluate("""async () => { (await import(new URL('js/search.js', document.querySelector('script[type=module]').src).href)).openSoulseek(); }""")
    row = page.locator(".sk-item")
    row.locator(".ibx-says", has_text="1 file can't be read").wait_for()  # read by itself: it decides whether to replace yours
    page.wait_for_timeout(400)
    assert row.bounding_box()["height"] < 130
    shot = lambda n: os.environ.get("SHOTS") and page.screenshot(path=f"{os.environ['SHOTS']}/skx-{page.layout}-{n}.png")  # noqa: E731
    shot("row")
    row.locator(".inbox-toggle").click()
    look = page.locator(".sk-look")
    look.locator(".sk-look-songs li").first.wait_for()
    page.wait_for_timeout(200)
    shot("open")
    text = row.inner_text()
    for part in ("seller", "A/B", "MP3 192 → FLAC", "Lost Song", "3:21", "Hi-Res FLAC", "30 MB", "Can't be read"):
        assert part in text, (part, text)
    body = page.locator("#soulseek-body")
    assert body.evaluate("(b) => b.scrollWidth <= b.clientWidth")
    # One button, whole, and the rest in a menu: five of them once squeezed "Replace album" down to "ce a".
    buttons = row.locator(".inbox-actions .btn")
    assert buttons.all_inner_texts() == ["Replace…"] and buttons.evaluate("(b) => b.scrollWidth <= b.clientWidth")
    row.locator(".inbox-more").click()
    assert [x.split("\n")[0] for x in page.get_by_role("menuitem").all_inner_texts()] == ["Try the next copy", "Check tags", "Remove"]


def test_soulseek_rows_fit_whatever_they_are_doing(page):
    """Searching, picking, downloading, failed, filed: each a short row, and a request that waits for you is open."""
    cand = {"username": "a-very-long-user-name-from-soulseek", "folder": "f", "name": "Slime Season 2 (2015) [24B-48kHz] Young Thug", "tracks": 22, "size": 5e8,
            "quality": "FLAC 16-bit/44.1 kHz", "lossless": True, "free_slot": True, "speed": 1e6, "queue": 0, "score": 1, "tried": False, "files": ["1.flac"]}
    base = {"query": "Young Thug Slime Season 2", "note": "", "progress": 0, "eta": None, "created": 1, "updated": 1, "upgrade": "", "current": None, "candidates": [], "inbox": None}
    now = {**cand, "index": 0}
    jobs = [{**base, "id": "a", "status": "searching"}, {**base, "id": "b", "status": "choosing", "candidates": [now, {**cand, "index": 1}]},
            {**base, "id": "c", "status": "downloading", "progress": 0.4, "eta": 200, "current": now, "candidates": [now, {**cand, "index": 1}]},
            {**base, "id": "d", "status": "failed", "note": "The sender went offline.", "current": now},
            {**base, "id": "e", "status": "imported", "current": now, "inbox": {"key": "k", "status": "filed", "title": "Slime Season 2", "artist": "Young Thug",
                "release": None, "score": 99, "note": "", "paths": [], "recordings": {}, "dest": "Young Thug/Slime Season 2"}}]
    page.route("**/api/slskd", lambda r: r.fulfill(json={"enabled": True, "configured": True, "url": "", "has_key": True, "locked": {}, "settings": {}, "inbox": {"folder": "@inbox"},
        "blocked": 0, "check": None, "jobs": jobs}))
    page.evaluate("""async () => { (await import(new URL('js/search.js', document.querySelector('script[type=module]').src).href)).openSoulseek(); }""")
    rows = page.locator(".sk-item")
    rows.first.wait_for()
    page.wait_for_timeout(400)
    if os.environ.get("SHOTS"):
        page.screenshot(path=f"{os.environ['SHOTS']}/skx-{page.layout}-mix.png")
    assert rows.count() == 5 and page.locator(".sk-item .ibx-more").count() == 1 and page.locator(".sk-item.choosing .sk-cands > li").count() == 2
    assert "40%" in rows.nth(2).inner_text() and "The sender went offline." in rows.nth(3).inner_text()
    assert page.evaluate("""() => { const b = document.querySelector('#soulseek-body'); return b.scrollWidth <= b.clientWidth
        && [...b.querySelectorAll('.inbox-actions .btn, .sk-cands .btn')].every((x) => x.scrollWidth <= x.clientWidth); }""")
    rows.nth(2).locator(".inbox-more").click()
    page.get_by_role("menuitem", name="Pick another copy (1)").click()
    assert rows.nth(2).locator(".sk-cands > li").count() == 2
    rows.nth(1).locator(".inbox-toggle").click()
    assert not rows.nth(1).locator(".ibx-more").count()  # closed stays closed, though it still waits
    assert rows.nth(1).locator(".inbox-actions .btn").inner_text() == "Pick"


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_the_console_drops_down_and_knows_only_its_own_commands(page):
    """Advanced mode's console: ~ opens it, never while typing, and it runs Codetta's commands and nothing else."""
    shots = os.environ.get("SHOTS")
    box, line = page.locator("dialog.con"), page.locator(".con-type input")
    page.locator("body").press("`")
    assert box.count() == 0  # Advanced mode is off
    page.evaluate("""async () => { const at = (f) => new URL(`js/${f}`, document.querySelector('script[type=module]').src).href;
        (await import(at('editor.js'))).setAdvanced(true); }""")
    page.locator("#filter").focus()
    page.locator("#filter").press("`")
    assert box.count() == 0  # typing in a box is typing
    page.locator("#filter").fill("")
    page.evaluate("document.activeElement.blur()")
    page.locator("body").press("`")
    box.wait_for()
    page.wait_for_timeout(500)
    if shots:
        box.evaluate("(b) => { b.dataset.look = 'terminal'; }")
        page.wait_for_timeout(300)
        page.screenshot(path=f"{shots}/con-{page.viewport_size['width']}-banner.png")
        box.evaluate("(b) => { b.dataset.look = 'original'; }")

    def run(text):
        line.fill(text)
        line.press("Enter")
    run("rm -rf /music; ls")
    page.locator(".con-say.error", has_text="rm: not a command").wait_for()
    run("constructor")
    page.locator(".con-say.error", has_text="constructor: not a command").wait_for()
    run("status")
    page.locator(".con-table:not(.hello)", has_text="up for").wait_for()
    run("tags")
    page.locator(".con-table", has_text="TITLE").first.wait_for()
    line.fill("sta")
    line.press("Tab")
    assert line.input_value() == "status "
    line.fill("")
    line.press("ArrowUp")
    assert line.input_value() == "tags"
    line.fill("")
    phone = page.viewport_size["width"] < 760
    for look in ("original", "terminal"):
        run(f"look {look}")
        run("find song")
        page.wait_for_timeout(400)
        assert box.get_attribute("data-look") == look
        assert page.locator(".con-out").evaluate("(o) => o.scrollTop + o.clientHeight >= o.scrollHeight - 2")  # the newest line shows
        assert page.locator(".con-out").evaluate("(o) => o.scrollWidth <= o.clientWidth")  # and nothing is cut off
        assert page.locator(".con-table.hello").is_visible() == (look == "terminal")
        assert box.evaluate("(b) => b.scrollWidth <= b.clientWidth && b.querySelector('.con-type').getBoundingClientRect().bottom <= innerHeight")
        assert line.evaluate("(i) => i.getBoundingClientRect().width") > 60
        if phone:
            assert float(line.evaluate("(i) => getComputedStyle(i).fontSize").removesuffix("px")) >= 16
            x = page.locator(".con-x").bounding_box()
            assert x["width"] >= 44 and x["height"] >= 44
        if shots:
            page.screenshot(path=f"{shots}/con-{page.viewport_size['width']}-{look}.png")
    if phone:
        page.locator(".con-tabs button", has_text="Requests").click()
    else:
        run("show requests")
    assert page.locator(".con-line.request:visible").count() > 0 and page.locator(".con-line.log:visible").count() == 0
    line.press("`")
    page.wait_for_timeout(500)
    assert not box.evaluate("(b) => b.open")


@pytest.mark.parametrize("page", ["phone-app", "desktop"], indirect=True)
def test_two_fingers_bring_the_console_down_and_devrefresh_reloads(page):
    """Two fingers pulled down from the top open it, and pushed up close it; one finger, a pinch, or Advanced mode
    off do nothing. devrefresh waits for a server that's away, then loads the page again and says so."""
    box, line = page.locator("dialog.con"), page.locator(".con-type input")
    touch = """([type, points]) => { const e = new Event(type, { bubbles: true, cancelable: true });
      Object.defineProperty(e, 'touches', { value: points.map(([x, y]) => ({ clientX: x, clientY: y })) }); document.body.dispatchEvent(e); }"""

    def pull(a, b):
        page.evaluate(touch, ["touchstart", a])
        for part in (0.3, 0.6, 1):
            page.evaluate(touch, ["touchmove", [[p[0] + (q[0] - p[0]) * part, p[1] + (q[1] - p[1]) * part] for p, q in zip(a, b, strict=True)]])
        page.evaluate(touch, ["touchend", []])
        page.wait_for_timeout(400)
    is_open = lambda: box.count() == 1 and box.evaluate("(b) => b.open")  # noqa: E731
    down = [[[120, 100], [220, 110]], [[125, 200], [225, 212]]]
    pull(*down)
    assert not is_open()  # Advanced mode is off
    page.evaluate("""async () => { const at = (f) => new URL(`js/${f}`, document.querySelector('script[type=module]').src).href;
        (await import(at('editor.js'))).setAdvanced(true); }""")
    pull([[120, 100]], [[120, 250]])  # one finger scrolls
    pull([[120, 150], [220, 160]], [[40, 230], [330, 260]])  # a pinch
    low = page.viewport_size["height"] - 200
    pull([[120, low], [220, low]], [[120, low + 100], [220, low + 100]])  # not from the top
    assert not is_open()
    pull(*down)
    assert is_open()
    pull(*reversed(down))
    assert not is_open()
    pull(*down)
    page.evaluate("window.wasHere = true")
    down_for = {"n": 2}

    def answer(route):
        if route.request.resource_type == "fetch" and down_for["n"]:
            down_for["n"] -= 1
            route.fulfill(status=502, body="Bad gateway")
        else:
            route.continue_()
    page.route(lambda u: u.split("#")[0].rstrip("/").count("/") == 2, answer)
    at = page.evaluate("location.hash")
    line.fill("devrefresh")
    line.press("Enter")
    page.locator(".con-say", has_text="isn't answering yet").wait_for()
    assert page.evaluate("window.wasHere") is True
    page.wait_for_function("() => !window.wasHere")
    page.locator(".toast", has_text="Refreshed").wait_for()
    assert page.evaluate("location.hash") == at


@pytest.mark.parametrize("page", ["phone"], indirect=True)
def test_homes_four_buttons_fit(page):
    """Two by two, each with its cover (or its icon), its name and a count, down to the smallest phone."""
    page.evaluate("localStorage.setItem('codetta-layout', 'app'); location.hash = '#yours'")
    page.reload()
    for width in (320, 390):
        page.set_viewport_size({"width": width, "height": 700})
        page.locator(".yours-quick-btn").nth(3).wait_for()
        r = [rect(b) for b in page.locator(".yours-quick-btn").all()]
        assert r[0]["top"] == r[1]["top"] and r[2]["top"] == r[3]["top"] and r[2]["top"] >= r[0]["bottom"]
        assert all(x["right"] <= width and x["bottom"] - x["top"] >= 44 for x in r)
        # One thin line around the whole button, none around the picture in it.
        assert page.evaluate("getComputedStyle(document.querySelector('.yours-quick-btn'), '::after').borderTopWidth") == "1px"
        assert page.evaluate("[...document.querySelectorAll('.yours-quick-art img')].every((i) => getComputedStyle(i).outlineStyle === 'none')")
        assert page.locator(".yours-quick-name").all_inner_texts() == ["Albums", "Songs", "Favourites", "Most played"]
        assert page.evaluate("[...document.querySelectorAll('.yours-quick-name')].every((n) => n.scrollWidth <= n.clientWidth + 1 && n.scrollHeight <= n.clientHeight + 1)")


@pytest.mark.parametrize("page", ["phone"], indirect=True)
def test_a_long_greeting_leaves_stats_beside_it(page):
    """"Merry Christmas, gavin" pushed the Stats button onto a row of its own, looking lost."""
    page.evaluate("localStorage.setItem('codetta-layout', 'app'); location.hash = '#yours'")
    page.reload()
    page.locator(".yours-hello-stats").wait_for()
    for hello in ("Hi", "Merry Christmas, gavin", "Merry Christmas, somebody with a long name"):
        page.locator(".yours-hello h1").evaluate("(h, t) => { h.textContent = t; }", hello)
        h1, stats = rect(page.locator(".yours-hello h1")), rect(page.locator(".yours-hello-stats"))
        assert overlap({**h1, "left": 0, "right": 9999}, stats) and stats["left"] >= h1["right"], hello
        assert abs(stats["right"] - rect(page.locator(".yours-hello"))["right"]) < 1
        if os.environ.get("SHOTS"):
            page.screenshot(path=f"{os.environ['SHOTS']}/hello.png")


def _flat_rows_fit(page, body):
    """Every row says its piece on the left with its button on the right, inside the sheet, and none is a wall of buttons."""
    assert page.evaluate("(b) => { const e = document.querySelector(b); return e.scrollWidth <= e.clientWidth; }", body)
    for row in page.locator(f"{body} .ibx:visible").all():
        r, main, acts = rect(row), rect(row.locator(".inbox-main")), rect(row.locator(".inbox-actions"))
        assert main["right"] <= acts["left"] + 1 and acts["right"] <= r["right"] + 9, (r, main, acts)  # a phone's ⋯ hangs out a little, as in the Inbox
        assert row.locator(".inbox-actions .btn").count() == 1 and main["right"] - main["left"] >= 120
        if not row.locator(".ibx-more:visible").count():
            assert r["bottom"] - r["top"] <= 140


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_filling_in_credits_from_library_health(page):
    base = {"running": False, "available": True, "left": {"albums": 302, "songs": 3507}, "albums": 0, "done": 0, "songs": 0, "failed": 0, "album": "", "error": None, "finished": False}
    now = [base]

    def answer(r):
        if r.request.method == "POST":
            now[0] = {**base, "running": True, "albums": 302, "done": 40, "songs": 411}
        elif r.request.method == "DELETE":
            now[0] = {**base, "finished": True, "albums": 302, "done": 41, "songs": 420, "left": {"albums": 261, "songs": 3000}}
        r.fulfill(json=now[0])

    page.route("**/api/credits-fill", answer)
    page.evaluate("() => import(document.querySelector('script[type=module][src]').src.replace('app.js', 'js/library.js')).then((m) => m.openHealth())")
    row = page.locator("#health-dialog .credits-fill")
    row.wait_for()
    page.wait_for_timeout(400)
    assert "3507 songs without credits" in row.inner_text() and covered(row.locator(".btn")) == ""
    shot(page, "credits-fill")
    row.locator(".btn", has_text="Fill in").click()
    row.locator("progress").wait_for()
    assert "Album 41 of 302. 411 songs" in row.inner_text()
    shot(page, "credits-filling")
    row.locator(".btn", has_text="Stop").click()
    row.locator(".btn", has_text="Carry on").wait_for()
    assert page.evaluate("() => { const b = document.getElementById('health-body'); return b.scrollWidth <= b.clientWidth; }")



def js(page, code, arg=None):
    """Run ``code`` with ``mod(name)``: one of the page's own modules."""
    return page.evaluate("async (arg) => { const mod = (n) => import(new URL(`js/${n}.js`, document.querySelector('script[type=module][src]').src).href); " + code + " }", arg)


@pytest.mark.parametrize("page", ["desktop"], indirect=True)
def test_track_number_suggestion_counts_each_disc(page):
    """On a multi-disc album in one folder, Track suggests the song's place on its own disc."""
    js(page, """const { state } = await mod('state');
      state.folder.tracks.forEach((t, i) => { t.partial = false; t.tags = { ...t.tags, discnumber: [String(i < 7 ? 1 : 2)] }; });
      await (await mod('editor')).openEditor([state.folder.tracks[7].path]);""")
    track = page.locator("#f-tracknumber")
    track.wait_for()
    track.focus()
    page.locator(".suggest-item").first.wait_for()
    assert page.locator(".suggest-item .suggest-value").first.text_content() == "1/7"
    assert page.locator(".suggest-item .suggest-note").first.text_content() == "Position on disc 2"


@pytest.mark.parametrize("page", ["desktop"], indirect=True)
def test_desktop_app_can_change_its_music_folder_in_settings(page):
    """The desktop app's Settings → Library has a button that picks a new music folder."""
    page.route("**/api/desktop/music-folder", lambda r: r.fulfill(json={"changed": True, "path": "/music/new"}))
    js(page, """const { state } = await mod('state');
      state.auth = { ...state.auth, desktop: true };
      await (await mod('settings')).openSettings('library');""")
    button = page.locator("#set-folders button", has_text="Change music folder…")
    button.wait_for()
    button.click()
    page.get_by_text("Music folder set to /music/new", exact=False).wait_for()


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_organize_previews_and_applies_saved_patterns_by_default(page):
    applied = []

    def preview(route):
        custom = route.request.post_data_json.get("pattern")
        dst = "One-time/Song.flac" if custom == "One-time/{title}" else "Saved/Song.flac"
        route.fulfill(json={"counts": {"move": 1, "same": 0}, "extras": 0, "retag": 0,
                            "pattern_revision": None if custom else "saved-patterns",
                            "moves": [{"src": f"{ALBUM}/song.flac", "dst": dst, "status": "move", "companions": []}]})

    def apply(route):
        applied.append(route.request.post_data_json)
        route.fulfill(json={"moved": 1, "retagged": 0, "results": []})

    page.route("**/api/organize/preview", preview)
    page.route("**/api/organize/apply", apply)
    js(page, "await (await mod('library')).openOrganize()")
    box = page.locator("#organize-dialog")
    assert box.locator("#org-pattern").is_hidden()
    box.get_by_text("Saved/Song.flac", exact=False).wait_for()
    custom = box.get_by_role("checkbox", name="Use one custom pattern for this run")
    custom.check()
    box.locator("#org-pattern").fill("One-time/{title}")
    box.get_by_text("One-time/Song.flac", exact=False).wait_for()
    custom.uncheck()
    box.get_by_text("Saved/Song.flac", exact=False).wait_for()
    box.locator("#org-go").click()
    box.wait_for(state="hidden")
    assert applied == [{"folder": ALBUM, "recursive": False, "pattern_revision": "saved-patterns"}]


@pytest.mark.parametrize("page", ["phone"], indirect=True)
def test_a_lost_first_answer_never_leaves_a_blank_page(page):
    lost = [2]

    def drop(route):
        lost[0] -= 1
        return route.abort() if lost[0] >= 0 else route.continue_()
    page.route("**/api/auth/status", drop)
    page.reload()
    page.locator(".track-row:not(.head)").first.wait_for()  # asked again, and nobody noticed
    lost[0] = 10_000
    page.reload()
    again = page.get_by_role("button", name="Try again")
    again.wait_for()
    shot(page, "no-server")
    assert "isn't answering" in page.locator(".quit-note").inner_text()
    lost[0] = 0
    again.click()
    page.locator(".track-row:not(.head)").first.wait_for()


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_a_lost_script_opens_the_page_again(page):
    """What Chrome does when the network changes while a page opens: it drops what it was fetching."""
    lost = [2]

    def drop(route):
        lost[0] -= 1
        return route.abort() if lost[0] >= 0 else route.continue_()

    def fresh(route):  # under another address, or WebKit takes the scripts from its cache
        if route.request.resource_type != "document":
            return route.fallback()
        asked[0] += 1
        res = route.fetch()
        return route.fulfill(response=res, body=re.sub(r"/static/v-[0-9a-f]+/", f"/static/v-{asked[0]:016x}/", res.text()))
    asked = [0]
    page.route("**/*", fresh)
    page.route("**/js/taptime.js*", drop)
    page.reload()
    page.locator(".track-row:not(.head)").first.wait_for()
    assert lost[0] < 0 and page.evaluate("sessionStorage.getItem('codetta-reopened')") is None
    lost[0] = 10_000
    page.reload()
    again = page.get_by_role("button", name="Try again")
    again.wait_for(timeout=20000)
    lost[0] = 0
    again.click()
    page.locator(".track-row:not(.head)").first.wait_for()


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_finding_lyrics_from_library_health(page):
    base = {"running": False, "available": True, "left": {"none": 1782, "words": 313}, "waiting": 0, "can_undo": False, "total": 0, "done": 0, "found": 0, "saved": 0,
            "close": 0, "failed": 0, "song": "", "folder": "", "error": None, "finished": False}
    now, sent = [base], []
    waiting = [{"id": f"w{n}", "path": f"a/{n}.flac", "title": name, "artist": "Young Thug", "album": "Slime Season 2", "duration": 200, "synced": n != 1, "words": n == 2,
                "found": {"title": f"{name} (Remastered)", "artist": "Young Thug", "album": "", "duration": 203}, "text": "[00:01.00]First line of it\n[00:05.00]Second line\n" * 9}
               for n, name in enumerate(["Big Racks", "A Rather Long Title That Goes On And On (feat. Somebody Else)", "Twerk It"])]

    def answer(r):
        if r.request.url.endswith("/undo"):
            now[0] = {**base, "undone": 900, "skipped": 0}
        elif "/waiting" in r.request.url:
            if r.request.method == "POST":
                sent.append(r.request.post_data_json)
                waiting[:] = [w for w in waiting if w["id"] not in sent[-1]["ids"]]
                return r.fulfill(json={"saved": len(sent[-1]["ids"]) if sent[-1]["keep"] else 0, "waiting": len(waiting)})
            return r.fulfill(json={"items": waiting, "total": len(waiting)})
        elif r.request.method == "POST":
            sent.append(r.request.post_data_json)
            now[0] = {**base, "running": True, "total": 2095, "done": 40, "found": 31}
        elif r.request.method == "DELETE":
            now[0] = {**base, "finished": True, "total": 2095, "done": 900, "saved": 702, "waiting": 3, "close": 3, "can_undo": True}
        return r.fulfill(json=now[0])

    page.route("**/api/lyrics-fill**", answer)
    js(page, "(await mod('library')).openHealth();")
    row = page.locator("#lyrics-fill .credits-fill")
    row.wait_for()
    page.wait_for_timeout(400)
    assert "1782 songs without lyrics" in row.inner_text() and "313 songs with words" in row.inner_text()
    shot(page, "lyrics-row")
    row.get_by_role("button", name="Find lyrics").click()
    page.locator("#confirm-dialog select").select_option("lrc")
    page.wait_for_timeout(400)
    shot(page, "lyrics-ask")
    page.locator("#confirm-ok").click()
    row.locator("progress").wait_for()
    assert sent == [{"where": "lrc"}] and "Song 41 of 2095" in row.inner_text()
    row.get_by_role("button", name="Stop").click()
    row.get_by_role("button", name="Undo").wait_for()
    shot(page, "lyrics-done")
    for b in row.get_by_role("button").all():
        assert covered(b) == ""
    row.get_by_role("button", name="Check 3").click()
    items = page.locator(".lf-item")
    items.first.wait_for()
    page.wait_for_timeout(500)
    shot(page, "lyrics-check")
    assert items.count() == 3 and "[00:" not in items.first.inner_text()
    items.first.get_by_role("button", name="Use these").click()
    page.wait_for_function("() => document.querySelectorAll('.lf-item').length === 2")
    items.first.get_by_role("button", name="Not this one").click()
    page.wait_for_function("() => document.querySelectorAll('.lf-item').length === 1")
    assert sent[1:] == [{"ids": ["w0"], "keep": True, "where": "lrc"}, {"ids": ["w1"], "keep": False, "where": "lrc"}]
    assert page.evaluate("() => { const b = document.getElementById('health-body'); return b.scrollWidth <= b.clientWidth; }")
    page.locator("#confirm-ok").click()
    page.wait_for_timeout(400)
    row.get_by_role("button", name="Undo").click()
    page.get_by_text("Every song is as it was").wait_for()


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_timing_lyrics_by_tapping(page):
    """Paste the words, tap as each line starts, listen back, move a line, save. Closed halfway, it's there to go on with."""
    saved = []
    page.route("**/api/lyrics/save", lambda r: (saved.append(r.request.post_data_json), r.fulfill(json={"ok": True, "source": "tag", "saved": []})))
    page.route("**/api/lyrics?**", lambda r: r.fulfill(json={"lyrics": "", "source": None, "synced": False, "words": False}))
    # A song that "plays" without sound: the clock moves when the test says so, the same in every browser.
    page.evaluate("""() => { window.Audio = class extends EventTarget { constructor() { super(); this.paused = true; this.at = 0; this.duration = 60; this.playbackRate = 1; window.fake = this; }
        get currentTime() { return this.at; } set currentTime(v) { this.at = v; }
        play() { this.paused = false; this.dispatchEvent(new Event('play')); return Promise.resolve(); } pause() { this.paused = true; this.dispatchEvent(new Event('pause')); }
        load() {} removeAttribute() {} }; }""")
    js(page, "(await mod('taptime')).openTapTime({ path: 'x/y.flac', title: 'My Song', artist: 'Someone' });")
    d = page.locator("#tap-dialog[open]")
    d.locator("textarea").fill("My Song Lyrics\n[Verse 1]\nHello there\n\nSecond line here\nYou might also like\nThird and last5Embed")
    link = d.get_by_role("link", name="Search on Genius")
    assert link.get_attribute("href") == "https://genius.com/search?q=Someone%20My%20Song" and "noopener" in link.get_attribute("rel")
    page.wait_for_timeout(500)
    shot(page, "tap-words")
    d.get_by_role("button", name="Next").click()
    lines = d.locator(".tt-line .tt-text")
    assert lines.all_text_contents() == ["My Song Lyrics", "Hello there", "Second line here", "Third and last"]
    big = d.locator(".tt-tap")
    assert big.inner_text() == "Start" and covered(big) == ""
    big.click()
    assert not page.evaluate("fake.paused") and big.inner_text() == "Tap" and d.locator(".tt-line.done").count() == 0

    def tap_at(t):
        page.evaluate("(t) => { fake.at = t; }", t)
        big.click()
    tap_at(1.12)
    tap_at(5.12)
    shot(page, "tap-going")
    # Missed it: a line back, and the song with it
    d.get_by_role("button", name="Back a line").click()
    assert d.locator(".tt-line.done").count() == 1 and page.evaluate("fake.at") < 1
    # Closed halfway by accident: nothing is lost
    d.locator("[data-close]").first.click()
    page.locator(".toast-act", has_text="Carry on").click()
    d.locator(".tt-line.done").first.wait_for()
    assert d.locator(".tt-line.done").count() == 1
    big.click()
    for t in (6.12, 9.12):
        tap_at(t)
    assert d.get_by_role("button", name="Save", exact=True).is_disabled()
    tap_at(12.12)
    assert big.is_hidden() and page.evaluate("fake.paused")
    page.wait_for_timeout(400)
    d.locator(".tt-pick").nth(1).click()  # hear it, and move it
    d.get_by_role("button", name="This line later").click()
    d.get_by_role("button", name="This line later").click()
    page.wait_for_timeout(300)
    shot(page, "tap-check")
    assert page.evaluate("() => { const b = document.getElementById('tap-body'); return b.scrollWidth <= b.clientWidth; }")
    for b in d.locator("button:visible").all():
        r = rect(b)
        assert page.layout != "phone" or r["bottom"] - r["top"] >= 43, b.inner_text()
    # A word put right keeps every time
    d.get_by_role("button", name="Edit words").click()
    d.locator("textarea").fill("My Song Lyrics\nHello there!\nSecond line here\nThird and last")
    d.get_by_role("button", name="Next").click()
    d.get_by_role("button", name="Save", exact=True).click()
    page.get_by_text("Lyrics saved for").wait_for()
    assert saved == [{"path": "x/y.flac", "lyrics": "[00:01.00]My Song Lyrics\n[00:06.20]Hello there!\n[00:09.00]Second line here\n[00:12.00]Third and last", "where": "tag"}]


@pytest.mark.parametrize("page", ["desktop"], indirect=True)
def test_timed_lyrics_read_and_written_back(page):
    """What was timed comes back the same; moved, the times of each word go along."""
    out = js(page, """const m = await mod('lyrics'); const both = (t, by = 0) => { const d = m.readTimed(t); for (const r of d.rows) r.t += by; return m.writeTimed(d); };
        return [both(arg[0]), both(arg[0], 1.5), both(arg[1]), both(arg[2])];""",
             ["[ar:Someone]\n[00:01.00]<00:01.00>Hel<00:01.40>lo\n[01:02.50]Plain", "[offset:+500]\n[00:02.00]One\n[00:04.000]Two", "[00:10.00][00:30.00]Again\n[00:20.00]Between"])
    assert out == ["[ar:Someone]\n[00:01.00]<00:01.00>Hel<00:01.40>lo\n[01:02.50]Plain", "[ar:Someone]\n[00:02.50]<00:02.50>Hel<00:02.90>lo\n[01:04.00]Plain",
                   "[00:01.50]One\n[00:03.50]Two", "[00:10.00]Again\n[00:20.00]Between\n[00:30.00]Again"]


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_the_editors_lyrics_tools(page):
    path = page.locator(".track-row:not(.head)").first.get_attribute("data-path")
    js(page, "(await mod('editor')).openEditor([arg]);", path)
    page.wait_for_timeout(1200)  # the whole tags arrive and the editor is drawn again
    page.locator("#editor details.group summary", has_text="Lyrics").click()
    row = page.locator(".lyrics-lookup-row")
    row.scroll_into_view_if_needed()
    shot(page, "lyrics-editor")
    assert row.get_by_role("link", name="Search on Genius").count() == 1
    page.locator(".lyrics-input").fill("[00:01.00]One\n[00:02.00]Two")
    row.get_by_role("button", name="Tap to time").click()
    d = page.locator("#tap-dialog[open]")
    d.get_by_role("button", name="Every line later").click()
    d.get_by_role("button", name="Use these").click()
    page.wait_for_timeout(500)
    assert page.locator(".lyrics-input").input_value() == "[00:01.10]One\n[00:02.10]Two"  # still yours to save


def test_library_health_auto_match_and_deleted_look_like_the_inbox(page):
    """One flat row an album in each: the one thing to know, one button, the rest behind ⋯ or a tap."""
    check = lambda i, label: {"id": i, "category": "tracks", "label": label, "about": "", "enabled": True}  # noqa: E731
    issue = lambda n, album, message, **more: {"id": f"i{n}", "check": "gaps", "category": "tracks", "folder": f"{ALBUM}", "album": album,  # noqa: E731
                                               "artist": "Young Thug", "tracks": 21, "message": message, "detail": ["Track 4"], "more": 0, "fix": None, "actions": ["open"], **more}
    issues = [issue(1, "Slime Season 2", "1 track missing"),
              issue(2, "A Rather Long Album Title That Goes On And On, Deluxe Edition", "12 songs with damaged audio that skip or stop early", folder="No/Cover Here", tracks=1),
              issue(3, "Twice", "2 songs are here twice", fix={"label": "Keep the best copies", "summary": "", "kind": "keep"}),
              issue(4, "Spread out", "Also in 1 other folder", folders=[ALBUM, "Somewhere Else/With A Long Folder Name (2015) [FLAC 24B-48kHz]"])]
    health = {"enabled": True, "indexing": False, "audio_left": 0, "source_left": 0, "albums": 438, "tracks": 5000, "unmatched": 33, "count": 4, "shown_total": 4,
              "categories": [{"id": "tracks", "label": "Tracks", "count": 3}, {"id": "tags", "label": "Tags & files", "count": 1}, {"id": "server", "label": "For your music server and apps", "count": 3}],
              "checks": [check("gaps", "Missing tracks")], "category": "all", "offset": 0, "issues": issues, "ignored": [issue(9, "Left alone", "No cover")], "ignored_total": 1}
    page.route("**/api/folder-covers", lambda r: r.fulfill(json={"covers": {ALBUM: {"path": f"{ALBUM}/01.flac", "hash": "a"}}}))
    page.route("**/api/art?*", lambda r: r.fulfill(content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><path fill="#a43" d="M0 0h9v9H0z"/></svg>'))
    page.route("**/api/library-health?*", lambda r: r.fulfill(json=health))
    page.route("**/api/library-health/ignore", lambda r: r.fulfill(json={**health, "issues": issues[1:], "count": 3, "shown_total": 3}))
    call = """async ([file, fn]) => { (await import(new URL(`js/${file}.js`, document.querySelector('script[type=module]').src).href))[fn](); }"""
    page.evaluate(call, ["library", "openHealth"])
    body = page.locator("#health-body")
    body.locator(".ibx-cover img").first.wait_for()  # the album's own cover
    _flat_rows_fit(page, "#health-body")
    assert body.locator(".inbox-actions .btn").all_inner_texts() == ["Open", "Open", "Fix", "Open"]
    tabs = rect(body.locator(".inbox-tabs"))
    assert tabs["bottom"] - tabs["top"] <= 60  # one line, swiped sideways
    row = body.locator(".ibx").first
    row.locator(".inbox-toggle").click()
    assert "Missing tracks" in row.locator(".ibx-more").inner_text() and "Track 4" in row.locator(".ibx-more").inner_text()
    body.locator(".ibx").nth(3).locator(".inbox-toggle").click()
    _flat_rows_fit(page, "#health-body")
    if os.environ.get("SHOTS"):
        page.wait_for_timeout(500)
        page.screenshot(path=f"{os.environ['SHOTS']}/flat-health-{page.layout}.png")
    row.locator(".inbox-more").click()
    page.get_by_role("menuitem", name="Ignore").click()
    page.wait_for_timeout(200)
    assert body.locator(".inbox-title").first.inner_text().startswith("A Rather Long")
    page.locator("#health-dialog [data-close]").first.click()
    page.wait_for_timeout(400)

    care = {"enabled": True, "mode": "tags", "paused": False, "done": 444, "total": 444, "started": 1766481720, "finished": 1766481740, "current": "", "running": False,
            "counts": {"tagged": 23, "organized": 0, "skipped": 393, "review": 2, "error": 1, "ignored": 1}, "ignored": ["Artist/Left Alone"],
            "review": [{"folder": ALBUM, "status": "review", "note": "Not sure it's the right album (82% match)", "title": ""},
                       {"folder": "Los Tigres/En El Norte La Musica Nunca Se Acaba (Deluxe)", "status": "review", "note": "Couldn't find it online", "title": ""},
                       {"folder": "Loose", "status": "error", "note": "Something went wrong while it was being written to the disk", "title": ""}]}
    page.route("**/api/library-care", lambda r: r.fulfill(json=care))
    page.evaluate(call, ["library", "openCare"])
    page.locator(".care-sheet").wait_for()
    page.locator(".care-ignored summary").evaluate("(s) => s.click()")
    page.wait_for_timeout(500)
    _flat_rows_fit(page, "#confirm-body")
    assert page.locator(".care-sheet .inbox-actions .btn").all_inner_texts() == ["Open", "Open", "Open", "Show again"]
    if os.environ.get("SHOTS"):
        page.screenshot(path=f"{os.environ['SHOTS']}/flat-care-{page.layout}.png")
    more = page.locator(".care-sheet .inbox-more").first
    more.evaluate("(b) => b.scrollIntoView({ block: 'center' })")
    more.click()
    assert page.get_by_role("menuitem").count() == 2
    page.get_by_role("menuitem", name="Try again").click(trial=True)
    page.locator("#confirm-title").click()
    page.locator("#confirm-ok").click()
    page.wait_for_timeout(400)

    now = page.evaluate("Date.now() / 1000")
    items = [{"id": f"t{i}", "what": w, "files": 3, "size": 9e7, "deleted": now - 86400, "expires": now + 86400 * n}
             for i, (w, n) in enumerate([("Artist/An Album With A Name That Is Rather Long (2015)", 12), ("song.flac", 0)])]
    page.route("**/api/deleted", lambda r: r.fulfill(json={"items": items, "files": 6, "size": 18e7, "keep_days": 30}))
    page.evaluate(call, ["files", "openTrash"])
    page.locator(".trash-list .ibx").first.wait_for()
    page.wait_for_timeout(400)
    page.locator(".trash-list .inbox-toggle").first.click()
    _flat_rows_fit(page, "#confirm-body")
    if os.environ.get("SHOTS"):
        page.screenshot(path=f"{os.environ['SHOTS']}/flat-deleted-{page.layout}.png")
    page.locator(".trash-list .inbox-more").first.click()
    page.get_by_role("menuitem", name="Delete now").click()
    page.get_by_text("Number of files").wait_for()  # still asks for the number before anything is erased


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_the_artists_page(page):
    """#68: every artist with their picture, sorted by name, plays or date, and a shelf of them on Home."""
    page.evaluate("() => import(document.querySelector('script[type=module][src]').src.replace('app.js', 'js/browse.js')).then((m) => m.navigate(m.YOURS + 'artists'))")
    cards = page.locator("#folders .yours-artist")
    cards.first.wait_for()
    page.wait_for_timeout(500)
    shot(page, "artists")
    assert page.locator(".yours-title-row h1").inner_text() == "Artists"
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
    box = cards.first.locator(".folder-cover").bounding_box()
    assert abs(box["width"] - box["height"]) < 2 and box["width"] > 80
    page.locator(".sort-chip").click()
    page.locator(".sort-menu").wait_for()
    assert page.locator(".sort-menu [role=menuitemradio]").all_inner_texts()[:3] == ["Name", "Date added", "Most played"]
    page.locator(".sort-menu [role=menuitemradio]", has_text="Most played").first.click()
    page.wait_for_timeout(500)
    assert "Most played" in page.locator(".sort-chip").inner_text()
    page.locator(".view-toggle [aria-label='Show as a list']").first.click()
    page.locator("#folders a.yours-row").first.wait_for()
    shot(page, "artists-list")
    page.locator("#folders a.yours-row").first.click()
    page.locator(".artist-hero-pic").first.wait_for()


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_listening_in_the_inbox(page):
    """#69: a play button on the cover, songs you can tap, and Hold; filing goes on playing from the library."""
    tracks = page.evaluate("(p) => fetch(`/api/browse?path=${encodeURIComponent(p)}`).then((r) => r.json()).then((d) => d.tracks.slice(0, 3))", ALBUM)
    paths = [t["path"] for t in tracks]
    d = _inbox([("Slime Season 2", "ready"), ("Another", "review")])
    d["groups"][0].update(paths=paths, files=3, held=False)
    sent = []

    def hold(r):
        sent.append(r.request.post_data_json)
        d["groups"][0]["held"] = sent[-1]["held"]
        r.fulfill(json=d)

    page.route("**/api/inbox", lambda r: r.fulfill(json=d))
    page.route("**/api/inbox/hold", hold)
    page.route("**/api/inbox/songs?*", lambda r: r.fulfill(json={"tracks": tracks}))
    page.evaluate("() => import(document.querySelector('script[type=module][src]').src.replace('app.js', 'js/inbox.js')).then((m) => m.openInbox())")
    row = page.locator("#inbox-body .ibx").first
    play = row.locator(".ibx-play")
    play.wait_for()
    page.wait_for_timeout(500)
    assert covered(play) == "" and play.bounding_box()["height"] >= 44
    play.click()
    row.locator(".ibx-play.on").wait_for()
    shot(page, "inbox-listen")
    row.locator(".inbox-toggle").click()
    songs = row.locator("button.inbox-song")
    songs.nth(2).click()
    page.wait_for_function("() => document.querySelectorAll('#inbox-body button.inbox-song')[2].classList.contains('on')")
    row.locator(".inbox-more").click()
    page.locator(".tools-item", has_text="Hold for a listen").click()
    row.locator(".ibx-says", has_text="Held for a listen").wait_for()
    assert sent == [{"key": d["groups"][0]["key"], "held": True}]
    shot(page, "inbox-held")
    assert page.locator("#inbox-dialog button", has_text="confident match").count() == 0  # "File all" leaves it alone
    # Filed while it plays: the queue goes by the songs' new places.
    now = page.evaluate("""async () => { const m = await import(new URL('js/player.js', document.querySelector('script[type=module]').src).href);
      document.querySelector('#inbox-body button.inbox-song').click();
      for (let i = 0; !m.player.track && i < 150; i++) await new Promise((r) => setTimeout(r, 20));
      if (!m.player.track) return ['nothing plays', document.querySelector('.toast')?.textContent, document.querySelectorAll('#inbox-body button.inbox-song').length, ''];
      const was = m.player.path; m.songsMoved({ [was]: was + '?new' }); return [was + '?new', m.player.path, m.player.track.path, m.player.audio.src]; }""")
    assert now[0] == now[1] == now[2] and "%3Fnew" in now[3]


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_playlists_dropped_on_each_other_make_a_folder(page):
    """Hold one over another: a folder, open downward. More can go in, and out again; a menu exports it. In covers and rows, and the sidebar."""
    desktop = page.layout == "desktop"
    ids = page.evaluate("""async () => { const out = []; for (const name of ["Alpha", "Bravo", "Charlie", "Delta"]) out.push(String((await (await fetch("/api/playlists", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, paths: [] }) })).json()).id)); return out; }""")
    where = "side" if desktop else "home"
    at = lambda key: page.locator(f'[data-lists="{where}"] > [data-list="{key}"]')  # noqa: E731
    fire = """([sel, x, y, type, kind]) => (sel ? document.querySelector(sel) : document).dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true,
      pointerId: 7, pointerType: kind, isPrimary: true, button: type === "pointermove" ? -1 : 0, clientX: x, clientY: y }))"""
    lists = lambda: page.evaluate("async () => (await (await fetch('/api/yours')).json()).lists")  # noqa: E731

    def drag(key, spot, wait=500, look=None):
        """Drag ``key`` until its middle is over ``spot()``, and wait there."""
        el = at(key)
        el.evaluate("(e) => e.scrollIntoView({ block: 'center' })")
        page.wait_for_timeout(250)
        kind, sel, b = "mouse" if desktop else "touch", f'[data-lists="{where}"] > [data-list="{key}"]', rect(el)
        x, y = (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2
        page.evaluate(fire, [sel, x, y, "pointerdown", kind])
        if not desktop:
            page.locator(".ctx-menu").wait_for()
        page.evaluate(fire, [sel, x + 12, y + 12, "pointermove", kind])  # open folders fold away now
        tx, ty = spot()
        page.evaluate(fire, [sel, tx, ty, "pointermove", kind])
        page.wait_for_timeout(wait)
        if look:
            shot(page, look)
        page.evaluate(fire, [sel, tx, ty, "pointerup", kind])
        page.wait_for_timeout(400)

    def middle(key):
        def of():
            b = rect(at(key))
            return (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2
        return of
    try:
        page.reload()
        if desktop:
            at(ids[0]).wait_for()
            if page.get_by_text("Try song recognition").count():  # room for the whole list
                page.locator(".heard-side .heard-close").first.click()
        else:
            page.locator("#tab-yours").tap()
            at(ids[0]).wait_for()
        for view in ("list",) if desktop else ("grid", "list"):
            if not desktop:
                page.locator(f'.yours-pls .view-toggle [aria-label="Show as a {view}"]').tap()
                page.wait_for_timeout(300)
            drag(ids[1], middle(ids[0]), look=f"folder-drop-{view}")
            page.locator("#confirm-dialog input").fill("Road trips")
            page.locator("#confirm-ok").click()
            page.wait_for_timeout(500)
            got = lists()["folders"]
            assert [(f["name"], f["lists"]) for f in got] == [("Road trips", [ids[0], ids[1]])], view
            fid = got[0]["id"]
            folder = page.locator(f'[data-lists="{where}"] > [data-list="{fid}"]')
            tray = page.locator(f'[data-tray="{fid}"][data-lists="{where}"]')
            assert folder.get_attribute("aria-expanded") == "true" and tray.locator("[data-list]").count() == 2  # opened downward
            assert rect(tray)["top"] >= rect(folder)["bottom"] - 1
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            drag(ids[2], middle(fid))  # another one in
            assert lists()["folders"][0]["lists"] == ids[:3], view
            shot(page, f"folder-open-{view}")
            folder.click()
            page.wait_for_timeout(300)
            assert tray.count() == 0 and folder.get_attribute("aria-expanded") == "false"
            shot(page, f"folder-closed-{view}")
            folder.click()
            tray.wait_for()
            page.wait_for_timeout(300)
            drag(ids[0], middle(ids[3]), wait=60)  # out of the tray, let go at once: beside that one, not in a new folder
            d = lists()
            assert d["folders"][0]["lists"] == ids[1:3] and ids[0] in d["order"], (view, d)
            # Its menu: export, and take it apart.
            folder.click(button="right") if desktop else folder.evaluate("(e) => e.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 60, clientY: 300 }))")
            menu = page.locator(".ctx-menu")
            menu.get_by_text("Export", exact=True).click()
            with page.expect_download() as dl:
                menu.get_by_text("A list to read (.txt)").click()
            assert dl.value.suggested_filename.replace("_", " ") == "Road trips.txt"  # WebKit writes the space its own way
            page.wait_for_timeout(800)  # two menus within a moment are one long press
            folder.click(button="right") if desktop else folder.evaluate("(e) => e.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 60, clientY: 300 }))")
            menu.get_by_text("Take the folder apart").click()
            page.locator("#confirm-ok").click()
            page.wait_for_timeout(400)
            d = lists()
            assert d["folders"] == [] and set(ids) <= {e for e in page.locator(f'[data-lists="{where}"] > [data-list]').evaluate_all("(l) => l.map((e) => e.dataset.list)")}
            page.evaluate("""() => fetch("/api/yours/lists", { method: "PUT", headers: { "Content-Type": "application/json" }, body: '{"order": [], "folders": []}' })""")
            page.reload()
            at(ids[0]).wait_for()
    finally:
        page.evaluate("""async (ids) => { for (const id of ids) await fetch(`/api/playlists/${id}`, { method: "DELETE" });
          await fetch("/api/yours/lists", { method: "PUT", headers: { "Content-Type": "application/json" }, body: '{"order": [], "folders": []}' }); }""", ids)


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_artist_folders_in_settings(page):
    page.evaluate("() => import(new URL('js/settings.js', document.querySelector('script[type=module]').src).href).then((m) => m.openSettings('library'))")
    fold = page.locator("#set-artist-folders-fold")
    fold.locator("summary").click()
    fold.get_by_role("button", name="Add an artist").click()
    fold.locator("input[type=text]").first.fill("Northern Lights")
    fold.locator(".af-folder").fill("Northern")
    fold.get_by_role("button", name="Save").click()
    fold.locator(".af-takes").wait_for()
    assert "Northern Lights" in fold.locator(".af-takes").inner_text()
    fold.locator(".af-item").scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    shot(page, "artist-folders")
    assert fold.evaluate("(e) => e.scrollWidth <= e.clientWidth + 1")
    fold.get_by_role("button", name="Remove").click()
    fold.get_by_role("button", name="Save").click()
    page.wait_for_timeout(400)
    assert page.evaluate("async () => (await (await fetch('/api/artist-folders')).json()).artists.length") == 0


@pytest.mark.parametrize("page", ["phone", "desktop"], indirect=True)
def test_an_artists_folder_leads_to_their_page_in_home(page):
    page.evaluate("() => { location.hash = '#/Northern%20Lights'; }")
    link = page.locator(".artist-head .yours-link")
    link.wait_for()
    page.wait_for_timeout(400)
    shot(page, "artist-show-in-home")
    assert link.inner_text() == "Show in Home" and covered(link) == ""
    link.click()
    page.locator(".artist-hero").first.wait_for()
    assert page.locator(".artist-hero h1").inner_text() == "Northern Lights"


def test_snow_settles_on_the_player_and_stays_thin(page):
    """The holiday snow gathers on top of the player: on its edge, out of the way of taps, never deep, and it can be shovelled off."""
    page.evaluate("""async () => { window.fest = await import(document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/festive.js'));
      const now = Date.now; window.later = (s) => { Date.now = () => now() + s * 1000; }; fest.setFestive(true); fest.setSnow(true); }""")
    bank = page.locator("#now-playing > .festive-bank path")
    if page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches"):
        assert bank.count() == 0
        return
    bank.wait_for(state="attached")
    tall = lambda: rect(player(page))["top"] - rect(bank)["top"]  # noqa: E731
    first = tall()
    page.evaluate("() => { later(3600); dispatchEvent(new Event('resize')); document.querySelector('#now-playing').append(document.createComment('')); }")
    page.wait_for_timeout(300)
    if os.environ.get("LAYOUT_SHOTS"):
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        page.screenshot(path=f"{os.environ['LAYOUT_SHOTS']}/snow-{page.layout}.png")
    assert 0 < first < tall() < 9, (first, tall())
    box, bar = rect(bank), rect(player(page))
    assert box["left"] >= bar["left"] - 2 and box["right"] <= bar["right"] + 2
    check_player(page)
    page.evaluate("fest.setBank(false)")
    assert bank.count() == 0 and page.locator(".festive-snow").count() == 1
    page.evaluate("fest.setBank(true)")
    assert bank.count() == 1
    page.evaluate("fest.setFestive(false)")
    assert bank.count() == 0


@pytest.mark.parametrize("page", ["phone", "desktop", "desktop-small"], indirect=True)
def test_the_library_album_page_keeps_its_tools_in_one_row(page):
    """An album with a cover: match, find and the tools in one row under the head, all in reach."""
    page.evaluate("() => { location.hash = '#/Northern%20Lights'; }")
    page.locator("#folders .folder").first.click()
    page.locator(".folder-actions").wait_for()
    page.wait_for_timeout(500)
    acts = page.locator(".folder-actions > *:visible")
    boxes = [rect(a) for a in acts.all()]
    assert boxes and max(b["top"] for b in boxes) - min(b["top"] for b in boxes) < 40, boxes
    if page.layout.startswith("desktop") and page.locator(".album-head").count():
        assert boxes[0]["top"] >= rect(page.locator(".album-head"))["bottom"] - 1
    # Keep as one album, from its menu
    page.locator(".folder-actions button[aria-label=More]:visible, .folder-actions .tool-more:visible").first.click()
    menu = page.locator(".tools-menu")
    item = menu.get_by_text("Keep as one album")
    if not item.is_visible():
        menu.get_by_text("Fix tags").click()
    item.click()
    page.get_by_text("These songs are one album already").wait_for()
    shot(page, "keep-as-one")


def test_a_page_stays_when_only_its_refresh_fails(page):
    """Opening a page you've been to shows it straight away and asks for it again. When that went wrong (a
    phone between two networks, a server restarting) the good page was wiped for an error."""
    rows = page.locator(".track-row:not(.head)")
    count, album = rows.count(), page.evaluate("location.hash")
    page.evaluate("location.hash = '#/'")
    page.wait_for_function("(n) => document.querySelectorAll('.track-row:not(.head)').length !== n", arg=count)
    asked, this = [], "**/api/browse?path=Northern*"  # (the page looks ahead at other folders by itself)

    def broken(route):
        asked.append(route.request.url)
        route.abort() if len(asked) == 1 else route.fulfill(status=503, body="")
    page.route(this, broken)
    for turn in (1, 2):  # no answer at all, then a server that isn't ready
        page.evaluate("(to) => { location.hash = to; }", album)
        page.wait_for_function("(n) => document.querySelectorAll('.toast.error').length >= n", arg=turn)
        assert len(asked) == turn and rows.count() == count and page.locator(".empty-back").count() == 0
        if turn == 1:
            page.unroute(this)
            page.evaluate("location.hash = '#/'")
            page.wait_for_function("(n) => document.querySelectorAll('.track-row:not(.head)').length !== n", arg=count)
            page.wait_for_timeout(1700)  # (an answer is shared for a moment by whoever asks next)
            page.route(this, broken)
    # A folder that's really gone still says so.
    page.unroute(this)
    page.evaluate("location.hash = '#/'")
    page.wait_for_function("(n) => document.querySelectorAll('.track-row:not(.head)').length !== n", arg=count)
    page.wait_for_timeout(1700)
    page.route(this, lambda route: route.fulfill(status=404, json={"detail": "No such folder"}))
    page.evaluate("(to) => { location.hash = to; }", album)
    page.locator(".empty-back").wait_for()


def test_every_window_blurs_the_page_the_same(page):
    """One light blur behind all of them, notifications and the account panel too, made by blurring the page:
    a blurred backdrop is worked out again for every frame that scrolls over it (#15)."""
    blur = "() => getComputedStyle(document.querySelector('.app')).filter"
    page.add_style_tag(content=".app { transition: none !important; }")
    assert page.evaluate(blur) == "none"
    page.evaluate("""async () => { const at = document.querySelector('script[type=module]').src;
      (await import(new URL('js/coverview.js', at).href)).openCoverView('/api/art?path=x', { title: 'x' }); }""")
    page.evaluate("() => document.querySelectorAll('dialog[open]').forEach((d) => d.close())")
    seen = page.evaluate("""() => [...document.querySelectorAll('dialog')].map((d) => { d.showModal();
      const got = [d.id || d.className, getComputedStyle(document.querySelector('.app')).filter, getComputedStyle(d, '::backdrop').backdropFilter || 'none'];
      d.close(); return got; })""")
    assert len(seen) > 20
    for name, behind, backdrop in seen:
        assert (behind, backdrop) == ("none" if name == "player-dialog" else "blur(3px)", "none"), name
    page.evaluate("document.querySelector('#notif-btn').click()")
    page.locator("#notif-panel").wait_for()
    assert page.evaluate(blur) == "blur(3px)"
    page.keyboard.press("Escape")


SIGNED_IN = """async () => {
  const { state } = await import(new URL("js/state.js", document.querySelector("script[type=module]").src).href);
  state.auth = { ...state.auth, auth_enabled: true, username: "ann" };
}"""


@pytest.mark.parametrize("page", ["phone", "tablet", "desktop"], indirect=True)
def test_your_links_sit_under_your_name(page):
    """Nothing filled in: a quiet way there. Filled in: one icon each, big enough to tap, inside the panel."""
    from playwright.sync_api import expect

    page.route("**/api/listenbrainz", lambda r: r.fulfill(json={"enabled": True, "has_token": True, "user_name": "ann-lb"}))
    page.evaluate(SIGNED_IN)
    page.locator("#account-btn").click()
    links = page.locator("#cc-links a")
    expect(links).to_have_count(0)
    page.locator("#cc-links-add").click()
    field = lambda site: page.locator(f"#link-{site}")  # noqa: E731
    expect(field("listenbrainz")).to_have_value("ann-lb")  # scrobbling knows it already
    field("musicbrainz").fill("https://www.discogs.com/user/ann")
    field("musicbrainz").press("Enter")
    expect(page.locator("#link-musicbrainz-error")).to_be_visible()
    for site, typed, after in (("musicbrainz", "ann b", "ann b"), ("rym", "https://rateyourmusic.com/~ann", "ann"), ("aoty", "ann", "ann"),
                               ("discogs", "discogs.com/release/1", "discogs.com/release/1")):
        field(site).fill(typed)
        field(site).press("Enter")
        expect(field(site)).to_have_value(after)
    expect(page.locator("#link-musicbrainz-error")).to_be_hidden()
    page.locator("#set-links").scroll_into_view_if_needed()
    shot(page, "links-settings")
    page.locator("#settings-dialog [data-close]:visible").first.click() if page.layout != "phone" else page.evaluate("() => history.go(-2)")
    expect(page.locator("#settings-dialog")).to_be_hidden()
    page.locator("#account-btn").click()
    expect(links).to_have_count(5)
    assert not page.evaluate("() => document.activeElement.matches('#cc-links a')")  # no ring around the first one
    page.wait_for_timeout(1200)
    shot(page, "links-panel")
    assert links.evaluate_all("(els) => els.map((a) => a.href)") == [
        "https://musicbrainz.org/user/ann%20b", "https://listenbrainz.org/user/ann-lb/", "https://rateyourmusic.com/~ann",
        "https://www.albumoftheyear.org/user/ann/", "https://discogs.com/release/1"]
    card = page.locator("#cc-who").bounding_box()
    for i in range(5):
        b = links.nth(i).bounding_box()
        assert b["width"] >= 43.5 and b["height"] >= 43.5
        assert b["x"] >= card["x"] and b["x"] + b["width"] <= card["x"] + card["width"] + 0.5
        assert b["y"] + b["height"] <= card["y"] + card["height"] + 0.5
    # Not for everyone: one switch puts them away, and back again as they were.
    page.evaluate("() => document.querySelector('#open-settings').click()")
    if page.layout == "phone":
        page.locator("#set-nav-list button", has_text="General").click()
    switch = page.locator("#set-links .set-row")
    switch.click()
    expect(field("musicbrainz")).to_be_hidden()
    shot(page, "links-off")
    page.evaluate("() => document.querySelector('#account-btn').click()")
    expect(links).to_have_count(0)
    expect(page.locator("#cc-links-add")).to_be_hidden()
    switch.evaluate("(el) => el.click()")
    expect(field("musicbrainz")).to_have_value("ann b")
    expect(links).to_have_count(5)


def test_today_and_moments_in_stats(page):
    """Today so far keeps up by itself, and every kind of moment fits its row."""
    from playwright.sync_api import expect

    track = page.evaluate("(p) => fetch(`/api/browse?path=${encodeURIComponent(p)}`).then((r) => r.json()).then((d) => d.tracks[5])", ALBUM)
    now, long = time.time(), "Somebody With Quite A Long Name For A Band Indeed, Really"
    kinds = [{"kind": "song", "n": 50, "name": track["title"] if "title" in track else "Song 6", "path": track["path"], "track": track, "cover": None}, {"kind": "artist", "n": 500, "name": long, "folder": None},
             {"kind": "album", "id": "al-x", "name": "Ultimate Northern Lights: The Complete And Expanded Collection", "cover": None},
             {"kind": "back", "days": 800, "name": "Lee", "folder": None}, {"kind": "streak", "n": 30}, {"kind": "busiest", "n": 84}]

    def stats(route):
        d = route.fetch().json()
        d.update(first_play=now - 1e7, today={"plays": 14, "minutes": 52, "artist": long}, moments=[{**m, "at": now - i * 90_000} for i, m in enumerate(kinds)])
        route.fulfill(json=d)

    page.route("**/api/stats?*", stats)
    page.route("**/api/stats/today?*", lambda r: r.fulfill(json={"plays": 15, "minutes": 56, "artist": None}))
    page.clock.install()
    page.evaluate("() => { location.hash = '#yours/stats'; }")
    rows = page.locator(".st-moments > *")
    expect(rows).to_have_count(6)
    expect(page.locator(".st-today")).to_contain_text("52 min")
    page.locator(".st-moments").scroll_into_view_if_needed()
    shot(page, "moments")
    page.evaluate("() => document.querySelector('.st-today').scrollIntoView({ block: 'center' })")
    shot(page, "today")
    width = page.evaluate("() => document.documentElement.clientWidth")
    for box in [page.locator(".st-today").bounding_box(), *(rows.nth(i).bounding_box() for i in range(6))]:
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + 0.5
    expect(rows.nth(3)).to_contain_text("Back after 2 years")
    page.clock.run_for(31_000)
    expect(page.locator(".st-today")).to_contain_text("56 min")


BELL = {
    "live": [
        {"id": "lyrics", "title": "Looking for lyrics", "done": 1240, "total": 3456, "unit": "song", "percent": 35, "now": "Everything In Its Right Place (Live From A Very Long Title Indeed)",
         "eta": None, "paused": False, "can": "stop", "open": {"open": "health"}, "quiet": False},
        {"id": "soulseek", "title": "Downloading", "done": None, "total": None, "unit": "song", "percent": 62, "now": "Radiohead In Rainbows", "eta": 180, "paused": False,
         "can": None, "open": {"open": "soulseek"}, "quiet": False},
        {"id": "damage", "title": "Listening for damaged audio", "done": 812, "total": 3456, "unit": "song", "percent": 23, "now": "", "eta": None, "paused": False,
         "can": "pause", "open": {"open": "health"}, "quiet": True}],
    "items": [
        {"id": 3, "kind": "health", "title": "Library health found 14 things", "body": "No cover (9)", "counts": [{"label": "No cover", "n": 9}, {"label": "Disc numbers missing", "n": 5}],
         "action": {"open": "health"}, "read": False, "can_undo": False, "left": 14, "fixable": ["a", "b", "c", "d", "e"],
         "items": [{"id": "a", "folder": ALBUM, "title": "The Dark Side of the Moon", "note": "Set the disc number from its folder (“CD2” → 2) on 5 songs",
                    "buttons": [{"label": "Fix", "do": "health-fix", "issue": "a"}, {"label": "Ignore", "do": "health-ignore", "issue": "a"}]},
                   {"id": "f", "folder": "Artist 00", "title": "Blonde", "note": "No cover", "buttons": [{"label": "Open", "do": "folder", "path": "X"}, {"label": "Ignore", "do": "health-ignore", "issue": "f"}]}],
         "buttons": [{"label": "Fix 5", "do": "health-fix-all"}, {"label": "See all", "do": "health"}]},
        {"id": 2, "kind": "done", "title": "Lyrics found for 212 songs", "body": "Some matches are close but not certain. Check those yourself.", "action": {"open": "health"}, "read": False,
         "can_undo": True, "buttons": [{"label": "Check 18", "do": "lyrics-check"}]},
        {"id": 1, "kind": "problem", "title": "Lidarr isn't picking up your edits", "body": "It can't be reached.", "action": {"open": "settings"}, "read": True, "can_undo": False}],
}


def test_the_bell_shows_whats_under_way_and_what_to_do(page):
    """How far each job is, a Stop on it, and buttons on what was found: all of it on the screen and big enough to tap."""
    import copy

    from playwright.sync_api import expect
    bell, asked = copy.deepcopy(BELL), []
    now = time.time()

    def answer(route):
        r, path = route.request, route.request.url.split("/api/notifications", 1)[1].split("?")[0]
        if r.method != "GET":
            asked.append((r.method, path, r.post_data_json if r.post_data else None))
        if r.method == "DELETE":
            bell["items"] = [n for n in bell["items"] if str(n["id"]) != path[1:]]
        if path == "/live/lyrics":
            bell["live"] = bell["live"][1:]
        route.fulfill(json={"items": [{**n, "time": now - 60 * n["id"]} for n in bell["items"]], "unread": sum(not n["read"] for n in bell["items"]), "last_id": 3, "live": bell["live"]})

    def fix(route):
        asked.append(("POST", "fix", route.request.post_data_json))
        bell["items"][0]["items"].pop(0)
        bell["items"][0]["left"] = 13
        route.fulfill(json={"fixed": 5, "failed": 0, "errors": [], "health": {}})

    page.route("**/api/notifications**", answer)
    page.route("**/api/library-health/fix", fix)
    page.route("**/api/library-health/ignore", lambda r: r.fulfill(json={}))
    js(page, "(await mod('notifications')).pollNotifications()")
    expect(page.locator("#notif-btn[data-busy]")).to_have_count(1)
    page.locator("#notif-btn").click()
    panel = page.locator("#notif-panel")
    expect(panel.locator(".notif-live")).to_have_count(3)
    expect(panel.locator(".notif-pct").first).to_have_text("35%")
    page.wait_for_timeout(700)
    shot(page, "bell")
    width = page.evaluate("() => document.documentElement.clientWidth")
    phone = page.layout.startswith("phone")
    for b in panel.locator("button:visible").all():
        box = b.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + 0.5, b.inner_text()
        if phone and not {"link-btn", "btn"} & set((b.get_attribute("class") or "").split()):
            assert box["height"] >= 43.5, b.inner_text()
        assert b.evaluate("(x) => getComputedStyle(x).boxShadow") == "none", b.inner_text()  # flat, like the Inbox
    assert panel.evaluate("(p) => p.scrollWidth <= p.clientWidth + 1")
    for row in panel.locator(".notif-row").all():  # the button beside what it's about, never on a line of its own
        text, acts = row.locator(".notif-item").bounding_box(), row.locator(".inbox-actions").bounding_box()
        assert acts["x"] >= text["x"] + text["width"] - 1
    panel.get_by_role("button", name="Fix", exact=True).click()
    expect(panel.locator(".notif-things .ibx")).to_have_count(1)
    assert ("POST", "fix", {"id": "a"}) in asked
    page.locator(".toast", has_text="Fixed.").wait_for()
    # Ignoring one can be undone, and that button isn't behind the panel.
    menu = page.locator(".tools-menu")
    panel.locator(".notif-things .inbox-more").click()
    menu.get_by_text("Ignore", exact=True).click()
    expect(panel).to_be_visible()  # the menu is the panel's own: using it doesn't close it
    undo = page.locator(".toast-act", has_text="Undo")
    undo.wait_for()
    page.wait_for_timeout(500)
    assert undo.evaluate("(t) => { const b = t.getBoundingClientRect(); return t.contains(document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2)); }")
    expect(panel.locator(".notif-live .notif-x svg").first).to_be_visible()
    panel.locator(".notif-card", has_text="Lidarr").scroll_into_view_if_needed()
    shot(page, "bell-end")
    panel.get_by_role("button", name="Stop: Looking for lyrics").click()
    expect(panel.locator(".notif-live")).to_have_count(2)
    assert ("POST", "/live/lyrics", {"do": "stop"}) in asked
    panel.locator(".notif-card", has_text="Lidarr").locator(".inbox-more").click()
    menu.get_by_text("Dismiss", exact=True).click()
    expect(panel.locator(".notif-card")).to_have_count(2)
    assert ("DELETE", "/1", None) in asked
    panel.locator(".notif-card", has_text="Lyrics found").evaluate("""(el) => {
      const at = (type, x) => el.dispatchEvent(Object.assign(new Event(type, { bubbles: true }), { touches: type === 'touchend' ? [] : [{ clientX: x, clientY: 300 }] }));
      at('touchstart', 300); at('touchmove', 280); at('touchmove', 180); at('touchend', 180); }""")
    expect(panel.locator(".notif-card")).to_have_count(1)


def test_arrange_home_is_a_button_clear_of_whats_around_it(page):
    page.evaluate("() => { location.hash = '#yours'; }")
    btn = page.locator(".home-arrange-btn")
    btn.wait_for()
    btn.evaluate("(b) => b.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(300)
    shot(page, "arrange-home")
    assert btn.bounding_box()["height"] >= 43.5
    assert btn.evaluate("(b) => getComputedStyle(b).backgroundColor") not in ("rgba(0, 0, 0, 0)", "transparent")
    gap = page.evaluate("() => { const a = document.querySelector('.home-arrange-btn').getBoundingClientRect(), p = document.querySelector('.home-arrange').previousElementSibling; return p ? a.top - p.getBoundingClientRect().bottom : 99; }")
    assert gap >= 40


# ---- Someone the owner added ----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def household(tmp_path_factory):
    """A Codetta with sign-in and ten artists: its address, and a way to add someone."""
    import urllib.request

    import uvicorn

    from codetta.web.app import Settings, create_app
    root = tmp_path_factory.mktemp("household")
    for n in range(10):
        dest = root / "music" / f"Singer {n}" / "First"
        dest.mkdir(parents=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", dest / "01.flac")
        MetadataEngine().update_tags(dest / "01.flac", {"title": f"Song {n}", "artist": f"Singer {n}", "albumartist": f"Singer {n}", "album": f"First {n}", "tracknumber": "1"})
    app = create_app(Settings(music_dir=root / "music", config_dir=root / "config"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    end = time.time() + 20
    while not srv.started:
        assert time.time() < end, "the test server didn't start"
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())

    def send(path, body):
        opener.open(urllib.request.Request(url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "Origin": url}), timeout=10).read()
    send("/api/auth/setup", {"username": "sam", "password": "owner-pass-1"})
    yield url, lambda name: send("/api/people", {"username": name, "password": "listener-1"})
    srv.should_exit = True
    thread.join(10)


def signed_in(browser, household, layout, name, welcomed):
    from codetta import __version__
    url, add = household
    name = f"{name}-{browser.browser_type.name}-{layout}"  # someone new each time: the welcome comes once
    add(name)
    viewport, touch, _ = LAYOUTS[layout]
    ctx = browser.new_context(viewport=viewport, has_touch=touch)
    ctx.add_init_script(f"localStorage.setItem('codetta-seen-version', '{__version__}');" + ("localStorage.setItem('codetta-welcomed', '1');" if welcomed else ""))
    pg = ctx.new_page()
    pg.goto(url)
    pg.fill("#auth-user", name)
    pg.fill("#auth-pass", "listener-1")
    pg.press("#auth-pass", "Enter")
    return pg, name


@pytest.mark.parametrize("layout", ["phone", "desktop"])
def test_a_listener_gets_a_welcome_and_a_music_app(browser, household, layout):
    expect = sync_api.expect
    pg, name = signed_in(browser, household, layout, "robin", welcomed=False)
    try:
        expect(pg.locator("#setup-step h1")).to_have_text(f"Welcome, {name}")
        box = pg.locator("#welcome").bounding_box()
        assert box["y"] == 0 and box["height"] == pg.viewport_size["height"]  # nothing of the page behind shows
        pg.click(".hello-go")
        expect(pg.locator(".hello-go")).to_be_disabled()
        pg.locator(".hello-artist").nth(2).click()
        expect(pg.locator(".hello-artist").nth(2)).to_have_attribute("aria-pressed", "true")
        pg.click(".hello-go")
        expect(pg.locator("#setup-step h1")).to_have_text("You're all set")
        pg.click(".hello-go")
        expect(pg.locator("#welcome")).to_be_hidden()
        assert pg.evaluate("location.hash") == "#yours"
        expect(pg.locator("#tagfilter-btn")).to_be_hidden()
        assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
        pg.reload()
        expect(pg.locator("#folder-head h1")).to_be_visible()
        expect(pg.locator("#welcome")).to_be_hidden()  # once is enough
    finally:
        pg.context.close()


def test_a_listeners_library_is_their_music_first(browser, household):
    expect = sync_api.expect
    pg, _ = signed_in(browser, household, "phone", "kim", welcomed=True)
    try:
        expect(pg.locator("html.app-mode")).to_have_count(1)
        pg.locator("#tab-library").click()
        expect(pg.locator(".lib-name")).to_have_text(["Favourites", "Artists", "Albums", "Songs", "Genres", "Folders"])
        assert min(b["height"] for b in (r.bounding_box() for r in pg.locator(".lib-row").all())) >= 44
        pg.locator(".lib-row").nth(1).click()
        expect(pg.locator("#folder-head h1")).to_have_text("Artists")
        expect(pg.locator("#tab-library")).to_have_class(re.compile("active"))  # still the tab it came from
        pg.reload()  # its address opens it again
        expect(pg.locator("#folder-head h1")).to_have_text("Artists")
        pg.locator("#tab-yours").click()
        expect(pg.locator("#tab-yours")).to_have_class(re.compile("active"))
        pg.locator("#tab-library").click()
        pg.locator(".lib-row").last.click()
        pg.wait_for_function("location.hash === '#/'")  # the folders
    finally:
        pg.context.close()


# ---- Right-to-left layouts (Arabic) -----------------------------------------------------------------------------

@pytest.mark.parametrize("rtl_page", ["phone", "desktop"], indirect=True)
def test_rtl_language_sets_direction_and_persists(rtl_page):
    """Arabic sets the page right to left, keeps the user's own text untouched, and survives a reload."""
    pg = rtl_page
    assert pg.evaluate("document.documentElement.dir") == "rtl"
    assert pg.evaluate("document.documentElement.lang") == "ar"
    assert pg.evaluate("getComputedStyle(document.documentElement).direction") == "rtl"
    assert pg.locator("#tab-library span").first.text_content() == "المكتبة"
    row = pg.locator(".track-row:not(.head)").first
    assert row.locator(".main-text").first.text_content() == "Song 1"
    assert row.locator(".main").first.get_attribute("translate") == "no"
    assert row.locator(".col-artist").first.text_content() == "Northern Lights"
    assert row.locator(".col-album").first.text_content() == "Quiet Harbour"
    pg.reload()
    pg.locator(".track-row:not(.head)").first.wait_for()
    pg.locator("html[lang='ar'][dir='rtl']").wait_for(state="attached")
    assert pg.locator("#tab-library span").first.text_content() == "المكتبة"


@pytest.mark.parametrize("rtl_locale_page", ["phone"], indirect=True)
def test_rtl_follows_the_browser_language(rtl_locale_page):
    """With nothing saved, an Arabic browser gets Arabic and right-to-left from the start."""
    pg = rtl_locale_page
    assert pg.evaluate("document.documentElement.dir") == "rtl"
    assert pg.evaluate("document.documentElement.lang") == "ar"
    assert pg.evaluate("getComputedStyle(document.documentElement).direction") == "rtl"


@pytest.mark.parametrize("rtl_page", ["phone", "desktop"], indirect=True)
def test_rtl_language_picker_switches_direction(rtl_page):
    """Choosing English in Settings switches the page back to left-to-right; Arabic switches it to right-to-left."""
    pg = rtl_page
    open_settings_section(pg, "general")
    select = pg.locator("#set-lang-card select")
    select.wait_for()
    assert select.input_value() == "ar"
    with pg.expect_navigation():
        select.select_option("en")
    pg.locator(".track-row:not(.head)").first.wait_for()
    pg.wait_for_load_state("networkidle")
    pg.locator("html[lang='en']").wait_for(state="attached")
    assert pg.evaluate("getComputedStyle(document.documentElement).direction") == "ltr"
    assert pg.locator("#tab-library span").first.text_content() == "Library"
    open_settings_section(pg, "general")
    pg.locator("#set-lang-card select").wait_for()
    with pg.expect_navigation():
        pg.locator("#set-lang-card select").select_option("ar")
    pg.locator(".track-row:not(.head)").first.wait_for()
    pg.wait_for_load_state("networkidle")
    pg.locator("html[lang='ar'][dir='rtl']").wait_for(state="attached")
    assert pg.evaluate("getComputedStyle(document.documentElement).direction") == "rtl"


# ---- Right-to-left in the new design (Arabic) --------------------------------------------------------------------

@pytest.mark.parametrize("rtl_look_page", ["phone", "tablet", "desktop"], indirect=True)
def test_rtl_new_design_pages_stay_inside_the_window(rtl_look_page):
    """The new design in Arabic: right to left, no sideways scroll, the bars and cards inside the window."""
    pg = rtl_look_page
    assert pg.evaluate("document.documentElement.dir") == "rtl"
    assert pg.evaluate("document.documentElement.classList.contains('look')")
    assert_no_horizontal_overflow(pg, "album")
    pg.evaluate("location.hash = '#/'")
    pg.locator("#folders .folder").first.wait_for()
    pg.wait_for_timeout(300)
    assert_no_horizontal_overflow(pg, "library")
    pg.evaluate("location.hash = '#yours/songs'")
    pg.locator("#tracks .track-row:not(.head)").first.wait_for()
    pg.wait_for_timeout(300)
    assert_no_horizontal_overflow(pg, "songs")
    pg.evaluate("location.hash = '#yours/albums'")
    pg.locator('[data-name="Quiet Harbour"]').first.wait_for()
    pg.wait_for_timeout(300)
    assert_no_horizontal_overflow(pg, "albums")
    pg.evaluate("location.hash = '#activity'")
    pg.locator(".al-search").wait_for()
    pg.wait_for_timeout(300)
    assert_no_horizontal_overflow(pg, "activity")
    open_settings_section(pg, "general")
    pg.locator("#set-lang-card").wait_for(state="visible")
    pg.wait_for_timeout(400)
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert_inside_window(pg.locator("#set-main"), pg)
    assert pg.locator("#set-body").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
    for card in pg.locator("#set-main .set-card:visible").all():
        assert_inside_window(card, pg)
    pg.keyboard.press("Escape")


@pytest.mark.parametrize("rtl_look_page", ["phone", "tablet", "desktop"], indirect=True)
def test_rtl_new_design_player_and_selection_bar_stay_usable(rtl_look_page):
    """In the new design, right-to-left keeps the player and selection bar whole and inside the window."""
    pg = rtl_look_page
    assert covered(player(pg).locator(".np-play")) == "", "play"
    assert_inside_window(player(pg), pg)
    select_a_song(pg)
    bar = pg.locator(".selection-bar")
    assert not overlap(rect(bar), rect(player(pg))), (rect(bar), rect(player(pg)))
    assert_inside_window(bar, pg)
    for button in bar.locator("button:visible").all():
        assert covered(button) == "", button.inner_text()
    assert_no_horizontal_overflow(pg, "selection")


@pytest.mark.parametrize("look_page", ["phone", "tablet", "desktop"], indirect=True)
def test_new_design_selection_bar_stays_usable(look_page):
    """The selection bar sits above the floating sidebar and Up next panel, so every button can be tapped."""
    pg = look_page
    select_a_song(pg)
    bar = pg.locator(".selection-bar")
    assert_inside_window(bar, pg)
    for button in bar.locator("button:visible").all():
        assert covered(button) == "", button.inner_text()


@pytest.mark.parametrize("rtl_look_page", ["tablet", "desktop"], indirect=True)
def test_rtl_new_design_chrome_is_mirrored(rtl_look_page):
    """Sidebar on the right, the page and player beside it, Up next on the left, rows read right to left."""
    pg = rtl_look_page
    pg.evaluate("location.hash = '#yours/songs'")
    pg.locator("#tracks .track-row:not(.head)").first.wait_for()
    pg.wait_for_timeout(300)
    assert_no_horizontal_overflow(pg, "songs")
    row = pg.locator("#tracks .track-row:not(.head)").first
    assert row.locator(".col-title").evaluate("(el) => getComputedStyle(el).textAlign") == "right"
    title, dur = center_x(row.locator(".col-title")), center_x(row.locator(".col-dur"))
    assert title > dur
    side = pg.locator("#side")
    side_box = side.bounding_box()
    w = pg.viewport_size["width"]
    assert side_box and side_box["x"] > w / 2 and side_box["x"] + side_box["width"] <= w
    assert rect(row)["right"] <= side_box["x"] + 1
    bar = player(pg)
    assert covered(bar.locator(".np-play")) == "", "play"
    assert_inside_window(bar, pg)
    assert rect(bar)["right"] <= side_box["x"] + 1
    panel = pg.locator("#rpanel")
    if panel.is_visible():
        panel_box = rect(panel)
        assert panel_box["left"] < w / 2 and panel_box["right"] <= rect(row)["left"] + 1
        assert panel_box["bottom"] <= rect(bar)["top"] + 1
        actions = pg.locator(".topbar .topbar-actions")
        assert rect(actions)["left"] >= panel_box["right"] - 1
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


@pytest.mark.parametrize("rtl_look_page", ["phone", "tablet", "desktop"], indirect=True)
def test_rtl_new_design_home_hero_stays_inside_the_window(rtl_look_page):
    """The big mix on Home fits, with its name on the reading side (the right)."""
    pg = rtl_look_page
    pg.evaluate("location.hash = '#yours'")
    pg.locator(".look-hero h1").wait_for()
    pg.wait_for_timeout(500)
    assert_no_horizontal_overflow(pg, "home")
    hero = rect(pg.locator(".look-hero"))
    assert hero["left"] <= 0.5 and hero["right"] >= pg.viewport_size["width"] - 0.5
    name = pg.locator(".look-hero h1")
    assert_inside_window(name, pg)
    if pg.layout != "phone":
        side = pg.locator("#side").bounding_box()
        assert side and side["x"] > pg.viewport_size["width"] / 2
        assert name.bounding_box()["x"] + name.bounding_box()["width"] <= side["x"] + 1


@pytest.mark.parametrize("rtl_look_page", ["phone", "desktop"], indirect=True)
def test_rtl_new_design_menus_and_tooltips_stay_on_screen(rtl_look_page):
    """Context menus and the "Favourited!" pill open in the window in the new design too."""
    pg = rtl_look_page
    last = pg.locator(".track-row:not(.head)").last
    last.scroll_into_view_if_needed()
    last.click(button="right")
    menu = pg.locator(".ctx-menu:visible")
    menu.wait_for()
    assert_inside_window(menu, pg, margin=1)
    for item in menu.locator("[role=menuitem]:visible, button:visible").all():
        assert covered(item) == "", item.inner_text()
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(200)
    pg.evaluate("location.hash = '#yours/songs'")
    pg.locator("#tracks .track-row:not(.head)").first.wait_for()
    pg.evaluate("""async () => {
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/shown.js');
      (await import(src)).setMarkPlace('heart', 'right');
    }""")
    heart = pg.locator("#tracks .track-row:not(.head) .mark-slot.mark-heart .heart-btn.in-row").first
    heart.wait_for()
    heart.evaluate("(el) => el.classList.add('say')")
    say = heart.locator(".heart-say")
    say.wait_for(state="visible")
    assert_inside_window(say, pg, margin=1)


@pytest.mark.parametrize("rtl_look_page", ["phone", "desktop"], indirect=True)
def test_rtl_new_design_settings_navigation_and_layout(rtl_look_page):
    """Settings in the new design follows the reading direction: nav on the right, Back flips, arrows flip."""
    pg = rtl_look_page
    open_settings_section(pg)
    if pg.layout.startswith("phone"):
        nav = pg.locator(".set-nav")
        item = pg.locator(".set-nav-list .set-nav-item").first
        item.wait_for()
        assert_inside_window(nav, pg)
        assert covered(item) == ""
        item.click()
        pg.locator("#settings-dialog.in-section").wait_for(state="attached")
        assert_inside_window(pg.locator("#set-main"), pg)
        back = pg.locator("#set-back")
        assert covered(back) == ""
        flip = back.locator("svg").evaluate("(el) => getComputedStyle(el).transform")
        assert flip != "none" and float(flip.split("(")[1].split(",")[0]) < 0, flip
        back.click()
        pg.locator("#settings-dialog:not(.in-section)").wait_for(state="attached")
    else:
        pg.locator("#set-lang-card").wait_for(state="visible")
        pg.wait_for_timeout(400)
        arrow = pg.locator("#set-lang-card select")
        style = arrow.evaluate("(el) => { const s = getComputedStyle(el); return { image: s.backgroundImage, pos: s.backgroundPosition }; }")
        assert "315deg" in style["image"] and "225deg" in style["image"]
        assert "10px 50%" in style["pos"] and "5px 50%" in style["pos"]
        account_name = pg.locator("#account-name")
        assert account_name.get_attribute("dir") == "auto" and account_name.get_attribute("translate") == "no"
        nav_box = pg.locator(".set-nav").bounding_box()
        assert nav_box and nav_box["x"] > pg.viewport_size["width"] / 2
        assert_inside_window(pg.locator(".set-main"), pg)
        borders = pg.locator(".set-nav").evaluate("(el) => [getComputedStyle(el).borderLeftWidth, getComputedStyle(el).borderRightWidth]")
        assert borders[0] != "0px" and borders[1] == "0px", borders
        assert pg.locator("#set-body").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
    pg.keyboard.press("Escape")


@pytest.mark.parametrize("rtl_look_page", ["phone", "desktop"], indirect=True)
def test_rtl_new_design_account_menu_stays_in_the_window(rtl_look_page):
    """The account panel opens under the picture, inside the window, right to left, in the new design."""
    pg = rtl_look_page
    pg.evaluate("""async () => {
      const js = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/');
      const { state } = await import(js + 'state.js');
      state.auth = { auth_enabled: true, username: 'Gavin', desktop: false, role: 'owner' };
      const account = await import(js + 'account.js');
      account.openAccount();
    }""")
    panel = pg.locator("#account-dialog[open] .cc-panel")
    panel.wait_for()
    pg.wait_for_timeout(650)
    assert_inside_window(panel, pg, margin=1)
    name = pg.locator("#cc-name")
    assert name.get_attribute("dir") == "auto" and name.get_attribute("translate") == "no"
    assert name.evaluate("(el) => getComputedStyle(el).textAlign") == "right"
    for el in pg.locator("#account-dialog .cc-toggle:visible, #account-dialog .cc-row:visible, #account-dialog .cc-foot:visible").all():
        assert_inside_window(el, pg, margin=1)


@pytest.mark.parametrize("rtl_page", ["phone", "phone-app", "tablet", "desktop"], indirect=True)
def test_rtl_player_and_selection_bar_stay_usable(rtl_page):
    """In right-to-left the player, selection bar and their buttons stay in the window and out of each other's way."""
    pg = rtl_page
    check_player(pg)
    assert_no_horizontal_overflow(pg, "album")
    assert_inside_window(player(pg), pg)
    select_a_song(pg)
    check_player(pg)
    bar = pg.locator(".selection-bar")
    assert not overlap(rect(bar), rect(player(pg))), (rect(bar), rect(player(pg)))
    assert_inside_window(bar, pg)
    for button in bar.locator("button:visible").all():
        assert covered(button) == "", button.inner_text()
    assert_no_horizontal_overflow(pg, "selection")
    if os.environ.get("LAYOUT_SHOTS"):
        pg.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"rtl-selection-{pg.layout}.png"))


@pytest.mark.parametrize("rtl_page", ["tablet", "desktop-small", "desktop"], indirect=True)
def test_rtl_track_rows_and_desktop_chrome_are_mirrored(rtl_page):
    """Track columns run right to left; on a computer the sidebar is on the right with its border on the inside."""
    pg = rtl_page
    row = pg.locator(".track-row:not(.head)").first
    num, title, dur = center_x(row.locator(".col-num")), center_x(row.locator(".col-title")), center_x(row.locator(".col-dur"))
    assert num > title > dur, (num, title, dur)
    assert row.locator(".col-title").evaluate("(el) => getComputedStyle(el).textAlign") == "right"
    assert row.locator(".col-title").evaluate("""(el) => { const r = document.createRange(); r.selectNodeContents(el); return Math.abs(el.getBoundingClientRect().right - r.getBoundingClientRect().right - parseFloat(getComputedStyle(el).paddingRight)); }""") < 2
    if pg.layout in DESK:
        side = pg.locator("#side")
        side_box = side.bounding_box()
        assert side_box and side_box["x"] + side_box["width"] / 2 > pg.viewport_size["width"] / 2
        layout_box = pg.locator(".layout").bounding_box()
        assert layout_box and layout_box["x"] + layout_box["width"] <= side_box["x"] + 1
        borders = side.evaluate("(el) => [getComputedStyle(el).borderLeftWidth, getComputedStyle(el).borderRightWidth]")
        assert borders[0] != "0px" and borders[1] == "0px", borders
        assert covered(side.locator(".side-brand")) == "" and covered(side.locator(".side-link").first) == ""
        rpanel = pg.locator("#rpanel")
        if rpanel.is_visible():
            panel_box = rpanel.bounding_box()
            assert panel_box and panel_box["x"] + panel_box["width"] / 2 < pg.viewport_size["width"] / 2


@pytest.mark.parametrize("rtl_page", ["phone", "tablet", "desktop"], indirect=True)
def test_rtl_pages_do_not_overflow_horizontally(rtl_page):
    """Arabic labels on the main pages and in Settings do not push controls past the window's edges."""
    pg = rtl_page
    assert_no_horizontal_overflow(pg, "album")
    pg.evaluate("location.hash = '#/'")
    pg.locator("#folders .folder").first.wait_for()
    pg.wait_for_timeout(300)
    assert pg.locator("#folders .folder .folder-name").first.evaluate("(el) => getComputedStyle(el).textAlign") == "right"
    assert_no_horizontal_overflow(pg, "library")
    pg.evaluate("location.hash = '#yours/songs'")
    pg.locator("#tracks .track-row:not(.head)").first.wait_for()
    pg.wait_for_timeout(300)
    assert_no_horizontal_overflow(pg, "songs")
    pg.evaluate("location.hash = '#yours/albums'")
    pg.locator('[data-name="Quiet Harbour"]').first.wait_for()
    pg.wait_for_timeout(300)
    assert_no_horizontal_overflow(pg, "albums")
    pg.evaluate("location.hash = '#activity'")
    pg.locator(".al-search").wait_for()
    pg.wait_for_timeout(300)
    assert_no_horizontal_overflow(pg, "activity")
    open_settings_section(pg, "general")
    pg.locator("#set-lang-card").wait_for(state="visible")
    pg.wait_for_timeout(400)
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert_inside_window(pg.locator("#set-main"), pg)
    assert pg.locator("#set-body").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
    for card in pg.locator("#set-main .set-card:visible").all():
        assert_inside_window(card, pg)
    pg.keyboard.press("Escape")


@pytest.mark.parametrize("rtl_page", ["phone", "desktop"], indirect=True)
def test_rtl_menus_and_tooltips_stay_on_screen(rtl_page):
    """Context menus and the "Favourited!" pill open in the window, not past the edge they used to point to."""
    pg = rtl_page
    last = pg.locator(".track-row:not(.head)").last
    last.scroll_into_view_if_needed()
    last.click(button="right")
    menu = pg.locator(".ctx-menu:visible")
    menu.wait_for()
    assert_inside_window(menu, pg, margin=1)
    for item in menu.locator("[role=menuitem]:visible, button:visible").all():
        assert covered(item) == "", item.inner_text()
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(200)
    pg.evaluate("location.hash = '#yours/songs'")
    pg.locator("#tracks .track-row:not(.head)").first.wait_for()
    pg.evaluate("""async () => {
      const src = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/shown.js');
      (await import(src)).setMarkPlace('heart', 'right');
    }""")
    heart = pg.locator("#tracks .track-row:not(.head) .mark-slot.mark-heart .heart-btn.in-row").first
    heart.wait_for()
    heart.evaluate("(el) => el.classList.add('say')")
    say = heart.locator(".heart-say")
    say.wait_for(state="visible")
    assert_inside_window(say, pg, margin=1)
    assert covered(heart) == ""


@pytest.mark.parametrize("rtl_page", ["phone", "desktop"], indirect=True)
def test_rtl_settings_navigation_and_layout(rtl_page):
    """Settings follows the reading direction: nav on the right, phone Back works, arrows and borders flip."""
    pg = rtl_page
    open_settings_section(pg)
    if pg.layout.startswith("phone"):
        nav = pg.locator(".set-nav")
        item = pg.locator(".set-nav-list .set-nav-item").first
        item.wait_for()
        assert_inside_window(nav, pg)
        assert covered(item) == ""
        arrow = pg.locator("#set-lang-card select")
        arrow.wait_for(state="attached")
        style = arrow.evaluate("(el) => { const s = getComputedStyle(el); return { image: s.backgroundImage, pos: s.backgroundPosition, padLeft: s.paddingLeft }; }")
        assert style["image"].find("315deg") != -1 and style["image"].find("225deg") != -1
        assert style["image"].find("315deg") < style["image"].find("225deg")
        assert "10px 50%" in style["pos"] and "5px 50%" in style["pos"]
        assert style["padLeft"] != "0px"
        item.click()
        pg.locator("#settings-dialog.in-section").wait_for(state="attached")
        assert_inside_window(pg.locator("#set-main"), pg)
        nav_tx = pg.locator(".set-nav").evaluate("(el) => new DOMMatrixReadOnly(getComputedStyle(el).transform).m41")
        assert nav_tx > 0, nav_tx
        back = pg.locator("#set-back")
        assert covered(back) == "" and rect(back)["left"] >= 0 and rect(back)["right"] <= pg.viewport_size["width"]
        flip = back.locator("svg").evaluate("(el) => getComputedStyle(el).transform")
        assert flip != "none" and float(flip.split("(")[1].split(",")[0]) < 0, flip
        back.click()
        pg.locator("#settings-dialog:not(.in-section)").wait_for(state="attached")
        rect(pg.locator(".set-nav"))
        assert covered(pg.locator(".set-nav-list .set-nav-item").first) == ""
        hidden_tx = pg.locator("#set-main").evaluate("(el) => new DOMMatrixReadOnly(getComputedStyle(el).transform).m41")
        assert hidden_tx < -50, hidden_tx
    else:
        pg.locator("#set-lang-card").wait_for(state="visible")
        pg.wait_for_timeout(400)
        arrow = pg.locator("#set-lang-card select")
        style = arrow.evaluate("(el) => { const s = getComputedStyle(el); return { image: s.backgroundImage, pos: s.backgroundPosition, padLeft: s.paddingLeft }; }")
        assert style["image"].find("315deg") != -1 and style["image"].find("225deg") != -1
        assert style["image"].find("315deg") < style["image"].find("225deg")
        assert "10px 50%" in style["pos"] and "5px 50%" in style["pos"]
        assert style["padLeft"] != "0px"
        account_name = pg.locator("#account-name")
        assert account_name.get_attribute("dir") == "auto" and account_name.get_attribute("translate") == "no"
        nav = pg.locator(".set-nav")
        nav_box = nav.bounding_box()
        assert nav_box and nav_box["x"] + nav_box["width"] / 2 > pg.viewport_size["width"] / 2
        assert_inside_window(pg.locator(".set-main"), pg)
        borders = nav.evaluate("(el) => [getComputedStyle(el).borderLeftWidth, getComputedStyle(el).borderRightWidth]")
        assert borders[0] != "0px" and borders[1] == "0px", borders
        assert pg.locator("#set-body").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
    pg.keyboard.press("Escape")


@pytest.mark.parametrize("rtl_page", ["phone", "desktop"], indirect=True)
def test_rtl_account_menu_stays_in_the_window(rtl_page):
    """The account quick-switch panel opens under the picture, inside the window, right to left."""
    pg = rtl_page
    pg.evaluate("""async () => {
      const js = document.querySelector('script[type=module]').src.replace(/app\\.js.*/, 'js/');
      const { state } = await import(js + 'state.js');
      state.auth = { auth_enabled: true, username: 'Gavin', desktop: false, role: 'owner' };
      const account = await import(js + 'account.js');
      account.openAccount();
    }""")
    panel = pg.locator("#account-dialog[open] .cc-panel")
    panel.wait_for()
    pg.wait_for_timeout(650)
    name = pg.locator("#cc-name")
    assert name.get_attribute("dir") == "auto" and name.get_attribute("translate") == "no"
    assert name.evaluate("(el) => [getComputedStyle(el).direction, getComputedStyle(el).textAlign]") == ["ltr", "right"]
    assert name.evaluate("""(el) => { const r = document.createRange(); r.selectNodeContents(el); return el.getBoundingClientRect().right - r.getBoundingClientRect().right; }""") < 2
    if os.environ.get("LAYOUT_SHOTS"):
        pg.screenshot(path=os.path.join(os.environ["LAYOUT_SHOTS"], f"rtl-account-{pg.layout}.png"))
    assert_inside_window(panel, pg, margin=1)
    assert pg.locator("#account-dialog .cc-toggle:visible").count() >= 1
    chevrons = pg.locator("#account-dialog .conn-toggle:visible > svg:last-child").evaluate_all(
        "(els) => els.map((el) => getComputedStyle(el).transform)")
    assert chevrons
    for transform in chevrons:
        assert transform != "none" and float(transform.split("(")[1].split(",")[0]) < 0, transform
    for el in pg.locator("#account-dialog .cc-toggle:visible, #account-dialog .cc-row:visible, #account-dialog .cc-foot:visible").all():
        assert_inside_window(el, pg, margin=1)
    if pg.layout in DESK:
        btn_box = pg.locator("#account-btn").bounding_box()
        panel_box = panel.bounding_box()
        assert panel_box and btn_box and abs(panel_box["x"] - btn_box["x"]) <= 12, (panel_box, btn_box)


@pytest.mark.parametrize("rtl_page", ["phone", "desktop"], indirect=True)
def test_rtl_make_a_mix_sheet_fits(rtl_page):
    """The Make a mix sheet fits the window and keeps Save and Close reachable right to left."""
    pg = rtl_page
    pg.goto(pg.url.split("#")[0] + "#%02")
    card = pg.locator(".make-mix").first
    card.wait_for()
    card.scroll_into_view_if_needed()
    card.click()
    save = pg.locator("#mm-foot .btn.primary")
    save.wait_for()
    pg.locator("#mm-dialog .mm-chip").first.wait_for()
    pg.wait_for_timeout(600)
    sheet = rect(pg.locator("#mm-dialog"))
    assert sheet["top"] >= -0.5 and sheet["bottom"] <= sheet["h"] + 0.5, sheet
    assert_inside_window(pg.locator("#mm-dialog"), pg)
    assert covered(save) == "", "Save"
    assert covered(pg.locator("#mm-dialog .sheet-head .icon-btn")) == "", "Close"
    body = pg.locator("#mm-body")
    assert body.evaluate("(el) => el.scrollHeight > el.clientHeight")
    body.evaluate("(el) => { el.scrollTop = el.scrollHeight; }")
    pg.wait_for_timeout(200)
    assert covered(save) == ""
    assert pg.locator("#mm-dialog").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
    pg.keyboard.press("Escape")


@pytest.mark.parametrize("rtl_page", ["phone"], indirect=True)
def test_rtl_back_from_an_album_goes_up_and_never_loops(rtl_page):
    """Back links keep pointing up the folder trail in Arabic, with the arrow flipped to point right."""
    pg = rtl_page
    pg.evaluate("location.hash = '#/Northern%20Lights/Quiet%20Harbour%20(2019)'")
    back = pg.locator("#crumbs .crumb-back")
    pg.wait_for_function("decodeURIComponent(location.hash).endsWith('Quiet Harbour (2019)')")
    back.wait_for(state="visible")
    arrow = back.evaluate("(el) => getComputedStyle(el, '::before').transform")
    assert arrow != "none" and float(arrow.split("(")[1].split(",")[0]) < 0, arrow
    seen = []
    for _ in range(3):
        if not back.count() or not back.is_visible():
            break
        seen.append(back.inner_text())
        back.click()
        pg.wait_for_timeout(500)
    assert seen == ["Northern Lights", "المكتبة"], seen
    assert pg.evaluate("location.hash") in ("#/", "")


@pytest.mark.parametrize("rtl_page", ["phone", "desktop"], indirect=True)
def test_rtl_a_to_z_scrubber_stays_clear_and_jumps(rtl_page):
    """The A–Z scrubber stays in the window, clear of the player and the folder rows, and still jumps."""
    pg = rtl_page
    pg.evaluate("localStorage.setItem('codetta-az', 'always'); location.hash = '#/x'")
    pg.wait_for_timeout(300)
    pg.evaluate("location.hash = '#/'")
    bar = pg.locator(".az-scrubber")
    bar.wait_for(state="visible")
    pg.wait_for_timeout(400)
    assert_inside_window(bar, pg)
    for letter in ("#", "A", "M", "Z"):
        assert covered(bar.locator(f"button[data-letter='{letter}']")) == "", letter
    assert not overlap(rect(bar), rect(player(pg))), (rect(bar), rect(player(pg)))
    row = pg.locator("#folders .folder").first
    assert not overlap(rect(row), rect(bar)), (rect(row), rect(bar))
    bar.locator("button[data-letter='Q']").click()
    pg.wait_for_timeout(300)
    seen = pg.locator("#browser").evaluate("""(el) => { const b = el.getBoundingClientRect();
      const q = [...document.querySelectorAll('#folders .folder')].find((e) => e.querySelector('.folder-name').textContent.startsWith('Q'));
      const r = q.getBoundingClientRect(); return r.top >= b.top - 1 && r.bottom <= b.bottom + 1; }""")
    assert seen, "the first Q artist isn't on screen after tapping Q"


@pytest.mark.parametrize("rtl_page", ["phone", "tablet"], indirect=True)
def test_rtl_a_long_press_menu_takes_the_next_tap(rtl_page):
    """A long press opens the song's menu in Arabic and its Select item still starts selection."""
    pg = rtl_page
    row = pg.locator(".track-row:not(.head)").nth(3).locator(".main-text")
    box = row.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    press = """([x, y, type]) => {
      const el = document.elementFromPoint(x, y);
      const init = {bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, pointerId: 7, pointerType: "touch", isPrimary: true, button: type === "contextmenu" ? 2 : 0};
      el.dispatchEvent(type === "contextmenu" ? new MouseEvent(type, init) : new PointerEvent(type, init));
    }"""
    pg.evaluate(press, [x, y, "pointerdown"])
    pg.wait_for_timeout(600)
    pg.evaluate(press, [x, y, "contextmenu"])
    pg.evaluate(press, [x, y, "pointerup"])
    pg.wait_for_timeout(1000)
    menu = pg.locator(".ctx-menu:visible")
    assert menu.count() == 1
    assert_inside_window(menu, pg, margin=1)
    item = menu.locator("[role=menuitem]", has_text="تحديد")
    item.wait_for()
    item.tap()
    pg.locator(".selection-bar:not([hidden])").wait_for(timeout=3000)
