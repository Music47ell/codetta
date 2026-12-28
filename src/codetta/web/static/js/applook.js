// Codetta's look: a Home that opens on today's mix, edge to edge, and album pages that
// open on the cover, which fades into its own colour. The iPhone app always has it; a browser and the Home
// Screen app have it unless Settings → General → Design says Classic. On phones in the listening layout, and on
// a computer's wide window.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, onSwipe, setKids } from "./dom.js";
import { els, state, toast } from "./state.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { YOURS, hashFor } from "./browse.js";
import { bringBack, playAll, player } from "./player.js";
import { appMode, deskLook, newDesign, onLayoutChange } from "./appmode.js";
import { inIphoneApp } from "./nativeaudio.js";
import { albumCover, shows } from "./shown.js";

export const appLook = () => deskLook() || (appMode() && (inIphoneApp || newDesign()));

/** Which kind of page is showing, on <html>, for app.css. Called with every page drawn. */
export function markLook() {
  const root = document.documentElement, y = state.folder?.yours, on = appLook();
  const album = on && y?.view === "album" && !!y.album?.cover;
  const home = on && !!y && !y.view && !!heroMix(y);
  root.classList.toggle("look", on);
  root.classList.toggle("look-home", home);
  root.classList.toggle("look-parts", on && !!y && !y.view); // Home, with or without the big mix on top
  root.classList.toggle("look-album", album);
  root.classList.toggle("look-center", album && albumCover() !== "wide");
  root.classList.toggle("look-beside", album && deskLook() && albumCover() === "beside");
  root.classList.toggle("look-page", on && !home && !album); // every other page: the same bar, big title and lists
  root.classList.toggle("look-root", on && !state.path);
  root.classList.toggle("look-music", on && (!!y || !!state.folder?.search)); // music, not files: no file names under the songs
  if (home) root.style.setProperty("--hero", heroMix(y).colour);
  if (on && !watching) {
    watching = true;
    // The page blurs away towards the clock and behind the bars at the bottom, more the closer it gets (app.css).
    const edge = (side) => h("div", { class: `look-edge look-edge-${side}`, "aria-hidden": "true" }, h("i"), h("i"), h("i"));
    // Inside the page, like the bars: behind a window the page is blurred as one, and they must stay under the bars then too.
    document.querySelector("#app").append(edge("top"), edge("bottom"));
    if (!inIphoneApp) easeOff(root);
    swipeAway(document.querySelector("#now-playing"));
    swipeBack(document.querySelector("#tabbar"));
    els.browser.addEventListener("scroll", () => root.classList.toggle("look-scrolled", els.browser.scrollTop > 6), { passive: true });
  }
}
let watching = false;

/** Blur is the dear part of the glass. A phone that can't keep up while it scrolls gets a plainer kind (app.css .look-lite). */
function easeOff(root) {
  try { if (sessionStorage.getItem("codetta-lite") === "1") { root.classList.add("look-lite"); return; } } catch { /* private mode */ }
  let last = 0, timer = 0, frames = [];
  const tick = (now) => { if (last) frames.push(now - last); last = now; timer = requestAnimationFrame(tick); };
  const judge = () => {
    cancelAnimationFrame(timer); timer = 0; last = 0;
    if (frames.length < 60) return; // too little scrolling to say, so far
    const usual = frames.sort((a, b) => a - b)[frames.length >> 1];
    frames = [];
    if (usual < 30) return; // over 33 frames a second
    root.classList.add("look-lite");
    els.browser.removeEventListener("scroll", watch);
    try { sessionStorage.setItem("codetta-lite", "1"); } catch { /* private mode */ }
  };
  let still = 0;
  const watch = () => { if (!timer) timer = requestAnimationFrame(tick); clearTimeout(still); still = setTimeout(judge, 160); };
  els.browser.addEventListener("scroll", watch, { passive: true });
}

/** A swipe up on the bar at the bottom brings the player you put away back up. The bar follows a little, so it
 *  feels like pulling something out of it. */
function swipeBack(bar) {
  onSwipe(bar, {
    take: (s) => s.axis === "y" && s.dy < 0 && !player.track,
    move: (s) => { bar.style.translate = `0 ${-14 * (1 - Math.exp(Math.min(0, s.dy) / 60))}px`; },
    end: (s, { speed, cancelled }) => {
      bar.style.translate = "";
      if (!cancelled && (s.dy < -34 || (s.dy < -16 && speed > 0.4))) { hint?.remove(); bringBack(); }
    },
  });
}

/** Said once: where the player went, and how to get it back. */
let hint = null;
function sayOnce() {
  try {
    if (localStorage.getItem("codetta-told-bring-back")) return;
    localStorage.setItem("codetta-told-bring-back", "1");
  } catch { return; }
  hint = toast("Swipe up on the bar at the bottom to bring the player back.");
}

