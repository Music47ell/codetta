// The look of Codetta's iPhone app: a Home that opens on today's mix, edge to edge, and album pages that
// open on the cover, which fades into its own colour. Only inside the app (``window.codettaNative``) and only
// in the listening layout; a browser and the Home Screen app keep the pages they have.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, setKids } from "./dom.js";
import { els, plural, state, toast } from "./state.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { YOURS, hashFor } from "./browse.js";
import { playAll } from "./player.js";
import { appMode, onLayoutChange } from "./appmode.js";
import { inIphoneApp } from "./nativeaudio.js";

export const appLook = () => inIphoneApp && appMode();

/** Which kind of page is showing, on <html>, for app.css. Called with every page drawn. */
export function markLook() {
  const root = document.documentElement, y = state.folder?.yours, on = appLook();
  const album = on && y?.view === "album" && !!y.album?.cover;
  const home = on && !!y && !y.view && !!heroMix(y);
  root.classList.toggle("look", on);
  root.classList.toggle("look-home", home);
  root.classList.toggle("look-album", album);
}
onLayoutChange(markLook);

const TIMES = [["morning", 5, 12], ["afternoon", 12, 17], ["evening", 17, 22], ["night", 22, 29]];
/** Home's big one: the mix for this time of day, or the first there is. */
export function heroMix(y) {
  const hour = (new Date().getHours() + 19) % 24 + 5; // 5 to 28: the small hours belong to the night before
  const now = TIMES.find(([, from, to]) => hour >= from && hour < to)?.[0];
  const mixes = (y.mixes || []).filter((m) => m.lines && m.family !== "smart");
  return mixes.find((m) => m.id === now) || mixes[0] || null;
}

/** Play a mix from Home, without opening its page. */
export async function playMix(m, btn) {
  if (btn?.disabled) return;
  if (btn) btn.disabled = true;
  try {
    const d = await api("GET", `/api/yours?view=mix&album=${encodeURIComponent(m.id)}`);
    if (d.tracks?.length) playAll(d.tracks); else toast("Nothing in this mix today", "error");
  } catch (err) { toast(err.message, "error"); } finally { if (btn) btn.disabled = false; }
}

const mixHref = (m) => hashFor(`${YOURS}mix:${m.id}`);

/** A note's first sentence, in the page's language; while a mix is still learning, just how many songs. */
const brief = (note, long) => { const one = tr(note).split(/(?<=[.!?。])\s/)[0]; return one.length > 90 ? long : one; };

export function homeHero(m) {
  const [bold, light] = m.lines;
  const tiles = m.art.length ? Array.from({ length: 4 }, (_, i) => m.art[i % m.art.length]) : [];
  return h("div", { class: "look-hero", "data-ink": m.ink, style: `--hero:${m.colour}` },
    h("div", { class: "look-tiles", "aria-hidden": "true" }, tiles.map((a) => h("img", { alt: "", decoding: "async",
      src: `/api/art?path=${encodeURIComponent(a.path)}${a.hash ? `&v=${a.hash}` : ""}&size=300`, onerror: (e) => e.currentTarget.remove() }))),
    h("h1", { dir: "auto", translate: m.subject ? "no" : null, class: bold.length > 11 || /\S{10}/.test(bold) ? "long" : null },
      h("a", { href: mixHref(m) }, tr(bold), light ? h("span", {}, tr(light)) : null)),
    h("p", {}, brief(m.note, tr("Made from what you play most."))),
    h("button", { class: "look-play", type: "button", onclick: (e) => playMix(m, e.currentTarget) }, icon("play"), "Play"));
}

/** The other mixes: a tap opens one, its button plays it. */
export function moreMixes(mixes, cover, make) {
  if (!mixes.length && !make) return null;
  return h("section", { class: "yours-sec look-mixes" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, "More mixes")),
    h("div", { class: "yours-rows" }, mixes.map((m) => h("div", { class: "look-mix" },
      h("a", { class: "yours-row", "data-list": m.id, href: mixHref(m) },
        h("span", { class: "yours-thumb" }, cover(m)),
        h("span", { class: "yours-row-text" },
          h("span", { class: "yours-row-name", dir: "auto", translate: m.subject ? "no" : null }, m.subject || tr(m.name)),
          h("span", { class: "yours-row-meta", dir: "auto" }, m.recipe || !m.note ? plural(m.count, "song") : brief(m.note, plural(m.count, "song"))))),
      h("button", { class: "icon-btn", type: "button", "aria-label": tr("Play {name}", { name: m.subject || tr(m.name) }), onclick: (e) => playMix(m, e.currentTarget) }, icon("play")))), make));
}

/** What an album's page has under its songs here: tags, stars and the bio, out of the way of Play. */
export function albumFoot(...parts) {
  document.querySelector("#look-foot")?.remove();
  const some = parts.filter(Boolean);
  if (!some.length) return;
  const foot = h("section", { id: "look-foot", class: "look-foot" });
  setKids(foot, some);
  els.tracks.after(foot);
}
