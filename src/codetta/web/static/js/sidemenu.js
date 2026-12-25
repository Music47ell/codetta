// Your mixes and playlists, in the desktop sidebar and on Home: sorted, dragged into your own order, and
// several picked at once, the same in both. And the menus of the places (Library, Songs...): a right-click,
// or a long press on a phone. The sidebar itself is drawn by desk.js, Home by yours.js.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, ask, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { TILE, els, isListener, plural, state, toast } from "./state.js";
import { YOURS, folderCache, hashFor, navigate } from "./browse.js";
import { fetchYours, mixCover, newPlaylist, renamePlaylist, deletePlaylist, recreateItems, favouritesChanged, viewToggle, yours, yoursKey, yoursView } from "./yours.js";
import { coverMenu, describePlaylist, playlistCover } from "./playlistpage.js";
import { openSharing } from "./sharing.js";
import { openMixMaker } from "./mixmaker.js";
import { playAll, queueTracks } from "./player.js";
import { openHealth, openOrganize } from "./library.js";
import { openToolsMenu, refreshLibrary } from "./tools.js";
import { closeContextMenu, openTrash, pickImport } from "./files.js";
import { deskMode } from "./desk.js";
import { openPlaylistImport } from "./playlistfiles.js";
import { undoEntry } from "./activity.js";
import { refreshInboxBadge, toastFiled } from "./inbox.js";
import { activityKey } from "./activitypage.js";
import { openSettings } from "./settings.js";
import { setPeriod } from "./stats.js";
import { t as tr } from "./i18n.js";

const SORT_KEY = "codetta-side-sort";
const QUICK_KEY = "codetta-quick-actions"; // "0": right-clicking a place gives the browser's own menu
const SORTS = [["mine", "My order", "grip"], ["last", "Last played", "history"], ["most", "Most played", "plays"], ["name", "Name", "rows"]];
const MIXES_SHOWN = 6;

const read = (key) => { try { return localStorage.getItem(key); } catch { return null; } };
const write = (key, value) => { try { if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value); } catch { /* private mode */ } };

export const quickActions = () => read(QUICK_KEY) !== "0";
export const setQuickActions = (on) => write(QUICK_KEY, on ? null : "0");
const sortNow = () => (SORTS.some(([id]) => id === read(SORT_KEY)) ? read(SORT_KEY) : "mine");

let drawSidebar = () => {};
/** Draw them again wherever they show: the sidebar, and Home's playlists. */
function redraw() {
  if (deskMode()) drawSidebar();
  const home = $(".yours-pls");
  if (home && state.path === YOURS) home.replaceWith(homePlaylists(state.folder.yours));
}
const seen = new WeakSet(); // the server's answers already taken in
const side = { rows: [], order: [], played: {}, picked: null, dragging: false, moved: 0, scroll: 0 };
/** Whether a row is being dragged: the sidebar isn't redrawn under it. */
export const sideBusy = () => side.dragging;

// ---- The list ------------------------------------------------------------------------------------------

/** Every row, in the order chosen. A list's key: a playlist's number, or a mix's ID (as the server names them). */
function sorted(y) {
  const all = [
    ...(y.mixes || []).slice(0, MIXES_SHOWN).map((m) => ({ key: m.id, mix: m, name: tr(m.name), path: yoursKey("mix", m.id), sub: m.subject || plural(m.count, "song") })),
    ...(y.playlists || []).map((p) => ({ key: String(p.id), list: p, name: p.name, path: yoursKey("playlist", p.id), sub: plural(p.tracks, "song") }))];
  const place = new Map(side.order.map((k, i) => [k, i]));
  const mine = all.map((r, i) => [place.has(r.key) ? place.get(r.key) : side.order.length + i, r]).sort((a, b) => a[0] - b[0]).map(([, r]) => r);
  const by = sortNow(), of = (r) => side.played[r.key] || {};
  if (by === "last") return mine.sort((a, b) => (of(b).last || 0) - (of(a).last || 0));
  if (by === "most") return mine.sort((a, b) => (of(b).count || 0) - (of(a).count || 0));
  if (by === "name") return mine.sort((a, b) => a.name.localeCompare(b.name));
  return mine;
}

