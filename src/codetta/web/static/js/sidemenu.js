// Your mixes and playlists, in the desktop sidebar and on Home: sorted, dragged into your own order, and
// several picked at once, the same in both. And the menus of the places (Library, Songs...): a right-click,
// or a long press on a phone. The sidebar itself is drawn by desk.js, Home by yours.js.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { HOME_PARTS, homeOrder, setHomeOrder, setShows } from "./shown.js";
import { $, ask, h, icon, reducedMotion, replay } from "./dom.js";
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
import { deskMode } from "./appmode.js";
import { openPlaylistImport } from "./playlistfiles.js";
import { saveDownload } from "./backup.js";
import { undoEntry } from "./activity.js";
import { refreshInboxBadge, toastFiled } from "./inbox.js";
import { activityKey } from "./activitypage.js";
import { openSettings } from "./settings.js";
import { setPeriod } from "./stats.js";
import { t as tr } from "./i18n.js";
import { showPill } from "./multiselect.js";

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
const side = { rows: [], tree: [], order: [], folders: [], played: {}, picked: null, dragging: false, moved: 0, scroll: 0 };
/** Whether a row is being dragged: the sidebar isn't redrawn under it. */
export const sideBusy = () => side.dragging;

// ---- The list ------------------------------------------------------------------------------------------

/** What's shown, in the order chosen: lists, and folders with the lists in them (``rows``). A list's key: a
 *  playlist's number, or a mix's ID (as the server names them); a folder's starts with "folder-". */
function sorted(y) {
  const lists = [
    ...(y.mixes || []).map((m) => ({ key: m.id, mix: m, name: tr(m.name), path: yoursKey("mix", m.id), sub: m.subject || plural(m.count, "song") })),
    ...(y.playlists || []).map((p) => ({ key: String(p.id), list: p, name: p.name, path: yoursKey("playlist", p.id), sub: plural(p.tracks, "song") }))];
  const byKey = new Map(lists.map((r) => [r.key, r]));
  const folders = side.folders.map((f) => {
    const rows = ordered(f.lists.map((k) => byKey.get(k)).filter(Boolean)); // a mix that isn't there today keeps its place in the folder
    for (const r of rows) { byKey.delete(r.key); r.in = f.id; }
    return { key: f.id, folder: f, name: f.name, rows, sub: insideOf(rows) };
  });
  const shown = new Set((y.mixes || []).slice(0, MIXES_SHOWN).map((m) => m.id));
  const all = [...folders, ...lists.filter((r) => byKey.has(r.key) && (r.list || shown.has(r.key)))];
  const place = new Map(side.order.map((k, i) => [k, i]));
  const mine = all.map((r, i) => [place.has(r.key) ? place.get(r.key) : side.order.length + i, r]).sort((a, b) => a[0] - b[0]).map(([, r]) => r);
  return ordered(mine);
}

/** Rows sorted by last played, most played or name; in "My order" as they are. A folder counts as what's in it. */
function ordered(rows) {
  const by = sortNow(), of = (r) => side.played[r.key] || {};
  const last = (r) => (r.rows ? Math.max(0, ...r.rows.map(last)) : of(r).last || 0);
  const count = (r) => (r.rows ? r.rows.reduce((n, x) => n + count(x), 0) : of(r).count || 0);
  if (by === "last") return rows.sort((a, b) => last(b) - last(a));
  if (by === "most") return rows.sort((a, b) => count(b) - count(a));
  if (by === "name") return rows.sort((a, b) => a.name.localeCompare(b.name));
  return rows;
}

/** "3 playlists", "2 mixes", "1 playlist · 2 mixes". */
function insideOf(rows) {
  const mixes = rows.filter((r) => r.mix).length, lists = rows.length - mixes;
  return [lists ? plural(lists, "playlist") : null, mixes ? plural(mixes, "mix", "mixes") : null].filter(Boolean).join(" \u00b7 ") || tr("Empty");
}

/** Take in what the server sent: once per answer, as what was moved or played here since is newer than it. */
function feed(y) {
  if (y.lists && !seen.has(y.lists)) { seen.add(y.lists); side.order = y.lists.order || []; side.played = y.lists.played || {}; side.folders = y.lists.folders || []; }
  side.tree = sorted(y);
  side.rows = side.tree.flatMap((r) => r.rows || [r]);
  if (side.picked) side.picked = new Set(side.rows.map((r) => r.key).filter((k) => side.picked.has(k)));
  if (side.picked || side.told) { side.told = !!side.picked; queueMicrotask(tellPill); }
}

