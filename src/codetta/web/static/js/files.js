// The context menu, importing music, Recently deleted and Report a problem.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { keepItem, keepItems } from "./onphone.js";
import { hideItem } from "./hidden.js";
import { fact, flatRow } from "./flatrow.js";
import { $, ask, closeDialog, floatMenu, h, icon, replay, setKids } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { channelsLabel, els, first, fmtBytes, fmtDuration, isListener, isSpecialPath, plural, state, toast } from "./state.js";
import { YOURS, folderCache, isSearch, loadFolder, navigate, renderSelectionBar, toggleSelect, trackByPath } from "./browse.js";
import { findOnSlskd, setBang } from "./search.js";
import { downloadFile, downloadSelection, downloadZip, fillMenu, folderCovers, isLibraryRoot, isPhone, makeFolder, openActions, setSelectMode } from "./tools.js";
import { closeEditor, confirmDiscard } from "./editor.js";
import { refreshActivity } from "./activity.js";
import { openMusicBrainzFor } from "./musicbrainz.js";
import { openReplayGain, replayGainReady } from "./replaygain.js";
import { openFromNames } from "./fromnames.js";
import { openTracklist } from "./tracklist.js";
import { openCoverExport } from "./coverexport.js";
import { loadInbox, skReady } from "./inbox.js";
import { appStarted, copyText, showAuth } from "./account.js";
import { copySelected, pasteSelected } from "./selection.js";
import { openEditor } from "./editor.js";
import { playAll, playNow, playingSong, queueDrop, queueJump, queueSelecting, queueSong, queueToNext, queueTracks } from "./player.js";
import { loadQuiet, openAddTo, openCredits, scrobbleItem } from "./yours.js";
import { leaveSearchBox, suggestCell } from "./suggest.js";
import { songStars } from "./ratings.js";
import { shows } from "./shown.js";
import { heartSong, songHearted } from "./hearts.js";
import { replaceFile } from "./replacefile.js";
import { openQuality } from "./quality.js";
import { testAudio } from "./damage.js";
import { visitArtist } from "./artists.js";
import { sideTarget } from "./sidemenu.js";
import { withSelect } from "./multiselect.js";
import { playlistSongItems, selectedSongItems } from "./playlistsongs.js";
import { canFindLyrics, findLyricsFor } from "./findlyrics.js";
import { openTapTime } from "./taptime.js";

// ---- Context menu: right-click on a computer, a long press on a phone ---------------------------------
//
// Two menus. In Home it's a player's: play, queue, favourites, and only Edit tags and Open in Library for the files.
// In the Library it's everything: play, tags, files, and the rarer tools a page further in (see fillMenu). What you'd
// use most is at the top, Delete at the very bottom. Moves and deletes go through the same safe mover as Organize
// (nothing overwritten, one undo); Delete sends things to "Recently deleted" for 30 days.

const ctx = { menu: null, button: null, held: null, off: null, openedAt: 0, at: null, press: null, suppressClick: false };
const LONG_PRESS_MS = 500;
// Firefox on Android can send one more press where the finger lifts after a long press: that is
// the press that opened the menu, not a new one.
const echo = (e) => !!ctx.at && Date.now() - ctx.openedAt < 800 && Math.hypot(e.clientX - ctx.at.x, e.clientY - ctx.at.y) < 24;

export function closeContextMenu() {
  ctx.off?.(); // its listeners go with it: a stale one would close the next menu under your finger
  ctx.off = null;
  ctx.menu?.remove();
  ctx.menu = ctx.button = null;
  ctx.held?.classList.remove("menu-open");
  ctx.held = null;
}

// What a menu's first row of buttons is made of, and the word under each.
const TILES = { play: "Play", shuffle: "Shuffle", next: "Next", queue: "Queue", heart: "Favourite" };

/** Playing and queueing, side by side at the top instead of a line each: a menu under a thumb stays short.
 *  Four at most (an album has no room left for its heart), and never a row of only one or two. */
export function withTiles(items) {
  const list = items.filter(Boolean);
  const quick = list.filter((t) => TILES[t.icon] && !t.items && !t.group).slice(0, 4);
  if (quick.length < 3 || quick[0].icon !== "play") return list;
  return [{ tiles: quick.map((t) => ({ ...t, short: TILES[t.icon] })) }, "-", ...list.filter((t) => !quick.includes(t))];
}

/** ``held``: what the menu is about. It's lit while the menu is open, and on a phone the menu opens beside it,
 *  not over it. */
function openContextMenu(x, y, items, from = null, held = null) {
  closeContextMenu();
  document.querySelector(".tools-menu")?.remove();
  const menu = h("div", { class: "tools-menu ctx-menu", role: "menu" });
  fillMenu(menu, withTiles(items), closeContextMenu, () => place());
  floatMenu(menu, from);
  // Next to the pointer, but always fully on screen, and above the phone's tab bar and the bar of the
  // song that's playing (never behind them). Too tall for the space: it scrolls.
  const tops = ["tabbar", "now-playing"].map((id) => document.getElementById(id)?.getBoundingClientRect())
    .filter((r) => r && r.height && r.top > window.innerHeight / 2).map((r) => r.top);
  const floor = Math.min(window.innerHeight, ...(isPhone() ? tops : [])) - 8;
  menu.style.setProperty("max-height", `${floor - 8}px`);
  const spot = held?.getBoundingClientRect();
  held?.classList.add("menu-open");
  ctx.held = held;
  const place = () => {
    const left = Math.min(Math.max(8, x), window.innerWidth - menu.offsetWidth - 8);
    let top = Math.max(8, Math.min(y, floor - menu.offsetHeight));
    if (isPhone() && spot) {
      if (spot.bottom + 6 + menu.offsetHeight <= floor) top = spot.bottom + 6;
      else if (spot.top - 6 - menu.offsetHeight >= 8) top = spot.top - 6 - menu.offsetHeight;
    }
    Object.assign(menu.style, { left: `${left}px`, top: `${top}px` });
    menu.style.transformOrigin = `${x - left}px ${y - top}px`;
  };
  place();
  replay(menu, "opening");
  ctx.menu = menu;
  ctx.openedAt = Date.now();
  ctx.at = { x, y };
  // No focus on open (a ring around the first item after a click looks like a selection);
  // the first arrow key moves into the menu instead.
  const away = (e) => { if (!menu.contains(e.target) && !ctx.button?.contains(e.target) && !echo(e)) closeContextMenu(); };
  const key = (e) => {
    if (e.key === "Escape") { closeContextMenu(); return; }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const btns = [...menu.querySelectorAll("button")];
      const i = btns.indexOf(document.activeElement);
      btns[(i + (e.key === "ArrowDown" ? 1 : btns.length - 1)) % btns.length]?.focus();
      e.preventDefault();
    }
  };
  const off = () => { document.removeEventListener("pointerdown", away, true); document.removeEventListener("keydown", key, true);
    window.removeEventListener("scroll", scrolled, true); };
  // Lyrics following the song isn't you scrolling, and neither is scrolling the menu itself (a long one
  // on a phone) or the browser's toolbar sliding away just as the long press opens it.
  const scrolled = (e) => {
    if (e.target?.closest?.(".ps-lyrics") || (e.target instanceof Node && menu.contains(e.target)) || Date.now() - ctx.openedAt < 800) return;
    closeContextMenu();
  };
  ctx.off = off;
  setTimeout(() => {
    if (ctx.menu !== menu) return; // already closed: nothing to listen for
    document.addEventListener("pointerdown", away, true);
    document.addEventListener("keydown", key, true);
    window.addEventListener("scroll", scrolled, true);
  }, 0);
}

