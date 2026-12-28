// Search as you type: under the search box, the best matches in your library (the artist first,
// then albums, songs, genres, playlists, mixes and lyrics), and the categories of a full search.
// Only ever your own library (server: core/suggest.py, /api/search/suggest).
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, playOut, replay, setKids } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { THUMB, els, plural, state, toast } from "./state.js";
import { SEARCH, isSearch, navigate } from "./browse.js";
import { artistAvatar, goTo } from "./artists.js";
import { playAll, playNow } from "./player.js";
import { yoursKey } from "./yours.js";

const cache = new Map(); // query -> { at, answer: Promise } (a few, for typing back and forth)
const KEEP_MS = 60_000; // after a minute, ask again: the library may have changed
let asked = 0; // the newest request: an older answer arriving late is dropped

function suggestions(q) {
  const key = q.trim().toLowerCase();
  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < KEEP_MS) return hit.answer;
  const answer = api("GET", `/api/search/suggest?q=${encodeURIComponent(q.trim())}`).catch((err) => { cache.delete(key); throw err; });
  cache.delete(key);
  cache.set(key, { at: Date.now(), answer });
  if (cache.size > 40) cache.delete(cache.keys().next().value);
  return answer;
}

const coverUrl = (c) => (c?.path ? `/api/art?path=${encodeURIComponent(c.path)}${c.hash ? `&v=${c.hash}` : ""}&size=${THUMB}` : null);
const songCover = (t) => (t?.art ? coverUrl({ path: t.path, hash: t.art.hash }) : null);

function thumb(url, cls = "") {
  const box = h("span", { class: cls ? "sg-thumb " + cls : "sg-thumb", "aria-hidden": "true" });
  if (url) box.append(h("img", { src: url, alt: "", loading: "lazy", decoding: "async", onerror: (e) => e.currentTarget.remove() }));
  else box.append(icon("note"));
  return box;
}

/** Where each kind of match goes when it's picked. */
function open(e) {
  if (e.kind === "artist") return goTo(e);
  if (e.kind === "album") return navigate(e.tagged ? yoursKey("album", e.id) : e.folder);
  if (e.kind === "genre") return navigate(yoursKey("genre", e.name));
  if (e.kind === "playlist") return navigate(yoursKey("playlist", e.id));
  if (e.kind === "mix") return navigate(yoursKey("mix", e.id));
  if (e.kind === "song" && e.track) return playAll([e.track]);
  return null;
}

/** On a phone in the new design, search is a screen of its own: it stays when the keyboard goes, until you cancel
 *  it, pick something or go elsewhere. */
export const searchStays = () => document.documentElement.matches(".look:not(.desk)") && !isSearch()
  && !!document.getElementById("search-wrap")?.classList.contains("active");

/** Dragging what's under the search box puts the keyboard away, and until then the list ends above it. */
export function setupSearchScreen() {
  const box = panel(), vv = window.visualViewport;
  let from = 0;
  box.addEventListener("touchstart", (e) => { from = e.touches[0].clientY; }, { passive: true });
  box.addEventListener("touchmove", (e) => {
    if (searchStays() && document.activeElement === els.filter && Math.abs(e.touches[0].clientY - from) > 10) els.filter.blur();
  }, { passive: true });
  vv?.addEventListener("resize", () => box.style.setProperty("--keyboard", `${Math.max(0, Math.round(window.innerHeight - vv.height))}px`));
}

/** Leave the search box (and its folder filter) before going somewhere, so the new page isn't filtered. */
function leaveBox() {
  els.filter.value = "";
  if (state.filter) state.filter = "";
  els.filter.blur();
  document.getElementById("search-wrap")?.classList.remove("active");
  hidePanel();
}

const subOf = (e) => ({
  artist: () => [e.albums ? plural(e.albums, "album") : null, plural(e.songs, "song")].filter(Boolean).join(" · "),
  album: () => [e.artist, e.year].filter(Boolean).join(" · "),
  song: () => [e.artist, e.album].filter(Boolean).join(" · "),
  genre: () => plural(e.songs, "song"),
  playlist: () => plural(e.count, "song"),
  mix: () => e.subject || "Mix",
}[e.kind] || (() => ""))();