/** Take in what the server sent: once per answer, as what was moved or played here since is newer than it. */
function feed(y) {
  if (y.lists && !seen.has(y.lists)) { seen.add(y.lists); side.order = y.lists.order || []; side.played = y.lists.played || {}; }
  side.rows = sorted(y);
  if (side.picked) side.picked = new Set(side.rows.map((r) => r.key).filter((k) => side.picked.has(k)));
}

/** The heading and the rows, for desk.js. ``again`` draws the sidebar again. */
export function sideLists(y, again) {
  drawSidebar = again;
  feed(y);
  if (!side.rows.length) return null;
  const old = $(".side-lists");
  if (old) side.scroll = old.scrollTop;
  const box = h("div", { class: `side-lists${side.picked ? " picking" : ""}`, "data-lists": "side", onscroll: () => { side.scroll = box.scrollTop; } }, side.rows.map(rowOf));
  requestAnimationFrame(() => { box.scrollTop = side.scroll; });
  return [side.picked ? h("div", { class: "side-head-row picking" }, pickedTools()) : listHead(), box];
}

/** Home's playlists: covers or a list, in the same order as the sidebar's. */
export function homePlaylists(y) {
  feed(yours.summary?.playlists && y.playlists !== yours.summary.playlists ? { ...y, playlists: yours.summary.playlists } : y);
  const rows = side.rows.filter((r) => r.list), by = SORTS.find(([id]) => id === sortNow());
  const grid = yoursView("playlists") === "grid";
  return h("section", { class: `yours-pls${side.picked ? " picking" : ""}` },
    side.picked ? h("div", { class: "yours-pl-picked" }, pickedTools())
      : h("div", { class: "yours-pl-head" }, h("h2", {}, "Playlists"),
        rows.length > 1 ? h("button", { class: "sort-chip", type: "button", "aria-haspopup": "menu", "aria-label": tr("Sorted by: {order}", { order: tr(by[1]) }),
          onclick: (e) => openToolsMenu(e.currentTarget, headItems()) }, h("span", {}, by[1]), icon("chevron")) : null,
        rows.length ? viewToggle("playlists") : null,
        h("span", { class: "yours-pl-actions" },
          h("button", { class: "btn small", type: "button", "aria-haspopup": "menu",
            onclick: (e) => openPlaylistImport(e.currentTarget, () => { yours.summary = null; favouritesChanged(null); }) }, icon("download"), "Import"),
          h("button", { class: "btn small", type: "button", onclick: () => newPlaylist([]) }, icon("plus"), "New playlist"))),
    rows.length ? h("div", { class: grid ? "yours-playlists" : "yours-rows yours-pl-rows", "data-lists": "home" }, rows.map((r) => homeRow(r, grid)))
      : h("p", { class: "hint yours-empty" }, "No playlists yet. Make one here, or in any music app connected to Codetta."));
}

