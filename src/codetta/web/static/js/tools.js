// Batch tools: find & replace in tags, rename a folder, actions.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { keepItems, phoneMark } from "./onphone.js";
import { albumFoot, appLook, markLook } from "./applook.js";
import { deskLook } from "./appmode.js";
import { hideItem } from "./hidden.js";
import { ripChip } from "./rip.js";
import { renderYoursArtist } from "./artistpage.js";
import { dragScroll, $, ask, closeDialog, coverRatio, drawInBatches, fitCover, floatMenu, h, icon, openDialog, replay, setKids } from "./dom.js";
import { api } from "./api.js";
import { PART, apiInParts, jobNote, lookingIn, writingOn } from "./inparts.js";
import { connectionOn } from "./setup.js";
import { currentLanguage, t as tr } from "./i18n.js";
import { THUMB, TILE, changeLine, els, first, fmtDuration, fmtLabel, isListener, isSpecialPath, plural, runtime, state, toast, trackNo } from "./state.js";
import {
  discInfo, fold, folderCache, hashFor, loadFolder, mbFindButton, navigate, renderSearchHead,
  renderSelectionBar, selectAll, toggleSelect, updateRowStates, visibleTracks,
} from "./browse.js";
import { iconButton, renderMbBody, renderMbHead, selectButtons, skFindButton } from "./search.js";
import { canPlay, openTrack, syncPlayer, togglePlay } from "./player.js";
import { artUrlFor, fieldLabel } from "./editor.js";
import { refreshActivity } from "./activity.js";
import { openApply } from "./presets.js";
import { skReady } from "./inbox.js";
import { openOrganize, runTaggerScripts, updateHealthSlot } from "./library.js";
import { saveDownload } from "./backup.js";
import { clearMissing, showMissing } from "./missing.js";
import { openReplayGain, replayGainReady } from "./replaygain.js";
import { openFromNames } from "./fromnames.js";
import { openFillTag } from "./filltag.js";
import { openTracklist } from "./tracklist.js";
import { openCoverExport } from "./coverexport.js";
import { canFindLyrics, findLyricsFor } from "./findlyrics.js";
import { openQuality } from "./quality.js";
import { testAudio } from "./damage.js";
import { albumBio, albumCredits, artistAvatar, artistButton, artistHead } from "./artists.js";
import { albumBackdrop } from "./albumbg.js";
import { pickImport, quickImportFolder } from "./files.js";
import { scrubber } from "./scrubber.js";
import { loadPopular, popularStar } from "./popular.js";
import { albumCover as coverPlace, markPlace, shows } from "./shown.js";
import { albumExtras, albumMenuStars, albumTagRow, openRecreateMenu, qualityBadge, scrobbleItem, yoursLink, renderYoursBody, renderYoursFavourites, renderYoursLibrary, reorderGrip, yoursHead, yoursView, playlistTools, reordering, setReorder } from "./yours.js";
import { moreSongs, renderYoursGenre, songsShown } from "./genrepage.js";
import { playlistCoverUrl } from "./playlistpage.js";
import { openAddSongs } from "./addsongs.js";
import { readyLists } from "./sidemenu.js";
import { sharedCoverUrl, sharingButton } from "./sharing.js";
import { renderYoursStats } from "./stats.js";
import { activityKey, renderActivityPage } from "./activitypage.js";
import { heartButton } from "./hearts.js";
import { keepTogether, copySelected, pasteSelected } from "./selection.js";
import { openCoverView } from "./coverview.js";
import { animate, animateLater, forgetMotion, motionKnown, setAppleMotion } from "./motion.js";

/** The album's cover at its own shape: square, taller (an obi, a cassette J-card) or wider (a long sleeve).
 *  A tap shows it full size. */
function albumCover(t, title = "") {
  const src = artUrlFor(t); // the picture as it is in the file, for the full-size view
  // On the page, a 600 px copy: a cover inside a song is often 3,000 px and several MB, which a
  // phone would download (and draw top to bottom) just to show it at 100 px.
  const img = h("img", { class: "album-cover", src: artUrlFor(t, 600), alt: "", decoding: "async" });
  img.style.setProperty("--ar", String(coverRatio(t.art)));
  const size = t.art?.width && t.art?.height ? `${t.art.width} × ${t.art.height}` : "";
  if (!t.art?.width) {
    img.addEventListener("load", () => {
      img.style.setProperty("--ar", String(coverRatio({ width: img.naturalWidth, height: img.naturalHeight })));
    }, { once: true });
  }
  const btn = h("button", { class: "album-cover-btn", type: "button", "aria-label": "Show the cover full size", title: "Show full size",
    onclick: () => openCoverView(src, { title, caption: size, preview: img.src,
      // The Library: where an album's files are looked after, so where you add an animated cover.
      extra: !isListener() && !motionKnown(t.path)?.src ? motionAdder(t.path) : null }) }, img);
  animate(btn, t.path, { main: true }); // the album's animated cover, if it has one
  return btn;
}

const libraryRoots = () => new Set((state.status?.music_folders || []).map((x) => x.name));
export const isLibraryRoot = (path) => !!path && !path.includes("/") && libraryRoots().has(path);

/** An artist's folder: directly under the library root, or directly under a mounted/linked library folder. */
const isArtistFolder = (f) => {
  if (f.search || f.mb || f.yours || !f.path || isSpecialPath(f.path) || isLibraryRoot(f.path)) return false;
  const parts = f.path.split("/");
  const atArtistDepth = parts.length === 1 || (parts.length === 2 && isLibraryRoot(parts[0]));
  return atArtistDepth && f.folders.length > 0 && f.tracks.length <= 2;
};

// ---- Batch tools: find & replace in tags, rename a folder, actions -----------------------------------

/** The folder page's batch tools (icon buttons on computers, a "…" menu on phones). */
function folderTools(f) {
  const keep = f.tracks.length && !f.mb ? keepItems((fn) => () => fn(songsOf(f)), songsOf(f), { kind: f.yours?.view === "mix" ? "mix" : f.yours && f.yours.view !== "album" ? "songs" : "album" }) : []; // on the phone, in its app
  if (isListener()) return keep; // every folder tool changes files: the owner's
  // Worked out as a tool is pressed: the songs that are ticked, or else every song on the page.
  const on = (tool, folder = { folder: state.path }) => () => {
    const ticked = [...state.selected];
    if (ticked.length) { tool({ paths: ticked }, plural(ticked.length, "selected song")); return; }
    const all = f.tracks.map((t) => t.path);
    if (f.search || f.yours) tool({ paths: all }, plural(all.length, f.yours ? "song" : "result"));
    else tool(!folder.recursive && all.length > PART ? { paths: all } : folder, "this folder");
  };
  return [
    ...keep,
    (f.tracks.length || f.folders.length) && !(f.search || f.yours) && !f.mb ? { icon: "layers", label: "Organize", run: openOrganize, primary: true,
      title: "Rename and move files into folders from their tags (you see everything first)" } : null,
    f.tracks.length ? { icon: "replace", label: "Find & replace", run: on(openReplace), primary: true, group: "Fix tags",
      title: "Find & replace in the tags of these songs (you see every change first)" } : null,
    replayGainReady() && (f.tracks.length || (f.folders.length && !(f.search || f.yours) && !f.mb)) && !f.mb
      ? { icon: "volume", label: "ReplayGain", group: "Fix tags", run: on(openReplayGain),
        title: "Even out the volume: measure loudness and write ReplayGain tags (you see every value first)" } : null,
    f.tracks.length && !f.mb ? { icon: "copy", label: "Copy tags", group: "Fix tags", run: () => copySelected(songsOf(f).slice(0, PART)),
      title: "Pick tags from these songs to paste onto others" } : null,
    f.tracks.length && !f.mb && state.clipboard ? { icon: "paste", label: `Paste ${plural(Object.keys(state.clipboard.tags).length, "tag")}`, group: "Fix tags",
      run: () => pasteSelected(songsOf(f)), title: "Paste the copied tags onto every song here (you see them first)" } : null,
    f.tracks.length > 1 && !(f.search || f.yours) && !f.mb ? { icon: "disc", label: "Keep as one album", group: "Fix tags", run: keepTogether,
      title: "When some songs show up as a separate album: gives every song here the same album tags (you see every change first)" } : null,
    f.tracks.length ? { icon: "tag", label: "Tags from file names", group: "Fix tags", run: on(openFromNames),
      title: "Fill in tags from file and folder names with a pattern (you see every change first)" } : null,
    f.tracks.length ? { icon: "tag", label: "Fill a tag", group: "Fix tags", run: on(openFillTag),
      title: "Fill one tag from the others with a pattern, like sort names from $swapprefix({albumartist}) (you see every change first)" } : null,
    f.tracks.length && !(f.search || f.yours) ? { icon: "paste", label: "Paste a tracklist", group: "Fix tags", run: on(openTracklist),
      title: "Titles and numbers from a tracklist you paste (Discogs, Bandcamp, Wikipedia…), paired with the files" } : null,
    f.tracks.length && !f.mb && canFindLyrics() ? { icon: "lyrics", label: "Find lyrics", group: "Fix tags", run: on(findLyricsFor),
      title: "Look on LRCLIB for the songs here that have no lyrics, or none in time with the music" } : null,
    // On an album's own page too: that's where people look for what to do with its cover.
    (f.tracks.length || f.folders.length) && !f.search && (!f.yours || f.yours.view === "album") && !f.mb
      ? { icon: "folder", label: "Save covers as files", group: f.yours ? "Fix tags" : "Folder", run: on(openCoverExport),
        title: "Save the cover as cover.jpg in the album's folder, and take it out of the songs to make them smaller if you like" } : null,
    f.tracks.length || (state.path && f.folders.length && !(f.search || f.yours || isLibraryRoot(f.path))) && !f.mb ? { icon: "chart", label: "Check quality", group: "Folder",
      run: on((songs) => openQuality(songs)), title: "Is it really lossless, or made from an MP3 or an AAC?" } : null,
    f.tracks.length || (state.path && f.folders.length && !(f.search || f.yours || isLibraryRoot(f.path))) && !f.mb ? { icon: "pulse", label: "Test audio", group: "Folder",
      run: on((target) => testAudio({ ...target, recursive: true })), title: "Play these songs through and say if any are cut short or damaged" } : null,
    f.tracks.length || f.folders.length ? { icon: "code", label: "Run tagger scripts", group: "Fix tags", run: on(runTaggerScripts, { folder: state.path, recursive: true }),
      title: "Picard's tagger scripts from Settings → Library, on these songs (you see every change first)" } : null,
    f.tracks.length ? { icon: "wand", label: "Actions", group: "Fix tags", run: on(openActions),
      title: "Clean up titles, Title Case and trim spaces (you see every change first)" } : null,
    f.tracks.length && !f.mb ? { icon: "trash", label: "Wipe all tags", group: "Danger", danger: true, run: on(wipeTags),
      title: "Remove every tag from these songs (asks twice; Activity can undo it)" } : null,
    state.path && !(f.search || f.yours) && !f.mb ? { icon: "rename", label: "Rename folder", group: "Folder", run: renameFolder, title: "Rename this folder" } : null,
    !state.path && !f.mb ? { icon: "history", label: "Activity", group: "Folder", run: () => navigate(activityKey()),
      title: "Every change Codetta made, with Undo" } : null,
    (f.tracks.length || f.folders.length) && !(f.search || f.yours) && !f.mb
      ? { icon: "download", label: "Download tags", group: "Folder", run: () => exportFolder(state.path),
        title: "Every song in this folder with its tags, as a spreadsheet (CSV)" } : null,
    !(f.search || f.yours || f.mb) && !isSpecialPath(f.path) ? { icon: "upload", label: "Quick import here", group: "Folder", run: () => pickImport({ quick: true }),
      title: quickImportFolder() ? "Add music to this folder as it is: no matching, nothing moved" : "Add music to the top of your library as it is: no matching, nothing moved" } : null,
    !f.mb ? { icon: "inbox", label: "Import and match", group: "Folder", run: () => pickImport(),
      title: "Add music to your inbox (or Imported), matched and placed like new music" } : null,
    !f.mb ? { icon: "refresh", label: "Refresh library", group: "Folder", run: () => refreshLibrary(),
      title: "Show music added, moved or changed outside Codetta (a file manager, a sync)" } : null,
    !(f.search || f.yours) && !f.mb ? { icon: "plus", label: "New folder", group: "Folder", run: newFolderHere, title: "Make a new folder in here" } : null,
    state.path && !(f.search || f.yours) && !f.mb && !isSpecialPath(state.path) && (f.tracks.length || f.folders.length)
      ? { icon: "download", label: "Download as .zip", group: "Folder", run: () => downloadZip(state.path), title: "Download this folder as a .zip file" } : null,
    state.path && !(f.search || f.yours) && !f.mb && !isSpecialPath(state.path) && !isLibraryRoot(state.path) ? hideHere(state.path) : null,
  ].filter(Boolean).sort((a, b) => GROUPS.indexOf(a.group) - GROUPS.indexOf(b.group));
}