const baseOf = (p) => p.split("/").pop();
const stemOf = (name) => (name.includes(".") ? name.slice(0, name.lastIndexOf(".")) : name);

async function afterFileChange(paths = []) {
  folderCache.clear(); folderCovers.clear();
  if (state.editor && state.editor.paths.some((p) => paths.some((q) => p === q || p.startsWith(`${q}/`)))) closeEditor(true);
  for (const p of paths) state.selected.delete(p);
  renderSelectionBar();
  refreshActivity();
  await loadFolder(state.path, { keepScroll: true });
}

const inHome = () => state.path.startsWith(YOURS);

/** Edit the tags of songs from anywhere. The editor works on the songs of the page you're on, so when they're
 *  not on it (a card in Home, Up next, a search), their page opens first: ``page``, or the song's folder. */
async function editSongs(paths, page = null) {
  if (!paths.length) { toast("There are no songs directly in this folder."); return; }
  const here = () => paths.every((p) => trackByPath(p));
  if (!here()) {
    if (page === null) await goToTrack(paths[0]);
    else await navigate(page);
    for (let i = 0; i < 100 && !here(); i++) await new Promise((r) => setTimeout(r, 50));
    if (!here()) return; // you stayed where you were (unsaved changes), or went on elsewhere
  }
  openEditor(paths);
}

function trackMenu(t, row = null) {
  const many = state.selected.has(t.path) && state.selected.size > 1;
  const paths = many ? [...state.selected] : [t.path];
  const title = first(t, "title") || t.name;
  const label = many ? plural(paths.length, "selected song") : `“${title}”`;
  const artist = first(t, "artist") || first(t, "albumartist");
  // Search results come from all over the library: offer the way to where the track lives.
  const away = !many && isSearch() && t.path.includes("/");
  const songs = () => paths.map(trackByPath).filter((x) => x && !x.error);
  return [
    away ? { icon: "folder", label: first(t, "album") ? "Go to album" : "Go to folder", run: () => goToTrack(t.path) }
      : !many && inHome() ? { icon: "folder", label: "Open in Library", run: () => goToTrack(t.path) } : null,
    "-",
    many ? { icon: "play", label: "Play", run: () => playAll(songs()) } : { icon: "play", label: "Play now", run: () => playNow(t) },
    { icon: "next", label: "Play next", run: () => queueTracks(many ? songs() : [t], true) },
    { icon: "queue", label: "Add to queue", run: () => queueTracks(many ? songs() : [t]) },
    ...many ? keepItems((fn) => () => fn(songs()), songs(), { kind: "songs" }) : [keepItem(t)],
    "-",
    ...many ? selectedSongItems() : playlistSongItems(t, row),
    "-",
    { icon: "pencil", label: "Edit tags", run: () => editSongs(paths) },
    state.status?.matching ? { icon: "musicbrainz", label: "Match on MusicBrainz", run: () => openMusicBrainzFor({ body: { paths }, label }) } : null,
    { icon: "wand", label: "Actions…", run: () => openActions({ paths }, label) },
    { icon: "tag", label: "More tag tools", items: [
      ...tagClipboard(() => paths),
      { icon: "tag", label: "Tags from file names…", run: () => openFromNames({ paths }, label) },
      many ? { icon: "paste", label: "Paste a tracklist…", run: () => openTracklist({ paths }, label) } : null,
      many ? canFindLyrics() ? { icon: "lyrics", label: "Find lyrics", run: () => findLyricsFor({ paths }) } : null
        : { icon: "lyrics", label: "Lyrics & timing", run: () => openTapTime(t) },
      replayGainReady() ? { icon: "volume", label: "ReplayGain…", run: () => openReplayGain({ paths }, label) } : null,
      many ? { icon: "chart", label: "Check quality", run: () => openQuality({ paths }) } : null,
      many ? { icon: "pulse", label: "Test audio", run: () => testAudio({ paths }) } : null,
    ] },
    "-",
    many ? null : { icon: "swap", label: "Replace file…", run: () => replaceFile(t) },
    many ? null : { icon: "rename", label: "Rename…", run: () => renameEntry(t.path, false) },
    { icon: "move", label: "Move to…", run: () => moveEntries(paths, label) },
    many ? null : { icon: "select", label: "Select", run: () => { if (isPhone()) setSelectMode(true); toggleSelect(t.path, true, false); } },
    many ? { icon: "download", label: `Download ${paths.length} as .zip`, run: () => downloadSelection(paths) } : { icon: "more", label: "More", items: [
      { icon: "info", label: "Get info", run: () => showInfo(t.path) },
      { icon: "chart", label: "Check quality", run: () => openQuality({ paths }) },
      { icon: "pulse", label: "Test audio", run: () => testAudio({ paths }) },
      { icon: "download", label: "Download", run: () => downloadFile(t.path) },
      skReady() ? { icon: "slskd", label: "Find in slskd", run: () => slskdFor([artist, title].filter(Boolean).join(" ")) } : null,
    ] },
    "-",
    { icon: "trash", label: "Delete…", danger: true, run: () => deleteEntries(paths, label) },
  ];
}

// ---- Home's menu is a player's: play, queue, favourites, playlists. Edit tags is there too, and Open in Library
// leads to where the song's file is, with the Library's own menu for the rest.

const MENU_KEY = "codetta-yours-menu"; // "player" (the default) or "full"
export const yoursMenu = () => { try { return localStorage.getItem(MENU_KEY) === "full" ? "full" : "player"; } catch { return "player"; } };
export function setYoursMenu(v) { try { localStorage.setItem(MENU_KEY, v); } catch { /* private mode */ } }
const playerMenus = () => inHome() && yoursMenu() === "player";

/** A song anywhere on a Your music page (a row in a list, a card on the overview, an artist's top songs, your stats). */
export function yoursTrack(path) {
  const y = state.folder?.yours || {};
  return trackByPath(path) || [y.played_songs, y.recent_songs, y.updated_songs, y.top, y.stats?.top_songs?.map((x) => x.track)].flat().find((t) => t?.path === path) || null;
}

/** "Add to favourites", or "Remove from favourites" for a song that is one. */
function favouriteItem(t) {
  const on = songHearted(t.path) || (state.folder?.yours?.starred || []).includes(t.path);
  return { icon: "heart", on, label: on ? "Remove from favourites" : "Add to favourites", run: () => heartSong(t.path, !on) };
}

