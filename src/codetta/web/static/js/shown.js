// What you see: which badges, stars, hearts and names Codetta shows, and where a song's marks sit
// (Settings → What you see). Each person's own, the same on every device (js/prefsync.js). Hiding
// something only hides it: ratings, favourites and tags stay as they are.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

const SHOWN = {
  quality: "codetta-quality-badges", // Hi-Res, Lossless, MP3 320
  surround: "codetta-show-surround", // Dolby Atmos, 5.1
  ratings: "codetta-show-ratings", // your five stars, on albums and in song menus
  tags: "codetta-show-tags", // an album page's row of genres, edition, discs
  filenames: "codetta-show-filenames", // under a song's title
  formats: "codetta-show-formats", // the Library's FLAC / MP3 column
};

/** Whether to show it: everything is, until you switch it off. */
export function shows(what) {
  try { return localStorage.getItem(SHOWN[what]) !== "off"; } catch { return true; }
}
export function setShows(what, on) {
  try { on ? localStorage.removeItem(SHOWN[what]) : localStorage.setItem(SHOWN[what], "off"); } catch { /* private mode */ }
  changed();
}

// A song's marks in Home, each on its own: beside the title (as Apple Music does: they read as part of the
// song's name), on the right, lined up down the list beside the time (jpjpjunior's idea, #41), or not there.
export const MARK_PLACES = [["title", "Beside the title"], ["right", "On the right"], ["off", "Off"]];
const MARK_KEYS = { heart: "codetta-mark-heart", star: "codetta-mark-star", badge: "codetta-mark-badge" };
export function markPlace(kind) {
  let v = null;
  try { v = localStorage.getItem(MARK_KEYS[kind]); } catch { /* private mode */ }
  return v === "right" || v === "off" ? v : "title";
}
export function setMarkPlace(kind, place) {
  try { place === "title" ? localStorage.removeItem(MARK_KEYS[kind]) : localStorage.setItem(MARK_KEYS[kind], place); } catch { /* private mode */ }
  changed();
}

/** The page behind Settings follows at once (tools.js listens). */
const changed = () => document.dispatchEvent(new CustomEvent("codetta:shown-changed"));