const hideHere = (path) => { const item = hideItem({ path }, path.split("/").pop()); return item && { ...item, group: "Folder" }; };

// What you'd reach for less often is a page further in, so the menu itself stays short enough to read.
const RARER = [
  { group: "Fix tags", label: "More tag tools", icon: "tag", has: new Set(["volume", "copy", "code"]), also: (t) => /^Paste \d/.test(t.label) },
  { group: "Folder", label: "More", icon: "more", has: new Set(["refresh"]), also: (t) => t.label === "Download tags" || t.label === "Save covers as files" || /^(Hide from|Show to) listeners$/.test(t.label) },
];
function tuckAway(tools) {
  let out = tools;
  for (const r of RARER) {
    const rare = out.filter((t) => t.group === r.group && (r.has.has(t.icon) || r.also(t)));
    if (rare.length < 2) continue; // a page for one thing is only another tap
    out = out.filter((t) => !rare.includes(t));
    const last = out.map((t) => t.group).lastIndexOf(r.group);
    const at = last >= 0 ? last + 1 : out.findLastIndex((t) => GROUPS.indexOf(t.group) < GROUPS.indexOf(r.group)) + 1;
    out = out.toSpliced(at, 0, { icon: r.icon, label: r.label, group: r.group, items: rare.map((t) => ({ ...t, group: undefined })) });
  }
  return out;
}
const songsOf = (f) => (state.selected.size ? [...state.selected] : f.tracks.filter((t) => !t.error).map((t) => t.path));

/** On an album's page: take Apple's animated cover away when it's the wrong album, or bring it back.
 *  Worked out as the menu opens: the cover asks for it after the page is drawn. */
function motionTools(f) {
  const path = !isListener() && !f.search && (!f.yours || f.yours.view === "album") ? f.tracks.find((t) => !t.error)?.path : null;
  const m = path ? motionKnown(path) : null;
  const run = (on) => async () => {
    try {
      const r = await setAppleMotion(path, on);
      toast(on ? (r.src ? "The animated cover is back." : "Looking for the animated cover again: it shows when you next open the album.")
        : "Animated cover removed. Codetta won't look for Apple's for this album again.");
    } catch (err) { toast(err.message, "error"); }
  };
  if (m?.source === "apple") {
    return [{ icon: "close", label: "Remove animated cover", group: "Fix tags", run: run(false),
      title: "Apple Music's animated cover is of another album: remove it, and don't look for it again" }];
  }
  if (m?.removed) return [{ icon: "spark", label: "Bring back animated cover", group: "Fix tags", run: run(true), title: "Look for Apple Music's animated cover again" }];
  return [];
}
const GROUPS = [undefined, "Fix tags", "Folder", "Danger"]; // menu order: ungrouped (Organize) first

const sizeText = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);

function clickDownload(href, name) {
  const a = h("a", { href, download: name || "", hidden: true });
  document.body.append(a);
  a.click();
  a.remove();
}

/** Download one track as it is. */
export function downloadFile(path) {
  clickDownload(`/api/files/download?path=${encodeURIComponent(path)}`, path.split("/").pop());
}

/** Download a selection: one track as it is, several as one .zip (lyrics files come along). */
export async function downloadSelection(paths) {
  if (paths.length === 1) { downloadFile(paths[0]); return; }
  try {
    const d = await api("POST", "/api/files/zip", { paths });
    clickDownload(d.url, d.name);
    toast(`Zipping ${plural(d.files, "file")} (${sizeText(d.size)}). It downloads as it's made.`, "success");
  } catch (err) { toast(err.message, "error"); }
}

/** Download a folder as a .zip. The server streams it, so the browser's own download shows the progress. */
export async function downloadZip(path) {
  let info;
  try { info = await api("GET", `/api/files/info?path=${encodeURIComponent(path)}`); } catch (err) { toast(err.message, "error"); return; }
  if (!info.files) { toast("That folder is empty, so there's nothing to zip up.", "error"); return; }
  clickDownload(`/api/folders/zip?path=${encodeURIComponent(path)}`, `${info.name || "Music"}.zip`);
  toast(`Zipping “${info.name}” (${plural(info.files, "file")}, ${sizeText(info.size)}). It downloads as it's made.`, "success");
}

/** Wipe all tags: asked twice, centre stage, because it leaves the tracks with nothing. */
async function wipeTags(target) {
  let info;
  try { info = await apiInParts("POST", "/api/tags/wipe", { ...target, dry_run: true }); } catch (err) { toast(err.message, "error"); return; }
  if (!info.changing) { toast(info.tracks ? "These songs have no tags to wipe." : "There are no songs here.", "success"); return; }
  const n = plural(info.changing, "song");
  if (!await ask({ title: "Wipe all tags?", cls: "confirm-center", danger: true, confirmLabel: "Continue",
    message: `Every tag on ${n} is removed: titles, artists, album, track numbers, genres, lyrics and MusicBrainz IDs. The audio and the cover stay.`,
    details: info.tracks > info.changing ? h("p", { class: "hint" }, `Songs here that already have no tags: ${info.tracks - info.changing}.`) : null })) return;
  if (!await ask({ title: "Are you sure?", cls: "confirm-center wipe-final-step", danger: true, confirmLabel: `Wipe ${n}`,
    details: h("div", { class: "wipe-final" },
      h("span", { class: "wipe-ico", "aria-hidden": "true" }, icon("trash")),
      h("p", {}, `${n} will have no title, artist or album. Music apps will show them as unknown until you tag them again.`),
      h("p", { class: "hint" }, "You can undo this from Activity.")) })) return;
  const note = jobNote("Writing… {done} of {total}");
  try {
    const r = await apiInParts("POST", "/api/tags/wipe", { ...target, dry_run: false }, { progress: note.progress });
    toast(r.failed ? `Wiped ${plural(r.changed, "song")}, ${r.failed} couldn't be changed` : `Wiped the tags from ${plural(r.changed, "song")}`, r.failed ? "error" : "success");
    folderCache.clear(); folderCovers.clear();
    refreshActivity();
    loadFolder(state.path, { keepScroll: true });
  } catch (err) { toast(err.message, "error"); } finally { note.end(); }
}

/** Fill ``menu`` with ``items``: a tool, "-" for a line, or {node} drawn by whoever asked for it (a song's stars).
 *  Tools that name a group get a small heading above the first of them. One with ``items`` of its own opens them
 *  as a page in the same menu, with a way back. {tiles} is a row of buttons. ``close`` runs before a tool does; ``place`` after a page changes. */