const KIND = { artist: "Artist", album: "Album", song: "Song", genre: "Genre", playlist: "Playlist", mix: "Mix" };

function picture(e, size) {
  if (e.kind === "artist") return artistAvatar(e, size);
  if (e.kind === "album") return thumb(coverUrl(e.cover));
  if (e.kind === "song") return thumb(songCover(e.track));
  if (e.kind === "mix") return thumb(`/api/mixes/${encodeURIComponent(e.id)}/cover?size=300${e.cover ? `&v=${e.cover}` : ""}`);
  return thumb(null, "sg-icon sg-" + e.kind);
}

// What each cell stands for, so a long press or right-click on one can open that song's or album's menu (files.js).
const cells = new WeakMap();
const cell = (el, e) => { cells.set(el, e); return el; };
/** The match a cell under ``el`` shows, and the cell: ``{ e, cell }``, or null. */
export function suggestCell(el) {
  const found = el.closest?.(".sg-row, .sg-top");
  return found && cells.has(found) ? { e: cells.get(found), cell: found } : null;
}
/** Leave the search box, for a menu item that opens a page. */
export function leaveSearchBox() { leaveBox(); }

function row(e, onPick) {
  return cell(h("button", { class: "sg-row sg-" + e.kind, type: "button", role: "option",
    onpointerdown: (ev) => ev.preventDefault(), // keep the keyboard up until something is picked
    onclick: () => onPick(e) },
  picture(e, 34),
  h("span", { class: "sg-text" },
    h("span", { class: "sg-name", dir: "auto", translate: "no" }, e.name || e.title),
    h("span", { class: "sg-sub", dir: "auto" }, subOf(e))),
  e.kind === "song" ? h("span", { class: "sg-play", "aria-hidden": "true" }, icon("play")) : icon("chevron")), e);
}

function topCard(e, onPick) {
  return cell(h("button", { class: "sg-top sg-" + e.kind, type: "button", role: "option",
    onpointerdown: (ev) => ev.preventDefault(), onclick: () => onPick(e) },
  picture(e, 56),
  h("span", { class: "sg-text" },
    h("span", { class: "sg-name", dir: "auto", translate: "no" }, e.name || e.title),
    h("span", { class: "sg-sub" }, h("b", {}, KIND[e.kind]), subOf(e) ? ` · ${subOf(e)}` : ""))), e);
}

// ---- Recent searches: in the empty search box --------------------------------------------------------
// What you picked (an artist, an album…) or searched for in words, newest first. Kept in this browser only,
// apart for each account, and forgotten when you sign out.

const RECENT = "codetta-recent-searches";
const KEEP_RECENT = 12, SHOW_RECENT = 5;
const recentKey = () => `${RECENT}:${state.auth?.username || ""}`;
const recentId = (e) => (e.kind === "text" ? `text:${e.bang || ""}:${e.q.toLowerCase()}` : `${e.kind}:${e.kind === "song" ? e.path : e.id ?? e.folder ?? e.name}`);

function recents() {
  try { const list = JSON.parse(localStorage.getItem(recentKey()) || "[]"); return Array.isArray(list) ? list.filter((e) => e?.kind) : []; } catch { return []; }
}
function keepRecents(list) {
  try { if (list.length) localStorage.setItem(recentKey(), JSON.stringify(list.slice(0, KEEP_RECENT))); else localStorage.removeItem(recentKey()); } catch { /* private mode, or full */ }
}

/** Remember something picked, or words searched for ({ kind: "text", q, bang }). */
export function rememberSearch(e) {
  if (e.kind === "text" && [...e.q].filter((c) => /[\p{L}\p{N}]/u.test(c)).length < 2) return;
  let kept = { ...e };
  if (e.kind === "song" && e.track) { // only what its row and menu need
    const { path, name, format, duration, art } = e.track;
    const tags = Object.fromEntries(["title", "artist", "albumartist", "album"].filter((k) => e.track.tags?.[k]).map((k) => [k, e.track.tags[k]]));
    kept = { ...e, track: { path, name, format, duration, art, tags } };
  }
  keepRecents([kept, ...recents().filter((x) => recentId(x) !== recentId(e))]);
}