/** The heading and the rows, for desk.js. ``again`` draws the sidebar again. */
export function sideLists(y, again) {
  drawSidebar = again;
  feed(y);
  if (!side.tree.length) return null;
  const old = $(".side-lists");
  if (old) side.scroll = old.scrollTop;
  const box = h("div", { class: `side-lists${side.picked ? " picking" : ""}`, "data-lists": "side", onscroll: () => { side.scroll = box.scrollTop; } }, withTrays(side.tree, "side", rowOf));
  requestAnimationFrame(() => { box.scrollTop = side.scroll; });
  return [listHead(), box];
}

/** Home's playlists: covers or a list, in the same order as the sidebar's. */
export function homePlaylists(y) {
  feed(yours.summary?.playlists && y.playlists !== yours.summary.playlists ? { ...y, playlists: yours.summary.playlists } : y);
  const rows = side.tree.filter((r) => r.list || r.folder), by = SORTS.find(([id]) => id === sortNow());
  const grid = yoursView("playlists") === "grid";
  return h("section", { class: `yours-pls${side.picked ? " picking" : ""}` },
    h("div", { class: "yours-pl-head" }, h("h2", {}, "Playlists"),
        rows.length > 1 ? h("button", { class: "sort-chip", type: "button", "aria-haspopup": "menu", "aria-label": tr("Sorted by: {order}", { order: tr(by[1]) }),
          onclick: (e) => openToolsMenu(e.currentTarget, headItems()) }, h("span", {}, by[1]), icon("chevron")) : null,
        rows.length ? viewToggle("playlists") : null,
        h("span", { class: "yours-pl-actions" },
          h("button", { class: "btn small", type: "button", "aria-haspopup": "menu",
            onclick: (e) => openPlaylistImport(e.currentTarget, () => { yours.summary = null; favouritesChanged(null); }) }, icon("download"), "Import"),
          h("button", { class: "btn small", type: "button", onclick: () => newPlaylist([]) }, icon("plus"), "New playlist"))),
    rows.length ? h("div", { class: grid ? "yours-playlists" : "yours-rows yours-pl-rows", "data-lists": "home" }, withTrays(rows, "home", (r) => homeRow(r, grid)))
      : h("p", { class: "hint yours-empty" }, "No playlists yet. Make one here, or in any music app connected to Codetta."));
}

// ---- Folders: a tap opens one downward, showing what's in it ----------------------------------------------

const OPEN_KEY = "codetta-list-folders"; // which are open, on this device
const openOnes = () => new Set((read(OPEN_KEY) || "").split(",").filter(Boolean));
const isOpen = (id) => openOnes().has(id);
function setOpen(id, on) {
  const open = openOnes();
  if (on) open.add(id); else open.delete(id);
  write(OPEN_KEY, [...open].filter((k) => k === id || side.folders.some((f) => f.id === k)).join(",") || null);
}

/** The rows, each open folder followed by its tray. */
const withTrays = (rows, where, draw) => rows.flatMap((r) => (r.folder && isOpen(r.key)
  ? [draw(r), h("div", { class: `pl-tray${where === "home" ? ` ${yoursView("playlists") === "grid" ? "yours-playlists" : "yours-rows yours-pl-rows"}` : ""}`, "data-tray": r.key, "data-lists": where, role: "group", "aria-label": r.name },
    r.rows.length ? r.rows.map(draw) : h("p", { class: "hint pl-tray-empty" }, "Nothing in here yet. Drag a playlist onto the folder."))]
  : [draw(r)]));

const listCover = (r, size) => (r.mix ? mixCover(r.mix.id, r.mix.cover, size) : playlistCover(r.list, size));
/** A folder's cover: the first four covers in it. */
const folderCover = (r, size) => h("span", { class: "pl-folder-art", "aria-hidden": "true" },
  r.rows.length ? r.rows.slice(0, 4).map((x) => h("span", {}, listCover(x, size))) : icon("folder"));
const coverOf = (r, size) => (r.folder ? folderCover(r, Math.max(96, size / 2)) : listCover(r, size));