function playerSongMenu(t, el, at) {
  return [
    { icon: "play", label: "Play now", run: () => playNow(t) },
    { icon: "next", label: "Play next", run: () => queueTracks([t], true) },
    { icon: "queue", label: "Add to queue", run: () => queueTracks([t]) },
    favouriteItem(t),
    keepItem(t),
    ...playlistSongItems(t, el),
    "-",
    { icon: "plus", label: "Add to…", run: () => openAddTo(el, [t.path]) },
    onItsAlbum(t) ? null : albumItem(t),
    artistItem(t, at),
    ...restOfSong(t, el.closest(".track-row") ? el : null),
  ];
}

/** The end of a song's menu: Edit tags, its stars, and what's needed less often a page further in. */
function restOfSong(t, row = null, away = (fn) => fn) {
  const [edit, ...files] = fileItems(t, away);
  return [
    edit,
    "-",
    ...(shows("ratings") ? [{ node: songStars(t.path) }, "-"] : []),
    { icon: "more", label: "More", items: [
      row ? { icon: "select", label: "Select", run: () => { if (isPhone()) setSelectMode(true); toggleSelect(t.path, true, false); } } : null,
      { icon: "credits", label: "Song credits", run: () => openCredits(t) },
      { icon: "download", label: "Download", run: () => downloadFile(t.path) },
      ...files,
    ] },
  ];
}

/** Already on this song's album in Home: "Go to album" would lead nowhere. */
const onItsAlbum = (t) => state.folder?.yours?.view === "album" && !!trackByPath(t.path);

/** "Go to album": its page in Home (its folder, for a song Home has no album for). */
function albumItem(t, away = (fn) => fn) {
  return first(t, "album") ? { icon: "disc", label: "Go to album", run: away(async () => {
    let id = null;
    try { id = (await api("GET", `/api/yours/album-of?song=${encodeURIComponent(t.path)}`)).id; } catch { /* its folder, then */ }
    if (id) navigate(`${YOURS}album:${id}`); else goToTrack(t.path);
  }) } : null;
}

/** The two ways from Home to a song's file, for whoever looks after the music. */
const fileItems = (t, away = (fn) => fn) => (isListener() ? [] : [
  { icon: "pencil", label: "Edit tags", run: away(() => editSongs([t.path])) },
  { icon: "folder", label: "Open in Library", run: away(() => goToTrack(t.path)) },
  { icon: "lyrics", label: "Lyrics & timing", run: away(() => openTapTime(t)) },
  { icon: "info", label: "Get info", run: away(() => showInfo(t.path)) }, // where the file is, its format and size
]);

/** "Go to artist": their page, or (several on the song) a pick of them where the menu was. */
function artistItem(t, at) {
  const anchor = { getBoundingClientRect: () => new DOMRect(at.x, at.y, 0, 0), closest: () => null };
  return t.tags.artist?.length ? { icon: "user", label: "Go to artist", run: () => visitArtist(anchor, t.tags.artist) } : null;
}

/** A song waiting in Up next (``qi`` is its place in the player's queue): what a song's menu has in
 *  Your music, with the queue's own moves on top. The player closes for anything that opens a page. */
function queueSongMenu(t, qi, panel, at) {
  const here = { getBoundingClientRect: () => new DOMRect(at.x, at.y, 0, 0), closest: (s) => panel.closest(s) }; // the row may be redrawn meanwhile
  const away = (fn) => () => { const d = $("#player-dialog"); if (d?.open) closeDialog(d); fn(); };
  return [
    { icon: "play", label: "Play now", run: () => queueJump(qi) },
    { icon: "next", label: "Play next", run: () => queueToNext([qi]) },
    favouriteItem(t),
    { icon: "takeout", label: "Remove from the queue", run: () => queueDrop([qi]) },
    "-",
    { icon: "plus", label: "Add to…", run: () => openAddTo(here, [t.path]) },
    albumItem(t, away),
    artistItem(t, at),
    ...restOfSong(t, null, away),
  ];
}

/** The song that's playing: what the player itself has no button for. */
function playingMenu(t, at, from) {
  const here = { getBoundingClientRect: () => new DOMRect(at.x, at.y, 0, 0), closest: (s) => from.closest(s) };
  const away = (fn) => () => { const d = $("#player-dialog"); if (d?.open) closeDialog(d); fn(); };
  return [
    { icon: "plus", label: "Add to…", run: () => openAddTo(here, [t.path]) },
    albumItem(t, away),
    artistItem(t, at),
    ...restOfSong(t, null, away),
  ];
}

/** The player's ⋯. */
export function openPlayingMenu(btn) {
  if (ctx.menu?.isConnected && ctx.button === btn) { closeContextMenu(); return; } // one tap opens it, the next one closes it
  const r = btn.getBoundingClientRect(), at = { x: r.left, y: r.top };
  openContextMenu(at.x, at.y, playingMenu(playingSong(), at, btn), btn, btn);
  ctx.button = btn;
}

/** Held (or right-clicked): the cover and title in the player, or in the bar at the bottom. */
function playingTarget(el) {
  const box = el.closest?.(".ps-top, .ps-mini-main, #now-playing .np-left"), t = box && playingSong();
  if (!t || el.closest(".heart-btn, .np-expand")) return null;
  return { player: true, from: box, items: (at) => playingMenu(t, at, box) };
}

function queueTarget(el) {
  const row = el.closest?.(".ps-queue .ps-item[data-qi]");
  if (!row || queueSelecting() || el.closest(".ps-grip, .ps-remove")) return null;
  const qi = Number(row.dataset.qi), t = queueSong(qi);
  const panel = row.closest(".ps-queue");
  return t ? { player: true, from: panel, items: (at) => queueSongMenu(t, qi, panel, at) } : null;
}

/** Do something with an album's or a folder's songs: read first, and said so when there are none. */
function withSongs(path, albumId = null) {
  const songs = async () => {
    try {
      // By its ID when there is one: an album in disc folders is more than the songs in one folder.
      const d = albumId ? await api("GET", `/api/yours?view=album&album=${encodeURIComponent(albumId)}`)
        : folderCache.get(path) || await api("GET", `/api/browse?path=${encodeURIComponent(path)}`);
      return d.tracks.filter((t) => !t.error);
    } catch (err) { toast(err.message, "error"); return null; }
  };
  return (fn) => async () => {
    const list = await songs();
    if (list?.length) fn(list); else if (list) toast("There are no songs directly in this album's folder.");
  };
}

const playItems = (run) => [
  { icon: "play", label: "Play now", run: run((list) => playAll(list)) },
  { icon: "shuffle", label: "Shuffle", run: run((list) => playAll(list, true)) },
  { icon: "next", label: "Play next", run: run((list) => queueTracks(list, true)) },
  { icon: "queue", label: "Add to queue", run: run((list) => queueTracks(list)) },
];

function playerAlbumMenu(path, albumId = null, name = "") {
  const run = withSongs(path, albumId);
  const scrobble = scrobbleItem(albumId, name || path.split("/").pop());
  return [
    ...playItems(run),
    ...keepItems(run, null, { folder: path }),
    "-",
    { icon: "download", label: "Download as .zip", run: () => downloadZip(path) },
    hideItem(albumId ? { album: albumId } : { path }, name || path.split("/").pop()),
    scrobble && { ...scrobble, group: undefined }, // no heading for one item
    ...isListener() ? [] : ["-",
      { icon: "pencil", label: "Edit tags", run: run((list) => editSongs(list.map((t) => t.path), albumId ? `${YOURS}album:${albumId}` : path)) },
      canFindLyrics() ? { icon: "lyrics", label: "Find lyrics", run: run((list) => findLyricsFor({ paths: list.map((t) => t.path) })) } : null,
      { icon: "folder", label: "Open in Library", run: () => navigate(path) }],
  ];
}

