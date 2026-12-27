// App state, formatting helpers and toasts.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { countWord, t as tr } from "./i18n.js";
import { $, h, icon, playOut } from "./dom.js";
import { loadClipboard } from "./editor.js";

// ---- State -------------------------------------------------------------------------------

export const state = {
  path: "",
  folder: null,           // last /api/browse response
  fields: [],             // known tags, in display order
  fieldMap: new Map(),
  placeholders: [],
  presets: [],
  selected: new Set(),    // selected track paths
  lastClicked: null,      // for shift-click ranges
  filter: "",
  editor: null,           // { paths, changes: Map, extraKeys: [], errors: [] }
  rows: new Map(),        // track path -> { row, checkbox }
  tagFilters: [],         // [{ key, value }] — value "" means "has no value"
  selectMode: false,      // phones: selection circles only show after tapping "Select"
  clipboard: loadClipboard(), // copied tags: { tags: {key: [values]}, from }
  advanced: (() => { try { return localStorage.getItem("codetta-advanced") === "1"; } catch { return false; } })(),
  loadToken: 0,
};

export const els = {
  crumbs: $("#crumbs"),
  banner: $("#banner"),
  folderHead: $("#folder-head"),
  folders: $("#folders"),
  foldersHead: $("#folders-head"),
  tracks: $("#tracks"),
  tracksHead: $("#tracks-head"),
  browser: $("#browser"),
  filter: $("#filter"),
  editor: $("#editor"),
  editorForm: $("#editor-form"),
  editorTitle: $("#editor-title"),
  editorSub: $("#editor-sub"),
  editorSave: $("#editor-save"),
  editorSaveFolder: $("#editor-save-folder"),
  toolbarLeft: $("#toolbar-left"),
  filterChips: $("#filter-chips"),
  filterDialog: $("#filter-dialog"),
  selBar: $("#selection-bar"),
  selCount: $("#selection-count"),
  toasts: $("#toasts"),
  applyDialog: $("#apply-dialog"),
  manageDialog: $("#manage-dialog"),
};

// ---- Formatting --------------------------------------------------------------------------

export const fmtDuration = (s) => {
  if (!s && s !== 0) return "";
  const t = Math.round(s); // round first: 239.6 s is 4:00, never 3:60
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
};
export const first = (track, key) => (track.tags[key] || [])[0] || "";
const FORMAT_LABELS = { wavpack: "WV", oggflac: "Ogg FLAC", speex: "SPX", wma: "WMA", ape: "APE", mpc: "MPC", dff: "DFF" };
export const fmtBytes = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : n >= 1e3 ? `${Math.round(n / 1e3)} KB` : `${n} bytes`);
export const fmtLabel = (format) => FORMAT_LABELS[format] || (format || "").toUpperCase();
/** "Stereo", "5.1", "Dolby Atmos": how a file's channels are laid out. */
export const channelsLabel = ({ channels, atmos }) => (atmos ? "Dolby Atmos" : !channels ? ""
  : { 1: "Mono", 2: "Stereo", 3: "3.0", 4: "4.0", 5: "5.0", 6: "5.1", 7: "6.1", 8: "7.1" }[channels] || `${channels} channels`);
/** How long music runs, from minutes: "45 min", "1 hr 39 min", "2 hr". */
export const fmtMinutes = (minutes) => {
  const all = Math.round(minutes), hr = Math.floor(all / 60), m = all % 60; // round first: never "1 hr 60 min"
  return !hr ? tr("{n} min", { n: m }) : m ? tr("{h} hr {m} min", { h: hr, m }) : tr("{h} hr", { h: hr });
};
export const runtime = (tracks) => {
  const secs = tracks.reduce((sum, t) => sum + (t.duration || 0), 0);
  return secs >= 60 ? `, ${fmtMinutes(secs / 60)}` : "";
};
export const trackNo = (v) => { const n = (v || "").split("/")[0].trim(); return /^\d$/.test(n) ? `0${n}` : n; };
export const plural = (n, word, many = `${word}s`) => countWord(n, word, many);

