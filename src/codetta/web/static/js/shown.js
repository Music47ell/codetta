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
  formats: "codetta-show-formats", // the FLAC / MP3 column
};

// Whole parts of the page, as "home:mixes": each group keeps a list of the ones switched off. The columns are
// the other way round: extras, so the list is of the ones switched on.
const OFF_LISTS = { home: "codetta-home-off", side: "codetta-side-off", player: "codetta-player-off", album: "codetta-album-off", library: "codetta-library-off" };
const ON_LISTS = { column: "codetta-columns" };
const ORDER_KEY = "codetta-home-order";

const list = (key) => { try { return (localStorage.getItem(key) || "").split(",").filter(Boolean); } catch { return []; } };
const save = (key, value) => { try { value ? localStorage.setItem(key, value) : localStorage.removeItem(key); } catch { /* private mode */ } };

// The row of tags on an album's page, in Home and the Library, in this order: [id, name, there until you switch
// it off?]. What you chose is kept as the list of those on; an album only shows the ones it has.
export const ALBUM_TAGS = [["genre", "Genres", true], ["type", "Release type", true], ["edition", "Edition", true], ["version", "Album version", true],
  ["explicit", "Explicit", true], ["discs", "Number of discs", true], ["media", "Media", true], ["country", "Release country", true], ["original", "First release", true],
  ["label", "Label"], ["catalog", "Catalog number"], ["barcode", "Barcode"], ["status", "Release status"], ["language", "Language"], ["mood", "Mood"],
  ["grouping", "Grouping"], ["bpm", "BPM"], ["key", "Key"], ["composer", "Composer"], ["producer", "Producer"], ["conductor", "Conductor"],
  ["copyright", "Copyright"], ["comment", "Comment"]];
const TAGS_KEY = "codetta-album-tags", USUAL_TAGS = ALBUM_TAGS.filter((t) => t[2]).map(([id]) => id);
const tagsOn = () => { const mine = list(TAGS_KEY); return mine.length ? mine : USUAL_TAGS; };
function setTag(id, on) {
  const now = ALBUM_TAGS.map(([x]) => x).filter((x) => (x === id ? on : tagsOn().includes(x)));
  save(TAGS_KEY, now.join(",") === USUAL_TAGS.join(",") ? "" : now.join(",") || "none");
  changed();
}