export function fillMenu(menu, items, close, place = () => {}) {
  const draw = (list, parent = null, dir = "", focus = null) => {
    // Lines around a group left empty (its items don't apply here) don't double up.
    const shown = list.filter(Boolean).filter((t, i, all) => t !== "-" || (i > 0 && all[i - 1] !== "-" && i < all.length - 1));
    setKids(menu,
      parent ? h("button", { class: "tools-item tools-back", type: "button", role: "menuitem", "aria-label": tr("Back from {name}", { name: tr(parent.label) }),
        onclick: (e) => draw(items, null, "back", e.detail === 0 ? parent.label : null) }, icon("chevron"), parent.label) : null,
      shown.flatMap((t, i) => [
        t.group && t.group !== shown[i - 1]?.group ? h("div", { class: "tools-head", role: "presentation" }, t.group) : null,
        t === "-" ? h("div", { class: "ctx-sep", role: "separator" })
          : t.node ? t.node
          : t.tiles ? h("div", { class: "menu-tiles", role: "group" }, t.tiles.map((b) => h("button", { class: `menu-tile${b.on ? " on" : ""}`, type: "button",
            role: "menuitem", "aria-label": b.label, title: b.label, "data-item": b.label, onclick: () => { close(); b.run(); } }, icon(b.icon), h("span", {}, b.short))))
          : h("button", { class: `tools-item${t.danger ? " danger" : ""}${t.items ? " tools-page" : ""}`, type: "button", role: "menuitem", title: t.title || null,
            "aria-haspopup": t.items ? "menu" : null, "data-item": t.label,
            onclick: (e) => { if (t.items) draw(t.items, t, "forward", e.detail === 0 ? "" : null); else { close(); t.run(); } } },
          icon(t.icon), h("span", { class: "tools-label", translate: t.own ? "no" : null, dir: t.own ? "auto" : null }, t.label), t.items ? icon("chevron") : null)]));
    if (!dir) return;
    menu.scrollTop = 0;
    place();
    menu.classList.remove("opening", "page-forward", "page-back");
    replay(menu, `page-${dir}`);
    // From the keyboard: on to the first item, and back to where you came from.
    if (focus !== null) (focus ? [...menu.children].find((b) => b.dataset.item === focus) : menu.children[1])?.focus();
  };
  draw(items);
}

const opener = new WeakMap(); // an open menu -> its button
export function openToolsMenu(anchor, tools) {
  const menu = h("div", { class: "tools-menu", role: "menu" });
  fillMenu(menu, tools, () => menu.remove(), () => placeMenu(anchor, menu));
  popMenu(anchor, menu);
}

/** Show ``menu`` (class "tools-menu") under ``anchor``, kept on screen; a tap outside closes it. */
/** Show ``menu`` by the button that opens it. The same button closes it: one tap opens, the next one closes. */
export function popMenu(anchor, menu) {
  const open = document.querySelector(".tools-menu"), mine = open && opener.get(open) === anchor;
  open?.remove();
  if (mine) return;
  opener.set(menu, anchor);
  floatMenu(menu, anchor);
  placeMenu(anchor, menu);
  replay(menu, "opening");
  const gone = () => { menu.remove(); document.removeEventListener("pointerdown", close, true); document.removeEventListener("keydown", esc, true); };
  const close = (e) => { if (!menu.isConnected || (!menu.contains(e.target) && !anchor.contains(e.target))) gone(); }; // its own button: the tap that follows closes it
  const esc = (e) => {
    if (!menu.isConnected) { gone(); return; }
    if (e.key !== "Escape") return;
    e.preventDefault(); e.stopPropagation(); // the menu, not the window it's in
    gone();
    anchor.focus?.({ preventScroll: true });
  };
  setTimeout(() => document.addEventListener("pointerdown", close, true), 0);
  document.addEventListener("keydown", esc, true);
}

function placeMenu(anchor, menu) {
  const r = anchor.getBoundingClientRect();
  menu.style.maxHeight = "";
  menu.style.top = `${r.bottom + 8}px`;
  const left = Math.min(Math.max(12, r.left), window.innerWidth - menu.offsetWidth - 12);  // stays on screen
  menu.style.left = `${left}px`;
  // The phone's bottom pill (and the selection bar) cover the bottom of the screen: the menu stops above them.
  const bars = [...document.querySelectorAll(".tabbar, .selection-bar")].map((b) => b.getBoundingClientRect())
    .filter((b) => b.height && b.top < window.innerHeight);
  const floor = Math.min(window.innerHeight, ...bars.map((b) => b.top));
  // No room below: open upwards instead.
  const over = r.top - 16, under = floor - (r.bottom + 8) - 12;
  const up = menu.offsetHeight > under + 4 && over > under; // it fits on neither side: the one with more room
  if (up) menu.style.top = `${r.top - 8 - Math.min(menu.offsetHeight, Math.max(160, over))}px`;
  // Taller than the room it has (a long menu on a phone): it scrolls instead of running under the pill.
  const room = up ? over : under;
  if (menu.offsetHeight > room) menu.style.maxHeight = `${Math.max(160, room)}px`;
  menu.style.transformOrigin = `${up ? "bottom" : "top"} ${left > r.left - 1 ? "left" : "right"}`;
}

const act = { target: null, label: "", data: null, chosen: null, options: {}, token: 0 };

export async function openActions(target, label) {
  act.target = target; act.label = label; act.chosen = null;
  openDialog($("#actions-dialog"));
  setKids($("#actions-body"), h("p", { class: "loading" }, "Loading…"));
  setKids($("#actions-foot"));
  try { act.data = await api("GET", "/api/plugins"); } catch (err) { setKids($("#actions-body"), h("div", { class: "error-box" }, err.message)); return; }
  renderActions();
}

function renderActions() {
  const d = act.data;
  const byPlugin = new Map();
  for (const a of d.actions) { if (!byPlugin.has(a.plugin)) byPlugin.set(a.plugin, []); byPlugin.get(a.plugin).push(a); }
  const name = (pid) => d.plugins.find((p) => p.id === pid)?.name || pid;
  setKids($("#actions-body"),
    h("p", { class: "mb-lead" }, `On ${act.label}. Pick one to see what it would change; nothing is written until you say so.`),
    [...byPlugin].map(([pid, list]) => h("section", { class: "act-group" },
      h("h3", { class: "mbx-h" }, name(pid)),
      h("div", { class: "act-list" }, list.map((a) => h("button", { class: `act-item${act.chosen === a.id ? " on" : ""}`, type: "button",
        onclick: () => chooseAction(a.id) },
        h("strong", {}, a.label), a.description ? h("span", {}, a.description) : null))))),
    h("div", { class: "act-options", id: "act-options" }, actionOptions()),
    h("div", { class: "rep-preview", id: "act-preview" }, null));
  setKids($("#actions-foot"), h("span", { class: "spacer" }),
    h("button", { class: "btn", type: "button", "data-close": true }, "Cancel"),
    h("button", { class: "btn primary", type: "button", id: "act-apply", disabled: true, onclick: applyAction }, "Write"));
}

/** Dropdowns for the chosen action's choices (case, which tags, separator...). */
function actionOptions() {
  const a = act.data?.actions.find((x) => x.id === act.chosen);
  if (!a?.options?.length) return null;
  return a.options.map((o) => {
    const sel = h("select", { name: `act-${o.id}` }, o.choices.map(([v, label]) =>
      h("option", { value: v, selected: (act.options[o.id] ?? o.choices[0][0]) === v }, label)));
    sel.addEventListener("change", () => { act.options[o.id] = sel.value; previewAction(); });
    return h("label", { class: "field" }, h("span", { class: "field-label" }, o.label), sel);
  });
}

async function chooseAction(id) {
  if (act.chosen !== id) act.options = {};
  act.chosen = id;
  renderActions();
  previewAction();
}

async function previewAction() {
  const id = act.chosen;
  const box = $("#act-preview");
  const go = $("#act-apply");
  const token = ++act.token;
  setKids(box, h("p", { class: "hint mbx-wait" }, h("span", { class: "spinner", "aria-hidden": "true" }), "Looking…"));
  try {
    const d = await apiInParts("POST", `/api/actions/${encodeURIComponent(id)}/run`, { ...act.target, options: act.options, dry_run: true },
      { progress: lookingIn(box), stopped: () => token !== act.token || !$("#actions-dialog").open });
    if (!d || token !== act.token) return;
    go.disabled = !d.changing;
    go.textContent = d.changing ? `Write to ${plural(d.changing, "song")}` : "Write";
    setKids(box,
      h("p", { class: "rep-count" }, changeLine(d)),
      d.preview.length ? h("ul", { class: "rep-list" }, d.preview.slice(0, 200).map((p) => h("li", {},
        h("span", { class: "rep-file", dir: "auto" }, p.path.split("/").pop()),
        p.changes.map((ch) => h("span", { class: "rep-change" }, h("b", {}, fieldLabel(ch.key)), " ",
          h("del", { dir: "auto" }, ch.old), " → ", h("ins", { dir: "auto" }, ch.new || "(empty)")))))) : null,
      d.changing > Math.min(200, d.preview.length) ? h("p", { class: "hint" }, `…and ${d.changing - Math.min(200, d.preview.length)} more`) : null);
  } catch (err) {
    if (token !== act.token) return;
    setKids(box, h("p", { class: "field-error" }, err.message));
  }
}

async function applyAction() {
  const go = $("#act-apply");
  go.disabled = true; go.textContent = "Applying…";
  try {
    const d = await apiInParts("POST", `/api/actions/${encodeURIComponent(act.chosen)}/run`, { ...act.target, options: act.options, dry_run: false }, { progress: writingOn(go) });
    closeDialog($("#actions-dialog"));
    toast(d.failed ? `Changed ${d.changed}, ${d.failed} couldn't be changed` : `Changed ${plural(d.changed, "song")}`, d.failed ? "error" : "success");
    folderCache.clear(); folderCovers.clear();
    refreshActivity();
    loadFolder(state.path, { keepScroll: true });
  } catch (err) { toast(err.message, "error"); go.disabled = false; go.textContent = "Write"; }
}

