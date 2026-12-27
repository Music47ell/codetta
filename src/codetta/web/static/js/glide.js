// Small movements that say what a tap did: the player's views glide into each other, play turns into pause,
// next leans forward, the bar's highlight slides along. All of them stay still with Reduce Motion.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, icon, reducedMotion, setKids } from "./dom.js";

const GLIDE = "cubic-bezier(0.32, 0.72, 0, 1)"; // quick off the mark, a long soft landing
const TIME = 440; // ms

// ---- Buttons ---------------------------------------------------------------------------------------------

const shown = new WeakMap(); // button -> the icon it has

/** Give a button this icon; a different one than before grows in where the old one was. */
export function swapIcon(btn, name) {
  const was = shown.get(btn);
  if (was === name && btn.firstElementChild) return;
  shown.set(btn, name);
  setKids(btn, icon(name));
  if (was && !reducedMotion()) btn.firstElementChild.animate([{ opacity: 0, scale: 0.55 }, { opacity: 1, scale: 1 }], { duration: 260, easing: GLIDE });
}

/** A tap on ``btn`` leans its icon to one side (``way``: -1 or 1), or with no side makes it pop. */
export function feels(btn, way = 0) {
  btn.addEventListener("click", () => {
    const svg = btn.querySelector("svg");
    if (!svg || reducedMotion()) return;
    svg.animate(way ? [{ translate: "0 0" }, { translate: `${way * 7}px 0`, offset: 0.35 }, { translate: "0 0" }]
      : [{ scale: 0.78 }, { scale: 1.1, offset: 0.55 }, { scale: 1 }], { duration: way ? 340 : 320, easing: "ease-out" });
  });
}

/** Words that have just changed (another song): they ease in. */
export function easeIn(...els) {
  if (reducedMotion()) return;
  els.forEach((el, i) => el?.animate([{ opacity: 0, translate: "0 7px" }, { opacity: 1, translate: "0 0" }], { duration: 360, delay: i * 35, easing: GLIDE, fill: "backwards" }));
}

// ---- The full player: the cover, Up next and the lyrics --------------------------------------------------

let now = null; // the glide going on: {anims, fly, tidy}
const box = (el) => el.getBoundingClientRect();
const there = (el) => !!el && el.getClientRects().length > 0;

/** ``change()`` puts the player in another view (js/player.js, psTab). What's in both views travels from where it
 *  was to where it is; the list that comes rises in, and the one that goes fades out over it. A tap in the middle
 *  of a glide carries on from there. */
