// The desktop sidebar's right-click menus, and its mixes and playlists: sorted, dragged into your own
// order, and several picked at once. The sidebar itself is drawn by desk.js.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, ask, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { isListener, plural, state, toast } from "./state.js";
import { YOURS, folderCache, hashFor, navigate } from "./browse.js";
import { fetchYours, mixCover, newPlaylist, renamePlaylist, deletePlaylist, recreateItems, favouritesChanged, yours, yoursKey } from "./yours.js";
import { coverMenu, describePlaylist, playlistCover } from "./playlistpage.js";
import { openSharing } from "./sharing.js";
import { openMixMaker } from "./mixmaker.js";
import { playAll, queueTracks } from "./player.js";
import { openHealth, openOrganize } from "./library.js";
import { openToolsMenu, refreshLibrary } from "./tools.js";
import { openTrash, pickImport } from "./files.js";
import { undoEntry } from "./activity.js";
import { refreshInboxBadge } from "./inbox.js";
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

let redraw = () => {};
const side = { rows: [], from: null, order: [], played: {}, picked: null, dragging: false, moved: 0, scroll: 0 };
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

/** The heading and the rows, for desk.js. ``again`` draws the sidebar again. */
export function sideLists(y, again) {
  redraw = again;
  // Taken in once per answer from the server: what was moved or played here since is newer than it.
  if (y.lists && y.lists !== side.from) { side.from = y.lists; side.order = y.lists.order || []; side.played = y.lists.played || {}; }
  side.rows = sorted(y);
  if (!side.rows.length) return null;
  if (side.picked) {
    side.picked = new Set(side.rows.map((r) => r.key).filter((k) => side.picked.has(k)));
  }
  const old = $(".side-lists");
  if (old) side.scroll = old.scrollTop;
  const box = h("div", { class: `side-lists${side.picked ? " picking" : ""}`, onscroll: () => { side.scroll = box.scrollTop; } }, side.rows.map(rowOf));
  requestAnimationFrame(() => { box.scrollTop = side.scroll; });
  return [side.picked ? pickedHead() : listHead(), box];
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
  const on = !!side.picked?.has(r.key);
  const row = h("a", { class: `side-list${on ? " picked" : ""}`, href: hashFor(r.path), title: r.mix?.subject || r.name, draggable: "false", "data-list": r.key,
    "aria-current": state.path === r.path ? "page" : null, "aria-label": side.picked ? tr(on ? "{name}, selected" : "{name}, not selected", { name: r.name }) : null,
    onclick: (e) => {
      if (Date.now() - side.moved < 300) { e.preventDefault(); e.stopPropagation(); return; } // that was the end of a drag
      if (!side.picked) return;
      e.preventDefault(); e.stopPropagation();
      if (on) side.picked.delete(r.key); else side.picked.add(r.key);
      redraw();
      $(`.side-list[data-list="${CSS.escape(r.key)}"]`)?.focus({ preventScroll: true });
    },
    onpointerdown: (e) => startDrag(e, row, r),
    onkeydown: (e) => { // Alt and an arrow moves it, as dragging does
      if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown") || side.picked) return;
      e.preventDefault();
      const from = side.rows.indexOf(r);
      moveTo(from, from + (e.key === "ArrowUp" ? -1 : 1));
      $(`.side-list[data-list="${CSS.escape(r.key)}"]`)?.focus();
    } },
  h("span", { class: "side-cover" }, r.mix ? mixCover(r.mix.id, r.mix.cover, 96) : playlistCover(r.list, 96)),
  h("span", { class: "side-list-text" }, h("b", { dir: "auto", translate: r.mix ? null : "no" }, r.name), h("i", { dir: r.mix?.subject ? "auto" : null }, r.sub)),
  side.picked ? h("span", { class: "side-tick", "aria-hidden": "true" }, on ? icon("check") : null) : null);
  for (const img of row.querySelectorAll("img")) img.draggable = false; // the row moves, not a copy of its picture
  return row;
}

// ---- Your own order: drag a row with the mouse ------------------------------------------------------------

async function saveOrder(order) {
  side.order = order;
  if (yours.summary?.lists) yours.summary.lists.order = order;
  redraw();
  try { await api("PUT", "/api/yours/lists", { order }); } catch (err) { toast(err.message, "error"); }
}

function moveTo(from, to) {
  if (from < 0 || to < 0 || to >= side.rows.length || from === to) return;
  const keys = side.rows.map((r) => r.key);
  keys.splice(to, 0, ...keys.splice(from, 1));
  if (sortNow() !== "mine") { write(SORT_KEY, null); toast("Sorted your own way now"); } // starting from what was on screen
  // Lists that aren't on screen (a mix that isn't there today) keep their place at the end.
  saveOrder([...keys, ...side.order.filter((k) => !keys.includes(k))]);
}