/** Signing out: whoever uses this browser next doesn't see what you looked for. */
export function forgetSearches() {
  try { for (const k of Object.keys(localStorage)) if (k.startsWith(RECENT)) localStorage.removeItem(k); } catch { /* private mode */ }
}

/** A song from before may have moved or been replaced since: look for it as it is now. */
async function playRecent(e) {
  let songs = [];
  try { songs = (await suggestions(e.title || e.name || "")).songs || []; } catch (err) { toast(err.message, "error"); return; }
  const now = songs.find((s) => s.path === e.path) || songs.find((s) => s.title === e.title && s.artist === e.artist);
  if (now?.track) playAll([now.track]);
  else navigate(SEARCH + (e.title || e.name));
}

/** The "Recent searches" part of the menu. ``bangs``: the places outside your library, by name;
 *  ``searchIn(kind, words)`` searches one; ``redraw`` after something is removed. */
export function recentSearches({ bangs, searchIn, redraw }) {
  const list = recents().filter((e) => !e.bang || bangs[e.bang]?.available()).slice(0, SHOW_RECENT);
  if (!list.length) return [];
  const hold = (ev) => ev.preventDefault(); // keep the keyboard open
  const pick = (e) => {
    rememberSearch(e); // back to the top
    if (e.kind === "text" && e.bang) { searchIn(e.bang, e.q); return; }
    leaveBox();
    if (e.kind === "text") navigate(SEARCH + e.q);
    else if (e.kind === "song") playRecent(e);
    else open(e);
  };
  const textRow = (e) => h("button", { class: "sg-row sg-text-row", type: "button", role: "option", onpointerdown: hold, onclick: () => pick(e) },
    h("span", { class: "sg-thumb sg-icon", "aria-hidden": "true" }, icon(e.bang ? bangs[e.bang].icon : "search")),
    h("span", { class: "sg-text" }, h("span", { class: "sg-name", dir: "auto", translate: "no" }, e.q),
      e.bang ? h("span", { class: "sg-sub", translate: "no" }, bangs[e.bang].label) : null));
  return [
    h("div", { class: "sg-recent-head" }, h("p", { class: "bang-suggest-head" }, "Recent searches"),
      h("button", { class: "link-btn", type: "button", "aria-label": "Clear recent searches", onpointerdown: hold, onmousedown: hold,
        onclick: () => { keepRecents([]); redraw(); } }, "Clear")),
    ...list.map((e) => h("div", { class: "sg-recent" }, e.kind === "text" ? textRow(e) : row(e, pick),
      h("button", { class: "icon-btn sg-forget", type: "button", title: "Remove", onpointerdown: hold, onmousedown: hold,
        "aria-label": tr("Remove {x} from recent searches", { x: e.kind === "text" ? e.q : e.name || e.title }),
        onclick: () => { keepRecents(recents().filter((x) => recentId(x) !== recentId(e))); redraw(); } }, icon("close")))),
  ];
}

const same = (a, b) => a && b && a.kind === b.kind && (a.kind === "song" ? a.path === b.path : (a.id ?? a.name) === (b.id ?? b.name));

function sections(d, onPick, { top = true } = {}) {
  const out = [];
  if (top && d.top) out.push(h("p", { class: "bang-suggest-head" }, "Top result"), topCard(d.top, onPick));
  const group = (title, list, kind) => {
    const rest = (list || []).map((x) => ({ kind, ...x })).filter((x) => !(top && same(x, d.top)));
    if (rest.length) out.push(h("p", { class: "bang-suggest-head" }, title), ...rest.map((x) => row(x, onPick)));
  };
  group("Artists", d.artists, "artist");
  group("Albums", d.albums, "album");
  group("Songs", d.songs, "song");
  group("Genres", d.genres, "genre");
  group("Playlists", d.playlists, "playlist");
  group("Mixes", d.mixes, "mix");
  return out;
}