function homeRow(r, grid) {
  const tick = side.picked ? h("span", { class: "side-tick", "aria-hidden": "true" }, side.picked.has(r.key) ? icon("check") : null) : null;
  return listLink(r, grid ? "folder yours-pl" : "yours-row yours-pl-row", grid
    ? [h("span", { class: "folder-cover" }, playlistCover(r.list, TILE), tick),
      h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto" }, r.name), h("span", { class: "folder-meta" }, r.sub))]
    : [h("span", { class: "yours-thumb" }, playlistCover(r.list, 120)),
      h("span", { class: "yours-row-text" }, h("span", { class: "yours-row-name", dir: "auto" }, r.name), h("span", { class: "yours-row-meta" }, r.sub)), tick],
    { "data-path": r.path });
}

function listHead() {
  const by = sortNow();
  return h("div", { class: "side-head-row" }, h("h2", { class: "side-head" }, "Mixes & playlists"),
    h("button", { class: `side-tool${by === "mine" ? "" : " on"}`, type: "button", "aria-haspopup": "menu", "aria-label": "Sort mixes and playlists",
      title: tr("Sorted by: {order}", { order: tr(SORTS.find(([id]) => id === by)[1]) }), onclick: (e) => openToolsMenu(e.currentTarget, headItems()) }, icon("rows")));
}

const headItems = () => [
  ...SORTS.map(([id, label]) => ({ group: "Sort by", icon: id === sortNow() ? "check" : "blank", label, run: () => { write(SORT_KEY, id === "mine" ? null : id); side.scroll = 0; redraw(); } })),
  sortNow() === "mine" && side.order.length ? { group: "Sort by", icon: "undo", label: "Back to the usual order", run: () => saveOrder([]) } : null,
  "-",
  { icon: "select", label: "Select several", run: () => pick(null) },
  { icon: "plus", label: "New playlist", run: () => newPlaylist([]) },
].filter(Boolean);

function rowOf(r) {
  return listLink(r, "side-list", [
    h("span", { class: "side-cover" }, r.mix ? mixCover(r.mix.id, r.mix.cover, 96) : playlistCover(r.list, 96)),
    h("span", { class: "side-list-text" }, h("b", { dir: "auto", translate: r.mix ? null : "no" }, r.name), h("i", { dir: r.mix?.subject ? "auto" : null }, r.sub)),
    side.picked ? h("span", { class: "side-tick", "aria-hidden": "true" }, side.picked.has(r.key) ? icon("check") : null) : null],
  { title: r.mix?.subject || r.name, "aria-current": state.path === r.path ? "page" : null });
}

/** The row of ``key`` in the same place (the sidebar or Home) as ``where``, after a redraw. */
const focusRow = (where, key) => $(`[data-lists="${where}"] [data-list="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });

/** One list as a link: opens it, or picks it while selecting; dragged, it moves. */
function listLink(r, cls, inside, attrs = {}) {
  const on = !!side.picked?.has(r.key);
  const row = h("a", { class: `${cls}${on ? " picked" : ""}`, href: hashFor(r.path), draggable: "false", "data-list": r.key, ...attrs,
    "aria-label": side.picked ? tr(on ? "{name}, selected" : "{name}, not selected", { name: r.name }) : null,
    onclick: (e) => {
      if (Date.now() - side.moved < 300) { e.preventDefault(); e.stopPropagation(); return; } // that was the end of a drag
      if (!side.picked) return;
      e.preventDefault(); e.stopPropagation();
      const where = row.parentElement.dataset.lists;
      if (on) side.picked.delete(r.key); else side.picked.add(r.key);
      redraw();
      focusRow(where, r.key);
    },
    onpointerdown: (e) => startDrag(e, row),
    onkeydown: (e) => { // Alt and an arrow moves it, as dragging does
      const step = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[e.key];
      if (!e.altKey || !step || side.picked) return;
      e.preventDefault();
      const box = row.parentElement, from = [...box.children].indexOf(row);
      moveTo(box, from, from + step);
      focusRow(box.dataset.lists, r.key);
    } }, inside);
  // The row moves, not a copy of its picture; and a held finger drags it instead of scrolling the page.
  for (const img of row.querySelectorAll("img")) img.draggable = false;
  row.addEventListener("touchmove", (e) => { if (side.dragging) e.preventDefault(); }, { passive: false });
  return row;
}

// ---- Your own order: drag a row (on a phone: hold it, then move) ---------------------------------------------

async function saveOrder(order) {
  side.order = order;
  if (yours.summary?.lists) yours.summary.lists.order = order;
  redraw();
  try { await api("PUT", "/api/yours/lists", { order }); } catch (err) { toast(err.message, "error"); }
}

/** Move a row of ``box`` to another place in it. Home shows only the playlists: they change places among
 *  themselves, and the mixes between them stay where they are. */
function moveTo(box, from, to) {
  const shown = [...box.children].map((el) => el.dataset.list);
  if (from < 0 || to < 0 || to >= shown.length || from === to) return;
  const here = new Set(shown);
  shown.splice(to, 0, ...shown.splice(from, 1));
  const keys = side.rows.map((r) => (here.has(r.key) ? shown.shift() : r.key));
  if (sortNow() !== "mine") { write(SORT_KEY, null); toast("Sorted your own way now"); } // starting from what was on screen
  // Lists that aren't on screen (a mix that isn't there today) keep their place at the end.
  saveOrder([...keys, ...side.order.filter((k) => !keys.includes(k))]);
}

function startDrag(e, row) {
  const box = row.parentElement, rows = [...box.children], from = rows.indexOf(row), touch = e.pointerType !== "mouse";
  if (e.button !== 0 || side.picked || side.dragging || rows.length < 2) return;
  const scroller = box.dataset.lists === "home" ? els.browser : box;
  const x0 = e.clientX, y0 = e.clientY, id = e.pointerId;
  let x = x0, y = y0, to = from, frame = 0, rects = null, scroll0 = 0;
  const update = () => {
    const dx = scroller === box ? 0 : x - x0, dy = y - y0 + scroller.scrollTop - scroll0;
    row.style.setProperty("transform", `translate(${dx}px, ${dy}px)`);
    const far = (b) => Math.hypot(b.left - rects[from].left - dx, b.top - rects[from].top - dy);
    to = rects.reduce((best, b, i) => (far(b) < far(rects[best]) ? i : best), from); // the place it's nearest to
    rows.forEach((el, i) => {
      if (i === from) return;
      const at = i > from && i <= to ? i - 1 : i >= to && i < from ? i + 1 : i; // the others make room
      el.style.setProperty("transform", at === i ? "" : `translate(${rects[at].left - rects[i].left}px, ${rects[at].top - rects[i].top}px)`);
    });
  };
  const edge = () => { // near the top or bottom: scroll
    const b = scroller.getBoundingClientRect(), zone = scroller === box ? 30 : 90;
    const top = Math.max(b.top, 0) + zone, bottom = Math.min(b.bottom, window.innerHeight) - zone;
    const v = y < top ? -(top - y) / 5 : y > bottom ? (y - bottom) / 5 : 0;
    if (v) { scroller.scrollTop += v; update(); }
    frame = requestAnimationFrame(edge);
  };
  const move = (ev) => {
    if (ev.pointerId !== id) return;
    x = ev.clientX; y = ev.clientY;
    if (!row.isConnected) { end(null); return; } // drawn again just now
    if (!side.dragging) {
      if (Math.hypot(x - x0, y - y0) < (touch ? 10 : 6)) return; // a click that wobbled
      if (touch && !document.querySelector(".ctx-menu")) { end(null); return; } // not held: the finger is scrolling
      closeContextMenu(); // held, and now it moves: like an app on a phone's Home Screen
      side.dragging = true;
      rects = rows.map((el) => el.getBoundingClientRect());
      scroll0 = scroller.scrollTop;
      row.classList.add("dragging");
      box.classList.add("drag-active");
      frame = requestAnimationFrame(edge);
    }
    update();
  };
  const end = (ev) => {
    if (ev && ev.pointerId !== undefined && ev.pointerId !== id) return;
    document.removeEventListener("pointermove", move);
    document.removeEventListener("pointerup", end);
    document.removeEventListener("pointercancel", end);
    document.removeEventListener("keydown", esc, true);
    if (!side.dragging) return;
    cancelAnimationFrame(frame);
    side.dragging = false;
    side.moved = Date.now();
    if (scroller === box) side.scroll = box.scrollTop;
    for (const el of rows) el.style.removeProperty("transform");
    row.classList.remove("dragging");
    box.classList.remove("drag-active");
    if (ev?.type === "pointerup" && to !== from) moveTo(box, from, to); else redraw();
  };
  const esc = (ev) => { if (ev.key === "Escape" && side.dragging) { ev.preventDefault(); ev.stopPropagation(); end(null); } };
  document.addEventListener("pointermove", move);
  document.addEventListener("pointerup", end);
  document.addEventListener("pointercancel", end);
  document.addEventListener("keydown", esc, true);
}

// ---- Several at once ---------------------------------------------------------------------------------------

function pick(key) { side.picked = new Set(key ? [key] : []); redraw(); }
function unpick() { side.picked = null; redraw(); }
const pickedRows = () => side.rows.filter((r) => side.picked?.has(r.key));

/** What stands in for the heading while selecting: how many, and what to do with them. */
function pickedTools() {
  const n = side.picked.size;
  const tool = (ico, label, onclick, disabled = !n) => h("button", { class: "side-tool", type: "button", "aria-label": label, title: label, disabled, onclick }, icon(ico));
  return [h("span", { class: "side-picked", role: "status" }, tr("{n} selected", { n })),
    tool("play", "Play now", () => playLists(pickedRows())), tool("shuffle", "Play shuffled", () => playLists(pickedRows(), true)),
    tool("more", "More", (e) => openToolsMenu(e.currentTarget, pickedItems().slice(3))), tool("close", "Done", unpick, false)];
}

function pickedItems() {
  const rows = pickedRows(), lists = rows.filter((r) => r.list);
  return [
    { icon: "play", label: "Play now", run: () => playLists(rows) },
    { icon: "shuffle", label: "Play shuffled", run: () => playLists(rows, true) },
    "-",
    { icon: "next", label: "Play next", run: () => queueLists(rows, true) },
    { icon: "queue", label: "Add to queue", run: () => queueLists(rows) },
    "-",
    { icon: "plus", label: "Make one playlist of them", run: async () => { const t = await songsOf(rows); if (t.length) { await newPlaylist([...new Set(t.map((x) => x.path))]); unpick(); } } },
    { icon: "selectall", label: "Select all", run: () => { side.picked = new Set(side.rows.filter((r) => r.list || deskMode()).map((r) => r.key)); redraw(); } },
    lists.length ? "-" : null,
    lists.length ? { icon: "trash", label: lists.length === 1 ? "Delete 1 playlist" : tr("Delete {n} playlists", { n: lists.length }), danger: true, run: () => deleteLists(lists) } : null,
  ].filter(Boolean);
}

async function deleteLists(lists) {
  if (lists.length === 1) { await deletePlaylist(lists[0].list.id, lists[0].name); return; }
  if (!await ask({ title: tr("Delete {n} playlists?", { n: lists.length }), danger: true, confirmLabel: "Delete playlists",
    message: "They go, in Codetta and your music apps. The songs stay in your library.",
    details: h("ul", { class: "side-doomed" }, lists.map((r) => h("li", { dir: "auto", translate: "no" }, r.name))) })) return;
  let last = null, gone = 0;
  const open = lists.some((r) => r.path === state.path);
  for (const r of lists) {
    try { last = await api("DELETE", `/api/playlists/${r.list.id}`); gone += 1; } catch (err) { toast(err.message, "error"); }
  }
  side.picked = null;
  if (open) await navigate(YOURS);
  favouritesChanged(last);
  if (gone) toast(gone === 1 ? "Deleted 1 playlist" : tr("Deleted {n} playlists", { n: gone }), "success");
}

// ---- Playing them ------------------------------------------------------------------------------------------

/** A list's page, as opening it would show it. */
const pageOf = async (path) => folderCache.get(path) || fetchYours(path);

async function songsOf(rows) {
  try { return (await Promise.all(rows.map((r) => pageOf(r.path)))).flatMap((f) => f.tracks); }
  catch (err) { toast(err.message, "error"); return []; }
}

async function playLists(rows, shuffle = false) {
  const tracks = await songsOf(rows);
  if (!tracks.length) { toast("There are no songs in it yet."); return; }
  const unique = rows.length > 1 ? [...new Map(tracks.map((t) => [t.path, t])).values()] : tracks; // a song in two of them plays once
  await playAll(unique, shuffle, rows.length === 1 ? { path: rows[0].path, name: rows[0].name } : { path: YOURS, name: tr("{n} playlists", { n: rows.length }) });
  if (rows.length > 1) for (const r of rows) counted(r.key);
}

async function queueLists(rows, next = false) {
  const tracks = await songsOf(rows);
  if (tracks.length) queueTracks(tracks, next); else toast("There are no songs in it yet.");
}

/** A list started playing: remembered, for "Last played" and "Most played". */
async function counted(key) {
  try {
    const d = await api("POST", `/api/yours/lists/${encodeURIComponent(key)}/played`);
    side.played = d.played;
    if (yours.summary?.lists) yours.summary.lists.played = d.played;
    if (["last", "most"].includes(sortNow()) && !side.dragging) redraw();
  } catch { /* the music plays all the same */ }
}

let playing = null; // the list playing now: tapping another of its songs isn't playing it again
export function setupSideLists() {
  document.addEventListener("codetta:list-played", (e) => {
    const [, key] = String(e.detail || "").slice(YOURS.length).match(/^(?:playlist|mix):(.+)$/) || [];
    if (key && key !== playing) counted(key);
    playing = key || null;
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && side.picked && !e.defaultPrevented && !document.querySelector("dialog[open], .tools-menu")) unpick();
  });
}

// ---- The menus ---------------------------------------------------------------------------------------------

/** What a right-click (or a long press) on a list or a place opens; files.js asks. Null: nothing of ours. */
export function sideTarget(el) {
  if (!el.closest) return null;
  const at = el.closest("[data-list]");
  if (at) {
    const r = rowFor(at.dataset.list);
    if (!r) return null;
    if (side.picked?.has(r.key)) return { player: true, items: pickedItems };
    return { player: true, items: () => listItems(r, at) };
  }
  if (el.closest(".side-head-row, .yours-pl-head h2")) return side.picked ? null : { player: true, items: headItems };
  const place = quickActions() ? el.closest("[data-place]")?.dataset.place : null;
  const items = place && PLACE_ITEMS[place]?.().filter(Boolean);
  return items?.length ? { player: true, items: () => items } : null;
}

/** A list by its key: one of the rows, or a mix that's only on Home's shelves. */
function rowFor(key) {
  if (!side.rows.length && yours.summary) feed(yours.summary);
  const m = side.rows.some((r) => r.key === key) ? null : (state.folder?.yours?.mixes || yours.summary?.mixes || []).find((x) => x.id === key);
  return m ? { key, mix: m, name: tr(m.name), path: yoursKey("mix", m.id) } : side.rows.find((r) => r.key === key);
}

function listItems(r, at) {
  const withPage = (fn) => async () => { try { fn(await pageOf(r.path)); } catch (err) { toast(err.message, "error"); } };
  const m = r.mix, smart = m?.family === "smart";
  const box = at.closest("[data-lists]"); // null on Home's shelves of mixes: nothing to select or arrange there
  return [
    { icon: "play", label: "Play now", run: () => playLists([r]) },
    { icon: "shuffle", label: "Play shuffled", run: () => playLists([r], true) },
    { icon: "next", label: "Play next", run: () => queueLists([r], true) },
    { icon: "queue", label: "Add to queue", run: () => queueLists([r]) },
    "-",
    ...r.list ? [
      { icon: "rename", label: "Rename", run: () => renamePlaylist(r.list.id, r.name) },
      { icon: "pencil", label: "Description…", run: withPage(describePlaylist) },
      { icon: "note", label: "Change the cover…", run: withPage((f) => coverMenu($(`[data-lists="${box?.dataset.lists}"] [data-list="${CSS.escape(r.key)}"]`) || at, f)) },
    ] : [
      m.recipe ? { icon: "pencil", label: "Edit this mix", run: () => openMixMaker(m.recipe) } : null,
      ...m.recreate && !smart ? recreateItems(m).map((x) => ({ ...x, group: undefined })) : [],
    ],
    { icon: "people", label: "Sharing…", run: () => openSharing(r.key, m ? m.name : r.name, { mix: !!m }) },
    "-",
    box ? { icon: "select", label: "Select", run: () => pick(r.key) } : null,
    box && box.firstElementChild !== at ? { icon: "upload", label: "Move to the top", run: () => moveTo(box, [...box.children].findIndex((x) => x.dataset.list === r.key), 0) } : null,
    m && !smart ? { icon: "gear", label: "Mix settings", run: () => openSettings("listening", "set-mixes") } : null,
    r.list ? "-" : null,
    r.list ? { icon: "trash", label: "Delete playlist", danger: true, run: () => deletePlaylist(r.list.id, r.name) } : null,
  ].filter(Boolean);
}

/** Play a whole section: every song of ``view``, sorted the way it reads. */
async function playSection(query, name, path, shuffle = false) {
  try {
    const d = await api("GET", `/api/yours?${query}`);
    if (!d.tracks.length) { toast("There's nothing to play here yet."); return; }
    await playAll(d.tracks, shuffle, { path, name: tr(name) });
  } catch (err) { toast(err.message, "error"); }
}
const playBoth = (query, name, view) => [
  { icon: "play", label: "Play all", title: "From A to Z", run: () => playSection(query, name, yoursKey(view)) },
  { icon: "shuffle", label: "Play all shuffled", run: () => playSection(query, name, yoursKey(view), true) }];

const anyOf = (list) => list[Math.floor(Math.random() * list.length)];
async function playAnyAlbum() {
  try {
    const a = anyOf((await api("GET", "/api/yours?view=albums")).albums.filter((x) => x.id));
    if (!a) { toast("There's nothing to play here yet."); return; }
    const path = yoursKey("album", a.id);
    await playAll((await pageOf(path)).tracks, false, { path, name: a.name });
    toast(tr("Playing “{name}”", { name: a.name }));
  } catch (err) { toast(err.message, "error"); }
}
async function openAnyArtist() {
  try {
    const a = anyOf((await api("GET", "/api/yours?view=artists")).artists);
    if (a) navigate(yoursKey("artist", a.id)); else toast("There's nothing here yet.");
  } catch (err) { toast(err.message, "error"); }
}
async function playAnyGenre() {
  try {
    const g = anyOf((await api("GET", "/api/yours?view=genres")).genres.filter((x) => x.songs > 4 || x.songs === undefined));
    if (!g) { toast("There's nothing to play here yet."); return; }
    const path = yoursKey("genre", g.name);
    await playAll((await pageOf(path)).tracks, true, { path, name: g.name });
    toast(tr("Playing “{name}”", { name: g.name }));
  } catch (err) { toast(err.message, "error"); }
}

async function undoLast() {
  try {
    const e = (await api("GET", "/api/activity")).find((x) => x.can_undo && x.kind !== "undo");
    if (!e) { toast("There's nothing to undo."); return; }
    // Said first: from here you don't see what it was. (More than one file: undoEntry asks, and says it too.)
    if (e.file_count > 1 || await ask({ title: "Undo this change?", message: `“${e.message}”`, confirmLabel: "Undo" })) await undoEntry(e);
  } catch (err) { toast(err.message, "error"); }
}

/** Organize works on the open page: the whole library is its top page, with nothing selected. */
async function organizeAll() {
  await navigate("");
  for (let i = 0; i < 100 && !(state.path === "" && state.folder); i++) await new Promise((r) => setTimeout(r, 50));
  if (state.path !== "" || !state.folder) return; // stayed where they were
  state.selected.clear();
  openOrganize();
}

async function fileReady() {
  try {
    const d = await api("POST", "/api/inbox/accept-ready", {});
    refreshInboxBadge(d.inbox);
    if (d.total) toastFiled(d); else toast("Nothing in the Inbox is ready to file.");
  } catch (err) { toast(err.message, "error"); }
}

const homeMix = (id) => { const r = rowFor(id); return r ? { icon: "play", label: tr("Play {name}", { name: r.name }), run: () => playLists([r], id === "onrepeat") } : null; };
const period = (id, label) => ({ icon: "chart", label, run: () => { setPeriod(id); navigate(yoursKey("stats")); } });
const section = (id, ico, label) => ({ icon: ico, label, run: () => openSettings(id) });

const PLACE_ITEMS = {
  home: () => [homeMix("rediscover"), homeMix("onrepeat"), "-", { icon: "plus", label: "New playlist", run: () => newPlaylist([]) },
    yours.summary?.make_mix ? { icon: "spark", label: "Make a mix", run: () => openMixMaker() } : null],
  library: () => (isListener() ? [] : [
    { icon: "pulse", label: "Open Library health", run: () => openHealth() },
    { icon: "refresh", label: "Rescan library", run: () => refreshLibrary() },
    { icon: "layers", label: "Tidy up names and folders…", title: "Organize: you see every change first", run: organizeAll },
    "-",
    { icon: "upload", label: "Import music…", run: () => pickImport() },
    { icon: "trash", label: "Recently deleted", run: openTrash }]),
  albums: () => [...playBoth("view=songs&sort=artist", "Albums", "albums"), { icon: "disc", label: "Play a random album", run: playAnyAlbum }],
  artists: () => [{ icon: "user", label: "Open a random artist", run: openAnyArtist }],
  songs: () => playBoth("view=songs&sort=title", "Songs", "songs"),
  genres: () => [{ icon: "tag", label: "Play a random genre", run: playAnyGenre }, { icon: "shuffle", label: "Play all shuffled", run: () => playSection("view=songs", "Genres", yoursKey("genres"), true) }],
  starred: () => playBoth("view=starred", "Favourites", "starred").map((x) => ({ ...x, title: undefined })),
  stats: () => [period("week", "This week"), period("month", "This month"), period("year", "This year"), period("all", "All time")],
  inbox: () => [{ icon: "check", label: "File what's ready", run: fileReady }, { icon: "upload", label: "Import music…", run: () => pickImport() }, section("inbox", "gear", "Inbox settings")],
  activity: () => [{ icon: "undo", label: "Undo the last change", run: undoLast }, { icon: "trash", label: "Recently deleted", run: openTrash },
    { icon: "history", label: "See everything", run: () => navigate(activityKey()) }],
  settings: () => [section("general", "gear", "General"), section("listening", "autoplay", "Listening"),
    isListener() ? null : section("library", "folder", "Library"), isListener() ? null : section("connections", "spark", "Connections"), section("about", "info", "About")],
};