const rep = { target: null, label: "", timer: null, token: 0, data: null };
const REPLACE_FIELD_CHOICES = [["", "All text fields"], ["title", "Title"], ["artist", "Artist"], ["album", "Album"],
  ["albumartist", "Album artist"], ["genre", "Genre"], ["comment", "Comment"]];

export function openReplace(target, label) {
  rep.target = target; rep.label = label; rep.data = null;
  const f = {};
  f.find = h("input", { type: "text", placeholder: "Find, e.g. (Official Audio)", maxlength: "200", dir: "auto", spellcheck: "false", autocomplete: "off" });
  f.replace = h("input", { type: "text", placeholder: "Replace with (leave empty to remove it)", maxlength: "500", dir: "auto", spellcheck: "false", autocomplete: "off" });
  f.field = h("select", {}, REPLACE_FIELD_CHOICES.map(([v, l]) => h("option", { value: v }, l)));
  f.case = h("input", { type: "checkbox" });
  f.regex = h("input", { type: "checkbox" });
  rep.fields = f;
  for (const el of [f.find, f.replace, f.field, f.case, f.regex]) el.addEventListener("input", () => replacePreviewSoon());
  for (const el of [f.field, f.case, f.regex]) el.addEventListener("change", () => replacePreviewSoon());
  setKids($("#replace-body"),
    h("p", { class: "mb-lead" }, `In the tags of ${label}. You see every change before anything is written, and Activity can undo it.`),
    h("div", { class: "rep-grid" },
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Find"), f.find),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Replace with"), f.replace),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "In"), f.field)),
    h("div", { class: "rep-options" },
      h("label", { class: "rep-check" }, f.case, "Match case"),
      h("label", { class: "rep-check", title: "Regular expression: \\d+ for numbers, (…) and \\1 to keep parts" }, f.regex, "Pattern (regex)")),
    h("div", { class: "rep-preview", id: "rep-preview" }, h("p", { class: "hint" }, "Type what to find to see the changes.")));
  setKids($("#replace-foot"), h("span", { class: "spacer" }),
    h("button", { class: "btn", type: "button", "data-close": true }, "Cancel"),
    h("button", { class: "btn primary", type: "button", id: "rep-apply", disabled: true, onclick: applyReplace }, "Replace"));
  openDialog($("#replace-dialog"));
  f.find.focus();
}

function replaceBody(dryRun) {
  const f = rep.fields;
  return { ...rep.target, find: f.find.value, replace: f.replace.value, fields: f.field.value ? [f.field.value] : null,
    match_case: f.case.checked, regex: f.regex.checked, dry_run: dryRun };
}

function replacePreviewSoon() {
  clearTimeout(rep.timer);
  rep.timer = setTimeout(replacePreview, 300);
}

async function replacePreview() {
  const box = $("#rep-preview");
  const go = $("#rep-apply");
  if (!rep.fields.find.value) { setKids(box, h("p", { class: "hint" }, "Type what to find to see the changes.")); go.disabled = true; return; }
  const token = ++rep.token;
  setKids(box, h("p", { class: "hint mbx-wait" }, h("span", { class: "spinner", "aria-hidden": "true" }), "Looking…"));
  try {
    const d = await apiInParts("POST", "/api/tracks/replace", replaceBody(true),
      { progress: lookingIn(box), stopped: () => token !== rep.token || !$("#replace-dialog").open });
    if (!d || token !== rep.token) return;
    rep.data = d;
    go.disabled = !d.changing;
    go.textContent = d.changing ? `Replace in ${plural(d.changing, "song")}` : "Replace";
    setKids(box,
      h("p", { class: "rep-count" }, changeLine(d)),
      d.preview.length ? h("ul", { class: "rep-list" }, d.preview.slice(0, 200).map((p) => h("li", {},
        h("span", { class: "rep-file", dir: "auto" }, p.path.split("/").pop()),
        p.changes.map((ch) => h("span", { class: "rep-change" }, h("b", {}, fieldLabel(ch.key)), " ",
          h("del", { dir: "auto" }, ch.old), " → ", h("ins", { dir: "auto" }, ch.new || "(empty)")))))) : null,
      d.changing > Math.min(200, d.preview.length) ? h("p", { class: "hint" }, `…and ${d.changing - Math.min(200, d.preview.length)} more`) : null);
  } catch (err) {
    if (token !== rep.token) return;
    go.disabled = true;
    setKids(box, h("p", { class: "field-error" }, err.message));
  }
}

async function applyReplace() {
  const go = $("#rep-apply");
  go.disabled = true; go.textContent = "Replacing…";
  try {
    const d = await apiInParts("POST", "/api/tracks/replace", replaceBody(false), { progress: writingOn(go) });
    closeDialog($("#replace-dialog"));
    toast(d.failed ? `Changed ${d.changed}, ${d.failed} couldn't be changed` : `Changed ${plural(d.changed, "song")}`, d.failed ? "error" : "success");
    folderCache.clear(); folderCovers.clear();
    refreshActivity();
    loadFolder(state.path, { keepScroll: true });
  } catch (err) { toast(err.message, "error"); go.disabled = false; go.textContent = "Replace"; }
}

/** Make a folder inside ``parent`` (asks for its name). Returns its path, or null. */
export async function makeFolder(parent, name) {
  try {
    const r = await api("POST", "/api/folders/new", { parent, name });
    folderCache.clear(); folderCovers.clear();
    refreshActivity();
    return r.path;
  } catch (err) { toast(err.message, "error"); return null; }
}

async function newFolderHere() {
  const input = h("input", { type: "text", maxlength: "255", dir: "auto", spellcheck: "false", autocomplete: "off", class: "rename-input",
    placeholder: "Folder name" });
  setTimeout(() => input.focus(), 80);
  const where = state.path ? `“${state.path.split("/").pop()}”` : "your library";
  const ok = await ask({ title: "New folder", message: `A new, empty folder in ${where}. Activity can undo it while it's still empty.`,
    details: h("label", { class: "field" }, h("span", { class: "field-label" }, "Name"), input), confirmLabel: "Make folder" });
  const name = input.value.trim();
  if (!ok || !name) return;
  const path = await makeFolder(state.path, name);
  if (path) { toast(`Made “${path.split("/").pop()}”`, "success"); navigate(path); }
}

async function renameFolder() {
  const current = state.path.split("/").pop();
  const input = h("input", { type: "text", value: current, maxlength: "255", dir: "auto", spellcheck: "false", autocomplete: "off", class: "rename-input" });
  setTimeout(() => { input.focus(); input.select(); }, 80);
  const ok = await ask({ title: "Rename folder", message: "Every file moves with it. Nothing is overwritten, and Activity can undo it.",
    details: h("label", { class: "field" }, h("span", { class: "field-label" }, "New name"), input), confirmLabel: "Rename" });
  const name = input.value.trim();
  if (!ok || !name || name === current) return;
  try {
    const r = await api("POST", "/api/folders/rename", { path: state.path, name });
    toast(r.failed ? `Moved ${r.moved}, ${r.failed} couldn't move` : `Renamed to “${r.path.split("/").pop()}”`, r.failed ? "error" : "success");
    folderCache.clear(); folderCovers.clear();
    refreshActivity();
    navigate(r.path);
  } catch (err) { toast(err.message, "error"); }
}

