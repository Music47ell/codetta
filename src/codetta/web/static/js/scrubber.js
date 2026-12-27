// The A–Z scrubber: letters down the right edge of a long list (your artists in the Library), like
// Apple Music's. Tap a letter, or slide along them, and the list jumps there; a big letter shows
// where you are while you slide. Letters with nothing under them are dimmed.
// It glides in while you scroll and away again shortly after, so it never sits over the page; a mouse near
// that edge brings it out too. Settings → General → A–Z bar keeps it there always.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h } from "./dom.js";
import { els } from "./state.js";
import { fold } from "./browse.js";

const LETTERS = ["#", ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"];
const MIN_ITEMS = 40; // shorter lists scroll fine on their own
const MIN_HEIGHT = 260; // less room than this (a phone on its side): no scrubber

const STAY = 1400; // ms on screen after the last scroll
const NEAR = 32; // px beside it where a mouse brings it out
const WIDTH = 28, GAP = 12; // px: the letters, and the space between them and a list they stand beside
const AZ_KEY = "codetta-az"; // "always", or nothing for while scrolling

export const azBar = () => { try { return localStorage.getItem(AZ_KEY) === "always" ? "always" : "scroll"; } catch { return "scroll"; } };
export function setAzBar(v) {
  try { if (v === "always") localStorage.setItem(AZ_KEY, v); else localStorage.removeItem(AZ_KEY); } catch { /* private mode */ }
  apply();
}

const bar = { el: null, bubble: null, first: new Map(), observer: null };

/** The letter a name files under: its first letter without accents, "#" for digits and the rest. */
export function letterOf(name) {
  const c = (fold(String(name || "")).trim()[0] || "").toUpperCase();
  return c >= "A" && c <= "Z" ? c : "#";
}

/** Where the list starts to show: in the new design the page runs on under the top bar. */
function listTop() {
  const top = els.browser.getBoundingClientRect().top;
  return document.documentElement.classList.contains("look") ? Math.max(top, document.querySelector(".topbar").getBoundingClientRect().bottom) : top;
}

function place() {
  const el = bar.el;
  if (!el || el.hidden) return;
  const r = els.browser.getBoundingClientRect();
  const pad = parseFloat(getComputedStyle(els.browser).paddingBottom) || 0;
  const top = listTop() + 8, bottom = Math.min(r.bottom, innerHeight) - Math.max(16, pad - 24);
  const height = bottom - top;
  el.classList.toggle("az-off", height < MIN_HEIGHT);
  el.style.top = `${top}px`;
  el.style.height = `${Math.max(0, height)}px`;
  // Beside the scroll bar where it takes room of its own, never over it. On a wide screen the list is a
  // column in the middle: there the letters stand right beside it, not away at the screen's edge.
  const edge = Math.max(0, innerWidth - r.right) + els.browser.offsetWidth - els.browser.clientWidth;
  const list = els.folders.getBoundingClientRect();
  const beside = (els.browser.clientWidth - list.width) / 2 >= WIDTH + 2 * GAP; // the same with or without room made for it
  el.classList.toggle("az-beside", beside);
  el.style.right = `${beside ? Math.max(edge, innerWidth - list.right - GAP - WIDTH) : edge}px`;
}

let leaving = 0, held = false; // held: a finger slides along it, or the mouse is there
/** Bring it out, for a moment (or for as long as it's held). */
function reveal() {
  if (!bar.el || bar.el.hidden || azBar() === "always") return;
  bar.el.classList.remove("az-away");
  clearTimeout(leaving);
  if (!held) leaving = setTimeout(() => bar.el.classList.add("az-away"), STAY);
}
function hold(on) {
  if (held === on) return;
  held = on;
  reveal();
}
/** The setting, as classes: "az-auto" takes no room from the list. */
function apply() {
  if (!bar.el) return;
  const auto = azBar() !== "always";
  bar.el.classList.toggle("az-auto", auto);
  if (auto) reveal(); else { clearTimeout(leaving); bar.el.classList.remove("az-away"); }
}

let jumps = 0;
function jump(letter) {
  // A letter with nothing under it goes to the next one that has something (Z with nothing: the last one).
  const from = LETTERS.indexOf(letter);
  const at = [...LETTERS.slice(from), ...LETTERS.slice(0, from).reverse()].find((l) => bar.first.has(l));
  const target = at && bar.first.get(at);
  if (!target) return;
  const row = els.folders.querySelector(`[data-path="${CSS.escape(target)}"]`);
  if (!row) return;
  // Rows are only measured as they come into sight, a little later on a slow phone: until then it's put
  // right again, unless another letter is chosen or the list is moved by hand.
  const mine = ++jumps, until = performance.now() + 1500;
  const go = () => {
    if (mine !== jumps) return;
    const off = row.getBoundingClientRect().top - listTop() - 12;
    if (Math.abs(off) >= 1) els.browser.scrollTop += off;
    if (performance.now() < until) requestAnimationFrame(go);
  };
  go();
}

function letterAt(y) {
  const r = bar.el.getBoundingClientRect();
  const i = Math.floor(((y - r.top) / r.height) * LETTERS.length);
  return LETTERS[Math.max(0, Math.min(LETTERS.length - 1, i))];
}

function show(letter) {
  bar.bubble.textContent = letter;
  bar.bubble.hidden = false;
  for (const b of bar.el.querySelectorAll("button")) b.classList.toggle("on", b.dataset.letter === letter);
}

function build() {
  for (const ev of ["touchstart", "wheel"]) els.browser.addEventListener(ev, () => { jumps++; }, { passive: true });
  bar.bubble = h("div", { class: "az-bubble", "aria-hidden": "true", hidden: true });
  bar.el = h("nav", { class: "az-scrubber", "aria-label": "Jump to a letter", hidden: true },
    LETTERS.map((l) => h("button", { type: "button", dataset: { letter: l }, "aria-label": l === "#" ? "Numbers and symbols" : l,
      onclick: (e) => { if (e.detail === 0) jump(l); } }, l)), // a keyboard press (a pointer goes through the slide below)
    bar.bubble);
  let sliding = null, last = "";
  const move = (e) => {
    const l = letterAt(e.clientY);
    if (l === last) return;
    last = l;
    show(l);
    jump(l);
  };
  bar.el.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    sliding = e.pointerId;
    last = "";
    bar.el.setPointerCapture(e.pointerId);
    bar.el.classList.add("sliding");
    hold(true);
    move(e);
  });
  bar.el.addEventListener("pointermove", (e) => { if (e.pointerId === sliding) move(e); });
  const end = (e) => {
    if (e.pointerId !== sliding) return;
    sliding = null;
    bar.el.classList.remove("sliding");
    hold(e.pointerType === "mouse" && bar.el.matches(":hover"));
    bar.bubble.hidden = true;
    for (const b of bar.el.querySelectorAll("button.on")) b.classList.remove("on");
  };
  bar.el.addEventListener("pointerup", end);
  bar.el.addEventListener("pointercancel", end);
  document.body.append(bar.el);
  bar.observer = new ResizeObserver(place);
  bar.observer.observe(els.browser);
  addEventListener("resize", place);
  els.browser.addEventListener("scroll", reveal, { passive: true });
  addEventListener("pointermove", (e) => {
    if (e.pointerType !== "mouse" || sliding !== null || bar.el.hidden) return;
    const r = bar.el.getBoundingClientRect(), right = innerWidth - (parseFloat(bar.el.style.right) || 0);
    const beyond = bar.el.classList.contains("az-beside") ? NEAR : 0; // from either side
    hold(e.clientX > right - WIDTH - NEAR && e.clientX <= right + beyond && e.clientY >= r.top && e.clientY <= r.bottom);
  }, { passive: true });
  document.documentElement.addEventListener("pointerleave", () => { if (sliding === null) hold(false); });
}

/** Show the scrubber for ``items`` ({path, name}, in the order they're drawn), or hide it (null, or a
 *  list too short to need one). */
export function scrubber(items) {
  if (!items || items.length < MIN_ITEMS) {
    if (bar.el) bar.el.hidden = true;
    return;
  }
  if (!bar.el) build();
  const list = `${items.length}:${items[0].path}:${items.at(-1).path}`;
  const opened = bar.el.hidden || bar.list !== list; // not the same list drawn again
  bar.list = list;
  bar.first = new Map();
  for (const it of items) {
    const l = letterOf(it.name);
    if (!bar.first.has(l)) bar.first.set(l, it.path);
  }
  for (const b of bar.el.querySelectorAll("button")) b.classList.toggle("empty", !bar.first.has(b.dataset.letter));
  bar.el.hidden = false;
  place();
  if (opened) apply(); // out for a moment as the list opens, so you know it's there
}