/** Whether to show it: everything is, until you switch it off. */
export function shows(what) {
  const [group, id] = what.split(":");
  if (group === "tag") return tagsOn().includes(id);
  if (id) return ON_LISTS[group] ? list(ON_LISTS[group]).includes(id) : !list(OFF_LISTS[group]).includes(id);
  if ((what === "filenames" || what === "formats") && document.documentElement.dataset.role === "listener") return false; // about files: not a listener's
  try { return localStorage.getItem(SHOWN[what]) !== "off"; } catch { return true; }
}
export function setShows(what, on) {
  const [group, id] = what.split(":");
  if (group === "tag") { setTag(id, on); return; }
  if (id) {
    const key = ON_LISTS[group] || OFF_LISTS[group], rest = list(key).filter((x) => x !== id);
    save(key, (on === !!ON_LISTS[group] ? [...rest, id] : rest).join(","));
    changed();
    return;
  }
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

// An album's page: its cover from edge to edge, in the middle with round corners, or (a computer) small beside
// the title with the songs under both. A phone has no room beside it: there that one is the middle too.
export const ALBUM_COVERS = [["wide", "Edge to edge"], ["center", "Centered"], ["beside", "Beside the title"]];
const COVER_KEY = "codetta-album-cover";
export function albumCover() { try { const v = localStorage.getItem(COVER_KEY); return v === "center" || v === "beside" ? v : "wide"; } catch { return "wide"; } }
export function setAlbumCover(v) { save(COVER_KEY, v === "wide" ? "" : v); changed(); }

// Library health and Auto-match on Home while they need you, instead of in the Library (js/library.js).
const TASKS_KEY = "codetta-tasks-home";
export function tasksAtHome() { try { return localStorage.getItem(TASKS_KEY) === "on"; } catch { return false; } }
export function setTasksAtHome(on) { save(TASKS_KEY, on ? "on" : ""); changed(); }

// ---- Home's parts, in your order ----------------------------------------------------------------------

export const HOME_PARTS = [["quick", "Quick buttons"], ["played", "Recently played"], ["mixes", "Mixes"], ["smart", "Smart playlists"], ["albums", "Albums"],
  ["songs", "Songs"], ["artists", "Artists"], ["genres", "Genres"], ["playlists", "Playlists"], ["shared", "Shared with you"]];
const USUAL = HOME_PARTS.map(([id]) => id);

/** Every part's id, in your order; one added since you arranged them comes after the part it usually follows. */
export function homeOrder() {
  const mine = list(ORDER_KEY).filter((id) => USUAL.includes(id));
  if (!mine.length) return [...USUAL];
  for (const [i, id] of USUAL.entries()) if (!mine.includes(id)) mine.splice(i ? mine.indexOf(USUAL[i - 1]) + 1 : 0, 0, id);
  return [...new Set(mine)];
}
export function setHomeOrder(ids) {
  save(ORDER_KEY, ids.join(",") === USUAL.join(",") ? "" : ids.join(","));
  changed();
}

// ---- The three looks: a starting point, then every switch is yours -----------------------------------------
// A look sets what shows. Where things sit (Home's order, marks on the right) is left as you have it.

const LOOKS = {
  player: { filenames: false, formats: false, side: ["activity"], library: ["health", "match"] },
  manager: { ratings: false, star: false, home: ["mixes", "smart", "shared"], side: ["stats"], player: ["lyrics", "learn"], column: ["year", "genre", "bitrate"] },
  everything: {},
};
const LOOK_KEYS = [...Object.values(SHOWN), ...Object.values(MARK_KEYS), ...Object.values(OFF_LISTS), ...Object.values(ON_LISTS)];
const read = (key) => { try { return localStorage.getItem(key); } catch { return null; } };

/** What each stored choice is under a look: null, the usual. */
function lookValues(id) {
  const look = LOOKS[id], out = {};
  for (const [what, key] of Object.entries(SHOWN)) out[key] = look[what] === false ? "off" : null;
  for (const [kind, key] of Object.entries(MARK_KEYS)) out[key] = look[kind] === false ? "off" : read(key) === "right" ? "right" : null;
  for (const [group, key] of Object.entries({ ...OFF_LISTS, ...ON_LISTS })) out[key] = look[group]?.join(",") || null;
  return out;
}
const plain = (v) => (v === null || v === "on" ? "" : v.split(",").filter(Boolean).sort().join(","));

/** The look everything matches right now, or "" once you've made it your own. */
export const lookNow = () => Object.keys(LOOKS).find((id) => Object.entries(lookValues(id)).every(([key, v]) => plain(v) === plain(read(key)))) || "";

/** Wear a look. Returns a function that puts back what you had. */
export function setLook(id) {
  const before = LOOK_KEYS.map((key) => [key, read(key)]);
  const put = (pairs) => { for (const [key, v] of pairs) save(key, v); changed(); };
  put(Object.entries(lookValues(id)));
  return () => put(before);
}

/** The parts CSS hides (the sidebar, the player, the Library's cards), as words on the page's root. */
export function applyShown() {
  const off = ["side", "player", "album", "library"].flatMap((group) => list(OFF_LISTS[group]).map((id) => `${group}:${id}`));
  if (off.length) document.documentElement.dataset.off = off.join(" "); else delete document.documentElement.dataset.off;
}
document.addEventListener("codetta:shown-changed", applyShown);
applyShown();

/** The page behind Settings follows at once (tools.js and yours.js listen). */
const changed = () => document.dispatchEvent(new CustomEvent("codetta:shown-changed"));