export function renderFolderHead() {
  const f = state.folder;
  if (!f) return;
  updateHealthSlot(); // only on the Library page itself
  markLook();
  const covered = appLook() && f.yours?.view === "album" && f.yours.album?.cover;
  const [bio, inLibrary] = covered ? albumExtras(f) : [], onTop = covered && deskLook(); // a computer has room for the bio over Play
  albumFoot(onTop ? null : bio, inLibrary);
  document.querySelector("#look-top")?.remove();
  if (f.yours) {
    // An album's page also has "Scrobbling…" (everyone's, listeners too: it's about their own plays).
    const album = f.yours.view === "album" ? f.yours.album : null;
    const playlist = f.yours.view === "playlist", mix = f.yours.view === "mix" ? f.yours.mix : null;
    const rename = () => els.folderHead.querySelector(".genre-rename"); // a genre's page: a button there, in ⋯ on a phone
    const renameHere = () => (rename() && !isListener() ? [{ icon: "rename", label: "Rename", title: "Rename this genre on every song, or merge it into another", run: () => rename()?.click() }] : []);
    const tools = [album?.id ? scrobbleItem(album.id, album.name) : null,
      album?.id ? hideItem({ album: album.id }, album.name) : null,
      ...!f.tracks.length || playlist ? [] : album || f.yours.view === "shared" ? folderTools(f).map((t) => ({ ...t, primary: false })) : folderTools(f)].filter(Boolean);
    const openPlaylistMenu = async (e) => {
      const at = e.currentTarget;
      await readyLists(String(f.yours.id));
      if (at.isConnected) openToolsMenu(at, playlistTools(f, folderTools(f)));
    };
    els.folderHead.replaceChildren(yoursHead(f), ...!f.tracks.length && !playlist ? [] : [h("div", { class: "folder-actions" },
      ...tools.filter((t) => t.primary).map((t) => iconButton(t.icon, t.label, t.run, { title: t.title, cls: "tool-desktop tool-labelled" })),
      tools.some((t) => !t.primary) ? iconButton("more", "More", (e) => openToolsMenu(e.currentTarget, tuckAway([...tools.filter((t) => !t.primary), ...motionTools(f)])),
        { title: "More for these songs", cls: "tool-desktop tool-labelled" }) : null,
      tools.length ? iconButton("more", "More", (e) => openToolsMenu(e.currentTarget, [...covered ? albumMenuStars(f) : [], ...tuckAway([...renameHere(), ...tools, ...motionTools(f)])]), { cls: "tool-more" }) : null,
      playlist ? iconButton("more", "More", openPlaylistMenu, { title: "More for this playlist", cls: "tool-labelled pl-more" }) : null,
      reordering() ? h("button", { class: "btn primary", type: "button", onclick: () => setReorder(false) }, icon("check"), "Done")
        : playlist && f.tracks.length ? h("button", { class: "btn pl-add", type: "button", onclick: () => openAddSongs(f) }, icon("plus"), "Add songs") : null,
      playlist ? sharingButton(String(f.yours.id), f.name, { shared: f.yours.shared })
        : mix ? sharingButton(mix.id, mix.name, { shared: mix.shared, mix: mix.family !== "smart" }) : null,
      // A mix's page: draw it again, or give it its own length and leanings.
      f.yours.view === "mix" && f.yours.mix?.recreate ? iconButton("refresh", "Recreate", (e) => openRecreateMenu(e.currentTarget, f.yours.mix),
        { title: "Fresh picks now, or this mix's own length and leanings", cls: "tool-labelled" }) : null,
      selectButtons(f),
      f.yours.view === "album" && f.yours.album?.folder != null
        ? h("a", { class: "btn phone-only show-in-lib owner-only", href: hashFor(f.yours.album.folder), title: "Open the album's folder, to edit its tags" }, icon("folder"), "Show in Library") : null)]);
    // A genre's page has a bio under its buttons: the tools go in the same row as Play. A phone has no room
    // there, so they end the line under the bio instead of taking one of their own.
    // A genre's buttons, and on a computer an album's: all in one row, with Play.
    const row = els.folderHead.querySelector(covered ? ".yours-album-actions" : isPhone() ? ".genre-foot" : ".genre-actions, .yours-album-head .yours-album-actions"), actions = els.folderHead.querySelector(":scope > .folder-actions");
    if (row && actions) row.append(actions);
    if (onTop && coverPlace() === "beside") { row.id = "look-bar"; if (bio) row.before(bio); } // everything beside the cover
    else if (onTop) { row.id = "look-bar"; els.tracks.before(h("section", { id: "look-top" }, bio, row)); } // a computer: over the songs, beside the cover
    els.tracks.classList.toggle("selecting", state.selectMode);
    return;
  }
  if (f.search) { renderSearchHead(f); return; }
  if (f.mb) { renderMbHead(f); return; }
  const counts = [];
  if (f.folders.length) counts.push(plural(f.folders.length, "folder"));
  if (f.tracks.length) counts.push(plural(f.tracks.length, "song"));
  const skippedNote = f.skipped ? h("span", {
    class: "skipped-note",
    title: "These names aren't valid UTF-8 text (often from old Windows zips), so Codetta can't show them. Renaming them fixes it.",
  }, ` · ${plural(f.skipped, "item")} with unreadable names hidden`) : null;
  const coverTrack = f.tracks.find((t) => t.art && !t.error);
  const common = (key) => {
    const values = new Set(f.tracks.filter((t) => !t.error).map((t) => first(t, key).trim()).filter(Boolean));
    return values.size === 1 ? [...values][0] : "";
  };
  // Every genre the album shares, however the file separates them (separate values,
  // ";", "," or "|"), shown in one chip as "Trap, Hip-Hop, New Jazz".
  const genres = (() => {
    const listOf = (t) => {
      const seen = new Map();
      for (const g of (t.tags.genre || []).flatMap((v) => v.split(/[;,|]/))) {
        const name = g.trim();
        if (name && !seen.has(name.toLowerCase())) seen.set(name.toLowerCase(), name);
      }
      return [...seen.values()].join(", ");
    };
    const set = new Set(f.tracks.filter((t) => !t.error).map(listOf).filter(Boolean));
    return set.size === 1 ? [...set][0] : "";
  })();
  const owner = !isListener();
  const canMatch = owner && f.tracks.length && state.status?.matching;
  const canSoulseek = owner && f.tracks.length && skReady() && !isSpecialPath(state.path);
  const app = appLook(), name = common("album") || f.name, by = common("albumartist") || common("artist");
  // In the iPhone app: the cover and the words, the genres in a row to swipe, then the tools, then the way to Home.
  const genreRow = app && coverTrack ? albumTagRow(genres ? genres.split(", ") : [], f.facts) : null;
  const heading = app && coverTrack ? [h("div", { class: "album-head look-files" },
    albumCover(coverTrack, name),
    h("div", { class: "look-files-text" },
      h("h1", { dir: "auto", translate: "no", class: `title-with-heart${name.length > 60 ? " long-title" : ""}` }, h("span", {}, name),
        isSpecialPath(state.path) ? null : heartButton("album", f.path, name, { cls: "in-title" })),
      by ? h("p", { class: "look-files-by", dir: "auto", translate: "no" }, artistButton(by, albumCredits(by, f.tracks), { pictures: false, faces: [], plain: true })) : null,
      h("p", { class: "album-meta" }, [common("date").slice(0, 4), ...counts].filter(Boolean).join("\u00a0· "), runtime(f.tracks), skippedNote),
      f.rip?.length ? h("div", { class: "album-chips" }, ripChip(f.rip)) : null)), genreRow]
    : coverTrack
    // A folder of tracks with a cover reads as the album's booklet spread.
    ? h("div", { class: "album-head" },
      albumCover(coverTrack, common("album") || f.name),
      h("div", {},
        h("h1", { dir: "auto", class: `title-with-heart${(common("album") || f.name).length > 60 ? " long-title" : ""}` },
          h("span", { title: common("album") || f.name }, common("album") || f.name), // at most three lines; the whole name on hover
          isSpecialPath(state.path) ? null : heartButton("album", f.path, common("album") || f.name, { cls: "in-title" })),
        h("p", { class: "album-meta" },
          [common("albumartist") || common("artist"), common("date").slice(0, 4)].filter(Boolean).flatMap((v, i) => [i ? "\u00a0· " : "",
            v === (common("albumartist") || common("artist")) && i === 0 ? h("b", {}, artistButton(v, albumCredits(v, f.tracks), { pictures: true, faces: albumCredits(v, f.tracks).slice(1) })) : h("b", { dir: "auto" }, v)]),
          counts.length ? [common("albumartist") || common("artist") || common("date") ? "\u00a0· " : "",
            h("span", { class: "nowrap" }, `${counts.join("\u00a0· ")}${runtime(f.tracks)}`)] : "", skippedNote),
        h("div", { class: "album-chips" },
          genres ? h("span", { class: "spot-chip", dir: "auto" }, genres) : null,
          ripChip(f.rip),
          isSpecialPath(state.path) ? null : yoursLink(f.path),
          canMatch ? mbFindButton("beside-genre") : null,
          canSoulseek ? skFindButton("beside-genre") : null)),
      isSpecialPath(state.path) ? null : albumBio(f.path))
    : isArtistFolder(f) ? artistHead(f, counts)
    : h("div", {},
      h("h1", { translate: f.path ? "no" : null }, f.path ? f.name : "Library"),
      h("p", {}, counts.join("\u00a0· ") || (f.skipped ? "" : "Empty folder"), skippedNote));
  els.folderHead.replaceChildren(
    ...[...[heading].flat(),
    h("div", { class: "folder-actions" },
      // Phones (and folders without a cover): first in the action row, on the left.
      canMatch ? mbFindButton(coverTrack ? "in-actions phone-only" : "in-actions") : null,
      canSoulseek ? skFindButton(coverTrack ? "in-actions phone-only" : "in-actions") : null,
      owner && !app && (f.tracks.length || f.folders.length) ? iconButton("preset", "Presets", () => openApply("folder"),
        { title: "Fill in this folder's tags from a Tag Preset, or make and edit presets", cls: "tool-labelled" }) : null,
      // Computers: the most-used tools as labelled buttons, the rest in a "More" menu. Phones: one "…" menu.
      ...folderTools(f).filter((t) => t.primary).map((t) => iconButton(t.icon, t.label, t.run, { title: t.title, cls: "tool-desktop tool-labelled" })),
      folderTools(f).some((t) => !t.primary) ? iconButton("more", "More", (e) => openToolsMenu(e.currentTarget, tuckAway([...folderTools(f).filter((t) => !t.primary), ...motionTools(f)])),
        { title: "More tools for this folder", cls: "tool-desktop tool-labelled" }) : null,
      folderTools(f).length ? iconButton("more", "More", (e) => openToolsMenu(e.currentTarget, tuckAway([...app && owner ? [{ icon: "preset", label: "Presets", run: () => openApply("folder") }] : [], ...folderTools(f), ...motionTools(f)])), { cls: "tool-more" }) : null,
      // Phones: selecting is a mode, like the Photos app.
      selectButtons(f)),
    app && coverTrack && !isSpecialPath(state.path) ? h("div", { class: "look-wide-row" }, yoursLink(f.path)) : null].filter(Boolean),
  );
  els.tracks.classList.toggle("selecting", state.selectMode);
}

export const isPhone = () => window.matchMedia("(max-width: 760px)").matches;

export function setSelectMode(on) {
  state.selectMode = on;
  if (!on) {
    state.selected.clear();
    state.lastClicked = null;
    updateRowStates();
    renderSelectionBar();
  }
  renderFolderHead();
}

export function allVisibleSelected() {
  const vis = visibleTracks();
  return vis.length > 0 && vis.every((t) => state.selected.has(t.path));
}

export function toggleSelectAllVisible() {
  selectAll(!allVisibleSelected());
}

// Folders show as a list by default (clean with hundreds of artists), or as a grid. The new design on a
// computer has room for pictures: a grid there, until you choose.
export function folderView() {
  const usual = deskLook() ? "grid" : "list";
  try { return localStorage.getItem("codetta-folder-view") || usual; } catch { return usual; }
}

export function setFolderView(view) {
  try { localStorage.setItem("codetta-folder-view", view); } catch { /* ignore */ }
  renderFolders();
}

/** What a folder's subfolders are: libraries (mounted/linked), albums (hold songs), artists (hold albums), or folders. */
function foldersTitle(f) {
  const subs = f.folders;
  if (!f.path && subs.length && subs.every((s) => isLibraryRoot(s.name))) return "Libraries";
  if (subs.length && subs.every((s) => s.tracks > 0 && !s.folders)) return "Albums";
  if ((!f.path || isLibraryRoot(f.path)) && subs.filter((s) => s.folders > 0).length * 2 > subs.length) return "Artists";
  return "Folders";
}

