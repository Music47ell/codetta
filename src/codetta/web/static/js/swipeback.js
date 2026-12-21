// Swipe back from the left edge, the way iPhone apps go back. Installed on an iPhone's Home Screen,
// Codetta has no browser around it, so no system swipe-back: this is it. Safari (which has its own)
// and Android (whose back gesture is the system's) are left alone.
//
// The page follows your finger; let go past a third of the screen, or with a quick flick, and it goes
// back exactly as the back link at the top does (to the page you came from, or up a level). Anything
// less springs back. It only takes over once the movement is clearly sideways, so scrolling stays
// scrolling, and never while a sheet or menu is open, or while songs are being selected.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { els, state } from "./state.js";
import { pathFromHash, skipNextSlide } from "./browse.js";
import { reducedMotion } from "./dom.js";

const EDGE = 24; // px from the left edge where a swipe back can start (iOS's own is about this)
const DECIDE = 10; // px of movement before deciding: sideways (ours) or up and down (scrolling)
const GO = 1 / 3; // of the screen's width: let go past this and it goes back
const FLICK = 0.5; // px per ms: a quick flick goes back from less far
const SETTLE_MS = 220;

/** Only where nothing else does it: an app on an iPhone's Home Screen (``navigator.standalone``). */
export const swipeBackOn = () => navigator.standalone === true;

const g = { phase: "", x0: 0, y0: 0, t0: 0, dx: 0, lastX: 0, lastT: 0, speed: 0 };

const backLink = () => {
  const a = document.querySelector("#crumbs .crumb-back");
  return a && a.offsetParent !== null ? a : null;
};

function blocked() {
  const html = document.documentElement.classList;
  return !!document.querySelector("dialog[open], .tools-menu, .ctx-menu") || state.selectMode || html.contains("st-editor") || html.contains("st-selection");
}

function place(x, animate) {
  const page = els.browser;
  page.style.transition = animate && !reducedMotion() ? `translate ${SETTLE_MS}ms cubic-bezier(0.2, 0.8, 0.2, 1)` : "none";
  page.style.translate = x ? `${x}px 0` : "";
  document.documentElement.classList.toggle("swiping-back", x > 0);
}

function reset() {
  const page = els.browser;
  page.style.transition = "";
  page.style.translate = "";
  document.documentElement.classList.remove("swiping-back");
}

/** Back, as the back link does it; the page waits off to the side until the one before it is drawn. */
function goBack(link) {
  const width = els.browser.offsetWidth;
  place(width, true);
  const was = state.path;
  setTimeout(() => {
    skipNextSlide(); // your finger already moved this page away
    link.click();
    const until = Date.now() + 4000;
    const shown = () => {
      if ((state.path !== was && state.folder && state.path === pathFromHash() && !els.browser.classList.contains("is-loading"))
          || Date.now() > until) {
        reset();
        if (!reducedMotion()) els.browser.animate([{ opacity: 0.4 }, { opacity: 1 }], { duration: 160, easing: "ease-out" });
        return;
      }
      requestAnimationFrame(shown);
    };
    requestAnimationFrame(shown);
  }, reducedMotion() ? 0 : SETTLE_MS);
}

function start(e) {
  g.phase = "";
  if (e.touches.length !== 1 || blocked()) return;
  const t = e.touches[0];
  if (t.clientX > EDGE || !backLink()) return;
  Object.assign(g, { phase: "maybe", x0: t.clientX, y0: t.clientY, t0: e.timeStamp, dx: 0, lastX: t.clientX, lastT: e.timeStamp, speed: 0 });
}

function move(e) {
  if (!g.phase) return;
  const t = e.touches[0];
  const dx = t.clientX - g.x0, dy = t.clientY - g.y0;
  if (g.phase === "maybe") {
    if (Math.abs(dy) > DECIDE && Math.abs(dy) >= Math.abs(dx)) { g.phase = ""; return; } // scrolling
    if (dx < DECIDE || dx < Math.abs(dy)) return;
    g.phase = "on";
  }
  e.preventDefault(); // ours now: no scrolling underneath
  const dt = e.timeStamp - g.lastT;
  if (dt > 0) g.speed = (t.clientX - g.lastX) / dt;
  g.lastX = t.clientX;
  g.lastT = e.timeStamp;
  g.dx = Math.max(0, dx);
  place(g.dx, false);
}

function end() {
  if (g.phase !== "on") { g.phase = ""; return; }
  g.phase = "";
  const link = backLink();
  const width = els.browser.offsetWidth || window.innerWidth;
  if (link && (g.dx > width * GO || (g.dx > 40 && g.speed > FLICK))) goBack(link);
  else {
    place(0, true);
    setTimeout(reset, reducedMotion() ? 0 : SETTLE_MS);
  }
}

export function initSwipeBack() {
  if (!swipeBackOn()) return;
  document.addEventListener("touchstart", start, { passive: true });
  document.addEventListener("touchmove", move, { passive: false }); // to stop the page scrolling once it's a swipe back
  document.addEventListener("touchend", end, { passive: true });
  document.addEventListener("touchcancel", end, { passive: true });
}