/** Copy tags… and Paste N tags (once something is copied), onto songs or the songs in a folder. */
function tagClipboard(paths) {
  const clip = state.clipboard;
  const n = clip ? Object.keys(clip.tags).length : 0;
  const run = (fn) => async () => {
    const list = await paths();
    if (list.length) fn(list); else toast("There are no songs directly in this folder.");
  };
  return [
    { icon: "copy", label: "Copy tags…", run: run(copySelected) },
    n ? { icon: "paste", label: `Paste ${plural(n, "tag")}…`, run: run(pasteSelected) } : null,
  ];
}

/** The songs directly in a folder (not in folders inside it, like the folder's own track list). */
async function folderSongs(path) {
  try {
    const d = folderCache.get(path) || await api("GET", `/api/browse?path=${encodeURIComponent(path)}`);
    return d.tracks.filter((t) => !t.error).map((t) => t.path);
  } catch (err) { toast(err.message, "error"); return []; }
}

function folderMenu(path) {
  const name = baseOf(path);
  const label = `“${name}”`;
  const parts = path.split("/");
  const isRoot = isLibraryRoot(path);
  // An artist's folder has albums in it, not songs: nothing to play or edit directly.
  const songs = state.folder?.folders?.find((f) => f.path === path)?.tracks !== 0;
  const run = withSongs(path);
  return [
    inHome() ? { icon: "folder", label: "Open in Library", run: () => navigate(path) } : null,
    "-",
    ...songs ? playItems(run) : [],
    "-",
    songs ? { icon: "pencil", label: "Edit tags", run: run((list) => editSongs(list.map((t) => t.path), path)) } : null,
    state.status?.matching ? { icon: "musicbrainz", label: "Match on MusicBrainz", run: () => openMusicBrainzFor({ body: { folder: path }, label }) } : null,
    songs ? { icon: "wand", label: "Actions…", run: () => openActions({ folder: path }, label) } : null,
    { icon: "tag", label: "More tag tools", items: [
      ...songs ? tagClipboard(() => folderSongs(path)) : [],
      songs ? { icon: "tag", label: "Tags from file names…", run: () => openFromNames({ folder: path }, label) } : null,
      songs ? { icon: "paste", label: "Paste a tracklist…", run: () => openTracklist({ folder: path }, label) } : null,
      canFindLyrics() ? { icon: "lyrics", label: "Find lyrics", run: () => findLyricsFor({ folder: path }) } : null,
      { icon: "folder", label: "Save covers as files…", run: () => openCoverExport({ folder: path }, label) },
      replayGainReady() ? { icon: "volume", label: "ReplayGain…", run: () => openReplayGain({ folder: path }, label) } : null,
    ] },
    "-",
    isRoot ? null : { icon: "rename", label: "Rename…", run: () => renameEntry(path, true) },
    isRoot ? null : { icon: "move", label: "Move to…", run: () => moveEntries([path], label) },
    { icon: "more", label: "More", items: [
      { icon: "info", label: "Get info", run: () => showInfo(path) },
      isRoot ? null : { icon: "chart", label: "Check quality", run: () => openQuality({ folder: path }) },
      isRoot ? null : { icon: "pulse", label: "Test audio", run: () => testAudio({ folder: path, recursive: true }) },
      { icon: "download", label: "Download as .zip", run: () => downloadZip(path) },
      isRoot ? null : hideItem({ path }, name),
      skReady() ? { icon: "slskd", label: "Find in slskd", run: () => slskdFor(parts.slice(-2).join(" ").replace(/\s*[([]\d{4}[)\]]\s*/g, " ").trim()) } : null,
    ] },
    "-",
    isRoot ? null : { icon: "trash", label: "Delete…", danger: true, run: () => deleteEntries([path], label) },
  ];
}

/** From a search result to the folder the track lives in: the search closes, the album opens, and
 *  the track is scrolled to and lit up for a moment. */
async function goToTrack(path) {
  els.filter.value = "";
  setBang(false);
  els.filter.blur();
  $("#search-wrap")?.classList.remove("active");
  const folder = path.slice(0, path.lastIndexOf("/"));
  await navigate(folder);
  for (let i = 0; i < 100; i++) { // the folder arrives in its own time (at once when cached)
    const row = state.path === folder && els.tracks.querySelector(`.track-row[data-path="${CSS.escape(path)}"]`);
    if (row) {
      row.scrollIntoView({ block: "center" });
      replay(row, "row-flash");
      return;
    }
    await new Promise((r) => setTimeout(r, 50));
  }
}

const slskdFor = (query) => findOnSlskd(query);

async function renameEntry(path, isFolder) {
  if (!(await confirmDiscard())) return;
  const name = baseOf(path);
  const ext = isFolder || !name.includes(".") ? "" : name.slice(name.lastIndexOf("."));
  const input = h("input", { type: "text", value: isFolder ? name : stemOf(name), maxlength: "255", dir: "auto", spellcheck: "false", autocomplete: "off", class: "rename-input" });
  setTimeout(() => { input.focus(); input.select(); }, 80);
  const ok = await ask({ title: isFolder ? "Rename folder" : "Rename file",
    message: isFolder ? "Every file moves with it. Nothing is overwritten, and Activity can undo it."
      : `The ${ext || "file"} extension stays, and a lyrics file with the same name follows. Activity can undo it.`,
    details: h("label", { class: "field" }, h("span", { class: "field-label" }, "New name"), input), confirmLabel: "Rename" });
  const value = input.value.trim();
  if (!ok || !value || value === (isFolder ? name : stemOf(name))) return;
  try {
    const r = await api("POST", isFolder ? "/api/folders/rename" : "/api/files/rename", { path, name: value });
    toast(r.failed ? `${r.failed} file(s) couldn't move` : `Renamed to “${baseOf(r.path)}”`, r.failed ? "error" : "success");
    await afterFileChange([path]);
  } catch (err) { toast(err.message, "error"); }
}