/** The small player has no ✕ here: a swipe down puts it away. */
function swipeAway(bar) {
  let from = null, began = 0;
  const follow = (down) => 72 * (1 - Math.exp(-down / 72)); // with your finger at first, never past the bar under it
  bar.addEventListener("touchstart", (e) => {
    from = deskLook() || e.target.closest("input") ? null : e.touches[0].clientY;
    began = e.timeStamp;
  }, { passive: true });
  bar.addEventListener("touchmove", (e) => {
    if (from === null) return;
    const down = Math.max(0, e.touches[0].clientY - from);
    bar.classList.toggle("dragged", down > 6);
    bar.style.translate = down > 6 ? `0 ${follow(down - 6)}px` : "";
  }, { passive: true });
  const end = (e) => {
    const down = from === null ? 0 : e.changedTouches[0].clientY - from;
    from = null;
    const away = e.type === "touchend" && (down > 48 || (down > 20 && down / Math.max(1, e.timeStamp - began) > 0.5));
    if (away) { // it sinks into the bar from where your finger left it (app.css)
      bar.style.setProperty("--from", `${follow(down - 6)}px`);
      bar.classList.add("by-swipe");
    } else bar.classList.remove("dragged"); // and springs back
    bar.style.translate = "";
    if (!away) return;
    bar.querySelector(".np-close")?.click();
    sayOnce();
  };
  bar.addEventListener("touchend", end);
  bar.addEventListener("touchcancel", end);
}
onLayoutChange(markLook);

const TIMES = [["morning", 5, 12], ["afternoon", 12, 17], ["evening", 17, 22], ["night", 22, 29]];
/** Home's big one: the mix for this time of day, or the first there is. */
export function heroMix(y) {
  if (!shows("home:hero")) return null;
  const hour = (new Date().getHours() + 19) % 24 + 5; // 5 to 28: the small hours belong to the night before
  const now = TIMES.find(([, from, to]) => hour >= from && hour < to)?.[0];
  const mixes = (y.mixes || []).filter((m) => m.lines && m.family !== "smart");
  return mixes.find((m) => m.id === now) || mixes[0] || null;
}

/** Play a mix from Home, without opening its page. */
export async function playMix(m, btn, shuffled = false) {
  if (btn?.disabled) return;
  if (btn) btn.disabled = true;
  try {
    const d = await api("GET", `/api/yours?view=mix&album=${encodeURIComponent(m.id)}`);
    if (d.tracks?.length) playAll(d.tracks, shuffled); else toast("Nothing in this mix today", "error");
  } catch (err) { toast(err.message, "error"); } finally { if (btn) btn.disabled = false; }
}

const mixHref = (m) => hashFor(`${YOURS}mix:${m.id}`);

/** A note's first sentence, in the page's language. */
const brief = (note) => { const one = tr(note).split(/(?<=[.!?。])\s/)[0]; return one.length > 90 ? tr("Made from what you play most.") : one; };

export function homeHero(m) {
  const [bold, light] = m.lines;
  // A computer: eight columns of four, as many as the window is wide for, and never a cover right under itself.
  const n = m.art.length, down = n % 3 ? 3 : 2;
  const tiles = !n ? [] : Array.from({ length: deskLook() ? 32 : 4 }, (_, i) => m.art[(deskLook() ? Math.floor(i / 4) + (i % 4) * down : i) % n]);
  return h("div", { class: "look-hero", "data-ink": m.ink },
    h("div", { class: "look-tiles", "aria-hidden": "true" }, tiles.map((a) => h("img", { alt: "", decoding: "async",
      src: `/api/art?path=${encodeURIComponent(a.path)}${a.hash ? `&v=${a.hash}` : ""}&size=300`, onerror: (e) => e.currentTarget.remove() }))),
    h("h1", { dir: "auto", translate: m.subject ? "no" : null, class: bold.length > 11 || /\S{10}/.test(bold) ? "long" : /\S{8}/.test(bold) ? "mid" : null },
      h("a", { href: mixHref(m) }, tr(bold), light ? h("span", {}, tr(light)) : null)),
    h("p", {}, brief(m.note)),
    h("div", { class: "look-hero-row" },
      h("button", { class: "look-play", type: "button", onclick: (e) => playMix(m, e.currentTarget) }, icon("play"), "Play"),
      deskLook() ? h("button", { class: "look-play look-hero-shuffle", type: "button", "aria-label": "Shuffle", title: "Shuffle", onclick: (e) => playMix(m, e.currentTarget, true) }, icon("shuffle")) : null));
}

/** Every part of the app's Home is made the same way: a title, See all, and one row of covers to swipe. */
export function lookShelf(title, all, cards) {
  if (!cards.length) return null;
  return h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, title), h("span", { class: "spacer" }), all ? h("a", { class: "yours-all", href: hashFor(YOURS + all) }, "See all") : null),
    h("div", { class: "yours-shelf" }, cards));
}

/** What an album's page has under its songs here: the bio, out of the way of Play. */
export function albumFoot(...parts) {
  document.querySelector("#look-foot")?.remove();
  const some = parts.filter(Boolean);
  if (!some.length) return;
  const foot = h("section", { id: "look-foot", class: "look-foot" });
  setKids(foot, some);
  els.tracks.after(foot);
}