/** A section's title line: its name and how many on the left, anything else (the grid/list buttons) on the right. */
function sectionHead(box, title, count, ...end) {
  box.hidden = false;
  box.replaceChildren(h("h2", {}, title), h("span", { class: "sec-count" }, count), h("span", { class: "spacer" }), ...end);
}

function folderToggle() {
  return h("div", { class: "view-toggle", role: "group", "aria-label": "Folder view" },
    ["grid", "list"].map((v) => h("button", {
      type: "button", class: "icon-btn", title: v === "list" ? "List" : "Grid",
      "aria-label": v === "list" ? "Show folders as a list" : "Show folders as a grid",
      "aria-pressed": String(folderView() === v),
      onclick: () => setFolderView(v),
    }, icon(v === "list" ? "rows" : "grid"))));
}

function folderSummary(f) {
  if (f.folders == null) return "";
  const parts = [];
  if (f.folders) parts.push(plural(f.folders, "folder"));
  if (f.tracks) parts.push(plural(f.tracks, "song"));
  return parts.join("\u00a0· ") || "Empty";
}

let folderCoverGen = 0;

export function renderFolders() {
  const coverGen = ++folderCoverGen;
  els.foldersHead.hidden = true;
  els.folders.classList.remove("look-people");
  const artistPage = state.folder?.yours?.view === "artist" ? state.folder.yours.artist : null;
  if (state.folder && isArtistFolder(state.folder) && !isListener()) showMissing(state.folder.path);
  else if (artistPage?.folder && !isListener()) showMissing(artistPage.folder, false, state.folder.path); // their page in Home
  else clearMissing();
  scrubber(null);
  const album = state.folder?.yours?.view === "album" ? state.folder.yours.album : null;
  const pl = state.folder?.yours?.view === "playlist" ? state.folder.yours : null; // a playlist's page takes its cover's colours too
  const theirs = state.folder?.yours?.view === "shared" ? state.folder.yours.list : null;
  // In the iPhone app an album's folder takes its colour like its page in Home does.
  const files = appLook() && state.folder && !state.folder.yours && !state.folder.search && !state.folder.mb ? state.folder.tracks.find((t) => t.art && !t.error) : null;
  albumBackdrop(pl?.cover ? playlistCoverUrl(pl.id, pl.cover, 600) : theirs?.cover ? sharedCoverUrl(theirs, 600) : album?.cover ? `/api/art?path=${encodeURIComponent(album.cover.path)}${album.cover.hash ? `&v=${album.cover.hash}` : ""}&size=600` : files ? artUrlFor(files, TILE) : null);
  els.folders.classList.toggle("mbx-host", !!state.folder?.mb);
  if (state.folder?.mb) { renderMbBody(state.folder); return; }
  const yv = state.folder?.yours?.view;
  const overview = !!state.folder?.yours && (!yv || yv === "library");
  els.folders.classList.toggle("yours-host", overview || yv === "genre" || yv === "family" || yv === "starred" || yv === "stats" || yv === "artist" || yv === "activity");
  if (yv === "artist") { els.folders.classList.remove("as-list", "yours-lib", "yours-grid", "yours-list"); renderYoursArtist(state.folder); return; }
  if (overview) { els.folders.classList.remove("as-list"); renderYoursBody(state.folder); return; }
  if (yv === "genre" || yv === "family") { els.folders.classList.remove("as-list", "yours-lib", "yours-grid", "yours-list"); renderYoursGenre(state.folder); return; }
  if (yv === "activity") { els.folders.classList.remove("as-list", "yours-lib", "yours-grid", "yours-list"); renderActivityPage(state.folder); return; }
  if (yv === "stats") { els.folders.classList.remove("as-list", "yours-lib", "yours-grid", "yours-list"); renderYoursStats(state.folder); return; }
  if (yv === "starred") { els.folders.classList.remove("as-list", "yours-lib", "yours-grid", "yours-list"); renderYoursFavourites(state.folder); return; }
  const shelf = yv === "albums" || yv === "artists" || yv === "genres" || (yv === "songs" && yoursView("songs") === "grid");
  els.folders.classList.toggle("yours-lib", shelf);
  if (!shelf) els.folders.classList.remove("yours-grid", "yours-list");
  if (shelf) { els.folders.classList.remove("as-list"); renderYoursLibrary(state.folder); return; }
  const q = fold(state.filter);
  const folders = (state.folder?.folders || []).filter((f) => !q || fold(f.name).includes(q));
  const list = folderView() === "list";
  els.folders.classList.toggle("as-list", list);
  els.folders.classList.toggle("look-people", appLook() && !list && !!state.folder && foldersTitle(state.folder) === "Artists"); // big picture cards (a computer)
  const f = state.folder;
  if (f && !f.search && folders.length) {
    const title = foldersTitle(f);
    const countLabel = title === "Libraries"
      ? plural(folders.length, "library", "libraries")
      : plural(folders.length, title === "Albums" ? "album" : title === "Artists" ? "artist" : "folder");
    sectionHead(els.foldersHead, title, countLabel, folderToggle());
  }
  const app = appLook(), title = state.folder ? foldersTitle(state.folder) : "", coverSlots = list && !app ? null : new Map();
  const isPerson = (sub) => list && app && title === "Artists" && sub.folders > 0;
  drawInBatches(els.folders, folders, (sub) => {
    if (list && app) { // the iPhone app: who it is or its cover, the name, and what's in it
      const person = isPerson(sub);
      const slot = h("span", { class: `folder-cover look-row-pic${person ? " round" : ""}` }, person ? artistAvatar({ name: sub.name, folder: sub.name }, 50) : folderCoverImg(sub.path, 250) || icon("folder"));
      if (!person) coverSlots.set(sub.path, slot);
      return h("a", { class: "folder look-row", href: hashFor(sub.path), title: sub.name, "data-path": sub.path }, slot,
        h("span", { class: "folder-text" }, h("span", { class: "folder-name", translate: "no" }, sub.name), h("span", { class: "folder-meta" }, folderSummary(sub))), icon("chevron"));
    }
    if (list) {
      return h("a", { class: "folder", href: hashFor(sub.path), title: sub.name, "data-path": sub.path },
        icon("folder"), h("span", { class: "folder-name", translate: "no" }, sub.name),
        h("span", { class: "folder-meta" }, folderSummary(sub)), icon("chevron"));
    }
    const slot = h("span", { class: "folder-cover" }, folderCoverImg(sub.path) || icon("folder"));
    coverSlots.set(sub.path, slot);
    return h("a", { class: "folder", href: hashFor(sub.path), title: sub.name, "data-path": sub.path },
      slot, app && title === "Artists" && sub.folders > 0 ? artistAvatar({ name: sub.name, folder: sub.name }, 46) : null, h("span", { class: "folder-text" }, h("span", { class: "folder-name", translate: "no" }, sub.name),
        h("span", { class: "folder-meta" }, folderSummary(sub))));
  });
  if (coverSlots) loadFolderCovers(folders.filter((f) => !isPerson(f)).map((f) => f.path), coverGen, coverSlots, list ? 250 : TILE);
  scrubber(f && !f.search && !q ? folders : null); // letters down the side of a long list (your artists)
}

// Grid view: each folder shows the cover of a track inside it (found in the search index).
export const folderCovers = new Map(); // folder path -> {path, hash} | null (none found)

function folderCoverImg(folder, size = TILE) {
  const c = folderCovers.get(folder);
  return c ? animateLater(fitCover(h("img", { src: `/api/art?path=${encodeURIComponent(c.path)}&v=${c.hash}&size=${size}`, alt: "", loading: "lazy", decoding: "async",
    onerror: (e) => e.currentTarget.replaceWith(icon("folder")) })), c.path) : null;
}

async function loadFolderCovers(paths, gen, slots, size) {
  const todo = paths.filter((p) => !folderCovers.has(p) && !isSpecialPath(p));
  for (let i = 0; i < todo.length; i += 200) {
    if (gen !== folderCoverGen) return;
    const chunk = todo.slice(i, i + 200);
    let found = {};
    try { found = (await api("POST", "/api/folder-covers", { paths: chunk })).covers; } catch { return; }
    if (gen !== folderCoverGen) return;
    for (const p of chunk) {
      folderCovers.set(p, found[p] || null);
      const img = found[p] && folderCoverImg(p, size);
      const slot = img && slots.get(p);
      if (slot?.isConnected) slot.replaceChildren(img);
    }
  }
}