// ---- Under the search box ---------------------------------------------------------------------------

const panel = () => document.getElementById("bang-suggest");

export function hideSuggestPanel() { hidePanel(); }

function hidePanel() {
  const box = panel();
  if (box && !box.hidden && !box.classList.contains("closing")) playOut(box, "closing", (back) => { if (back) return; box.hidden = true; box.classList.remove("live"); });
}

/** Search has closed: so has its list, at once, and no answer still on its way opens it again. Left open, it's out of
 *  sight with the box, but its sheet in the page's colour (app.css) would lie over the page. */
export function closePanel() {
  const box = panel();
  cancelLiveSuggestions();
  if (!box || box.hidden) return;
  box.hidden = true;
  box.classList.remove("live", "opening", "closing");
}

/** Show what the library has for ``q`` under the search box (called as you type, after a short pause). */
export async function showLiveSuggestions(q) {
  const mine = ++asked;
  let d;
  try { d = await suggestions(q); } catch { return; }
  if (mine !== asked || els.filter.value.trim() !== q.trim() || (document.activeElement !== els.filter && !searchStays()) || isSearch()) return;
  const box = panel();
  const pick = (e) => { rememberSearch(e); leaveBox(); open(e); };
  const found = sections(d, pick);
  const all = h("button", { class: "sg-all", type: "button", onpointerdown: (ev) => ev.preventDefault(),
    onclick: () => { const text = els.filter.value.trim(); rememberSearch({ kind: "text", q: text }); hidePanel(); navigate(SEARCH + text); } },
  icon("search"), h("span", {}, "See all results for ", h("b", { dir: "auto", translate: "no" }, `“${q.trim()}”`)), h("kbd", {}, "Enter"));
  // "genre: ambient" is a search by tag: these are matches by name, so finding none says nothing about it.
  const byTag = /(^|\s)[a-z0-9_]{2,}:/i.test(q);
  setKids(box, found.length ? found : byTag ? null : h("p", { class: "sg-none" }, "Nothing in your library matches that yet."), all);
  box.classList.add("live");
  box.classList.remove("closing");
  if (box.hidden) { box.hidden = false; replay(box, "opening"); }
  // Lyrics last: they're the slowest to look through, and a name is what's usually meant.
  if (byTag || q.trim().length < 3) return;
  const lines = await lyricsWith(q).catch(() => []);
  if (mine !== asked || !lines.length || !all.isConnected) return;
  box.querySelector(".sg-none")?.remove();
  all.before(h("p", { class: "bang-suggest-head" }, "Lyrics"), ...lines.slice(0, 3).map((x) => lyricRow(x, q, (t) => {
    const tag = (k) => (t.tags?.[k] || [])[0] || "";
    rememberSearch({ kind: "song", path: t.path, name: tag("title") || t.name, title: tag("title") || t.name, artist: tag("artist"), album: tag("album"), track: t });
    leaveBox();
    playNow(t);
  })));
}

/** Typing changed: forget a pending answer that no longer applies. */
export function cancelLiveSuggestions() { asked++; }

// ---- A full search: its categories ------------------------------------------------------------------

/** What the search page's categories show, asked once a minute at most: every kind of match, and lyrics. */
const pages = new Map(); // query -> { at, answer: Promise, d }
function everything(q) {
  const key = q.trim().toLowerCase(), hit = pages.get(key);
  if (hit && Date.now() - hit.at < KEEP_MS) return hit;
  const ask = encodeURIComponent(q.trim());
  const page = { at: Date.now(), d: null };
  page.answer = Promise.all([api("GET", `/api/search/suggest?full=true&q=${ask}`).catch(() => null), lyricsWith(q).catch(() => [])])
    .then(([d, lyrics]) => {
      if (!d) pages.delete(key); // didn't answer: ask again next time
      page.d = { ...d, lyrics };
      return page.d;
    });
  pages.set(key, page);
  if (pages.size > 12) pages.delete(pages.keys().next().value);
  return page;
}