async function moveEntries(paths, label) {
  if (!(await confirmDiscard())) return;
  const from = paths[0].includes("/") ? paths[0].slice(0, paths[0].lastIndexOf("/")) : "";
  const pick = { path: from };
  const box = h("div", { class: "picker" });
  const draw = async () => {
    let data;
    try { data = await api("GET", `/api/folders?path=${encodeURIComponent(pick.path)}`); } catch (err) { setKids(box, h("p", { class: "error-box" }, err.message)); return; }
    const crumbs = pick.path ? pick.path.split("/") : [];
    // A new folder right here, then step into it (so things can be moved into a folder that didn't exist).
    const nameInput = h("input", { type: "text", maxlength: "255", dir: "auto", spellcheck: "false", autocomplete: "off",
      class: "rename-input", placeholder: "New folder name", "aria-label": "New folder name" });
    const make = async () => {
      const name = nameInput.value.trim();
      if (!name) { nameInput.focus(); return; }
      const made = await makeFolder(pick.path, name);
      if (made) { pick.path = made; draw(); }
    };
    nameInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); make(); } });
    const newRow = h("div", { class: "picker-new", hidden: true }, nameInput, h("button", { class: "btn small", type: "button", onclick: make }, "Make"));
    setKids(box,
      h("div", { class: "picker-head" },
        pick.path ? h("button", { class: "icon-btn", type: "button", "aria-label": "Up one folder",
          onclick: () => { pick.path = crumbs.slice(0, -1).join("/"); draw(); } }, icon("chevron")) : null,
        h("strong", { class: "picker-where", translate: crumbs.length ? "no" : null }, crumbs.length ? crumbs[crumbs.length - 1] : "Library"),
        h("button", { class: "link-btn picker-new-btn", type: "button", onclick: () => { newRow.hidden = !newRow.hidden; if (!newRow.hidden) nameInput.focus(); } },
          icon("plus"), "New folder")),
      newRow,
      h("div", { class: "picker-list" }, data.folders.length
        ? data.folders.map((f) => h("button", { class: "picker-item", type: "button", disabled: paths.includes(f.path),
          onclick: () => { pick.path = f.path; draw(); } }, icon("folder"), h("span", {}, f.name), icon("chevron")))
        : h("p", { class: "hint" }, "No folders inside. Move here, or go up.")));
  };
  draw();
  const ok = await ask({ title: `Move ${label}`, message: "Pick the folder it goes into. Nothing is overwritten, and Activity can undo it.",
    details: box, confirmLabel: "Move here" });
  if (!ok) return;
  try {
    const r = await api("POST", "/api/files/move", { paths, to: pick.path });
    if (!r.moved && !r.failed) toast("It's already in that folder.");
    else toast(r.failed ? `Moved ${r.moved}, ${r.failed} couldn't move: ${r.errors[0]?.error || ""}` : `Moved to “${pick.path ? baseOf(pick.path) : "Library"}”`, r.failed ? "error" : "success");
    await afterFileChange(paths);
  } catch (err) { toast(err.message, "error"); }
}

async function deleteEntries(paths, label) {
  if (!(await confirmDiscard())) return;
  // One question: nothing is erased, so there's always a way back.
  if (!(await ask({ title: `Delete ${label}?`, danger: true, confirmLabel: "Move to Recently deleted",
    message: "It leaves your library and goes to Recently deleted, where it's kept for 30 days. Activity can put it back." }))) return;
  try {
    const r = await api("POST", "/api/files/delete", { paths });
    toast(r.failed ? `${r.failed} file(s) couldn't be deleted` : !r.moved ? `Deleted ${label}. Undo is in Activity.` : `Moved ${label} to Recently deleted. Undo is in Activity.`, r.failed ? "error" : "success");
    await afterFileChange(paths);
  } catch (err) { toast(err.message, "error"); }
}


async function showInfo(path) {
  let d;
  try { d = await api("GET", `/api/files/info?path=${encodeURIComponent(path)}`); } catch (err) { toast(err.message, "error"); return; }
  const when = new Date(d.modified * 1000).toLocaleString();
  const rows = d.kind === "folder" ? [
    ["Contains", `${plural(d.audio, "song")}${d.files - d.audio ? `, ${plural(d.files - d.audio, "other file")}` : ""}${d.capped ? " (counted the first 20,000)" : ""}`],
    ["Folders inside", String(d.folders)],
    ["Size", fmtBytes(d.size)],
    ["Modified", when],
    ["Location", d.path || "Library"],
    ...(state.advanced ? [["On disk", d.on_disk]] : []),
  ] : [
    ["Format", [d.format?.toUpperCase(), d.codec && d.codec.toLowerCase() !== d.format ? d.codec : null].filter(Boolean).join("\u00a0· ")],
    ["Length", d.duration ? fmtDuration(d.duration) : "Unknown"],
    ["Quality", [d.bits_per_sample ? `${d.bits_per_sample}-bit` : null, d.sample_rate ? `${(d.sample_rate / 1000).toFixed(1).replace(/\.0$/, "")} kHz` : null,
      d.bitrate ? `${Math.round(d.bitrate / 1000)} kbps` : null, channelsLabel(d)].filter(Boolean).join("\u00a0· ")],
    ["Size", fmtBytes(d.size)],
    ["Tags", d.tag_kind ? `${d.tag_kind}, ${plural(d.tag_count, "value")}` : "None"],
    ["Cover", d.art ? `${d.art.width && d.art.height ? `${d.art.width} × ${d.art.height}, ` : ""}${d.art.mime.replace("image/", "").toUpperCase()}, ${fmtBytes(d.art.size)}` : "None"],
    ["Modified", when],
    ["Location", d.path],
    ...(state.advanced ? [
      ["Encoder", d.encoder || "Not recorded"],
      ["Fields", d.fields_unsupported.length ? `${d.fields_supported} of ${d.fields_total} can be stored (not: ${d.fields_unsupported.join(", ")})`
        : `All ${d.fields_total} of Codetta's fields can be stored`],
      ["On disk", d.on_disk],
    ] : []),
  ];
  await ask({ title: d.name || "Library", details: h("dl", { class: "info-list" }, rows.map(([k, v]) => [h("dt", {}, k), h("dd", { dir: "auto", translate: "yes" }, v || "—")])),
    confirmLabel: "Done", cancelLabel: "Copy location" }).then((done) => {
    if (done === false) navigator.clipboard?.writeText(d.path).then(() => toast("Location copied"), () => {});
  });
}

/** A song or an album in the matches under the search box: the same menus as in Your music. What opens
 *  a page leaves the search box first, so the page isn't filtered by what was typed. */
function suggestTarget(el) {
  const hit = suggestCell(el);
  if (!hit) return null;
  const { e, cell } = hit;
  const leaving = new Set(["Go to album", "Go to artist", "Open in Library", "Edit tags"]);
  const wrap = (items) => items.map((it) => (it?.items ? { ...it, items: wrap(it.items) } : it && it !== "-" && leaving.has(it.label) ? { ...it, run: () => { leaveSearchBox(); it.run(); } } : it));
  if (e.kind === "song" && e.track && !e.track.error) return { player: true, items: (at) => wrap(playerSongMenu(e.track, cell, at)) };
  if (e.kind === "album" && (e.folder || e.id)) return { player: true, items: () => wrap(playerAlbumMenu(e.folder, e.tagged ? e.id : null)) };
  return null;
}