function startDrag(e, row, r) {
  if (e.button !== 0 || e.pointerType === "touch" || side.picked || side.rows.length < 2) return; // a finger scrolls
  const box = row.parentElement, rows = [...box.children], from = side.rows.indexOf(r);
  const y0 = e.clientY, scroll0 = box.scrollTop;
  let y = y0, to = from, frame = 0, mids = null, step = 0;
  const update = () => {
    const dy = y - y0 + box.scrollTop - scroll0, mid = mids[from] + dy;
    row.style.setProperty("transform", `translateY(${dy}px)`);
    to = from;
    mids.forEach((m, i) => { if (i < from && mid < m) to = Math.min(to, i); if (i > from && mid > m) to = Math.max(to, i); });
    rows.forEach((el, i) => {
      if (i === from) return;
      const shift = i > from && i <= to ? -step : i >= to && i < from ? step : 0;
      el.style.setProperty("transform", shift ? `translateY(${shift}px)` : "");
    });
  };
  const edge = () => { // near the top or bottom of the list: scroll it
    const b = box.getBoundingClientRect(), v = y < b.top + 30 ? -(b.top + 30 - y) / 4 : y > b.bottom - 30 ? (y - b.bottom + 30) / 4 : 0;
    if (v) { box.scrollTop += v; update(); }
    frame = requestAnimationFrame(edge);
  };
  const move = (ev) => {
    y = ev.clientY;
    if (!side.dragging) {
      if (Math.abs(y - y0) < 6) return; // a click that wobbled
      if (!row.isConnected) { end(null); return; } // the sidebar was drawn again just now
      side.dragging = true;
      const rects = rows.map((el) => el.getBoundingClientRect());
      mids = rects.map((b) => b.top + b.height / 2);
      step = rects[1].top - rects[0].top;
      row.classList.add("dragging");
      box.classList.add("drag-active");
      frame = requestAnimationFrame(edge);
    }
    update();
  };
  const end = (ev) => {
    document.removeEventListener("pointermove", move);
    document.removeEventListener("pointerup", end);
    document.removeEventListener("pointercancel", end);
    document.removeEventListener("keydown", esc, true);
    if (!side.dragging) return;
    cancelAnimationFrame(frame);
    side.dragging = false;
    side.moved = Date.now();
    side.scroll = box.scrollTop;
    for (const el of rows) el.style.removeProperty("transform");
    row.classList.remove("dragging");
    box.classList.remove("drag-active");
    if (ev?.type === "pointerup" && to !== from) moveTo(from, to); else redraw();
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

function pickedHead() {
  const n = side.picked.size;
  const tool = (ico, label, onclick, disabled = !n) => h("button", { class: "side-tool", type: "button", "aria-label": label, title: label, disabled, onclick }, icon(ico));
  return h("div", { class: "side-head-row picking" }, h("span", { class: "side-picked", role: "status" }, tr("{n} selected", { n })),
    tool("play", "Play now", () => playLists(pickedRows())), tool("shuffle", "Play shuffled", () => playLists(pickedRows(), true)),
    tool("more", "More", (e) => openToolsMenu(e.currentTarget, pickedItems().slice(3))), tool("close", "Done", unpick, false));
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
    { icon: "selectall", label: "Select all", run: () => { side.picked = new Set(side.rows.map((r) => r.key)); redraw(); } },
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

/** What a right-click in the sidebar opens (files.js asks). Null: nothing of ours, so the browser's own menu. */
export function sideTarget(el) {
  if (!el.closest?.("#side")) return null;
  const at = el.closest(".side-list[data-list]");
  if (at) {
    const r = side.rows.find((x) => x.key === at.dataset.list);
    if (!r) return null;
    if (side.picked?.size && side.picked.has(r.key)) return { player: true, items: pickedItems };
    return { player: true, items: () => listItems(r, at) };
  }
  if (el.closest(".side-head-row")) return side.picked ? null : { player: true, items: headItems };
  const place = quickActions() ? el.closest("[data-place]")?.dataset.place : null;
  const items = place && PLACE_ITEMS[place]?.().filter(Boolean);
  return items?.length ? { player: true, items: () => items } : null;
}

function listItems(r, at) {
  const withPage = (fn) => async () => { try { fn(await pageOf(r.path)); } catch (err) { toast(err.message, "error"); } };
  const m = r.mix, smart = m?.family === "smart";
  return [
    { icon: "play", label: "Play now", run: () => playLists([r]) },
    { icon: "shuffle", label: "Play shuffled", run: () => playLists([r], true) },
    { icon: "next", label: "Play next", run: () => queueLists([r], true) },
    { icon: "queue", label: "Add to queue", run: () => queueLists([r]) },
    "-",
    ...r.list ? [
      { icon: "rename", label: "Rename", run: () => renamePlaylist(r.list.id, r.name) },
      { icon: "pencil", label: "Description…", run: withPage(describePlaylist) },
      { icon: "note", label: "Change the cover…", run: withPage((f) => coverMenu($(`.side-list[data-list="${CSS.escape(r.key)}"]`) || at, f)) },
    ] : [
      m.recipe ? { icon: "pencil", label: "Edit this mix", run: () => openMixMaker(m.recipe) } : null,
      ...m.recreate && !smart ? recreateItems(m).map((x) => ({ ...x, group: undefined })) : [],
    ],
    { icon: "people", label: "Sharing…", run: () => openSharing(r.key, m ? m.name : r.name, { mix: !!m }) },
    "-",
    { icon: "select", label: "Select", run: () => pick(r.key) },
    side.rows[0] !== r ? { icon: "upload", label: "Move to the top", run: () => moveTo(side.rows.indexOf(r), 0) } : null,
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
    toast(d.total ? `Filed ${plural(d.filed, "album")}` : "Nothing in the Inbox is ready to file.", d.filed ? "success" : undefined);
  } catch (err) { toast(err.message, "error"); }
}

const homeMix = (id) => { const r = side.rows.find((x) => x.key === id); return r ? { icon: "play", label: tr("Play {name}", { name: r.name }), run: () => playLists([r], id === "onrepeat") } : null; };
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