function toggleFolder(r, where) {
  const on = !isOpen(r.key);
  setOpen(r.key, on);
  redraw();
  focusRow(where, r.key);
  const tray = on && $(`[data-lists="${where}"][data-tray="${r.key}"]`);
  if (tray) { replay(tray, "opening"); tray.scrollIntoView({ block: "nearest", behavior: reducedMotion() ? "auto" : "smooth" }); }
}

/** Ask for a folder's name; null when they changed their mind. */
async function folderName(title, name, confirmLabel) {
  const input = h("input", { type: "text", maxlength: "100", value: name, placeholder: tr("Road trips"), autocomplete: "off" });
  setTimeout(() => { input.focus(); input.select(); }, 80);
  return await ask({ title, details: h("label", { class: "field" }, h("span", { class: "field-label" }, "Name"), input), confirmLabel }) ? input.value.trim() || tr("New folder") : null;
}

const newId = () => `folder-${Math.random().toString(36).slice(2, 10).padEnd(4, "0")}`;
const without = (keys) => side.folders.map((f) => ({ ...f, lists: f.lists.filter((k) => !keys.includes(k)) }));
/** Folders that this emptied go, as on a phone's Home Screen; one that was empty before stays. */
const notEmptied = (folders) => folders.filter((f) => f.lists.length || !side.folders.find((x) => x.id === f.id)?.lists.length);

/** A new folder with ``keys`` in it, where ``at`` (one of them) stands. */
async function groupLists(keys, at = keys[0]) {
  const name = await folderName("New folder", "", "Make it");
  if (name === null) { redraw(); return; }
  const id = newId(), order = side.tree.map((r) => r.key), spot = order.indexOf(at);
  const next = spot < 0 ? [id, ...order] : order.flatMap((k) => (k === at ? [id, k] : [k]));
  setOpen(id, true);
  await saveLists(next.filter((k) => !keys.includes(k)), [...notEmptied(without(keys)), { id, name, lists: keys }]);
  toast(tr("Made “{name}”", { name }), "success");
}

function putInFolder(keys, id, before = null) {
  const folders = notEmptied(without(keys).map((f) => {
    if (f.id !== id) return f;
    const i = before ? f.lists.indexOf(before) : -1;
    return { ...f, lists: i < 0 ? [...f.lists, ...keys] : [...f.lists.slice(0, i), ...keys, ...f.lists.slice(i)] };
  }));
  return saveLists(side.tree.map((r) => r.key).filter((k) => !keys.includes(k)), folders);
}

/** Out of their folders: to just after the folder, or before or after ``at``. */
function takeOut(keys, at = side.rows.find((r) => r.key === keys[0])?.in, after = true) {
  const order = side.tree.map((r) => r.key), i = order.indexOf(at);
  order.splice(i < 0 ? order.length : i + (after ? 1 : 0), 0, ...keys);
  const folders = notEmptied(without(keys));
  return saveLists(order.filter((k) => !k.startsWith("folder-") || folders.some((f) => f.id === k)), folders);
}

async function removeFolder(r) {
  if (r.rows.length && !await ask({ title: tr("Take the folder “{name}” apart?", { name: r.name }), message: "Its playlists and mixes stay, where the folder was.", confirmLabel: "Take it apart" })) return;
  const order = side.tree.flatMap((x) => (x.key === r.key ? r.rows.map((y) => y.key) : [x.key]));
  saveLists(order, side.folders.filter((f) => f.id !== r.key));
}

/** "Put in a folder": the ones there are, or a new one. */
export function folderItem(keys, done = () => {}) {
  const row = (k) => side.rows.find((r) => r.key === k), now = new Set(keys.map((k) => row(k)?.in));
  return { icon: "folder", label: "Put in a folder", items: [
    ...side.tree.filter((r) => r.folder).map((r) => ({ icon: now.size === 1 && now.has(r.key) ? "check" : "folder", label: r.name, own: true, run: () => { putInFolder(keys, r.key); done(); } })),
    side.folders.length ? "-" : null,
    { icon: "plus", label: "New folder…", run: async () => { await groupLists(keys, row(keys[0])?.in || keys[0]); done(); } },
    [...now].some(Boolean) ? { icon: "upload", label: "Take out of the folder", run: () => { takeOut(keys.filter((k) => row(k)?.in)); done(); } } : null,
  ].filter(Boolean) };
}