/** "3 tracks of 12 would change", in a preview's summary. One track gets its own sentence, so a
 * translation can use a singular verb ("1 pista de 12 cambiaría"). */
export function changeLine(d) {
  if (!d.changing) return `Nothing to change in ${plural(d.tracks, "song")}.`;
  return d.changing === 1 ? `1 song of ${d.tracks} would change` : `${plural(d.changing, "song")} of ${d.tracks} would change`;
}
export const baseName = (path) => path.split("/").pop();
/** Cover sizes asked of the server (/api/art?size=): a list's small picture, and a grid tile. Phones
 *  have 3x screens, so a 40 px picture needs 120 pixels, and a tile half a phone wide needs 520. */
export const THUMB = 120;
export const TILE = 600;

export function relativeToFolder(path) {
  const prefix = state.path ? state.path + "/" : "";
  return path.startsWith(prefix) ? path.slice(prefix.length) : path;
}

// ---- Toasts --------------------------------------------------------------------------------

/** A listener plays music and keeps their own favourites and playlists, but changes nothing. */
export const isListener = () => state.auth?.role === "listener";
/** A library manager: a listener the owner trusts with the music. Changes the library, not Codetta's settings. */
export const isManager = () => state.auth?.role === "manager";
/** Someone with their own account who isn't the owner (a listener or a library manager): their own settings only. */
export const isPerson = () => isListener() || isManager();

/** ``action``: a button in it, { label, run } (Undo), and then it stays a little longer. */
export function toast(message, kind = "", action = null) {
  // While the sign-in screen is up it already explains what's wrong.
  if (kind === "error" && !$("#auth").hidden) return null;
  const el = h("div", { class: `toast ${kind}`, role: kind === "error" ? "alert" : "status" },
    kind === "success" ? h("span", { class: "toast-icon", "aria-hidden": "true" }, icon("check"))
      : kind === "error" ? h("span", { class: "toast-icon look-only", "aria-hidden": "true" }, icon("alert")) : null, h("span", { class: "toast-text" }, message),
    action ? h("button", { class: "toast-act", type: "button", onclick: () => { el.remove(); action.run(); } }, action.label) : null);
  showToast(el, kind === "error" || action ? 7000 : 3500);
  return el;
}

/** Where the toasts go: over whatever is on top right now. */
function placeToasts() {
  // A window (the full player, a sheet) sits in the browser's top layer and would cover it: go up there too, last.
  // And into the window itself, since nothing outside it can be tapped while it's open (Undo).
  const box = els.toasts;
  const home = [...document.querySelectorAll("dialog:modal:not(.closing)")].sort((a, b) => a.classList.contains("under") - b.classList.contains("under"))[0] || document.body;
  if (box.parentElement !== home) home.append(box);
  if (box.showPopover) {
    if (box.matches(":popover-open")) box.hidePopover();
    box.toggleAttribute("popover", false);
    if (document.querySelector("dialog:modal")) { box.setAttribute("popover", "manual"); box.showPopover(); }
  }
}
document.addEventListener("close", (e) => { if (e.target.contains?.(els.toasts)) placeToasts(); }, true); // their window closed: they stay

function showToast(el, ms) {
  placeToasts();
  els.toasts.append(el);
  setTimeout(() => playOut(el, "leaving", () => el.remove()), ms);
}

/** What a play button just switched to: a small pill at the bottom, "Shuffle enabled: …". The next one takes its place. */
export function modeToast(ico, name, what) {
  for (const old of els.toasts.querySelectorAll(".mode")) old.remove();
  showToast(h("div", { class: "toast mode", role: "status" }, icon(ico), h("span", {}, h("strong", {}, name), " ", h("span", {}, what))), 2600);
}

/** Codetta's own areas ("@inbox/…", "@deleted/…"); any other folder starting with "@" is ordinary (#5). */
export const isSpecialPath = (path) => /^@(inbox|replaced|deleted)(\/|$)/.test(path || "");