export function renderTracks() {
  state.rows.clear();
  const f = state.folder;
  els.tracksHead.hidden = true;
  if (!f) return;
  if (f.mb) { els.tracks.replaceChildren(); return; }
  if (f.yours && !f.tracks.length) { els.tracks.replaceChildren(); return; } // the head says what's empty
  if (f.yours?.view === "songs" && yoursView("songs") === "grid") { els.tracks.replaceChildren(); return; } // drawn as cards
  const tracks = visibleTracks();
  if (!f.search && !f.mb && !f.yours && tracks.length) sectionHead(els.tracksHead, "Songs", plural(tracks.length, "song"));
  if (f.search?.words.length && !f.search.clauses.length && tracks.length) sectionHead(els.tracksHead, "Songs", plural(f.search.total, "song"));
  if ((f.yours?.view === "genre" || f.yours?.view === "family" || (f.yours?.view === "starred" && (f.yours.albums.length || f.yours.artists.length))) && tracks.length) {
    sectionHead(els.tracksHead, "Songs", plural(tracks.length, "song"));
  }

  if (!f.tracks.length && f.search) {
    els.tracks.replaceChildren();
    // Words found only in a name or in lyrics: those are above, so "Nothing found" would be wrong.
    if (document.querySelector(".search-best:not([hidden])")) { els.folders.replaceChildren(); return; }
    els.folders.replaceChildren(h("div", { class: "empty search-empty" },
      h("strong", {}, "Nothing found"),
      h("span", {}, "Try fewer words, or search a tag: "),
      h("code", {}, "genre: rap, hip-hop"), " · ", h("code", {}, "artist: drake"), " · ", h("code", {}, "year: 2024")));
    return;
  }
  if (!f.tracks.length) {
    els.tracks.replaceChildren();
    if (!f.folders.length && !f.path && !isListener() && state.status?.music_dir) {
      // The whole library is empty: usually the music folder isn't the one mounted (a Docker volume, say).
      els.folders.replaceChildren(h("div", { class: "empty empty-library" },
        h("strong", {}, "Your music folder is empty"),
        h("span", {}, "Codetta is looking in ", h("code", { translate: "no" }, state.status.music_dir), "."),
        h("span", {}, "If your music is somewhere else, check the volume that mounts it at ",
          h("code", { translate: "no" }, "/music"), " in Docker, or set ", h("code", { translate: "no" }, "CODETTA_MUSIC_DIR"), ", then restart Codetta."),
        h("span", {}, "Codetta shows FLAC, MP3, M4A, OGG, Opus, WAV, AIFF, WMA, WavPack, DSF and more.")));
    } else if (!f.folders.length) {
      els.folders.replaceChildren(h("div", { class: "empty" },
        h("strong", {}, "No folders or songs here"),
        "Codetta shows FLAC, MP3, M4A, OGG, Opus, WAV, AIFF, WMA, WavPack, DSF and more."));
    }
    return;
  }
  if (!tracks.length) {
    els.tracks.replaceChildren(h("div", { class: "empty" }, h("strong", {}, "No matches"),
      state.filter ? `Nothing here matches “${state.filter}”` : "No songs in this folder match the tag filter.",
      state.tagFilters.length && state.filter ? " with the tag filter." : state.filter ? "." : ""));
    return;
  }

  // The extra columns you switched on, except one that says the same on every row of an album.
  const good = f.tracks.filter((t) => !t.error), alb = f.yours?.view === "album" || (!f.search && new Set(good.map((t) => first(t, "album"))).size === 1);
  extraCols = EXTRA_COLS.filter(([id, , , text]) => shows(`column:${id}`) && !(alb && good.every((t) => text(t) === text(good[0]))));
  const allSelected = tracks.every((t) => state.selected.has(t.path));
  const someSelected = tracks.some((t) => state.selected.has(t.path));
  const head = h("div", { class: "track-row head", role: "row" },
    h("label", { class: "check-cell", title: "Select all" },
      h("input", {
        type: "checkbox", "aria-label": "Select all songs",
        checked: allSelected, indeterminate: someSelected && !allSelected,
        onchange: (e) => selectAll(e.target.checked),
      })),
    h("div", { class: "col-num" }, "#"),
    h("div", { class: "col-art", "aria-hidden": "true" }),
    h("div", {}, "Title"),
    h("div", { class: "col-artist" }, "Artist"),
    h("div", { class: "col-album" }, "Album"),
    extraCols.map(([id, name]) => h("div", { class: `col-extra col-${id}` }, name)),
    h("div", { class: "col-fmt" }, "Format"),
    h("div", { class: "col-dur" }, "Time"),
    h("div", { class: "col-play" }),
  );
  const discs = discInfo();
  els.tracks.classList.toggle("multi-disc", !!discs);

  // A folder that is one album reads like a booklet: no column repeats a value
  // every row shares (album, album artist, format, cover).
  const readable = f.tracks.filter((t) => !t.error);
  const sameAll = (fn) => readable.length > 1 && readable.every((t) => fn(t) === fn(readable[0]));
  const artistOf = (t) => (t.tags.artist || []).join(", ");
  const albumView = f.yours?.view === "album"; // an album's own page is one album, whatever its songs' tags say
  // Most songs say the same and none says otherwise: a couple without tags don't make it a mixed folder.
  const agreed = (fn) => { const said = readable.map(fn).filter(Boolean); return said.length > 1 && said.length * 2 > readable.length && said.every((v) => v === said[0]) ? said[0] : ""; };
  const oneAlbum = albumView || (!f.search && agreed((t) => first(t, "album")) !== "");
  // Covers that differ stay in sight: they're worth fixing.
  const oneCover = albumView || (oneAlbum && (agreed((t) => t.art?.hash) !== "" || readable.every((t) => !t.art?.hash)));
  const albumArtist = albumView ? (f.yours.album?.artist || "")
    : oneAlbum ? agreed((t) => first(t, "albumartist")) || agreed(artistOf) : "";
  const sameArtist = oneAlbum && albumArtist !== "" && readable.every((t) => [albumArtist, ""].includes(artistOf(t)));
  const oneFormat = !shows("formats") || (!f.search && sameAll((t) => t.format || "")); // nothing to tell apart, or not wanted
  els.tracks.classList.toggle("one-album", oneAlbum);
  els.tracks.classList.toggle("one-cover", oneCover);
  els.tracks.classList.toggle("same-artist", sameArtist);
  els.tracks.classList.toggle("one-format", oneFormat);
  els.tracks.classList.toggle("album-page", ["album", "mix", "playlist", "shared"].includes(f.yours?.view)); // the pages of albums and lists: no file names
  els.tracks.classList.toggle("no-fnames", !shows("filenames"));
  els.tracks.classList.toggle("album-view", albumView); // on a phone: number, title and time, and a tap plays
  els.tracks.classList.toggle("in-home", !!f.yours); // every song's heart shows beside its title
  const col = (show, width) => (show ? [width] : []);
  const cols = (withAlbum) => ["44px", "40px", ...col(!oneCover, "48px"), "minmax(0, 2.2fr)", ...col(!sameArtist, "minmax(0, 1.4fr)"),
    ...col(!oneAlbum && withAlbum, "minmax(0, 1.4fr)"), ...(withAlbum ? extraCols.map(([, , width]) => width) : []), ...col(!oneFormat, "76px"), `${60 + marksWidth()}px`, "56px"].join(" ");
  els.tracks.style.setProperty("--cols", cols(true));
  els.tracks.style.setProperty("--cols-mid", cols(false));

  // What to draw, in order: disc separators and tracks (built lazily, a batch at a time).
  const items = [];
  let lastDisc = null;
  const drawn = songsShown(f, tracks.length); // a genre's page starts with a few
  for (const t of drawn < tracks.length ? tracks.slice(0, drawn) : tracks) {
    const disc = discs && !t.error ? discs.discOf(t) : null;
    if (discs && disc !== lastDisc && disc !== null) {
      items.push({ discHead: disc, t });
      lastDisc = disc;
    }
    items.push({ t, disc });
  }
  const editing = new Set(state.editor?.paths || []);
  const build = (it) => {
    if (it.discHead != null) {
      const subtitle = first(it.t, "discsubtitle");
      return h("div", { class: "disc-head", role: "row", dataset: { disc: String(it.discHead) } },
        h("span", { class: "disc-spin" }, icon("disc")),
        h("span", { class: "disc-name" }, `Disc ${it.discHead}`),
        subtitle ? h("span", { class: "disc-sub", dir: "auto" }, subtitle) : null);
    }
    return trackRow(it.t, { oneAlbum, albumArtist, disc: it.disc, editing });
  };
  const more = moreSongs(f, tracks.length);
  drawInBatches(els.tracks, items, build, { head: [head], first: more ? Math.max(120, els.tracks.childElementCount) : 40, group: more || reordering() ? 0 : 20,
    done: () => { if (more) els.tracks.append(more); updateRowStates(); syncPlayer(); } });
  if (items.length > 40) syncPlayer(); // highlight the playing row in the first screenful right away
  loadPopular(); // an album's page in Home: stars beside its most played songs
}

/** The line under a track's title: its artist (with their pictures on phones) and album. */
function subLine(t, { artist, album, title, oneAlbum, albumArtist }) {
  const text = t.error ? t.error
    : oneAlbum && (artist || album || title) ? (artist && artist !== albumArtist ? artist : "")
      : [artist, album].filter(Boolean).join("\u00a0· ") || (title ? t.name : `${fmtLabel(t.format)} · No tags yet`);
  const sub = h("span", { class: `sub${artist || album || title ? "" : " sub-untagged"}`, translate: t.error || !(artist || album || title) ? null : "no" }, h("span", { class: "sub-text" }, text));
  return sub;
}

/** In Your music lists, a song's place in the list (1, 2, 3…) instead of its album track number. */
function yoursPosition(t) {
  const f = state.folder;
  if (!f?.yours || f.yours.view === "album") return null; // an album page keeps its track numbers
  if (!f.positions) f.positions = new Map(f.tracks.map((x, i) => [x, String(i + 1)]));
  return f.positions.get(t) ?? null;
}

/** A song's quality badge on its album's page, marked when it only repeats the album's own badge
 *  (a phone leaves those out, so the title has the room). */
function rowBadge(t) {
  const badge = qualityBadge(t.quality);
  const all = state.folder?.yours?.album?.quality;
  const same = (what, key) => !shows(what) || (t.quality[key] || "") === (all[key] || "");
  if (badge && all && same("quality", "tier") && same("surround", "sound")) badge.classList.add("q-same");
  return badge;
}

const dayText = { format: (ms) => (dayText.made ||= new Intl.DateTimeFormat(currentLanguage(), { year: "numeric", month: "short", day: "numeric" })).format(ms) }; // made once: a list can have thousands

/** The columns you can add to song lists on a computer: id, name, width, what a song says in it. */
export const EXTRA_COLS = [
  ["year", "Year", "60px", (t) => (first(t, "date") || first(t, "originaldate") || "").slice(0, 4)],
  ["genre", "Genre", "minmax(0, 1fr)", (t) => (t.tags.genre || []).join(", ")],
  ["bitrate", "Bitrate", "84px", (t) => (t.bitrate ? `${Math.round(t.bitrate / 1000)} kbps` : "")],
  ["changed", "Changed", "118px", (t) => (t.mtime ? dayText.format(t.mtime / 1e6) : "")],
];
let extraCols = [];