// Each category in order, and how many of it the first page shows. Songs are the page's own list, below.
const CATS = [["artists", "Artists", "artist", 3], ["albums", "Albums", "album", 4], ["songs", "Songs"], ["lyrics", "Lyrics", null, 3],
  ["genres", "Genres", "genre", 2], ["playlists", "Playlists", "playlist", 2], ["mixes", "Mixes", "mix", 2]];
const chosen = new Map(); // query -> the category it was left on, for coming back to it

/** Songs is a list the page draws itself (browse.js): which category is open decides whether it shows. */
export function showCategory(cat) {
  if (cat) els.browser.dataset.cat = cat; else delete els.browser.dataset.cat;
}

/** The categories of a search for plain words: a row of them to pick from, and what's in the one picked.
 *  The first, Top results, has the best match and a few of each, with every song under them. */
export function searchCategories(q, songs) {
  const box = h("div", { class: "search-best", hidden: true });
  const key = q.trim().toLowerCase();
  const draw = (d, { focus = false } = {}) => {
    const has = { artists: d.artists?.length, albums: d.albums?.length, songs, lyrics: d.lyrics.length,
      genres: d.genres?.length, playlists: d.playlists?.length, mixes: d.mixes?.length };
    const count = (id) => Math.max(d.counts?.[id] || 0, has[id] || 0);
    const cats = CATS.filter(([id]) => has[id]);
    const cat = cats.some(([id]) => id === chosen.get(key)) ? chosen.get(key) : "top";
    showCategory(cat);
    if (!cats.length) { box.hidden = true; return; }
    const pick = (id) => {
      if (chosen.size > 40) chosen.clear();
      chosen.set(key, id);
      draw(d, { focus: true });
      els.browser.scrollTop = 0;
    };
    const pill = (id, name, n) => h("button", { class: "search-cat", type: "button", "aria-pressed": String(cat === id), "data-cat": id, onclick: () => pick(id) },
      h("span", {}, name), n ? h("span", { class: "search-cat-n" }, n.toLocaleString() + (id === "lyrics" && n >= 100 ? "+" : "")) : null);
    const bar = h("div", { class: "search-cats", role: "group", "aria-label": "Search categories" },
      pill("top", "Top results"), cats.map(([id, name]) => pill(id, name, count(id))));
    const list = (id, kind, most) => (id === "lyrics" ? d.lyrics.slice(0, most).map((x) => lyricRow(x, q))
      : d[id].map((x) => ({ kind, ...x })).filter((x) => cat !== "top" || !same(x, d.top)).slice(0, most)
        .map((x) => row(x, open)));
    const parts = [];
    if (cat === "top") {
      if (d.top && d.top.kind !== "song") parts.push(topCard(d.top, open));
      for (const [id, name, kind, most] of cats) {
        if (id === "songs") continue;
        const rows = list(id, kind, most);
        if (!rows.length) continue; // its only one is the top result
        parts.push(h("section", { class: "search-part", "aria-label": name },
          h("div", { class: "search-part-head" }, h("h2", {}, name),
            count(id) > most ? h("button", { class: "link-btn", type: "button", "aria-label": tr("Show more: {x}", { x: tr(name) }), onclick: () => pick(id) },
              "Show more", icon("chevron")) : null),
          h("div", { class: id === "lyrics" ? "lyric-hits" : "search-best-more" }, rows)));
      }
    } else if (cat !== "songs") {
      const [id, , kind] = cats.find((c) => c[0] === cat);
      parts.push(h("div", { class: id === "lyrics" ? "lyric-hits" : "search-best-more" }, list(id, kind)));
      if (count(id) > has[id]) parts.push(h("p", { class: "search-note" }, `Showing the first ${has[id].toLocaleString()}. Add more to the search to narrow it down.`));
    }
    const was = box.querySelector(".search-cats")?.scrollLeft || 0;
    setKids(box, bar, ...parts);
    box.hidden = false;
    bar.scrollLeft = was;
    const on = bar.querySelector("[aria-pressed=true]");
    const over = on.offsetLeft - bar.offsetLeft;
    if (over < bar.scrollLeft + 24) bar.scrollLeft = over - 24;
    else if (over + on.offsetWidth > bar.scrollLeft + bar.clientWidth - 24) bar.scrollLeft = over + on.offsetWidth - bar.clientWidth + 24;
    if (focus) on.focus({ preventScroll: true });
    if (!songs) document.querySelector(".search-empty")?.remove(); // something else matched after all
  };
  const page = everything(q);
  if (page.d) queueMicrotask(() => draw(page.d)); // the same search drawn again (a heart, a selection): at once
  else page.answer.then((d) => { if (box.isConnected) draw(d); });
  showCategory(chosen.get(key) || "top");
  return box;
}

