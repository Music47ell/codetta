// Several at once, anywhere: Ctrl-click (⌘-click on a Mac) a cover, a song, an artist, a genre, a playlist or a
// song in Up next, and a pill at the bottom says what you can do with them. Shift-click takes everything in between.
// On a phone it starts with Select in the menu of a long press. While something is chosen, a plain click adds the next.
// The songs in a table have boxes of their own (browse.js), the sidebar's lists and Up next remember their own choice
// (sidemenu.js, player.js); this module has the covers and rows, and the one pill for all but the table.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { YOURS, folderCache, pathFromHash, renderSelectionBar, toggleSelect, updateRowStates } from "./browse.js";
import { longPressed, moveOrDelete, yoursTrack } from "./files.js";
import { markSongs } from "./hearts.js";
import { openFillTag } from "./filltag.js";
import { playAll, queuePick, queueTracks } from "./player.js";
import { openQuality } from "./quality.js";
import { testAudio } from "./damage.js";
import { sidePick } from "./sidemenu.js";
import { els, isListener, plural, state, toast } from "./state.js";
import { t as tr } from "./i18n.js";
import { downloadSelection, isPhone, openActions, openReplace, openToolsMenu, setSelectMode } from "./tools.js";
import { favouritesChanged, fetchYours, openAddTo } from "./yours.js";

// ---- The pill --------------------------------------------------------------------------------------------

let shown = null; // { id, count, clear, actions, more }: who has the pill now

/** Show what's chosen in one place ("cards", "side" or "queue"), or (``spec`` null) that nothing is any more.
 *  ``actions``: [icon, label, run(button), { main, wide }]; ``more``: the rest, as a menu's items. */
export function showPill(id, spec) {
  if (!spec) {
    if (shown?.id !== id) return;
    shown = null;
    $("#pick-bar")?.remove();
    return;
  }
  const other = shown && shown.id !== id ? shown : null;
  shown = { id, ...spec };
  other?.clear(); // one choice at a time: this one takes over
  if (state.selected.size) clearTable();
  els.selBar.hidden = true; // one still sliding away as well: never two on top of each other
  draw();
}

function clearTable() {
  state.selected.clear();
  updateRowStates();
  renderSelectionBar();
}

/** Songs ticked in a table: whatever was chosen elsewhere is let go. */
export function tableChosen() { shown?.clear(); }

function draw() {
  const { count, actions, more, clear } = shown;
  let bar = $("#pick-bar");
  const button = ([ico, label, run, { main = false, wide = false } = {}]) => h("button", { type: "button", title: label, "aria-label": label,
    class: `btn${main ? " primary" : ""}${wide ? " wide-only" : ""}`, onclick: (e) => run(e.currentTarget) }, icon(ico), main ? h("span", { class: "lbl" }, label) : null);
  const kids = [h("span", { class: "pick-count", role: "status" }, tr("{n} selected", { n: count })),
    h("div", { class: "selection-actions" }, actions.map(button),
      button(["more", "More", (at) => openToolsMenu(at, [
        // What a phone's pill has no room for comes first in the menu.
        ...isPhone() ? actions.filter(([, , , o]) => o?.wide).map(([ico, label, run]) => ({ icon: ico, label, run: () => run(at) })) : [], ...more()])]),
      button(["close", "Clear", clear]))];
  if (bar) { setKids(bar, ...kids); return; }
  bar = h("div", { class: "selection-bar pick-bar", id: "pick-bar", role: "toolbar", "aria-label": "What to do with what you selected" }, kids);
  $("#selection-bar").after(bar);
}

// ---- Covers and rows --------------------------------------------------------------------------------------

const picks = { items: new Map(), last: null, page: null };
const CARD = ".yours-song[data-path], a.yours-card[href], a.yours-row[href], a.folder[data-path][href]";
const KINDS = /^(album|artist|genre|family|playlist|mix|shared):/;