const badgesShown = () => shows("quality") || shows("surround");
document.addEventListener("codetta:shown-changed", () => {
  if (!state.folder) return;
  const y = state.folder.yours;
  if (y?.view === "album" || (y && !y.view && appLook()) || (!y && state.folder.tracks?.length)) renderFolderHead(); // the app's Home: with or without its big mix
  if (state.folder.tracks?.length) renderTracks();
});

/** How much wider the time column is for the marks set to sit on the right (their slots and the gaps). */
function marksWidth() {
  const y = state.folder?.yours;
  if (!y) return 0;
  const album = y.view === "album";
  const slots = [album && badgesShown() && markPlace("badge") === "right" ? 76 : 0, markPlace("heart") === "right" ? 30 : 0,
    album && markPlace("star") === "right" ? 18 : 0].filter(Boolean);
  return slots.reduce((a, b) => a + b, 0) + slots.length * 8;
}

/** A song's heart, popular star and quality badge (Home only), each where Settings → What you see puts it:
 *  beside the title, not at all, or on the right by the time, in a slot of its own width so they line up down the list.
 *  The star's slot is drawn empty and filled when the album's popular songs are known. */
function rowMarks(t, title) {
  const out = { title: [], right: [] };
  if (t.error || !state.folder?.yours) return out; // the Library's rows are for the files
  const albumView = state.folder.yours.view === "album";
  const parts = [
    ["badge", albumView ? rowBadge(t) : null, albumView && badgesShown()],
    ["heart", heartButton("song", t.path, title || t.name, { cls: "in-row" }), true],
    ["star", h("span", { class: "pop-slot" }, popularStar(t.path)), albumView], // right of the heart: one of the album's most played
  ];
  for (const [kind, el, shown] of parts) {
    if (!shown || markPlace(kind) === "off") continue;
    if (markPlace(kind) === "right") out.right.push(h("span", { class: `mark-slot mark-${kind}` }, el));
    else if (el) out.title.push(el);
  }
  return out;
}

function trackRow(t, { oneAlbum, albumArtist, disc, editing }) {
  const title = first(t, "title");
  const marks = rowMarks(t, title);
  const artist = (t.tags.artist || []).join(", ");
  const album = first(t, "album");
  const selected = state.selected.has(t.path);
  const checkbox = h("input", {
    type: "checkbox",
    "aria-label": `Select ${title || t.name}`,
    checked: selected,
    onclick: (e) => { e.stopPropagation(); toggleSelect(t.path, e.target.checked, e.shiftKey); },
  });
  const row = h("div", {
    class: `track-row${t.error ? " has-error" : ""}${selected ? " selected" : ""}${editing?.has(t.path) ? " editing" : ""}`,
    tabindex: "0",
    role: "row",
    dataset: { path: t.path },
    onclick: (e) => {
      if (e.target.closest(".check-cell")) return;
      if (state.selectMode && isPhone()) toggleSelect(t.path, !state.selected.has(t.path), false);
      else openTrack(t);
    },
    onkeydown: (e) => {
      if (e.key === "Enter" && e.target === row) openTrack(t);
      if (e.key === " " && e.target === row) { e.preventDefault(); checkbox.click(); }
    },
  },
    h("label", { class: "check-cell", onclick: (e) => e.stopPropagation() }, checkbox),
    h("div", { class: "col-num" }, yoursPosition(t) ?? (disc != null
      // Multi-disc: pointing at a row shows "2/01" (disc/track).
      ? [h("span", { class: "num-track" }, trackNo(first(t, "tracknumber"))),
        h("span", { class: "num-disc" }, `${disc}/${trackNo(first(t, "tracknumber"))}`)]
      : trackNo(first(t, "tracknumber")))),
    h("div", { class: "col-art" }, t.art
      ? h("img", { src: artUrlFor(t, THUMB), alt: "", loading: "lazy", decoding: "async", width: "40", height: "40" })
      : h("span", { class: "art-none", title: "No cover" }, icon("note"))),
    h("div", { class: "col-title" },
      h("span", { class: "main", translate: "no" }, h("span", { class: "main-text" }, title || h("span", { class: "untitled" }, t.name)),
        marks.title),
      subLine(t, { artist, album, title, oneAlbum: oneAlbum && !["playlist", "shared"].includes(state.folder?.yours?.view), albumArtist }), // a list says who it's by, whatever's in it
      title ? h("span", { class: "fname", translate: "no", dir: "auto" }, t.name) : null), // the file itself, at a glance
    h("div", { class: "col-artist", translate: t.error ? null : "no" }, t.error ? t.error : artist ? artistButton(artist, t.tags.artist || []) : ""),
    h("div", { class: "col-album", translate: "no" }, album),
    extraCols.map(([id, , , text]) => h("div", { class: `col-extra col-${id}`, translate: "no", title: id === "genre" ? text(t) : null }, text(t))),
    h("div", { class: "col-fmt" }, t.format ? h("span", { class: "badge" }, fmtLabel(t.format)) : ""),
    h("div", { class: `col-dur${marks.right.length ? " has-marks" : ""}` }, marks.right.length ? h("span", { class: "row-marks" }, marks.right) : null,
      phoneMark(t.path), h("span", { class: "dur-text" }, fmtDuration(t.duration))),
    h("div", { class: "col-play" }, reorderGrip(t) || (!t.error && canPlay(t) ? h("button", {
      class: "play-btn", type: "button", "aria-label": `Play ${title || t.name}`,
      onclick: (e) => { e.stopPropagation(); togglePlay(t); },
    }, icon("play"), h("span", { class: "play-label" }, "Play")) : null)),
  );
  state.rows.set(t.path, { row, checkbox, track: t });
  return row;
}


function exportFolder(path) {
  const q = path ? `&folder=${encodeURIComponent(path)}` : "";
  saveDownload(`/api/export?format=csv${q}`, null,
    { fallback: "codetta-tags.csv", failed: "Couldn't export the tags ({status}).", done: "Tags downloaded" });
}

/** Look at the music folder again: what a file manager or a sync changed shows everywhere. */
export async function refreshLibrary(btn = null) {
  const sub = $("#cc-refresh-sub");
  const was = sub?.textContent;
  if (sub) sub.textContent = tr("Looking at your music folder…");
  if (btn) btn.disabled = true;
  try {
    const d = await api("POST", "/api/library/refresh");
    folderCache.clear();
    folderCovers.clear();
    loadFolder(state.path, { keepScroll: true });
    const news = [d.added ? tr("{n} new", { n: d.added }) : "", d.removed ? tr("{n} gone", { n: d.removed }) : ""].filter(Boolean).join(", ");
    toast(!d.done ? "Still looking: a big library takes a moment, and shows up as it's found."
      : news ? tr("Library refreshed: {what}", { what: news }) : d.changed ? "Library refreshed" : "Library refreshed: nothing new", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    if (sub) sub.textContent = was;
    if (btn) btn.disabled = false;
  }
}


/** "+ Add an animated album cover", under the cover shown full size: your own video as it is, or
 *  Apple Music's for this album (asked for now), with your own video if Apple has none. */
function motionAdder(songPath) {
  const box = h("div", { class: "cover-view-motion" });
  const file = h("input", { type: "file", accept: "video/mp4,video/quicktime,video/webm,.mp4,.m4v,.mov,.webm", hidden: true });
  const done = (d) => {
    forgetMotion(songPath);
    const open = box.closest("dialog");
    if (open) closeDialog(open);
    loadFolder(state.path, { keepScroll: true });
    toast(d?.source === "apple" ? "Added Apple Music's animated cover" : "Added the animated cover. Activity can undo it.", "success");
  };
  file.addEventListener("change", async () => {
    const f = file.files[0];
    file.value = "";
    if (!f) return;
    setKids(box, h("p", { class: "hint mbx-wait" }, h("span", { class: "spinner", "aria-hidden": "true" }), "Adding the video…"));
    let res, d = null;
    try {
      res = await fetch(`/api/motion/file?path=${encodeURIComponent(songPath)}`, { method: "POST", body: f,
        headers: { "Content-Type": f.type || "video/mp4" } });
      d = await res.json().catch(() => null);
    } catch { toast("Can't reach the Codetta server. Check your connection and try again.", "error"); setKids(box, choices()); return; }
    if (!res.ok) { toast(typeof d?.detail === "string" ? d.detail : tr("Couldn't add it ({status}).", { status: res.status }), "error"); setKids(box, choices()); return; }
    done(d);
  });
  const apple = async () => {
    setKids(box, h("p", { class: "hint mbx-wait" }, h("span", { class: "spinner", "aria-hidden": "true" }), "Looking on Apple Music…"));
    let d = null;
    try {
      await api("PUT", `/api/motion?path=${encodeURIComponent(songPath)}`); // even one removed before: look again
      d = await api("GET", `/api/motion?path=${encodeURIComponent(songPath)}&fetch=true`);
    } catch { /* no answer: your own instead */ }
    if (d?.src) { done(d); return; }
    toast(connectionOn("applemotion") ? "Apple Music has no animated cover for this album. Choose a video instead."
      : "Apple Music's animated covers are off (Settings → Connections). Choose a video instead.");
    setKids(box, choices());
    file.click();
  };
  const choices = () => [
    h("button", { class: "btn small", type: "button", onclick: () => file.click() }, icon("upload"), "Choose a video"),
    h("button", { class: "btn small", type: "button", onclick: apple }, icon("search"), "Find on Apple Music"),
    file,
  ];
  setKids(box, h("button", { class: "link-btn cover-view-add", type: "button", onclick: () => setKids(box, choices()) },
    icon("plus"), "Add an animated album cover"), file);
  return box;
}