// ---- Arrow keys (on a computer) -------------------------------------------------------------------

const choices = () => {
  const box = panel();
  return box && !box.hidden && !box.classList.contains("closing")
    ? [...box.querySelectorAll("button[role=option], .sg-all")] : [];
};

/** Move the highlight down (1) or up (-1) through what's under the search box. True when it moved. */
export function moveSuggestion(step) {
  const list = choices();
  if (!list.length) return false;
  const now = list.findIndex((b) => b.classList.contains("sg-on"));
  const next = now < 0 ? (step > 0 ? 0 : list.length - 1) : now + step;
  list.forEach((b) => { b.classList.remove("sg-on"); b.removeAttribute("aria-selected"); });
  if (next < 0 || next >= list.length) { els.filter.removeAttribute("aria-activedescendant"); return true; } // past either end: back to typing
  const on = list[next];
  on.classList.add("sg-on");
  on.setAttribute("aria-selected", "true");
  if (!on.id) on.id = "sg-opt-" + next;
  els.filter.setAttribute("aria-activedescendant", on.id);
  on.scrollIntoView({ block: "nearest" });
  return true;
}

/** Enter with something highlighted: pick it. False when nothing is highlighted. */
export function pickSuggestion() {
  const on = choices().find((b) => b.classList.contains("sg-on"));
  if (!on) return false;
  on.click();
  return true;
}

// ---- Words in lyrics -------------------------------------------------

/** ``line`` with the part that matches ``q`` (case and accents aside) marked, as nodes. */
function marked(line, q) {
  const fold = (c) => c.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  let flat = "";
  const at = []; // where each folded character came from in the line
  [...line].forEach((ch, i) => { for (const f of fold(ch)) { flat += f; at.push(i); } });
  const needle = [...q.trim()].map(fold).join("").replace(/\s+/g, " ");
  const start = needle ? flat.replace(/\s+/g, " ").indexOf(needle) : -1;
  if (start < 0) return [line];
  const chars = [...line], from = at[start], to = (at[start + needle.length - 1] ?? chars.length - 1) + 1;
  return [chars.slice(0, from).join(""), h("mark", {}, chars.slice(from, to).join("")), chars.slice(to).join("")];
}

/** Songs whose lyrics have these words: [{ track, line }], the line they're in. */
const lyricsWith = async (q) => (q.trim().length < 2 ? [] : (await api("GET", `/api/search/lyrics?q=${encodeURIComponent(q.trim())}`)).results || []);

/** One of them. A tap plays the song (Autoplay carries on from it). */
function lyricRow({ track: t, line }, q, onPick = null) {
  return h("button", { class: "lyric-hit", type: "button", role: onPick ? "option" : null,
    onpointerdown: onPick ? (ev) => ev.preventDefault() : null, onclick: () => (onPick ? onPick(t) : playNow(t)) },
  t.art ? h("img", { class: "lyric-hit-cover", src: coverUrl({ path: t.path, hash: t.art.hash }), alt: "", loading: "lazy", decoding: "async" })
    : h("span", { class: "lyric-hit-cover" }, icon("note")),
  h("span", { class: "lyric-hit-text" },
    h("span", { class: "lyric-hit-line", dir: "auto" }, "“", ...marked(line, q), "”"),
    h("span", { class: "lyric-hit-song", dir: "auto", translate: "no" },
      [(t.tags?.title || [t.name])[0], (t.tags?.artist || [])[0]].filter(Boolean).join(" · "))));
}