function contextTarget(el) {
  const row = el.closest(".track-row:not(.head)");
  const song = el.closest(".yours-song[data-path]"); // a song shown as a card
  if (playerMenus() && state.selected.size < 2) {
    const path = row?.dataset.path || song?.dataset.path;
    const t = path ? yoursTrack(path) : null;
    if (t && !t.error) return { player: true, items: (at) => playerSongMenu(t, row || song, at) };
    const album = el.closest(".folder.yours-card[data-path]:not(.yours-song)");
    if (album && !isSpecialPath(album.dataset.path)) {
      loadQuiet(); // known by the next menu if not by this one
      return { player: true, items: () => playerAlbumMenu(album.dataset.path, album.dataset.album || null, album.dataset.name || "") };
    }
  }
  if (row?.dataset.path) { const t = trackByPath(row.dataset.path); return t && !t.error ? { items: () => trackMenu(t, row) } : null; }
  if (song) { const t = yoursTrack(song.dataset.path); return t && !t.error ? { items: () => trackMenu(t) } : null; } // a file, not a folder
  const folder = el.closest(".folder[data-path]");
  if (folder && !isSpecialPath(folder.dataset.path) && !folder.dataset.path.startsWith(YOURS)) return { items: () => folderMenu(folder.dataset.path) };
  return null;
}

/** Whether the click now arriving is only the finger lifting after a long press. */
export const longPressed = () => ctx.suppressClick;

/** Move or delete several folders at once (js/multiselect.js). */
export const moveOrDelete = (what, paths, label) => (what === "move" ? moveEntries : deleteEntries)(paths, label);

export function setupContextMenu() {
  // A new press (not Firefox's echo of the long one): the long press's lift, if it sent a click at all,
  // has come and gone, so nothing is left to swallow, wherever the menu went meanwhile.
  document.addEventListener("pointerdown", (e) => { if (ctx.suppressClick && !echo(e)) ctx.suppressClick = false; }, true);
  // The page's songs and folders, and (anywhere: the player is a window of its own) the songs in Up next.
  const pageTarget = (el) => (state.folder?.mb ? null : withSelect(contextTarget(el), el));
  const floating = (el) => withSelect(queueTarget(el), el) || suggestTarget(el) || sideTarget(el) || playingTarget(el); // Up next in the player; the matches under the search box; the sidebar
  const heldAt = (el) => el.closest(".track-row, .yours-song, .folder, [data-list], .ps-item");
  for (const [host, find] of [[els.tracks, pageTarget], [els.folders, pageTarget], [document.body, floating]]) {
    host.addEventListener("contextmenu", (e) => {
      if (e.shiftKey) return; // Shift: the browser's own menu, always
      const target = find(e.target);
      if (!target || (isListener() && !target.player)) return; // move, rename, delete: the owner's
      e.preventDefault();
      if (Date.now() - ctx.openedAt < 700) return; // a long press already opened it (Android fires both)
      if (ctx.press) { // ...or it's about to: this one does, and the finger lifting mustn't also open the song
        clearTimeout(ctx.press.timer);
        ctx.press = null;
        ctx.suppressClick = true;
      }
      openContextMenu(e.clientX, e.clientY, target.items({ x: e.clientX, y: e.clientY }), target.from, heldAt(e.target));
    });
    host.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse") return;
      const target = find(e.target);
      if (!target || (isListener() && !target.player)) return;
      const start = { x: e.clientX, y: e.clientY };
      clearTimeout(ctx.press?.timer);
      ctx.press = { start, timer: setTimeout(() => {
        ctx.press = null;
        if (Date.now() - ctx.openedAt < 700) return; // the browser's own long press opened it first
        ctx.suppressClick = true; // the finger lifting must not also open the track
        navigator.vibrate?.(10);
        openContextMenu(start.x, start.y, target.items(start), target.from, heldAt(e.target));
      }, LONG_PRESS_MS) };
    });
    const cancel = (e) => {
      if (!ctx.press) return;
      if (e.type === "pointermove" && Math.hypot(e.clientX - ctx.press.start.x, e.clientY - ctx.press.start.y) < 10) return;
      clearTimeout(ctx.press.timer);
      ctx.press = null;
    };
    for (const type of ["pointermove", "pointerup", "pointercancel"]) host.addEventListener(type, cancel);
    host.addEventListener("click", (e) => {
      // Only the lift of the long press: never a tap in its menu (Firefox on Android sends no
      // click when the finger lifts, and the tap on Rename would be the one swallowed).
      if (ctx.suppressClick && !e.target.closest?.(".ctx-menu")) { ctx.suppressClick = false; e.preventDefault(); e.stopPropagation(); }
    }, true);
  }
}

// ---- Import: add music from this computer or phone ----------------------------------------------------
//
// Files go up one at a time (streamed to disk on the server) into one folder per import: the inbox,
// where they're matched and filed like new music, or "Imported" in the library, where Organize
// places them. Anything that isn't audio gets a warning first, never a refusal.

const AUDIO_EXT = /\.(flac|mp3|m4a|m4b|aac|ogg|oga|opus|wav|aif|aiff|dsf|dff|wv|tta|mp2|wma|spx|ape|mpc|mp\+)$/i;
const MAX_IMPORT_BYTES = 2 * 1024 ** 3; // the server's limit per file (MAX_IMPORT_BYTES in core/importer.py)

/** The Library folder a quick import would go into: the one open, if it's a real folder of the library. */
export function quickImportFolder() {
  const f = state.folder;
  // The open Library folder; anywhere else (Home, a search, the top of the Library), the top of the
  // library, where the artist folders are.
  return f && !f.search && !f.yours && !f.mb && f.path && !isSpecialPath(f.path) ? f.path : "";
}

/** How a quick import's destination is named: the folder's own name, or "your library". */
export const quickImportName = (to) => (to ? to.split("/").pop() : tr("your library"));

// Can this browser pick a whole folder? iPhones can since iOS 18.4. Before that they had "webkitdirectory" but
// ignored it, so a phone is asked for something else that arrived with 18.4 (iterator helpers) as well.
const canPickFolder = (input) => "webkitdirectory" in input && (!isPhone() || typeof globalThis.Iterator?.prototype?.map === "function");

/** ``quick``: straight into the open folder, as they are (no matching, nothing moved after). */
export function pickImport({ quick = false } = {}) {
  const to = quick ? quickImportFolder() : null;
  const files = h("input", { type: "file", multiple: true, hidden: true });
  const folder = h("input", { type: "file", multiple: true, hidden: true, webkitdirectory: true });
  const take = (input, useFolders) => () => {
    importFiles([...input.files].map((f) => ({ file: f, path: useFolders && f.webkitRelativePath ? f.webkitRelativePath : f.name })), { to });
    input.remove();
  };
  files.addEventListener("change", take(files, false));
  folder.addEventListener("change", take(folder, true));
  document.body.append(files, folder);
  if (!canPickFolder(folder)) { files.click(); return; }
  ask({ title: "Import music", message: "Pick some files, or a whole folder (an album, or several).",
    confirmLabel: "Choose a folder", cancelLabel: "Choose files" }).then((wantFolder) => {
    if (wantFolder !== null) (wantFolder ? folder : files).click(); // tapped outside: neither
  });
}