/** "Export": these lists (none: every playlist), as a list to read, a spreadsheet, or playlist files. */
export function exportItem(keys, label = "Export") {
  const get = (format, done) => () => saveDownload(`/api/yours/lists/export?format=${format}&keys=${keys.map(encodeURIComponent).join(",")}`, null,
    { fallback: `playlists.${format}`, failed: "Couldn't export it ({status}).", done });
  return { icon: "download", label, items: [
    { icon: "rows", label: "A list to read (.txt)", run: get("txt", "Saved the list") },
    { icon: "chart", label: "A spreadsheet (.csv)", run: get("csv", "Saved the spreadsheet") },
    { icon: "note", label: "For other players (.m3u8)", run: get("m3u", "Saved for other players") }] };
}

function homeRow(r, grid) {
  const tick = side.picked ? h("span", { class: "side-tick", "aria-hidden": "true" }, side.picked.has(r.key) ? icon("check") : null) : null;
  return listLink(r, grid ? "folder yours-pl" : "yours-row yours-pl-row", grid
    ? [h("span", { class: "folder-cover" }, coverOf(r, TILE), tick),
      h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto" }, r.name), h("span", { class: "folder-meta" }, r.sub, chevronOf(r)))]
    : [h("span", { class: "yours-thumb" }, coverOf(r, 120)),
      h("span", { class: "yours-row-text" }, h("span", { class: "yours-row-name", dir: "auto" }, r.name), h("span", { class: "yours-row-meta" }, r.sub)), tick, chevronOf(r)],
    r.path ? { "data-path": r.path } : {});
}
const chevronOf = (r) => (r.folder ? h("span", { class: "pl-chevron", "aria-hidden": "true" }, icon("chevron")) : null);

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
  { icon: "folder", label: "New folder", run: () => groupLists([]) },
  side.rows.some((r) => r.list) ? exportItem([], "Export playlists") : null,
].filter(Boolean);

function rowOf(r) {
  return listLink(r, "side-list", [
    h("span", { class: "side-cover" }, coverOf(r, 96)),
    h("span", { class: "side-list-text" }, h("b", { dir: "auto", translate: r.mix ? null : "no" }, r.name), h("i", { dir: r.mix?.subject ? "auto" : null }, r.sub)),
    side.picked ? h("span", { class: "side-tick", "aria-hidden": "true" }, side.picked.has(r.key) ? icon("check") : null) : null, chevronOf(r)],
  { title: r.mix?.subject || r.name, "aria-current": r.path && state.path === r.path ? "page" : null });
}

