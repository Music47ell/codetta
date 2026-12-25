// A song in a playlist of yours: hold it (or right-click) to take it out, or hold and move to give it another place.
// With a mouse, just drag it. Taking songs out says so with an Undo, which puts them back where they were.
// The drag itself is in yours.js, shared with the grips of Reorder.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { api } from "./api.js";
import { setupHoldDrag } from "./holddrag.js";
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
  setupHoldDrag(els.tracks, { rows: ".track-row[data-path]", can: () => canMove() && !reordering(), skipMouse: "button, a, input, label",
    begin: (start, row, over) => startDrag(start, row, row, over) });
}