/** The cover or row at ``el``, and what it stands for; null for anything that can't be chosen. */
function cardAt(el) {
  const card = el.closest?.(CARD);
  if (!card || !(els.folders.contains(card) || els.tracks.contains(card) || els.folderHead.contains(card)) || card.closest("[data-lists]")) return null;
  if (card.matches(".yours-song")) {
    const t = yoursTrack(card.dataset.path);
    return t && !t.error ? { card, key: `song:${t.path}`, kind: "song", track: t } : null;
  }
  const path = pathFromHash(card.getAttribute("href"));
  if (!path) return null;
  const kind = path.startsWith(YOURS) ? path.slice(YOURS.length).match(KINDS)?.[1] : /^[:?#]/.test(path) ? null : "folder";
  return kind ? { card, key: path, kind, path, folder: card.dataset.path || "", name: card.title || card.querySelector(".yours-row-name, .folder-name")?.textContent || "" } : null;
}

const keyOf = (card) => (card.matches(".yours-song") ? `song:${card.dataset.path}` : pathFromHash(card.getAttribute("href") || ""));

/** Ring the chosen ones; the page redraws its shelves now and then, so this runs again when it does. */
function paint() {
  for (const card of document.querySelectorAll(`:is(${CARD}):not([data-lists] *)`)) card.classList.toggle("is-picked", picks.items.has(keyOf(card)));
}
const redrawn = new MutationObserver(() => { if (state.path !== picks.page) clearCards(); else paint(); });

function clearCards() {
  picks.items.clear();
  picks.last = null;
  redrawn.disconnect();
  document.documentElement.classList.remove("picking-cards");
  paint();
  showPill("cards", null);
}

function changedCards() {
  if (!picks.items.size) { clearCards(); return; }
  if (picks.page !== state.path || picks.items.size === 1) {
    picks.page = state.path;
    for (const box of [els.folders, els.tracks, els.folderHead]) redrawn.observe(box, { childList: true, subtree: true });
  }
  document.documentElement.classList.add("picking-cards"); // a plain click adds the next one: the pointer says so
  paint();
  showPill("cards", { count: picks.items.size, clear: clearCards, actions: cardActions(), more: moreForCards });
}

const take = ({ card: _, ...item }) => { picks.items.set(item.key, item); };

function pickCard(item, range = false) {
  if (range && picks.last) {
    // Everything between the last one and this one, on the same shelf.
    const shelf = [...item.card.parentElement.children].map(cardAt).filter(Boolean);
    const [a, b] = [shelf.findIndex((x) => x.key === picks.last), shelf.findIndex((x) => x.key === item.key)].sort((x, y) => x - y);
    (a < 0 ? [item] : shelf.slice(a, b + 1)).forEach(take);
  } else if (picks.items.has(item.key)) picks.items.delete(item.key);
  else take(item);
  picks.last = item.key;
  changedCards();
}

// ---- What they hold ----------------------------------------------------------------------------------------

/** The songs of an album, an artist, a list… as its page would show them; a folder's with the folders inside it. */
async function songsIn(path, deep = 3) {
  const f = folderCache.get(path) || (path.startsWith(YOURS) ? await fetchYours(path) : await api("GET", `/api/browse?path=${encodeURIComponent(path)}`));
  if (path.startsWith(YOURS)) return f.yours?.artist?.all || f.tracks;
  const inside = deep ? await inTurn(f.folders || [], (d) => songsIn(d.path, deep - 1)) : [];
  return [...f.tracks, ...inside.flat()];
}

/** A few at a time, answers in order: forty albums aren't forty questions at once. */
async function inTurn(list, run) {
  const out = [];
  for (let i = 0; i < list.length; i += 4) out.push(...await Promise.all(list.slice(i, i + 4).map(run)));
  return out;
}

/** Every chosen song once, in the order they were chosen; nothing (and said so) when there are none. */
const withSongs = (run) => async (at) => {
  try {
    const all = await inTurn([...picks.items.values()], async (p) => (p.track ? [p.track] : songsIn(p.path)));
    const songs = [...new Map(all.flat().filter((t) => !t.error).map((t) => [t.path, t])).values()];
    if (songs.length) await run(songs, at); else toast("There are no songs in it yet.");
  } catch (err) { toast(err.message, "error"); }
};

const canHeart = (p) => p.kind === "song" || (p.kind === "album" && p.folder) || p.kind === "artist";

async function heartThem(on) {
  const items = [...picks.items.values()], songs = items.filter((p) => p.track).map((p) => p.track.path);
  try {
    let last = null;
    if (songs.length) { last = await api("POST", "/api/yours/star", { paths: songs, on }); markSongs(songs, on); }
    for (const p of items.filter((x) => !x.track)) {
      last = await api("POST", "/api/yours/favourite", p.kind === "artist" ? { kind: "artist", name: p.name, on } : { kind: "album", folder: p.folder, on });
    }
    clearCards();
    favouritesChanged(last);
    toast(on ? "Added to favourites" : "Removed from favourites", "success");
  } catch (err) { toast(err.message, "error"); }
}

function cardActions() {
  const items = [...picks.items.values()], off = state.folder?.yours?.view === "starred";
  return [
    ["play", "Play", withSongs((s) => playAll(s)), { main: true }],
    ["shuffle", "Shuffle", withSongs((s) => playAll(s, true)), { wide: true }],
    ["next", "Play next", withSongs((s) => queueTracks(s, true)), { wide: true }],
    ["queue", "Add to queue", withSongs((s) => queueTracks(s))],
    items.every(canHeart) ? ["heart", off ? "Remove from favourites" : "Add to favourites", () => heartThem(!off), { wide: true }] : null,
    ["plus", "Add to…", withSongs((s, at) => openAddTo(at, s.map((t) => t.path)))],
  ].filter(Boolean);
}

function moreForCards() {
  const items = [...picks.items.values()], folders = items.every((p) => p.kind === "folder");
  const label = () => (folders ? plural(items.length, "folder") : plural(items.length, "item"));
  const paths = (run) => withSongs((s) => run(s.map((t) => t.path), plural(s.length, "song")));
  return [
    { icon: "selectall", label: "Select all", run: selectShelf },
    ...isListener() ? [] : [
      { icon: "download", label: "Download as .zip", run: paths((p) => downloadSelection(p)) },
      "-",
      { icon: "tag", label: "Fill a tag", run: paths((p, name) => openFillTag({ paths: p }, name)) },
      { icon: "replace", label: "Find & replace", run: paths((p, name) => openReplace({ paths: p }, name)) },
      { icon: "wand", label: "Actions…", run: paths((p, name) => openActions({ paths: p }, name)) },
      { icon: "chart", label: "Check quality", run: paths((p) => openQuality({ paths: p })) },
      { icon: "pulse", label: "Test audio", run: paths((p) => testAudio({ paths: p })) },
      ...folders ? ["-",
        { icon: "move", label: "Move to…", run: () => moveOrDelete("move", items.map((p) => p.path), label()) },
        { icon: "trash", label: "Delete…", danger: true, run: () => moveOrDelete("delete", items.map((p) => p.path), label()) }] : [],
    ],
  ];
}

/** The rest of the shelf the last one was on. */
function selectShelf() {
  const last = [...document.querySelectorAll(".is-picked")].find((c) => keyOf(c) === picks.last) || document.querySelector(".is-picked");
  if (!last) return;
  [...last.parentElement.children].map(cardAt).filter(Boolean).forEach(take);
  changedCards();
}

// ---- Clicks -------------------------------------------------------------------------------------------------

/** What Ctrl-click, or Select in a menu, chooses at ``el``: a function that does it, or null. */
function chooser(el) {
  const row = el.closest?.(".track-row:not(.head)");
  if (row?.dataset.path) return (range) => { tableChosen(); toggleSelect(row.dataset.path, range || !state.selected.has(row.dataset.path), range); };
  return sidePick(el) || queuePick(el) || ((item) => (item ? (range) => pickCard(item, range) : null))(cardAt(el));
}

/** A menu with Select in it, for whatever can be chosen (it's how a phone starts). */
export function withSelect(target, el) {
  const card = cardAt(el);
  if (card && picks.items.has(card.key)) return { player: true, items: moreMenu };
  const pick = target && chooser(el);
  if (!pick) return target;
  return { ...target, items: (at) => {
    const items = target.items(at).filter(Boolean);
    if (items.some((x) => x.label === "Select" || x.items?.some((y) => y?.label === "Select"))) return items;
    const select = { icon: "select", label: "Select", run: () => { if (isPhone() && el.closest(".track-row")) setSelectMode(true); pick(false); } };
    if (items.at(-1)?.label === "More" && items.at(-1).items) return [...items.slice(0, -1), { ...items.at(-1), items: [select, ...items.at(-1).items] }];
    let end = items.lastIndexOf("-");
    if (end < 0) end = items.length;
    return [...items.slice(0, end), select, ...items.slice(end)];
  } };
}

/** The pill's own actions, for a right-click on something chosen. */
const moreMenu = () => [...cardActions().map(([ico, label, run]) => ({ icon: ico, label, run: () => run($("#pick-bar .btn:nth-last-child(2)")) })), "-", ...moreForCards()];

export function setupMultiSelect() {
  document.addEventListener("click", (e) => {
    if (e.button !== 0 || e.altKey || longPressed() || !e.target.closest) return;
    const mod = e.ctrlKey || e.metaKey, card = picks.items.size ? cardAt(e.target) : null;
    if (e.target.closest(".track-row .check-cell")) return; // its own box
    // Shift alone carries on from what's chosen; with nothing chosen it stays the browser's (a new window).
    const range = e.shiftKey && !!(card || (state.selected.size && e.target.closest(".track-row")));
    if (!mod && !range && !card) return;
    const pick = card ? (r) => pickCard(card, r) : chooser(e.target);
    if (!pick) return;
    e.preventDefault();
    e.stopPropagation();
    pick(e.shiftKey);
  }, true);
  // Shift-click would mark the text in between as well.
  document.addEventListener("mousedown", (e) => {
    if (e.shiftKey && (picks.items.size || state.selected.size) && e.target.closest?.(`${CARD}, .track-row`)) e.preventDefault();
  });
  document.addEventListener("codetta:navigated", () => { if (picks.items.size && state.path !== picks.page) clearCards(); });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented || state.editor || document.querySelector("dialog[open], .tools-menu") || e.target.closest?.("input:not([type=checkbox]), textarea")) return;
    if (shown) shown.clear(); else if (state.selected.size) clearTable();
  });
}