export function glideViews(e, change) {
  if (reducedMotion() || !there(e.cover)) { now?.tidy(); change(); return; }
  const phone = innerWidth <= 760 && innerHeight > 520; // beside the cover on anything wider: there only the list moves
  const dialog = e.cover.closest("dialog"), q = (sel) => $(sel, dialog);
  const parts = phone ? [".ps-meta", ".ps-seekrow", ".ps-controls", ".ps-foot"].map(q).filter(there) : [];
  const size = (el) => parseFloat(getComputedStyle(e.title).fontSize) * (el.offsetHeight ? box(el).height / el.offsetHeight : 1);
  const from = parts.map(box), typeFrom = phone ? size(parts[0]) : 0, coverFrom = box(now?.fly || e.cover);
  const out = [e.queue, e.lyrics].find(there), outAt = out && box(out), outTop = out?.scrollTop;
  const radius = parseFloat(getComputedStyle(e.cover).borderTopLeftRadius) || 0;
  now?.tidy();
  change();

  const anims = [], undo = [];
  const go = (el, frames, opts = {}) => anims.push(el.animate(frames, { duration: TIME, easing: GLIDE, fill: "backwards", ...opts }));
  const mine = now = { anims, fly: null, tidy() {
    if (now === mine) now = null;
    clearTimeout(timer);
    for (const a of anims) a.cancel();
    for (const f of undo) f();
  } };
  const timer = setTimeout(() => mine.tidy(), TIME + 120);

  parts.forEach((el, i) => {
    if (!there(el)) return;
    const to = box(el), k = i ? 1 : typeFrom / size(el);
    const dx = from[i].left - to.left, dy = from[i].top - to.top;
    if (Math.abs(dx) + Math.abs(dy) < 1 && Math.abs(k - 1) < 0.01) return;
    go(el, [{ transformOrigin: "0 0", transform: `translate(${dx}px, ${dy}px) scale(${k})` }, { transformOrigin: "0 0", transform: "none" }]);
  });

  const coverTo = box(e.cover);
  if (phone && Math.abs(coverTo.width - coverFrom.width) > 2) {
    // A copy at the larger of the two sizes does the travelling, so the picture is sharp all the way.
    const wide = coverTo.width > coverFrom.width ? coverTo : coverFrom, fly = e.cover.cloneNode(true);
    fly.classList.add("ps-fly");
    fly.setAttribute("aria-hidden", "true");
    Object.assign(fly.style, { width: `${wide.width}px`, height: `${wide.height}px`, maxHeight: "none" });
    dialog.append(fly);
    const o = box(fly), endRadius = parseFloat(getComputedStyle(e.cover).borderTopLeftRadius) || 0;
    const at = (r, round) => { const k = r.width / wide.width; return { transform: `translate(${r.left - o.left}px, ${r.top - o.top}px) scale(${k})`, borderRadius: `${round / k}px` }; };
    e.cover.style.visibility = "hidden";
    undo.push(() => { fly.remove(); e.cover.style.removeProperty("visibility"); });
    mine.fly = fly;
    go(fly, [at(coverFrom, radius), at(coverTo, endRadius)], { fill: "both" });
  }

  const into = [e.queue, e.lyrics].find((p) => there(p) && p !== out);
  if (into) go(into, [{ opacity: 0, translate: "0 34px" }, { opacity: 1, translate: "0 0" }], { delay: 60, duration: TIME - 40 });
  if (out && !there(out)) {
    out.hidden = false;
    out.classList.add("ps-going");
    Object.assign(out.style, { width: `${outAt.width}px`, height: `${outAt.height}px` });
    const o = box(out);
    Object.assign(out.style, { left: `${outAt.left - o.left}px`, top: `${outAt.top - o.top}px` });
    out.scrollTop = outTop;
    const gone = () => {
      if (!out.classList.contains("ps-going")) return;
      out.classList.remove("ps-going");
      for (const p of ["width", "height", "left", "top"]) out.style.removeProperty(p);
      out.hidden = true;
    };
    undo.push(gone);
    go(out, [{ opacity: 1, translate: "0 0" }, { opacity: 0, translate: "0 22px" }], { duration: 200, easing: "ease-in", fill: "both" });
    setTimeout(gone, 200);
  }
  for (const el of [e.lyricLine, q(".ps-learn")]) if (phone && there(el) && !into) go(el, [{ opacity: 0 }, {}], { delay: 160, duration: 260, easing: "ease" });
}

// ---- The bar along the bottom of a phone -------------------------------------------------------------------

/** Its highlight slides from the tab you were on to the one you tapped. */
export function setupTabGlide() {
  const bar = $("#tabbar");
  if (!bar) return;
  let at = bar.querySelector("button.active");
  new MutationObserver(() => {
    const to = bar.querySelector("button.active"), from = at;
    if (!to || to === from) return;
    at = to;
    if (!there(from) || !there(to) || reducedMotion()) return;
    const a = box(from), b = box(to);
    to.animate([{ transform: `translateX(${a.left - b.left}px) scaleX(${a.width / b.width})` }, { transform: "none" }], { duration: 420, easing: GLIDE, pseudoElement: "::before" });
  }).observe(bar, { attributes: true, attributeFilter: ["class"], subtree: true });
}