/** The row of ``key`` in the same place (the sidebar or Home) as ``where``, after a redraw. */
const focusRow = (where, key) => $(`[data-lists="${where}"] [data-list="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });

/** One list as a link: opens it, or picks it while selecting; dragged, it moves. A folder is a button that opens downward. */
function listLink(r, cls, inside, attrs = {}) {
  const on = !!side.picked?.has(r.key), folder = !!r.folder;
  const row = h(folder ? "button" : "a", { class: `${cls}${on ? " picked" : ""}${folder ? ` pl-folder${isOpen(r.key) ? " open" : ""}` : ""}`,
    ...folder ? { type: "button", "aria-expanded": String(isOpen(r.key)) } : { href: hashFor(r.path) }, draggable: "false", "data-list": r.key, ...attrs,
    "aria-label": side.picked && !folder ? tr(on ? "{name}, selected" : "{name}, not selected", { name: r.name }) : null,
    onclick: (e) => {
      if (Date.now() - side.moved < 300) { e.preventDefault(); e.stopPropagation(); return; } // that was the end of a drag
      if (folder) { e.stopPropagation(); toggleFolder(r, row.parentElement.dataset.lists); return; }
      if (!side.picked) return;
      e.preventDefault(); e.stopPropagation();
      const where = row.parentElement.dataset.lists;
      if (on) side.picked.delete(r.key); else side.picked.add(r.key);
      if (!side.picked.size) side.picked = null; // the last one let go: back to opening them
      redraw();
      focusRow(where, r.key);
    },
    onpointerdown: (e) => startDrag(e, row),
    onkeydown: (e) => { // Alt and an arrow moves it, as dragging does
      const step = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[e.key];
      if (!e.altKey || !step || side.picked) return;
      e.preventDefault();
      const box = row.parentElement, from = rowsIn(box).indexOf(row);
      moveTo(box, from, from + step);
      focusRow(box.dataset.lists, r.key);
    } }, inside);
  // The row moves, not a copy of its picture; and a held finger drags it instead of scrolling the page.
  for (const img of row.querySelectorAll("img")) img.draggable = false;
  row.addEventListener("touchmove", (e) => { if (side.dragging) e.preventDefault(); }, { passive: false });
  return row;
}

// ---- Your own order: drag a row (on a phone: hold it, then move) ---------------------------------------------

const saveOrder = (order) => saveLists(order, side.folders);

/** The order, and the folders. Lists that aren't on screen (a mix that isn't there today) keep their place at the end. */
async function saveLists(shown, folders) {
  const inside = new Set(folders.flatMap((f) => f.lists)), there = new Set(folders.map((f) => f.id));
  const order = shown.length ? [...new Set([...shown, ...side.order])].filter((k) => !inside.has(k) && (!k.startsWith("folder-") || there.has(k))) : [];
  Object.assign(side, { order, folders });
  if (yours.summary?.lists) Object.assign(yours.summary.lists, { order, folders });
  redraw();
  try { await api("PUT", "/api/yours/lists", { order, folders }); } catch (err) { toast(err.message, "error"); }
}

const rowsIn = (box) => [...box.children].filter((el) => el.dataset.list);

/** Move a row of ``box`` to another place in it. Home shows only the playlists: they change places among
 *  themselves, and the mixes between them stay where they are. */
function moveTo(box, from, to) {
  const shown = rowsIn(box).map((el) => el.dataset.list);
  if (from < 0 || to < 0 || to >= shown.length || from === to) return;
  const here = new Set(shown);
  shown.splice(to, 0, ...shown.splice(from, 1));
  const tray = box.dataset.tray, keys = side.tree.map((r) => (!tray && here.has(r.key) ? shown.shift() : r.key));
  if (sortNow() !== "mine") { write(SORT_KEY, null); toast("Sorted your own way now"); } // starting from what was on screen
  if (tray) saveLists(keys, side.folders.map((f) => (f.id === tray ? { ...f, lists: [...shown, ...f.lists.filter((k) => !shown.includes(k))] } : f)));
  else saveOrder(keys);
}

const HOLD_OVER = 240; // ms over another one until letting go puts them together

/** Dragged between others, a row takes that place. Held over another one for a moment, the two go in a folder
 *  (or it goes in that folder). Dragged off an open folder's tray, it comes out. */
function startDrag(e, row) {
  const box = row.parentElement, rows = rowsIn(box), from = rows.indexOf(row), touch = e.pointerType !== "mouse";
  const tray = box.dataset.tray, home = box.dataset.lists === "home", isFolder = row.classList.contains("pl-folder");
  if (e.button !== 0 || side.picked || side.dragging || (rows.length < 2 && !tray)) return;
  const outer = tray ? box.parentElement : box, targets = tray ? rowsIn(outer) : rows;
  const scroller = home ? els.browser : outer;
  const x0 = e.clientX, y0 = e.clientY, id = e.pointerId;
  let x = x0, y = y0, to = from, frame = 0, rects = null, around = null, area = null, scroll0 = 0, deepest = 0, jump = [0, 0];
  let over = null, onto = null, hold = 0, out = null; // the row under it, that one once held, and where it would go outside its tray
  const mid = (b) => [b.left + b.width / 2, b.top + b.height / 2];
  const mark = (el, cls) => { for (const t of targets) for (const c of ["drop-into", "drop-before", "drop-after"]) t.classList.toggle(c, t === el && c === cls); };
  const hover = (el) => {
    if (el === over) return;
    clearTimeout(hold); over = el; onto = null;
    if (el) hold = setTimeout(() => { onto = el; update(); }, HOLD_OVER);
  };
  const update = () => {
    const dx = (home ? x - x0 : 0) + jump[0], dy = y - y0 + scroller.scrollTop - scroll0 + jump[1];
    row.style.setProperty("transform", `translate(${dx}px, ${dy}px)`);
    const [sx, sy] = mid(rects[from]), cx = sx + dx, cy = sy + dy;
    const nearest = (list) => list.reduce((best, b, i) => { const [bx, by] = mid(b), [tx, ty] = mid(list[best]);
      return Math.hypot(bx - cx, by - cy) < Math.hypot(tx - cx, ty - cy) ? i : best; }, 0);
    const across = rects[from].width < (home ? els.browser.clientWidth * 0.7 : 0); // covers side by side, not rows
    const first = (b) => (across ? cx < mid(b)[0] : cy < mid(b)[1]);
    const outside = tray && (cy < area.top - 8 || cy > area.bottom + 8);
    const near = nearest(tray ? around : rects), b = (tray ? around : rects)[near], el = targets[near], [bx, by] = mid(b);
    const on = !isFolder && el !== row && (!tray || (outside && el.dataset.list !== tray)) && Math.abs(cy - by) < b.height * 0.3 && (!across || Math.abs(cx - bx) < b.width * 0.3);
    hover(on ? el : null);
    out = outside ? { key: el.dataset.list, after: !first(b) || el.dataset.list === tray } : null;
    row.classList.toggle("going-in", !!onto); // smaller, so what it goes into shows
    mark(onto || (out ? el : null), onto ? "drop-into" : out?.after ? "drop-after" : "drop-before");
    if (outside) to = from;
    else {
      const i = tray ? nearest(rects) : near;
      // Over the middle of another one it stays where it is, to be dropped on; past it, it makes room.
      to = isFolder || tray || i === from ? i : on ? (i > from ? i - 1 : i + 1) : i > from ? (first(rects[i]) ? i - 1 : i) : first(rects[i]) ? i : i + 1;
    }
    rows.forEach((r, i) => {
      if (i === from) return;
      const at = i > from && i <= to ? i - 1 : i >= to && i < from ? i + 1 : i; // the others make room
      r.style.setProperty("transform", at === i ? "" : `translate(${rects[at].left - rects[i].left}px, ${rects[at].top - rects[i].top}px)`);
    });
  };
  const edge = () => { // near the top or bottom: scroll
    const b = scroller.getBoundingClientRect(), zone = home ? 90 : 14;
    const top = Math.max(b.top, 0) + zone, bottom = Math.min(b.bottom, window.innerHeight) - zone;
    const v = y < top ? -(top - y) / 5 : y > bottom ? (y - bottom) / 5 : 0;
    if (v) { scroller.scrollTop = Math.min(scroller.scrollTop + v, deepest); update(); } // the row itself, dragged past the end, makes no more room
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
      const was = row.getBoundingClientRect();
      row.classList.add("dragging");
      box.classList.add("drag-active"); // open folders fold away meanwhile (CSS): the row stays under the pointer
      rects = rows.map((el) => el.getBoundingClientRect());
      around = tray ? targets.map((el) => el.getBoundingClientRect()) : null;
      area = tray ? box.getBoundingClientRect() : null;
      jump = [was.left - rects[from].left, was.top - rects[from].top];
      scroll0 = scroller.scrollTop;
      deepest = scroller.scrollHeight - scroller.clientHeight;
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
    clearTimeout(hold);
    side.dragging = false;
    side.moved = Date.now();
    if (!home) side.scroll = outer.scrollTop;
    for (const el of rows) el.style.removeProperty("transform");
    mark(null, "");
    row.classList.remove("dragging", "going-in");
    box.classList.remove("drag-active");
    const key = row.dataset.list, dropped = ev?.type === "pointerup";
    if (dropped && onto) { redraw(); dropOnto(key, onto.dataset.list); }
    else if (dropped && out) takeOut([key], out.key, out.after);
    else if (dropped && over && !tray) moveTo(box, from, rows.indexOf(over)); // let go over its middle, without waiting: its place
    else if (dropped && to !== from) moveTo(box, from, to);
    else redraw();
  };
  const esc = (ev) => { if (ev.key === "Escape" && side.dragging) { ev.preventDefault(); ev.stopPropagation(); end(null); } };
  document.addEventListener("pointermove", move);
  document.addEventListener("pointerup", end);
  document.addEventListener("pointercancel", end);
  document.addEventListener("keydown", esc, true);
}

function dropOnto(key, target) {
  const folder = side.folders.find((f) => f.id === target);
  if (!folder) { groupLists([target, key], target); return; }
  putInFolder([key], target);
  toast(tr("Put in “{name}”", { name: folder.name }), "success");
}

// ---- Several at once ---------------------------------------------------------------------------------------

function pick(key) { side.picked = new Set(key ? [key] : []); redraw(); }
function unpick() { side.picked = null; redraw(); }
const pickedRows = () => side.rows.filter((r) => side.picked?.has(r.key));

/** What's chosen, on the pill at the bottom (js/multiselect.js). */
function tellPill() {
  const n = side.picked?.size;
  showPill("side", n ? { count: n, clear: unpick, more: () => pickedItems().slice(6),
    actions: [["play", "Play", () => playLists(pickedRows()), { main: true }], ["shuffle", "Shuffle", () => playLists(pickedRows(), true), { wide: true }],
      ["next", "Play next", () => queueLists(pickedRows(), true), { wide: true }], ["queue", "Add to queue", () => queueLists(pickedRows())],
      ["folder", "Put in a folder", (at) => openToolsMenu(at, folderItem(pickedRows().map((r) => r.key), unpick).items || [folderItem(pickedRows().map((r) => r.key), unpick)])]] } : null);
}

/** Ctrl-click (or Select) on a list: a function that chooses it, or null. A folder stands for the lists in it. */
export function sidePick(el) {
  const row = el.closest?.("[data-lists] [data-list]"), r = row && rowFor(row.dataset.list);
  if (!r) return null;
  return (range) => {
    side.picked ||= new Set();
    const where = row.closest("[data-lists]").dataset.lists, keys = r.folder ? r.rows.map((x) => x.key) : [r.key];
    const order = side.rows.map((x) => x.key), from = order.indexOf(side.lastPick), to = order.indexOf(r.key);
    if (range && from >= 0 && to >= 0) for (const k of order.slice(Math.min(from, to), Math.max(from, to) + 1)) side.picked.add(k);
    else {
      const all = keys.every((k) => side.picked.has(k));
      for (const k of keys) if (all) side.picked.delete(k); else side.picked.add(k);
    }
    side.lastPick = r.key;
    if (r.folder && keys.length) setOpen(r.key, true);
    redraw();
    focusRow(where, r.key);
  };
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
    rows.length ? folderItem(rows.map((r) => r.key), unpick) : null,
    rows.length ? exportItem(rows.map((r) => r.key)) : null,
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
  unpick();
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
}

// ---- The menus ---------------------------------------------------------------------------------------------

/** What a right-click (or a long press) on a list or a place opens; files.js asks. Null: nothing of ours. */
export function sideTarget(el) {
  if (!el.closest) return null;
  const at = el.closest("[data-list]");
  if (at) {
    const r = rowFor(at.dataset.list);
    if (!r) return null;
    if (r.folder) return { player: true, items: () => folderItems(r, at) };
    if (side.picked?.has(r.key)) return { player: true, items: pickedItems };
    return { player: true, items: () => listItems(r, at) };
  }
  const part = el.closest("[data-part] :is(.yours-sec-head, .yours-pl-head) h2")?.closest("[data-part]").dataset.part;
  if (el.closest(".side-head-row, .yours-pl-head h2")) return side.picked ? null : { player: true, items: () => [...headItems(), ...part ? ["-", ...partItems(part)] : []] };
  const place = quickActions() ? el.closest("[data-place]")?.dataset.place : null;
  const items = place && PLACE_ITEMS[place]?.().filter(Boolean);
  const arrange = part ? partItems(part) : items && el.closest(".side-nav") && SIDE_PLACES.some(([id]) => id === place) ? placeItems(place) : [];
  const all = items?.length && arrange.length ? [...items, "-", ...arrange] : items?.length ? items : arrange;
  return all.length ? { player: true, items: () => all } : null;
}

// ---- Arranging Home and the sidebar from where you see them (all of it is in Settings → What you see too) ----

/** Hide a part or a place, and say how to get it back. */
function hide(what, name) {
  setShows(what, false);
  toast(tr("{name} is hidden. Settings → What you see brings it back.", { name: tr(name) }), "success", { label: "Undo", run: () => setShows(what, true) });
}

function partItems(id) {
  const shown = [...document.querySelectorAll("#folders > [data-part]")].map((x) => x.dataset.part), at = shown.indexOf(id);
  const beside = (other, after) => {
    const order = homeOrder().filter((x) => x !== id);
    order.splice(order.indexOf(other) + (after ? 1 : 0), 0, id);
    setHomeOrder(order);
  };
  return [
    at > 0 ? { icon: "up", label: "Move up", run: () => beside(shown[at - 1], false) } : null,
    at >= 0 && at < shown.length - 1 ? { icon: "down", label: "Move down", run: () => beside(shown[at + 1], true) } : null,
    { icon: "eyeoff", label: "Hide from Home", run: () => hide(`home:${id}`, HOME_PARTS.find(([x]) => x === id)[1]) },
    { icon: "eye", label: "Arrange Home…", run: () => openSettings("shown", "set-shown-home") },
  ].filter(Boolean);
}
const placeItems = (id) => [{ icon: "eyeoff", label: "Hide from the sidebar", run: () => hide(`side:${id}`, SIDE_PLACES.find(([x]) => x === id)[1]) },
  { icon: "eye", label: "Choose places…", run: () => openSettings("shown", "set-shown-side") }];

/** The places that can go. Home, Library and Settings always stay. */
export const SIDE_PLACES = [["albums", "Albums"], ["artists", "Artists"], ["songs", "Songs"], ["genres", "Genres"], ["starred", "Favourites"], ["stats", "Stats"],
  ["inbox", "Inbox"], ["activity", "Activity"]];

/** Make sure the list ``key`` is known here, for its menu on its own page (on a phone nothing may have drawn the lists yet). */
export async function readyLists(key) {
  if (side.rows.some((r) => r.key === key)) return;
  try { feed(await api("GET", "/api/yours")); } catch { /* the menu goes without folders */ }
}
export const listKnown = (key) => side.rows.some((r) => r.key === key);

/** A list by its key: one of the rows, or a mix that's only on Home's shelves. */
function rowFor(key) {
  if (!side.rows.length && yours.summary) feed(yours.summary);
  const f = side.tree.find((r) => r.key === key && r.folder);
  if (f) return f;
  const m = side.rows.some((r) => r.key === key) ? null : (state.folder?.yours?.mixes || yours.summary?.mixes || []).find((x) => x.id === key);
  return m ? { key, mix: m, name: tr(m.name), path: yoursKey("mix", m.id) } : side.rows.find((r) => r.key === key);
}

function folderItems(r, at) {
  const box = at.closest("[data-lists]"), where = box.dataset.lists, keys = r.rows.map((x) => x.key);
  return [
    ...keys.length ? [
      { icon: "play", label: "Play now", run: () => playLists(r.rows) },
      { icon: "shuffle", label: "Play shuffled", run: () => playLists(r.rows, true) },
      { icon: "next", label: "Play next", run: () => queueLists(r.rows, true) },
      { icon: "queue", label: "Add to queue", run: () => queueLists(r.rows) }, "-"] : [],
    { icon: "folder", label: isOpen(r.key) ? "Close the folder" : "Open the folder", run: () => toggleFolder(r, where) },
    { icon: "rename", label: "Rename", run: async () => {
      const name = await folderName("Rename folder", r.name, "Rename");
      if (name) saveLists(side.tree.map((x) => x.key), side.folders.map((f) => (f.id === r.key ? { ...f, name } : f)));
    } },
    keys.length ? exportItem([r.key]) : null,
    keys.length ? { icon: "select", label: "Select what's in it", run: () => { setOpen(r.key, true); side.picked = new Set(keys); redraw(); } } : null,
    rowsIn(box)[0] !== at ? { icon: "upload", label: "Move to the top", run: () => moveTo(box, rowsIn(box).findIndex((x) => x.dataset.list === r.key), 0) } : null,
    "-",
    { icon: "undo", label: keys.length ? "Take the folder apart" : "Remove the folder", run: () => removeFolder(r) },
  ].filter(Boolean);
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
    folderItem([r.key]),
    exportItem([r.key]),
    { icon: "people", label: "Sharing…", run: () => openSharing(r.key, m ? m.name : r.name, { mix: !!m }) },
    "-",
    box ? { icon: "select", label: "Select", run: () => pick(r.key) } : null,
    box && rowsIn(box)[0] !== at ? { icon: "upload", label: "Move to the top", run: () => moveTo(box, rowsIn(box).findIndex((x) => x.dataset.list === r.key), 0) } : null,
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
  settings: () => [section("general", "gear", "General"), section("shown", "eye", "What you see"), section("listening", "autoplay", "Listening"),
    isListener() ? null : section("library", "folder", "Library"), isListener() ? null : section("connections", "spark", "Connections"), section("about", "info", "About")],
};
