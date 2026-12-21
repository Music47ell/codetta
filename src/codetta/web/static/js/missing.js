// Missing albums on an artist's folder page: what MusicBrainz lists for them that the library
// doesn't have (routes/artists.py, core/missing.py). Studio albums unless the filter says more.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { els, plural, state, toast } from "./state.js";
import { popMenu } from "./tools.js";
import { setBang } from "./search.js";
import { skReady } from "./inbox.js";

const SHOW_KEY = "codetta-missing-show";
const OFF_KEY = "codetta-missing-off";
const FILTERS = [["album", "Studio albums"], ["ep", "Albums and EPs"], ["all", "Everything"]];
const KIND = { ep: "EP", other: "Live, compilation or mixtape" };
const box = () => $("#missing-albums");
let token = 0;
let shownFor = null; // the artist folder the row is for (drawn or on its way)

const stored = (key, fallback) => { try { return localStorage.getItem(key) || fallback; } catch { return fallback; } };
const store = (key, value) => { try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* private mode */ } };
export const missingOn = () => stored(OFF_KEY, "") !== "1";

/** Empty the row (any page that isn't an artist's folder). */
export function clearMissing() {
  token++;
  shownFor = null;
  const b = box();
  if (b) { b.hidden = true; b.replaceChildren(); }
}

/** The row for the artist folder ``folder``: drawn once MusicBrainz answers, or not at all. */
export async function showMissing(folder, again = false, here = folder) {
  if (folder === shownFor && !again) return; // the same artist (the filter box redraws the page): keep it
  clearMissing();
  shownFor = folder;
  if (!missingOn()) return; // MusicBrainz off: the server says so (the page may not know yet on first load)
  const mine = ++token;
  const show = stored(SHOW_KEY, "album");
  let d;
  try { d = await api("GET", `/api/artists/missing?folder=${encodeURIComponent(folder)}&show=${show}`); } catch { return; }
  if (mine !== token || state.folder?.path !== here || !d.available) return;
  draw(folder, d);
}

function draw(folder, d) {
  const b = box();
  const filter = h("select", { class: "missing-filter", "aria-label": "Which albums" },
    FILTERS.map(([v, label]) => h("option", { value: v, selected: d.show === v }, label)));
  filter.addEventListener("change", () => { store(SHOW_KEY, filter.value); showMissing(folder, true, state.folder?.path); });
  const hide = h("button", { class: "link-btn", type: "button", title: "Hide this on every artist (Settings → Library brings it back)",
    onclick: () => { store(OFF_KEY, "1"); clearMissing(); toast("Hidden on every artist. Settings → Library brings it back.", "success"); } }, "Hide");
  setKids(b,
    h("div", { class: "sec-head missing-head" },
      h("h2", {}, "Not in your library"),
      h("span", { class: "sec-count" }, d.albums.length ? plural(d.albums.length, "album") : ""),
      h("span", { class: "spacer" }), filter, hide),
    d.albums.length ? row(folder, d) 
      : h("p", { class: "hint" }, d.show === "album" ? "You have every studio album MusicBrainz lists for them." : "You have everything MusicBrainz lists for them here."));
  b.hidden = false;
}

// A computer shows the first two rows and "Show all"; a phone scrolls them sideways.
const FIRST = 8;

function row(folder, d) {
  const list = h("div", { class: "missing-row", role: "list" }, d.albums.map((a, i) => {
    const c = card(folder, a, d.artist.name);
    if (i >= FIRST) c.classList.add("missing-more");
    return c;
  }));
  if (d.albums.length <= FIRST) return list;
  const all = h("button", { class: "link-btn missing-all", type: "button", onclick: () => { list.classList.add("open"); all.remove(); } },
    `Show all ${d.albums.length}`);
  return [list, all];
}