async function importFiles(list, { to = null } = {}) {
  list = list.filter((x) => x.file && !x.path.split("/").some((p) => p.startsWith(".")));
  const huge = list.filter((x) => x.file.size > MAX_IMPORT_BYTES);
  if (huge.length) {
    list = list.filter((x) => x.file.size <= MAX_IMPORT_BYTES);
    toast(huge.length === 1 ? `“${huge[0].path.split("/").pop()}” is over 2 GB, the most one file can be, so it was skipped.`
      : `${huge.length} files are over 2 GB, the most one file can be, so they were skipped.`, "error");
  }
  if (!list.length) return;
  const other = list.filter((x) => !AUDIO_EXT.test(x.path));
  if (other.length && !(await ask({ title: other.length === list.length ? "These aren't music files" : "Some of these aren't music",
    message: other.length === 1 ? `1 file of ${list.length} isn't audio (${other[0].path.split("/").pop()}). It'll be imported too, next to the music.`
      : `${plural(other.length, "file")} of ${list.length} aren't audio (${other.slice(0, 3).map((x) => x.path.split("/").pop()).join(", ")}${other.length > 3 ? "…" : ""}). They'll be imported too, next to the music.`,
    confirmLabel: "Import anyway" }))) return;
  const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14);
  const batch = `${stamp}-${Math.random().toString(36).slice(2, 6)}`;
  const bar = h("div", { class: "import-progress", role: "status" }, h("span", {}, "Importing…"), h("span", { class: "import-bar" }, h("span", {})));
  document.body.append(bar);
  // The Inbox shows it arriving, song by song (it works without this too, just not as nicely).
  if (to === null) await api("POST", "/api/import/start", { batch, files: list.map((x) => ({ path: x.path, size: x.file.size })) }).catch(() => {});
  const done = [];
  let failed = 0, finished = 0, next = 0, signedOut = false;
  // Three at a time: on a phone each file's round trip, not the bytes, is most of the wait.
  const one = async (x) => {
    try {
      const where = to !== null ? `&to=${encodeURIComponent(to)}` : "";
      const res = await fetch(`/api/import?batch=${encodeURIComponent(batch)}&path=${encodeURIComponent(x.path)}${where}`, { method: "PUT", body: x.file });
      if (res.status === 401) { signedOut = true; return; }
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `Couldn't import ${x.path}`);
      done.push(data.path);
    } catch (err) {
      failed += 1;
      // fetch() itself fails (a TypeError) when the connection drops: say that, not "Failed to fetch".
      const why = err instanceof TypeError ? `Couldn't import “${x.path.split("/").pop()}”: the connection to Codetta dropped.` : err.message;
      if (failed === 1) toast(why, "error");
    } finally {
      finished += 1;
      bar.firstChild.textContent = `Importing ${Math.min(finished + 1, list.length)} of ${list.length}: ${x.path.split("/").pop()}`;
      bar.lastChild.firstChild.style.width = `${Math.round((finished / list.length) * 100)}%`;
    }
  };
  bar.firstChild.textContent = `Importing 1 of ${list.length}: ${list[0].path.split("/").pop()}`;
  await Promise.all(Array.from({ length: Math.min(3, list.length) }, async () => {
    while (next < list.length && !signedOut) await one(list[next++]);
  }));
  if (signedOut) showAuth("login", "Your session ended. Sign in again, then import again.");
  bar.remove();
  if (!done.length) return;
  try {
    const r = await api("POST", "/api/import/done", to !== null ? { batch, paths: done, to } : { batch, paths: done });
    const extra = failed ? ` ${plural(failed, "file")} couldn't be imported.` : "";
    if (r.where === "here") {
      toast(tr("Added {files} to “{folder}”, as they are.", { files: plural(r.files, "file"), folder: quickImportName(r.folder) }) + extra, failed ? "error" : "success");
    } else if (r.where === "inbox") {
      toast((r.files === 1 ? "Imported 1 file into your inbox: Codetta is matching it." : `Imported ${plural(r.files, "file")} into your inbox: Codetta is matching them.`) + extra, failed ? "error" : "success");
      if ($("#inbox-dialog").open) loadInbox();
    } else {
      const why = [r.stayed_taken ? `${r.stayed_taken} already in your library` : "", r.stayed_untagged ? `${r.stayed_untagged} without enough tags` : ""].filter(Boolean).join(", ");
      toast(`Imported ${plural(r.files, "file")}${r.organized ? `, ${r.organized} placed with your folder pattern` : ""}${r.stayed ? `; ${r.stayed} stayed in “${r.folder}” (${why})` : ""}.${extra}`, failed ? "error" : "success");
    }
    folderCache.clear(); folderCovers.clear();
    refreshActivity();
    loadFolder(state.path, { keepScroll: true });
  } catch (err) { toast(err.message, "error"); }
}

// Drag music (files or whole folders) onto the page to import it.
async function droppedFiles(dt) {
  const out = [];
  const walk = (entry, prefix) => new Promise((resolve) => {
    if (entry.isFile) entry.file((f) => { out.push({ file: f, path: prefix + f.name }); resolve(); }, () => resolve());
    else if (entry.isDirectory) {
      const reader = entry.createReader();
      const all = [];
      const more = () => reader.readEntries(async (batch) => {
        if (!batch.length) { for (const e of all) await walk(e, `${prefix}${entry.name}/`); resolve(); return; }
        all.push(...batch);
        more();
      }, () => resolve());
      more();
    } else resolve();
  });
  const entries = [...(dt.items || [])].map((it) => it.webkitGetAsEntry?.()).filter(Boolean);
  if (entries.length) { for (const e of entries) await walk(e, ""); return out; }
  return [...dt.files].map((f) => ({ file: f, path: f.name }));
}

export function setupDropImport() {
  let depth = 0;
  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  const zone = (mode, ico, title, sub) => h("div", { class: "drop-zone", "data-mode": mode }, icon(ico), h("strong", {}, title), h("span", {}, sub));
  const veil = h("div", { class: "drop-veil", hidden: true });
  document.body.append(veil);
  let here = ""; // where a quick import goes: the open Library folder, or the top of the library
  const show = () => {
    here = quickImportFolder();
    setKids(veil, [zone("quick", "upload", tr("Quick import into “{folder}”", { folder: quickImportName(here) }), "As they are: no matching, nothing moved."),
      zone("match", "inbox", "Import and match", "To your inbox (or Imported), matched and placed like new music.")]);
    veil.classList.add("two");
    veil.hidden = false;
  };
  // The veil lets the drop through to the page: which zone it's over goes by where the pointer is.
  const zoneAt = (x, y) => [...veil.querySelectorAll(".drop-zone")].find((z) => {
    const r = z.getBoundingClientRect();
    return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
  });
  document.addEventListener("dragenter", (e) => {
    if (!hasFiles(e) || !appStarted || isListener()) return;
    depth += 1;
    if (veil.hidden) show();
  });
  document.addEventListener("dragleave", (e) => { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (!depth) veil.hidden = true; });
  document.addEventListener("dragover", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    const z = zoneAt(e.clientX, e.clientY);
    for (const el of veil.querySelectorAll(".drop-zone")) el.classList.toggle("over", el === z);
  });
  document.addEventListener("drop", async (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    depth = 0;
    const z = zoneAt(e.clientX, e.clientY);
    veil.hidden = true;
    if (!appStarted || isListener()) return;
    // Two zones and dropped between them: nothing happens (better than the wrong one).
    if (!z) { toast("Drop onto Quick import or Import and match."); return; }
    importFiles(await droppedFiles(e.dataTransfer), { to: z?.dataset.mode === "quick" ? here : null });
  });
}

