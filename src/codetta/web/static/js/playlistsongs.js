// A song in a playlist of yours: hold it (or right-click) to take it out, or hold and move to give it another place.
// With a mouse, just drag it. Taking songs out says so with an Undo, which puts them back where they were.
// The drag itself is in yours.js, shared with the grips of Reorder.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { api } from "./api.js";
import { closeContextMenu } from "./files.js";
import { t as tr } from "./i18n.js";
import { renderSelectionBar, updateRowStates } from "./browse.js";
import { els, first, plural, state, toast } from "./state.js";
import { changed, reordering, setReorder, songRows, startDrag } from "./yours.js";

/** On the page of a playlist of yours (not a mix, nor one somebody shares). */
export const inPlaylist = () => state.folder?.yours?.view === "playlist";
const filtered = () => !!state.filter || state.tagFilters.length > 0;
const canMove = () => inPlaylist() && !filtered() && !state.selectMode && !state.selected.size && state.folder.tracks.length > 1;

/** Take the songs at these places out, with a way back. */
async function takeOut(places) {
  const { id } = state.folder.yours, tracks = state.folder.tracks;
  const songs = [...places].sort((a, b) => a - b).map((at) => ({ at, path: tracks[at].path }));
  if (!songs.length) return;
  const one = tracks[songs[0].at], put = (body) => api("PUT", `/api/playlists/${id}`, body);
  try {
    const d = await put({ take: songs });
    for (const s of songs) state.selected.delete(s.path);
    updateRowStates();
    renderSelectionBar();
    changed(d);
    toast(songs.length === 1 ? tr("Took “{name}” out", { name: first(one, "title") || one.name }) : `Took ${plural(songs.length, "song")} out`, "success",
      { label: "Undo", run: async () => { try { changed(await put({ put_back: songs })); } catch (err) { toast(err.message, "error"); } } });
  } catch (err) { toast(err.message, "error"); changed(); } // it changed elsewhere: shown as it is now
}

/** What a song's menu has more of in a playlist. ``row`` says which copy, for a song that's in it twice. */
export function playlistSongItems(t, row) {
  if (!inPlaylist()) return [];
  const { tracks } = state.folder, nth = filtered() ? -1 : songRows().indexOf(row);
  const at = tracks[nth]?.path === t.path ? nth : tracks.findIndex((x) => x.path === t.path);
  if (at < 0) return [];
  return ["-",
    { icon: "takeout", label: "Remove from this playlist", run: () => takeOut([at]) },
    canMove() && !reordering() ? { icon: "grip", label: "Reorder", title: "Drag songs into a new order", run: () => setReorder(true) } : null];
}

export const takeOutSelected = () => takeOut(state.folder.tracks.map((t, i) => (state.selected.has(t.path) ? i : -1)).filter((i) => i >= 0));

/** The same for everything selected. */
export const selectedSongItems = () => (inPlaylist() ? [{ icon: "takeout", label: "Remove from this playlist", run: takeOutSelected }] : []);

export function setupPlaylistSongs() {
  let armed = null, dropped = 0;
  const off = () => {
    armed = null;
    document.removeEventListener("pointermove", move);
    document.removeEventListener("pointerup", off);
    document.removeEventListener("pointercancel", off);
  };
  const move = (e) => {
    if (!armed || e.pointerId !== armed.e.pointerId) return;
    const { row, touch } = armed, start = armed.e;
    if (Math.hypot(e.clientX - start.clientX, e.clientY - start.clientY) < (touch ? 10 : 6)) return;
    off();
    if (touch && !document.querySelector(".ctx-menu")) return; // not held: the finger is scrolling, or swiping
    if (!row.isConnected || !canMove()) return;
    closeContextMenu(); // held, and now it moves: like an app on a phone's Home Screen
    getSelection()?.removeAllRanges();
    startDrag(start, row, row, () => { dropped = Date.now(); });
  };
  els.tracks.addEventListener("pointerdown", (e) => {
    const row = e.target.closest(".track-row[data-path]"), touch = e.pointerType !== "mouse";
    if (armed) off();
    if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || !row || !canMove() || reordering()) return;
    if (!touch && e.target.closest("button, a, input, label")) return;
    armed = { e, row, touch };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", off);
    document.addEventListener("pointercancel", off);
  });
  // Once a song is held, the finger moves it instead of the page.
  els.tracks.addEventListener("touchmove", (e) => {
    if (e.cancelable && (els.tracks.classList.contains("drag-active") || (armed && document.querySelector(".ctx-menu")))) e.preventDefault();
  }, { passive: false });
  els.tracks.addEventListener("dragstart", (e) => { if (canMove()) e.preventDefault(); }); // the row moves, not a copy of its cover
  els.tracks.addEventListener("click", (e) => { if (Date.now() - dropped < 300) { e.preventDefault(); e.stopPropagation(); } }, true); // the end of a drag isn't a click
}