function card(folder, a, artist) {
  const img = h("img", { src: `/api/musicbrainz/cover/${a.id}?kind=release-group&size=250`, alt: "", loading: "lazy", decoding: "async" });
  const cover = h("span", { class: "missing-cover" }, img);
  img.addEventListener("error", () => cover.replaceChildren(icon("note"))); // no cover on the Cover Art Archive
  return h("button", { class: "missing-card", type: "button", role: "listitem", onclick: (e) => menu(e.currentTarget, folder, a, artist) },
    cover,
    h("span", { class: "missing-title", dir: "auto", translate: "no" }, a.title),
    h("span", { class: "missing-meta" }, [a.year, KIND[a.kind]].filter(Boolean).join(" · ")));
}

function menu(anchor, folder, a, artist) {
  const close = () => m.remove();
  const item = (ic, label, run, extra = {}) => h("button", { class: "tools-item", type: "button", role: "menuitem", ...extra,
    onclick: () => { close(); run(); } }, icon(ic), h("span", {}, label));
  const m = h("div", { class: "tools-menu missing-menu", role: "menu" },
    h("p", { class: "missing-menu-head" }, h("strong", { dir: "auto", translate: "no" }, a.title),
      h("span", {}, [artist, a.year].filter(Boolean).join(" · "))),
    skReady() ? item("slskd", "Find in slskd", () => findIt(`${artist} ${a.title}`)) : null,
    h("a", { class: "tools-item", role: "menuitem", href: `https://musicbrainz.org/release-group/${a.id}`, target: "_blank",
      rel: "noopener noreferrer", onclick: close }, icon("musicbrainz"), h("span", {}, "View on MusicBrainz")),
    item("folder", "I have it under another name…", () => pickFolder(anchor, folder, a)),
    item("close", "Don't show this one again", async () => {
      try { await api("POST", "/api/artists/missing/dismiss", { id: a.id }); } catch (err) { toast(err.message, "error"); return; }
      showMissing(folder, true, state.folder?.path);
    }));
  popMenu(anchor, m);
}

function findIt(query) {
  els.filter.value = query;
  setBang(true, "");
  els.filter.focus();
  els.filter.select();
}

/** Which of the artist's albums it is: the release is tied to that folder and never offered again. */
function pickFolder(anchor, folder, a) {
  const albums = (state.folder?.folders || []);
  const m = h("div", { class: "tools-menu missing-menu", role: "menu" },
    h("p", { class: "missing-menu-head" }, h("strong", {}, "Which album is it?")),
    albums.map((sub) => h("button", { class: "tools-item", type: "button", role: "menuitem", onclick: async () => {
      m.remove();
      try { await api("POST", "/api/artists/missing/have", { id: a.id, folder: sub.path }); } catch (err) { toast(err.message, "error"); return; }
      showMissing(folder, true, state.folder?.path);
    } }, icon("folder"), h("span", { dir: "auto", translate: "no" }, sub.name))));
  popMenu(anchor, m);
}

/** Settings → Library: the row on artist pages (this browser), and bringing back hidden albums (everyone's). */
export function missingSettings() {
  const sw = h("input", { type: "checkbox", role: "switch", checked: missingOn() });
  sw.addEventListener("change", () => store(OFF_KEY, sw.checked ? null : "1"));
  const restore = h("button", { class: "btn", type: "button" }, "Show hidden albums again");
  restore.addEventListener("click", async () => {
    try {
      const d = await api("POST", "/api/artists/missing/restore");
      toast(d.restored ? `${plural(d.restored, "album")} back` : "Nothing was hidden", "success");
    } catch (err) { toast(err.message, "error"); }
  });
  return h("div", { class: "set-pad" },
    h("label", { class: "switch-row" },
      h("span", { class: "switch-text" }, h("span", { class: "switch-title" }, "Albums you don't have"),
        h("span", { class: "switch-sub" }, "On an artist's page, the albums MusicBrainz lists for them that aren't in your library. Needs the MusicBrainz connection.")),
      sw),
    h("div", { class: "set-actions" }, restore));
}