// ---- Recently deleted: put things back, or delete them for good (carefully) ---------------------------

export async function openTrash() {
  let d;
  try { d = await api("GET", "/api/deleted"); } catch (err) { toast(err.message, "error"); return; }
  const day = 86400000;
  const box = h("div", { class: "trash-list flat-rows" }), opened = new Set();
  const draw = () => {
    if (!d.items.length) { setKids(box, h("p", { class: "hint" }, "Nothing here. Deleted files stay for 30 days, then they're removed for good.")); return; }
    setKids(box, h("section", { class: "inbox-section" },
      h("div", { class: "inbox-section-head" }, h("h3", {}, "Deleted", h("span", { class: "inbox-n" }, d.items.length.toLocaleString())),
        h("button", { class: "link-btn danger-link", type: "button",
          onclick: () => { closeDialog($("#confirm-dialog")); setTimeout(() => trashErase(d.items.map((i) => i.id), d.files, "everything"), 250); } },
        `Empty (${plural(d.files, "file")})`)),
      h("div", { class: "inbox-list" }, d.items.map((it) => {
        const left = Math.max(0, Math.ceil((it.expires * 1000 - Date.now()) / day));
        return flatRow({ key: it.id, opened, ico: "trash", title: it.what.split("/").pop() || it.what, sub: ["", `${plural(it.files, "file")} · ${fmtBytes(it.size)}`],
          says: left ? `Removed in ${plural(left, "day")}` : "Removed today",
          main: { label: "Put back", run: () => trashRestore([it.id]) },
          more: [{ icon: "trash", label: "Delete now", danger: true, run: () => trashErase([it.id], it.files, it.what) }],
          inside: () => h("dl", {}, fact("Was in", h("span", { dir: "auto", translate: "no" }, it.what)),
            fact("Deleted", new Date(it.deleted * 1000).toLocaleDateString())) });
      }))));
  };
  const trashRestore = async (ids) => {
    try {
      const r = await api("POST", "/api/deleted/restore", { ids });
      toast(r.failed ? `Put back ${r.moved}; ${r.failed} couldn't (something else has that name now)` : `Put back ${plural(r.moved, "file")}`, r.failed ? "error" : "success");
      d = r; draw(); afterFileChange([]);
    } catch (err) { toast(err.message, "error"); }
  };
  const trashErase = async (ids, files, what) => {
    // The one thing that can't be undone: type the number of files to confirm.
    const input = h("input", { type: "text", inputmode: "numeric", autocomplete: "off", placeholder: String(files), class: "rename-input" });
    setTimeout(() => input.focus(), 80);
    const ok = await ask({ title: `Delete ${what === "everything" ? "everything" : `“${what.split("/").pop()}”`} for good?`, danger: true,
      message: files === 1 ? "1 file will be erased from the disk. This can't be undone, not even from Activity. To confirm, type 1."
        : `${plural(files, "file")} will be erased from the disk. This can't be undone, not even from Activity. To confirm, type ${files}.`,
      details: h("label", { class: "field" }, h("span", { class: "field-label" }, "Number of files"), input), confirmLabel: "Delete permanently" });
    if (!ok) { openTrash(); return; }
    if (Number(input.value.trim()) !== files) { toast("That number doesn't match, so nothing was deleted.", "error"); openTrash(); return; }
    try {
      const r = await api("POST", "/api/deleted/erase", { ids, confirm: files });
      toast(`Deleted ${plural(r.erased, "file")} for good`, "success");
      refreshActivity();
    } catch (err) { toast(err.message, "error"); }
    openTrash();
  };
  draw();
  await ask({ title: "Recently deleted", confirmLabel: "Done", cancelLabel: null, // one way out: nothing here needs a choice
    message: d.items.length ? `${plural(d.files, "file")}, ${fmtBytes(d.size)}. Each item is removed for good ${d.keep_days} days after it was deleted.` : "",
    details: box });
}

// ---- Report a problem: the details a bug report needs, ready to paste into a GitHub issue -------------

const ISSUES_URL = "https://github.com/gavndev/codetta/issues/new";

function browserName() {
  const ua = navigator.userAgent;
  const os = /iPhone|iPad/.test(ua) ? "iOS" : /Android/.test(ua) ? "Android" : /Mac OS X/.test(ua) ? "macOS" : /Windows/.test(ua) ? "Windows" : /Linux/.test(ua) ? "Linux" : "";
  const b = /Brave/.test(ua) || navigator.brave ? "Brave" : /Edg\//.test(ua) ? "Edge" : /Firefox|FxiOS/.test(ua) ? "Firefox"
    : /CriOS|Chrome/.test(ua) ? "Chrome" : /Safari/.test(ua) ? "Safari" : "a browser";
  return [b, os && `on ${os}`].filter(Boolean).join(" ");
}

/** The version, the browser and recent warnings, as text for a bug report. */
export async function reportText() {
  const r = await api("GET", "/api/report");
  const env = [`Codetta ${r.version} (${r.install}, Python ${r.python}, ${r.system})`, `Browser: ${browserName()}`,
    `Library: ${r.tracks} tracks · Auto-match: ${r.tidy_up} · Connections: ${r.connections.join(", ") || "none"}`].join("\n");
  const log = r.log.map((l) => `${new Date(l.time * 1000).toISOString().slice(0, 19).replace("T", " ")} ${l.level.toUpperCase()} ${l.message}`).join("\n");
  return log ? `${env}\n\nRecent warnings:\n${log}` : env;
}

export async function openReport() {
  let text;
  try { text = await reportText(); } catch (err) { toast(err.message, "error"); return; }
  const env = text.split("\n\nRecent warnings:\n")[0];
  const box = h("textarea", { class: "report-text", rows: "8", spellcheck: "false", "aria-label": "Details for the report" });
  box.value = text;
  const copy = h("button", { class: "btn small", type: "button", onclick: () => copyText(box.value) }, "Copy details");
  const body = (details) => `**What happened?**\n\n\n**What did you expect instead?**\n\n\n**Steps to get there**\n1. \n\n---\n<details><summary>Details from Codetta</summary>\n\n\`\`\`\n${details}\n\`\`\`\n</details>\n`;
  const ok = await ask({ title: "Report a problem", confirmLabel: "Open GitHub", cancelLabel: "Close",
    message: "Thanks for helping! These details go into a new GitHub issue for you to finish. Look them over first: log lines can include file and folder names, so remove anything you'd rather not share.",
    details: h("div", { class: "report-sheet" }, box, h("div", { class: "report-actions" }, copy)) });
  if (!ok) return;
  let url = `${ISSUES_URL}?labels=bug&body=${encodeURIComponent(body(box.value))}`;
  if (url.length > 7500) url = `${ISSUES_URL}?labels=bug&body=${encodeURIComponent(body(`${env}\n\n(Paste the copied details here.)`))}`;
  window.open(url, "_blank", "noopener");
}
