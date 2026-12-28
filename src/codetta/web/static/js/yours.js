// Your music: favourites, most and recently played, your albums, songs and genres (only the properly
// tagged ones), and playlists, shown like folders so playing, selecting and editing work as everywhere else. The same stars, plays and playlists your music apps
// see (kept by the server in listening.sqlite3); nothing here changes your files.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { downloadButton, keepItems, phoneMark } from "./onphone.js";
import { appLook, heroMix, homeHero, lookShelf } from "./applook.js";
import { $, ask, dragScroll, drawInBatches, fitCover, h, icon, lookingFor, ownShape, setKids } from "./dom.js";
import { openCoverView } from "./coverview.js";
import { animate, animateLater } from "./motion.js";
import { api } from "./api.js";
import { TILE, els, first, fmtDuration, fmtMinutes, isListener, plural, state, toast } from "./state.js";
import { albumStars } from "./ratings.js";
import { SEARCH, YOURS, fold, folderCache, hashFor, loadFolder, navigate, visibleTracks } from "./browse.js";
import { isPhone, openToolsMenu, popMenu, renderFolderHead, renderFolders, renderTracks } from "./tools.js";
import { artistPageHead } from "./artistpage.js";
import { heardCard } from "./heard.js";
import { hiddenMark } from "./hidden.js";
import { exportItem, folderItem, homePlaylists, listKnown } from "./sidemenu.js";
import { addToPlaylist } from "./addsongs.js";
import { playAll, queueTracks, togglePlay } from "./player.js";
import { currentLanguage, t as tr } from "./i18n.js";
import { ALBUM_TAGS, homeOrder, shows } from "./shown.js";
import { homeTasks } from "./library.js";
import { heartButton, markSongs, seedSongs } from "./hearts.js";
import { albumBio, albumCredits, artistAvatar, artistButton, artistName, bioTop } from "./artists.js";
import { selectedSongItems, setupPlaylistSongs } from "./playlistsongs.js";
import { coverMenu, describePlaylist, playlistCover, playlistHead } from "./playlistpage.js";
import { sharedHead, sharedShelf } from "./sharing.js";
import { statsHead, statsQuery } from "./stats.js";
import { activityHead, activityQuery } from "./activitypage.js";
import { deskLook, deskMode, appMode, onLayoutChange } from "./appmode.js";
import { festiveHello } from "./festive.js";
import { descriptionParts, genrePath, linkHelper } from "./genretext.js";
import { scrubber } from "./scrubber.js";
import { openMixMaker } from "./mixmaker.js";
import { openSmartEditor } from "./smartlists.js";
import { wrappedCard } from "./wrapped.js";
import { closePanel, searchStays } from "./suggest.js";

export const yoursKey = (view = "", id = "") => YOURS + (["playlist", "genre", "family", "album", "mix", "artist", "shared"].includes(view) ? `${view}:${id}` : view);
const parse = (key) => {
  const at = key.indexOf(":"); // a genre's name may have ":" in it: only the first one separates
  const view = at < 0 ? key.slice(1) : key.slice(1, at);
  const rest = at < 0 ? "" : key.slice(at + 1);
  return { view, id: Number(rest) || 0, genre: rest, album: rest };
};
const crumbs = () => [...isListener() ? [] : [{ name: "Library", path: "" }], { name: "Home", path: YOURS, ui: true }]; // a function: YOURS isn't there yet while modules load

/** The folder-shaped answer browse.js shows for a Your music "path". */
export async function fetchYours(path) {
  const { view, id, genre, album } = parse(path);
  if (!view || view === "library") {
    sendTimezone();
    const d = await api("GET", "/api/yours");
    yours.summary = d;
    if (view === "library") return { path, name: "Library", breadcrumbs: [...crumbs(), { name: "Library", path, ui: true }], folders: [], tracks: [], skipped: 0, yours: { view, ...d } };
    return { path, name: "Home", breadcrumbs: crumbs(), folders: [], tracks: [], skipped: 0, yours: { view: "", ...d } };
  }
  if (view === "activity") { // not music: it's listed beside Home, not in it
    const log = await api("GET", activityQuery());
    return { path, name: "Activity", breadcrumbs: [{ name: "Library", path: "" }, { name: "Activity", path, ui: true }], folders: [], tracks: [], skipped: 0,
      yours: { view, log } };
  }
  if (view === "stats") {
    const d = await api("GET", statsQuery());
    return { path, name: "Stats", breadcrumbs: [...crumbs(), { name: "Stats", path, ui: true }], folders: [], tracks: [], skipped: 0,
      yours: { view, stats: d } };
  }
  if (view === "shared") { // a playlist someone else here shares: "shared:<who>:<which>" (sharing.js)
    const d = await api("GET", `/api/shared/${album.split(":").map(encodeURIComponent).join("/")}`);
    seedSongs(d.tracks.map((t) => t.path), d.starred);
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path }], folders: [], tracks: d.tracks, skipped: 0,
      yours: { view, list: d, plays: d.plays, starred: d.starred, total: d.total } };
  }
  const extra = view === "playlist" ? `&id=${id}` : view === "genre" || view === "family" ? `&genre=${encodeURIComponent(genre)}&sort=${listSort("genrealbums").by}&turned=${listSort("genrealbums").turned}`
    : view === "album" || view === "mix" || view === "artist" ? `&album=${encodeURIComponent(album)}`
    : view === "albums" || view === "songs" || view === "artists" ? `&sort=${listSort(view).by}&turned=${listSort(view).turned}` : ""; // sorted by the server: Songs can have more than the page shows
  const d = await api("GET", `/api/yours?view=${encodeURIComponent(view)}${extra}`);
  if (Array.isArray(d.tracks) && Array.isArray(d.starred)) {
    seedSongs(d.tracks.map((t) => t.path), d.starred);
  }
  if (view === "mix") {
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path, ui: true }], folders: [], tracks: d.tracks, skipped: 0,
      yours: { view, mix: d, plays: d.plays, starred: d.starred, total: d.total } };
  }
  if (view === "artist") {
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path }], folders: [], tracks: [], skipped: 0,
      yours: { view, artist: d, top: d.tracks, plays: d.plays, starred: d.starred } };
  }
  if (view === "album") {
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: "Albums", path: yoursKey("albums"), ui: true }, { name: d.name, path }],
      folders: [], tracks: d.tracks, skipped: 0, yours: { view, album: d.album, rating: d.rating, household: d.household, plays: d.plays, starred: d.starred, total: d.total } };
  }
  if (view === "albums") {
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path, ui: true }], folders: [], tracks: [], skipped: 0,
      yours: { view, albums: d.albums, ratings: d.ratings || {} } };
  }
  if (view === "artists") {
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path, ui: true }], folders: [], tracks: [], skipped: 0,
      yours: { view, artists: d.artists } };
  }
  if (view === "genres") {
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path, ui: true }], folders: [], tracks: [], skipped: 0,
      yours: { view, genres: d.genres, families: d.families || [], trees: d.trees || {} } };
  }
  if (view === "family") {
    const all = yoursKey("genres");
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: "Genres", path: all, ui: true }, { name: d.name, path }], folders: [],
      tracks: d.tracks, skipped: 0, yours: { view, genre: d.name, members: d.members, tree: d.tree, albums: d.albums, plays: d.plays, starred: d.starred, total: d.total } };
  }
  if (view === "genre") {
    const all = yoursKey("genres");
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: "Genres", path: all, ui: true }, { name: d.name, path }], folders: [],
      tracks: d.tracks, skipped: 0, yours: { view, genre: d.name, partOf: d.part_of || null, tree: d.tree, spellings: d.spellings,
        albums: d.albums, plays: d.plays, starred: d.starred, total: d.total } };
  }
  return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path, ui: view !== "playlist" }], folders: [], tracks: d.tracks, skipped: 0,
    yours: { view, id, plays: d.plays, starred: d.starred, total: d.total, albums: d.albums || [], artists: d.artists || [],
      comment: d.comment || "", changed: d.changed, cover: d.cover || "", own_cover: !!d.own_cover, shared: !!d.shared } }; // a playlist's own
}

export const yours = { summary: null };

/** The overview's numbers and lists (playlists, mixes), fetched once and kept until something changes. */
export const yoursSummary = () => summary();
async function summary() {
  if (!yours.summary) {
    try { yours.summary = await api("GET", "/api/yours"); } catch { yours.summary = { starred: 0, played: 0, playlists: [] }; }
  }
  return yours.summary;
}

/** A heart was tapped somewhere (hearts.js): Your music's counts and lists are out of date. */
export function favouritesChanged(d) {
  changed(d);
}

/** Something changed: forget what's cached, and redraw if Your music is on screen. */
export function changed(d, { reload = true } = {}) {
  if (d && d.playlists) yours.summary = d;
  for (const key of [...folderCache.keys()]) if (key.startsWith(YOURS)) folderCache.delete(key);
  document.dispatchEvent(new CustomEvent("codetta:yours-changed")); // the desktop sidebar lists playlists too
  if (reload && state.path.startsWith(YOURS)) loadFolder(state.path, { keepScroll: true });
}

// ---- The head and the overview ---------------------------------------------------------------------

// ---- Audio quality badges (which are shown, and where: js/shown.js) ----------------------------------

/** "Hi-Res", "Lossless" or "MP3 320"; tapping it says exactly what the file is. Surround sound has a badge of its
 *  own: Dolby Atmos instead of the first, 5.1 beside it on an album, and only 5.1 on a song's row. */
export function qualityBadge(q, { album = false } = {}) {
  const sound = q && shows("surround") ? q.sound : "", tier = q && shows("quality") ? q.tier : "";
  if (!sound && !tier) return null;
  const label = q.tier === "lossy" ? q.label : tr(q.label);
  const detail = album && q.mixed ? `${q.detail} · ${tr("Lowest in this album; songs differ")}` : q.detail;
  const badge = (text, around) => h("button", { class: `q-badge${album ? " q-album" : ""}${around ? " q-sound" : ""}`, type: "button",
    dataset: { tier, sound }, translate: "no", title: detail, "aria-label": `${around ? sound : text}: ${detail}`,
    onclick: (e) => { e.stopPropagation(); toast(detail); } }, around ? icon("surround") : null, text);
  if (!sound) return badge(label);
  if (sound === "Dolby Atmos") return badge(album ? sound : "Atmos", true);
  return album && tier ? [badge(label), badge(sound, true)] : badge(sound, true);
}

// What kind of release an album is, as MusicBrainz names them in the "releasetype" tag.
const RELEASE_TYPES = { single: "Single", ep: "EP", soundtrack: "Soundtrack", compilation: "Compilation", live: "Live", remix: "Remix",
  "dj-mix": "DJ mix", "mixtape/street": "Mixtape", demo: "Demo", spokenword: "Spoken word", audiobook: "Audiobook",
  "audio drama": "Audio drama", interview: "Interview", broadcast: "Broadcast", "field recording": "Field recording" };

/** "Nov 20, 2026" from the date tag, in the page's language. */
function longDate(iso) {
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString(currentLanguage(), { year: "numeric", month: "short", day: "numeric" });
}

/** The name of a country or a language in the page's own, from its code ("GB", "eng"); the code if it has none. */
function codeName(type, code) {
  const own = type === "region" && { XW: "Worldwide", XE: "Europe" }[code];
  if (own) return tr(own);
  try { return new Intl.DisplayNames([currentLanguage()], { type }).of(code) || code; } catch { return code; }
}

/** An album's tags as a row of chips that scrolls sideways, on its page in Home and in the Library: its genres
 *  (each opens the genre), then whichever others are switched on (Settings → What you see → Tags on album pages). */
export function albumTagRow(genres, facts) {
  if (!shows("tags")) return null;
  const f = facts || {}, more = f.more || {};
  const chip = (ico, label, extra = {}) => h(extra.href ? "a" : "span", { class: "album-tag", ...extra }, ico ? icon(ico) : null, h("span", {}, label));
  const own = (ico, label, title) => chip(ico, label, { translate: "no", dir: "auto", title: tr(title) }); // the tag's own words
  const make = {
    genre: () => (genres || []).map((g) => chip("tag", g, { href: hashFor(yoursKey("genre", g)), translate: "no", dir: "auto", title: tr("Open this genre") })),
    type: () => (f.types || []).map((t) => chip(t === "compilation" ? "layers" : "note", tr(RELEASE_TYPES[t] || t))),
    edition: () => f.edition && own("spark", f.edition, "Edition"),
    version: () => f.version && own("spark", f.version, "Album version"),
    explicit: () => (f.explicit === "explicit" ? h("span", { class: "album-tag" }, h("span", { class: "e-mark", "aria-hidden": "true" }, "E"), h("span", {}, "Explicit"))
      : f.explicit === "clean" ? chip("check", "Clean") : null),
    discs: () => f.discs && chip("disc", plural(f.discs, "disc")),
    media: () => f.media && own("disc", f.media, "Media"),
    country: () => (f.country || []).map((c) => own("globe", codeName("region", c), "Release country")),
    original: () => f.original && chip("undo", tr("First released {year}").replace("{year}", f.original)),
    label: () => (f.labels || []).map((l) => own("disc", l, "Label")),
    language: () => (more.language || []).map((l) => own("globe", codeName("language", l), "Language")),
    bpm: () => more.bpm?.map((n) => own("pulse", `${n} BPM`, "BPM")),
  };
  const chips = ALBUM_TAGS.filter(([id]) => shows(`tag:${id}`))
    .flatMap(([id, name]) => (make[id] ? make[id]() : more[id]?.map((v) => own("tag", v, name))) || []);
  return chips.length ? dragScroll(h("div", { class: "album-tags", role: "list", "aria-label": "About this album" },
    chips.map((c) => h("span", { class: "album-tag-item", role: "listitem" }, c)))) : null;
}
const albumTags = (a) => albumTagRow(a.genres, a.facts);

const CREDIT_ROLES = [["composer", "Written by"], ["writer", "Written by"], ["lyricist", "Lyrics by"], ["producer", "Produced by"], ["engineer", "Engineered by"],
  ["mixer", "Mixed by"], ["arranger", "Arranged by"], ["remixer", "Remixed by"], ["conductor", "Conducted by"], ["djmixer", "DJ mix by"]];

/** Who made a song, from its tags: the artists, then each credit that's filled in. */
export function openCredits(t) {
  const all = (key) => [...new Set((t.tags?.[key] || []).flatMap((v) => String(v).split(";")).map((v) => v.trim()).filter(Boolean))];
  const rows = [["Performed by", all("artists").length ? all("artists") : all("artist")],
    ...CREDIT_ROLES.map(([key, label]) => [label, all(key)]), ["Record label", all("label")]].filter(([, names]) => names.length);
  const credited = rows.some(([label]) => label !== "Performed by" && label !== "Record label");
  ask({ title: first(t, "title") || t.name, confirmLabel: "Done", cancelLabel: null, cls: "credits-dialog",
    details: h("div", {},
      h("dl", { class: "credits" }, rows.flatMap(([label, names]) => [h("dt", {}, label), h("dd", { dir: "auto", translate: "no" }, names.join(", "))])),
      credited ? null : h("p", { class: "hint" }, "No more credits in this song's tags yet. Matching its album on MusicBrainz fills in who wrote and produced it.")) });
}

/** An album's own page: cover, title, artist, date · songs · length, its badge, its label and tags, then Play and Shuffle. */
/** The cover on an album's page: at its own shape (not cut or padded to a square), and a tap shows
 *  the picture itself, as it is in the file. */
function albumPageCover(a) {
  if (!a.cover) return h("span", { class: "yours-album-cover" }, icon("note"));
  const src = `/api/art?path=${encodeURIComponent(a.cover.path)}${a.cover.hash ? `&v=${a.cover.hash}` : ""}`;
  const img = ownShape(h("img", { src: `${src}&size=600`, alt: "", decoding: "async" }));
  const btn = h("button", { class: "yours-album-cover", type: "button", "aria-label": "Show the cover full size", title: "Show full size",
    onclick: () => openCoverView(src, { title: a.name, preview: img.src }) }, img);
  animate(btn, a.cover.path, { main: true }); // the album's animated cover, if it has one
  return btn;
}

/** The same in the iPhone app: the cover from edge to edge, fading into its colour, and one row of buttons. */
function coverHead(f) {
  const a = f.yours.album, facts = a.facts || {}, list = f.tracks;
  const round = (ico, label, attrs) => h(attrs.href ? "a" : "button", { class: "btn", type: attrs.href ? null : "button", "aria-label": label, title: label, ...attrs }, icon(ico));
  return h("div", { class: "yours-album-head" },
    albumPageCover(a),
    h("div", { class: "yours-album-text" },
      h("h1", { dir: "auto", translate: "no", class: a.name.length > 24 ? "long" : /\S{9}/.test(a.name) ? "mid" : null }, a.name, a.folder != null ? heartButton("album", a.folder, a.name, { cls: "in-title" }) : null),
      h("p", { class: "yours-album-artist", dir: "auto", translate: "no" },
        a.artist ? artistButton(a.artist, albumCredits(a.artist, list), { pictures: false, faces: [], plain: true }) : "", hiddenMark(a.id, { byName: true })),
      h("p", { class: "yours-album-meta" }, h("span", { class: "album-line" }, [(facts.date && longDate(facts.date)) || a.year, plural(a.songs, "song"), a.duration ? fmtMinutes(Math.round(a.duration / 60)) : ""].filter(Boolean).join("\u00a0· "), albumFlags(a)),
        qualityBadge(a.quality, { album: true })),
      albumTags(a),
      h("div", { class: "yours-album-actions" },
        h("button", { class: "btn look-main", type: "button", disabled: !list.length, onclick: () => playAll(list) }, icon("play"), "Play"),
        h("button", { class: "btn look-shuffle", type: "button", "aria-label": "Shuffle", title: "Shuffle", disabled: list.length < 2, onclick: () => playAll(list, true) },
          icon("shuffle"), h("span", { class: "look-shuffle-name" }, "Shuffle")), // its name shows on a computer, where it's as wide as Play
        downloadButton(list),
        a.folder != null && !isListener() ? round("pencil", "Edit tags", { class: "btn look-edit", href: hashFor(a.folder) }) : null)));
}

/** An album's bio, and the way to its files: under its songs in the app (on a computer the bio is over Play). */
export const albumExtras = (f) => { const a = f.yours.album; return [a.folder != null ? albumBio(a.folder) : null,
  a.folder != null && !isListener() ? h("a", { class: "btn look-wide look-lib", href: hashFor(a.folder), title: "Open the album's folder, to edit its tags" }, icon("folder"), "Show in Library") : null]; };
/** Its stars and the way to its files: in the app they're in the album's ⋯ menu. */
export const albumMenuStars = (f) => (shows("ratings") ? [{ node: albumStars(f.yours.album, f.yours.rating, f.yours.household) }, "-"] : [])
  .concat(f.yours.album.folder != null && !isListener() ? [{ icon: "folder", label: "Show in Library", run: () => navigate(f.yours.album.folder) }] : []);

function albumHead(f) {
  const a = f.yours.album;
  const phone = isPhone();
  const mins = Math.round((a.duration || 0) / 60);
  const facts = a.facts || {};
  const labels = (facts.labels || []).filter((name) => !/^\[.*\]$/.test(name.trim())); // "[no label]" is MusicBrainz saying there's none
  const from = labels.length ? h(phone ? "p" : "span", { class: "yours-album-label" }, labels.map((name, i) => [i ? ", " : "", h("a", { href: hashFor(SEARCH + `label:"${name}"`),
    translate: "no", dir: "auto", title: tr("Everything in your library from this label") }, name)])) : null;
  if (appLook() && a.cover) return coverHead(f);
  const rating = shows("ratings") ? albumStars(a, f.yours.rating, f.yours.household) : null;
  return h("div", { class: "yours-album-head" },
    albumPageCover(a),
    h("div", { class: "yours-album-text" },
      h("h1", { dir: "auto", translate: "no" }, a.name,
        a.folder != null ? heartButton("album", a.folder, a.name, { cls: "in-title" }) : null), // the same favourite as on its Library page
      h("p", { class: "yours-album-artist", dir: "auto", translate: "no" },
        a.artist ? artistButton(a.artist, albumCredits(a.artist, f.tracks), { pictures: true, faces: albumCredits(a.artist, f.tracks).slice(1), plain: true }) : "", hiddenMark(a.id, { byName: true })),
      h("p", { class: "yours-album-meta" }, h("span", { class: "album-line" }, [(facts.date && longDate(facts.date)) || a.year, plural(a.songs, "song"), mins ? fmtMinutes(mins) : ""].filter(Boolean).join("\u00a0· "), albumFlags(a)),
        phone ? null : from, qualityBadge(a.quality, { album: true })),
      phone ? from : null,
      phone ? albumTags(a) : rating || shows("tags") ? h("div", { class: "yours-album-facts" }, albumTags(a), rating) : null,
      h("div", { class: "yours-album-actions" },
        h("button", { class: "btn primary", type: "button", disabled: !f.tracks.length, onclick: () => playAll(f.tracks) }, icon("play"), "Play"),
        h("button", { class: "btn", type: "button", disabled: f.tracks.length < 2, onclick: () => playAll(f.tracks, true) }, icon("shuffle"), "Shuffle"),
        a.folder != null ? h("a", { class: "btn show-in-lib owner-only", href: hashFor(a.folder), title: "Open the album's folder, to edit its tags" }, icon("folder"), "Show in Library") : null),
      phone ? rating : null), // under Play there: above it, they'd push Play behind the player
    a.folder != null ? albumBio(a.folder) : null);
}

// ---- Mixes: playlists that build themselves (server: core/mixes.py) ------------------------------------

/** "Morning" is the listener's morning: tell the server this browser's time zone (once a visit). Its
 *  name ("Europe/London") lets the server place every past play right through daylight saving; the
 *  offset is for a browser that can't say. */
function sendTimezone() {
  const tz = -new Date().getTimezoneOffset();
  let zone = "";
  try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { /* an old browser: the offset will do */ }
  const sent = `${tz}|${zone}`;
  try { if (sessionStorage.getItem("codetta-tz-sent") === sent) return; sessionStorage.setItem("codetta-tz-sent", sent); } catch { /* private mode */ }
  api("PUT", "/api/mixes/settings", zone ? { tz, zone } : { tz }).catch(() => {});
}

/** What a mix of your own is made of, in the page's language ("1990s · Hip-Hop, R&B · Only favourites"). */
function recipeLine(r) {
  if (!r) return "";
  const some = (list, n) => list.slice(0, n).join(", ") + (list.length > n ? ` +${list.length - n}` : "");
  const parts = [];
  if (r.years) parts.push(`${r.years[0] || "…"}–${r.years[1] || "…"}`);
  else if (r.decades?.length) parts.push(r.decades.map((d) => `${d}s`).join(", "));
  if (r.genres?.length) parts.push(some(r.genres, 3));
  if (r.artist_names?.length) parts.push(some(r.artist_names, 2));
  if (r.bpm) parts.push(`${r.bpm[0]}–${r.bpm[1]} BPM`);
  if (r.favour === "only") parts.push(tr("Only favourites"));
  if (r.favour === "none") parts.push(tr("No favourites"));
  return parts.join(" · ") || tr("Your whole library");
}

/** A mix's description, in the page's language: what it is, then when it's updated. */
const mixNote = (m) => m.family === "custom"
  ? [recipeLine(m.recipe), m.updated ? tr(m.updated) : ""].filter(Boolean).join(" · ")  // a list of choices, then the sentence
  : [tr(m.note), m.updated ? tr(m.updated) : ""].filter(Boolean).join(" ");

const albumOf = new Map(); // a Library folder -> its album's ID in Your music (null: not a tagged album)

// ---- Where an album's plays go (each person's own): counted here, sent to ListenBrainz, to Last.fm ----
const scrob = { d: null, asking: null };
/** What the server says: the albums kept out of each, and which services are set up for this person. */
export function loadQuiet() {
  if (!scrob.asking) {
    scrob.asking = api("GET", "/api/yours/scrobble").then((d) => { scrob.d = d; return d; })
      .catch(() => scrob.d).finally(() => { setTimeout(() => { scrob.asking = null; }, 30000); });
  }
  return scrob.asking;
}

/** Whether none of this album's plays go out: not tracked at all, or kept from every service you have. */
function keptQuiet(id) {
  const d = scrob.d;
  if (!d || !id) return false;
  if ((d.untracked || []).includes(id)) return true;
  const svc = d.services || { listenbrainz: !!d.connected, lastfm: false };
  return (svc.listenbrainz || svc.lastfm) && (!svc.listenbrainz || d.quiet.includes(id)) && (!svc.lastfm || (d.lastfm_quiet || []).includes(id));
}

/** After an album's year, songs and length: a crossed-out eye when listeners don't see it, a crossed-out
 *  signal when its plays aren't scrobbled. Nothing at all otherwise. */
function albumFlags(a) {
  const box = h("span", { class: "album-flags" });
  const draw = () => {
    const quiet = keptQuiet(a.id) ? h("span", { class: "flag flag-quiet", role: "img", "aria-label": tr("Not scrobbled"), title: tr("Not scrobbled") }, icon("signaloff")) : null;
    setKids(box, ...[hiddenMark(a.id), quiet].filter(Boolean).flatMap((flag) => ["\u00a0· ", flag]));
  };
  draw();
  if (!scrob.d) loadQuiet().then(draw);
  return box;
}

/** The "Scrobbling…" item for an album's menus (its ⋯ on its page, and its long-press menu). */
export function scrobbleItem(id, name) {
  if (!id) return null;
  return { icon: "pulse", label: "Scrobbling…", group: "Listening", run: () => openScrobbling(id, name),
    title: "Whether this album's plays count here, and go to ListenBrainz and Last.fm" };
}

/** "Past plays": how many of yours are of this album, and a button to wipe them (tapped twice, the
 *  second time saying exactly what goes). Only here in Codetta: ListenBrainz and Last.fm keep theirs. */
function pastPlays(id) {
  const q = `/api/yours/scrobble/history?album=${encodeURIComponent(id)}`;
  const line = h("span", { class: "switch-sub" }, "…");
  const wipe = h("button", { class: "btn danger", type: "button", hidden: true }, "Wipe…");
  const row = h("div", { class: "switch-row past-plays" },
    h("span", { class: "switch-text" }, h("span", { class: "switch-title" }, "Past plays"), line), wipe);
  let n = 0;
  let armed = false;
  const show = (plays) => {
    n = plays;
    line.textContent = n ? tr(n === 1 ? "{n} play in your history" : "{n} plays in your history", { n }) : tr("None in your history");
    wipe.hidden = !n;
  };
  api("GET", q).then((d) => show(d.plays)).catch(() => { line.textContent = tr("Couldn't count them"); });
  wipe.addEventListener("click", async () => {
    if (!armed) {
      armed = true;
      wipe.textContent = tr("Wipe {n}", { n });
      wipe.className = "btn danger-fill";
      line.textContent = tr("Play counts, Stats, Mixes and Most played forget them. ListenBrainz and Last.fm keep what they already have.");
      return;
    }
    wipe.disabled = true;
    try {
      await api("DELETE", q);
      show(0);
      toast("Past plays wiped", "success");
    } catch (err) { toast(err.message, "error"); wipe.disabled = false; }
  });
  return row;
}

async function openScrobbling(id, name) {
  const d = await loadQuiet();
  if (!d) { toast("Couldn't load your scrobbling settings. Try again.", "error"); return; }
  const svc = d.services || { listenbrainz: !!d.connected, lastfm: false };
  const row = (key, title, sub, on) => h("label", { class: "switch-row" },
    h("span", { class: "switch-text" }, h("span", { class: "switch-title" }, title), h("span", { class: "switch-sub" }, sub)),
    h("input", { type: "checkbox", role: "switch", name: key, checked: on }));
  const quiet = row("untrack", "Don't track this album", "It still plays and shows up in search, but leaves no trace: nothing counted, sent or shown as playing",
    (d.untracked || []).includes(id));
  const box = h("div", { class: "sk-fields scrobble-switches" },
    quiet,
    row("count", "Count in Codetta", "Play counts, Stats, Mixes and Most played", !d.uncounted.includes(id)),
    svc.listenbrainz ? row("send", "Send to ListenBrainz", "Added to your ListenBrainz listening history", !d.quiet.includes(id)) : null,
    svc.lastfm ? row("lastfm", "Send to Last.fm", "Scrobbled to your Last.fm profile", !(d.lastfm_quiet || []).includes(id)) : null,
    svc.listenbrainz && svc.lastfm ? null : h("p", { class: "hint" }, "Connect ListenBrainz or Last.fm in Settings → Listening to scrobble your plays there."));
  box.append(pastPlays(id));
  const master = quiet.querySelector("input");
  const follow = () => { for (const r of box.querySelectorAll(".switch-row:not(.past-plays)")) if (r !== quiet) { r.classList.toggle("is-off", master.checked); r.querySelector("input").disabled = master.checked; } };
  master.addEventListener("change", follow);
  follow();
  if (!await ask({ title: tr("Scrobbling for “{x}”", { x: name }), message: "Where this album's plays go. Only for you: other people on this Codetta choose for themselves.",
    details: box, confirmLabel: "Save" })) return;
  const body = { album: id };
  for (const input of box.querySelectorAll("input")) body[input.name] = input.checked;
  body.track = !body.untrack;
  delete body.untrack;
  try {
    scrob.d = await api("PUT", "/api/yours/scrobble", body);
    if (state.folder?.yours?.view === "album") renderFolderHead();
    toast(tr("Saved for “{x}”", { x: name }), "success");
  } catch (err) { toast(err.message, "error"); }
}

/** "Show in Your music" for a Library album page: a link to the same album's listening page. It
 *  appears once the server has said which album the folder is (asked once per folder a visit). */
export function yoursLink(folder) {
  const a = h("a", { class: "spot-chip yours-link", hidden: true, title: "Open this album's page in Home, to listen" }, icon("play"), "Show in Home");
  // Not in Home (Home lists songs with a title and an artist): say what's missing instead of nothing.
  const why = h("span", { class: "yours-why", hidden: true, title: "Home lists songs that have a title and an artist. Add what's missing in the editor, and the album appears in Home." });
  const show = (d) => {
    if (d?.id) { a.href = hashFor(yoursKey("album", d.id)); a.hidden = false; return; }
    const missing = d?.missing || [];
    if (!missing.length) return;
    why.textContent = missing.includes("artist") && missing.includes("title") ? tr("Not in Home: some songs have no title or artist")
      : missing.includes("artist") ? tr("Not in Home: no artist tag") : tr("Not in Home: some songs have no title");
    why.hidden = false;
  };
  if (albumOf.has(folder)) show(albumOf.get(folder));
  else api("GET", `/api/yours/album-of?path=${encodeURIComponent(folder)}`).then((d) => { if (d.id) albumOf.set(folder, d); show(d); }).catch(() => {});
  return [a, why];
}

/** "Show in Home" on an artist's folder in the Library: their page there, once the server has said which it is. */
export function artistHomeLink(folder) {
  const a = h("a", { class: "spot-chip yours-link", hidden: true, title: "Open this artist's page in Home, to listen" }, icon("play"), "Show in Home");
  const show = (id) => { a.href = hashFor(yoursKey("artist", id)); a.hidden = false; };
  if (artistOf.has(folder)) show(artistOf.get(folder));
  else api("GET", `/api/yours/artist-of?path=${encodeURIComponent(folder)}`).then((d) => { if (d.id) { artistOf.set(folder, d.id); show(d.id); } }).catch(() => {});
  return a;
}
const artistOf = new Map(); // folder -> its artist page's ID

/** A mix's cover, drawn by the server (core/mixcovers.py): its colour, the name and a few of its albums.
 *  The same cover music apps show. ``key`` changes when the cover does, so each one is kept. */
export function mixCover(id, key, size = 600) {
  const src = `/api/mixes/${encodeURIComponent(id)}/cover?size=${size}&lang=${currentLanguage()}${key ? `&v=${key}` : ""}`;
  return h("span", { class: "mix-cover" }, h("img", { src, alt: "", loading: "lazy", decoding: "async",
    onerror: (e) => e.currentTarget.replaceWith(icon("autoplay")) }));
}

const mixCard = (m) => h("a", { class: "folder yours-card yours-mix", "data-list": m.id, href: hashFor(yoursKey("mix", m.id)), title: m.subject || tr(m.name) },
  h("span", { class: "folder-cover" }, mixCover(m.id, m.cover, 300)),
  h("span", { class: "folder-text" },
    h("span", { class: "folder-name", dir: "auto" }, tr(m.name)),
    h("span", { class: "folder-meta", dir: "auto", translate: m.subject ? "no" : null }, m.subject || plural(m.count, "song"))));

const mixRow = (m) => h("a", { class: "yours-row", "data-list": m.id, href: hashFor(yoursKey("mix", m.id)) },
  h("span", { class: "yours-thumb" }, mixCover(m.id, m.cover, 120)),
  h("span", { class: "yours-row-text" },
    h("span", { class: "yours-row-name", dir: "auto" }, tr(m.name)),
    h("span", { class: "yours-row-meta", dir: "auto", translate: m.subject ? "no" : null }, m.subject || plural(m.count, "song"))));

/** The last card on the mixes shelf: make one of your own. */
const makeMixCard = () => h("button", { type: "button", class: "folder yours-card yours-mix make-mix", onclick: () => openMixMaker() },
  h("span", { class: "folder-cover make-mix-cover" }, icon("plus")),
  h("span", { class: "folder-text" }, h("span", { class: "folder-name" }, "Make a mix"),
    h("span", { class: "folder-meta" }, "Pick years, genres, artists")));

const makeMixRow = () => h("button", { type: "button", class: "yours-row make-mix", onclick: () => openMixMaker() },
  h("span", { class: "yours-thumb make-mix-cover" }, icon("plus")),
  h("span", { class: "yours-row-text" }, h("span", { class: "yours-row-name" }, "Make a mix"),
    h("span", { class: "yours-row-meta" }, "Pick years, genres, artists")));

function mixShelf(mixes, canMake = false) {
  if (!mixes?.length && !canMake) return null;
  const shelf = shelfOf("mixes", mixes || [], mixCard, mixRow);
  if (canMake) shelf.append(shelf.classList.contains("yours-rows") ? makeMixRow() : makeMixCard());
  return h("section", { class: "yours-sec yours-mixes" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, "Mixes"), h("span", { class: "yours-sec-count" }, plural(mixes.length, "mix", "mixes")),
      h("span", { class: "spacer" }), viewToggle("mixes")),
    h("p", { class: "yours-sec-sub" }, "Playlists that build themselves from how you listen. They're in your music apps too."),
    shelf);
}

/** Smart playlists (.nsp rules: Settings → Listening → Smart playlists), on a shelf of their own. */
function smartShelf(lists) {
  if (!lists?.length) return null;
  return h("section", { class: "yours-sec yours-mixes yours-smart" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, "Smart playlists"), h("span", { class: "yours-sec-count" }, plural(lists.length, "playlist")),
      h("span", { class: "spacer" }), h("button", { class: "link-btn", type: "button", onclick: () => import("./settings.js").then((m) => m.openSettings("listening", "set-smart")) }, "Manage")),
    h("p", { class: "yours-sec-sub" }, "Their rules pick the songs, and they keep up as you listen. They're in your music apps too."),
    shelfOf("mixes", lists, mixCard, mixRow));
}

/** A mix's own page: its covers, name (or this week's subject), what it is, Play and Shuffle. */
function mixHead(f) {
  const m = f.yours.mix;
  const mins = Math.round(f.tracks.reduce((n, t) => n + (t.duration || 0), 0) / 60);
  return h("div", { class: "yours-album-head yours-mix-head" },
    h("span", { class: "yours-album-cover" }, mixCover(m.id, m.cover, 1000)),
    h("div", { class: "yours-album-text" },
      m.subject ? h("p", { class: "yours-mix-kind" }, tr(m.name)) : m.family === "smart" ? h("p", { class: "yours-mix-kind" }, "Smart playlist") : null,
      h("h1", { dir: "auto", translate: m.subject ? "no" : null }, m.subject || m.name),
      h("p", { class: "yours-mix-note" }, mixNote(m)),
      h("p", { class: "yours-album-meta" }, f.yours.total > f.tracks.length // a smart playlist of tens of thousands: the page has the first part
        ? tr("The first {shown} of {songs}", { shown: f.tracks.length.toLocaleString(), songs: plural(f.yours.total, "song") })
        : [plural(f.tracks.length, "song"), mins ? fmtMinutes(mins) : ""].filter(Boolean).join("\u00a0· ")),
      h("div", { class: "yours-album-actions" },
        h("button", { class: "btn primary", type: "button", disabled: !f.tracks.length, onclick: () => playAll(f.tracks) }, icon("play"), "Play"),
        h("button", { class: "btn", type: "button", disabled: f.tracks.length < 2, onclick: () => playAll(f.tracks, true) }, icon("shuffle"), "Shuffle"),
        m.family === "custom" && m.recipe ? h("button", { class: "btn", type: "button", onclick: () => openMixMaker(m.recipe) }, icon("pencil"), "Edit") : null,
        m.family === "smart" ? h("button", { class: "btn", type: "button", onclick: async () => { if (await openSmartEditor({ id: m.id })) loadFolder(state.path); } },
          icon("pencil"), "Edit") : null)));
}

// ---- Recreate a mix (its page's ⟳): fresh picks now, or its own length and leanings ---------------------

const LENGTHS = [["", "As in Settings"], ["s25", "25 songs"], ["s50", "50 songs"], ["s100", "100 songs"], ["s200", "200 songs"],
  ["m60", "About 1 hour"], ["m120", "About 2 hours"], ["m180", "About 3 hours"]];
const lengthKey = (l) => (!l ? "" : l.minutes ? `m${l.minutes}` : `s${l.songs}`);
const lengthOf = (k) => (!k ? null : k[0] === "m" ? { minutes: +k.slice(1) } : { songs: +k.slice(1) });

async function mixAgain(path, fn) {
  try { await fn(); } catch (err) { toast(err.message, "error"); return; }
  for (const key of [...folderCache.keys()]) if (key.startsWith(YOURS)) folderCache.delete(key); // Home's cards follow
  yours.summary = null;
  document.dispatchEvent(new CustomEvent("codetta:yours-changed")); // and the sidebar's
  await loadFolder(path);
}

/** One choice as a row of buttons (radio), for the Recreate sheet. */
function choice(name, options, now) {
  return h("div", { class: "segmented recreate-seg", role: "radiogroup", "aria-label": name }, options.map(([v, label]) =>
    h("label", {}, h("input", { type: "radio", name, value: v, checked: v === now }), h("span", {}, label))));
}

export const openRecreateMenu = (anchor, m) => openToolsMenu(anchor, recreateItems(m));

/** What Recreate offers for a mix (its page's ⟳, and its menu in the sidebar). */
export function recreateItems(m) {
  const r = m.recreate || {};
  const path = state.path;
  return [
    r.fresh ? { group: m.name, icon: "refresh", label: "Fresh picks now", title: "Draw this mix again today, from the same recipe",
      run: () => mixAgain(path, () => api("POST", `/api/mixes/${encodeURIComponent(m.id)}/fresh`)) } : null,
    { group: r.fresh ? undefined : m.name, icon: "wand", label: "Recreate…", run: () => openRecreate(m) },
    r.changed ? { icon: "undo", label: "Back to how Codetta makes it",
      run: () => mixAgain(path, () => api("DELETE", `/api/mixes/${encodeURIComponent(m.id)}/recreate`)) } : null,
  ].filter(Boolean);
}

async function openRecreate(m) {
  const r = m.recreate || {};
  const inSettings = r.settings_length && (LENGTHS.find(([v]) => v === lengthKey(r.settings_length))?.[1] || plural(r.settings_length.songs, "song"));
  const len = h("select", { "aria-label": "Length" }, LENGTHS.map(([v, label]) => h("option", { value: v, selected: v === lengthKey(r.length) },
    v || !inSettings ? label : tr("As in Settings ({x})", { x: tr(inSettings) }))));
  const favour = r.favour ? choice("recreate-favour", [["standard", "Standard"], ["more", "More"], ["fewer", "Fewer"]], r.chosen_favour || "standard") : null;
  const lean = r.lean ? choice("recreate-lean", [["week", "This week"], ["recent", "Recent weeks"], ["all", "All time"]], r.chosen_lean || "recent") : null;
  const keep = choice("recreate-keep", [["always", "From now on"], ["today", "Just today"]], r.keep || "always");
  const field = (label, control) => h("div", { class: "recreate-field" }, h("span", { class: "field-label" }, label), control);
  const ok = await ask({
    title: tr("Recreate {mix}", { mix: m.subject || m.name }), message: "Made again from your listening with these choices. Its name stays, so music apps keep it pinned.",
    details: h("div", { class: "recreate-form" }, field("Length", len), favour ? field("Favourites", favour) : null,
      lean ? field("Leans on", lean) : null, field("Keep these choices", keep)),
    confirmLabel: "Recreate",
  });
  if (!ok) return;
  const pick = (name) => document.querySelector(`input[name="${name}"]:checked`)?.value;
  await mixAgain(state.path, () => api("PUT", `/api/mixes/${encodeURIComponent(m.id)}/recreate`, {
    length: lengthOf(len.value), favour: pick("recreate-favour") || "standard", lean: pick("recreate-lean") || "recent",
    keep: pick("recreate-keep") || "always" }));
}

/** The one row of buttons on a genre's (or a family's) page. The page's tools join it (tools.js, renderFolderHead). */
function genreActions(f, ...more) {
  return h("div", { class: "yours-album-actions genre-actions" },
    h("button", { class: "btn primary", type: "button", disabled: !f.tracks.length, onclick: () => playAll(f.tracks) }, icon("play"), "Play"),
    h("button", { class: "btn", type: "button", disabled: f.tracks.length < 2, onclick: () => playAll(f.tracks, true) }, icon("shuffle"), "Shuffle"),
    ...more);
}

export function yoursHead(f) {
  const y = f.yours;
  if (y.view === "mix") return mixHead(f);
  if (y.view === "shared") return sharedHead(f);
  if (y.view === "artist") return artistPageHead(f);
  if (y.view === "activity") return activityHead();
  if (y.view === "stats") return statsHead(f);
  if (y.view === "album") return albumHead(f);
  if (!y.view && appLook() && heroMix(y)) return homeHero(heroMix(y));
  if (!y.view && appMode()) {
    // The listening layout's home: a greeting, with Stats a tap away.
    const hour = new Date().getHours();
    const name = state.auth?.username || "";
    const hello = festiveHello(name) || (hour < 12 ? (name ? `Good morning, ${name}` : "Good morning") : hour < 18 ? (name ? `Good afternoon, ${name}` : "Good afternoon")
      : (name ? `Good evening, ${name}` : "Good evening"));
    return h("div", { class: "yours-head yours-hello" },
      h("h1", { dir: "auto" }, hello),
      h("a", { class: "yours-hello-stats", href: hashFor(yoursKey("stats")), "aria-label": "Stats", title: "Stats: your listening in numbers" }, icon("chart")),
      wrappedCard(y.wrapped));
  }
  if (!y.view) {
    return h("div", { class: "yours-head" },
      h("h1", {}, "Home"),
      h("p", {}, "Favourites, plays, your albums, songs and genres, and playlists, shared with your music apps."),
      wrappedCard(y.wrapped));
  }
  if (y.view === "library") return h("div", { class: "yours-head" }, h("h1", {}, "Library"));
  if (y.view === "genres") {
    const n = y.genres.length;
    return h("div", { class: "yours-head" },
      h("div", { class: "yours-title-row" }, h("h1", {}, f.name), n ? genreSortControls() : null),
      h("p", {}, !n ? NO_GENRES : genreGroup() === "families" && y.families?.length // the chip says how they're sorted and grouped
        ? `${plural(n, "genre")}\u00a0· ${plural(y.families.length, "family", "families")}` : plural(n, "genre")));
  }
  if (y.view === "genre") {
    const n = f.tracks.length;
    const songs = y.total > n ? `The first ${n.toLocaleString()} of ${y.total.toLocaleString()} songs` : plural(n, "song");
    // The same genre spelled other ways in some files ("Hip Hop" next to "Hip-Hop") is shown here as one.
    const others = (y.spellings || []).filter((s) => s.name !== f.name);
    return h("div", { class: "yours-head" }, h("h1", { dir: "auto", translate: "no" }, f.name),
      h("p", {}, y.albums.length ? `${songs} · ${plural(y.albums.length, "album")}` : songs),
      y.partOf ? genrePath(y.tree, y.partOf) : null,
      others.length ? h("p", { class: "hint genre-spellings" },
        tr("Also spelled {names} in some files. They're shown together here, and Rename can write one spelling to all of them.",
          { names: others.map((s) => `“${s.name}”`).join(", ") })) : null,
      genreActions(f,
        h("button", { class: "btn owner-only genre-rename", type: "button", title: "Rename this genre on every song, or merge it into another",
          onclick: (e) => renameGenre(f.name, e.currentTarget, others.length > 0) }, icon("rename"), "Rename")),
      ...genreBio(f.name));
  }
  if (y.view === "family") {
    // A family of genres (Hip-Hop: Trap, Drill, Boom Bap…): every song of them, its genres to narrow it down.
    const n = f.tracks.length;
    const songs = y.total > n ? `The first ${n.toLocaleString()} of ${y.total.toLocaleString()} songs` : plural(n, "song");
    return h("div", { class: "yours-head" }, h("h1", { dir: "auto", translate: "no" }, f.name),
      h("p", {}, [songs, y.albums.length ? plural(y.albums.length, "album") : "", plural(y.members.length, "genre")].filter(Boolean).join("\u00a0· ")),
      dragScroll(h("div", { class: "album-tags family-genres" }, y.members.map((m) => h("a", { class: "album-tag", href: hashFor(yoursKey("genre", m.name)),
        translate: "no", dir: "auto", title: plural(m.songs, "song") }, icon("tag"), m.name)))),
      genreActions(f),
      ...genreBio(f.name));
  }
  if (y.view === "artists") {
    const n = y.artists.length;
    return h("div", { class: "yours-head" },
      h("div", { class: "yours-title-row" }, h("h1", {}, f.name), n ? listSortChip(y.view) : null, n ? viewToggle(y.view) : null),
      h("p", {}, n ? plural(n, "artist") : NO_ARTISTS));
  }
  if (y.view === "albums" || y.view === "songs") {
    const n = y.view === "albums" ? y.albums.length : f.tracks.length;
    const line = y.view === "albums"
      ? (n ? plural(n, "album") : NO_ALBUMS)
      : !n ? NO_SONGS
      : y.total > n ? `The first ${n.toLocaleString()} of ${y.total.toLocaleString()} songs. Search to find the others.` : plural(n, "song");
    return h("div", { class: "yours-head" },
      h("div", { class: "yours-title-row" }, h("h1", {}, f.name), n ? listSortChip(y.view) : null, n ? viewToggle(y.view) : null),
      h("p", {}, line));
  }
  if (y.view === "starred") {
    const parts = [[y.artists.length, "artist"], [y.albums.length, "album"], [f.tracks.length, "song"]].filter(([k]) => k).map(([k, w]) => plural(k, w));
    return h("div", { class: "yours-head" }, h("h1", {}, f.name),
      h("p", {}, parts.length ? parts.join("\u00a0· ") : "No favourites yet. Tap the ♥ on an album's page or next to a song."));
  }
  if (y.view === "playlist") {
    if (ro.id !== y.id) ro.on = false; // another playlist: reordering starts off
    return playlistHead(f);
  }
  const n = f.tracks.length;
  return h("div", { class: "yours-head" },
    h("h1", {}, f.name),
    h("p", {}, n ? plural(n, "song") : "Nothing played yet."));
}

// ---- A genre's bio, from Wikipedia (the Wikipedia connection) ------------------------------------------

const bioCache = new Map(); // genre + language -> the /api/genres/info answer (or a Promise of it)

/** Forget a genre's answers in every language (your own text is the same in all of them). */
export function forgetGenre(name) {
  const prefix = `${name.toLowerCase()}\u001f`;
  for (const k of [...bioCache.keys()]) if (k.startsWith(prefix)) bioCache.delete(k);
}

function genreInfo(name) {
  const key = `${name.toLowerCase()}\u001f${currentLanguage()}`;
  if (!bioCache.has(key)) {
    const p = api("GET", `/api/genres/info?name=${encodeURIComponent(name)}&lang=${encodeURIComponent(currentLanguage())}`)
      .then((d) => { bioCache.set(key, d); return d; })
      .catch(() => { bioCache.delete(key); return null; });
    bioCache.set(key, p);
    if (bioCache.size > 200) bioCache.delete(bioCache.keys().next().value);
  }
  return bioCache.get(key);
}

/** The bio under a genre's title, filled in when it arrives (the same look as an artist's): your own text
 * when you've written one (kept on this server), else Wikipedia's. A link below writes or edits yours. */
let draft = null; // { name, text, d }: a text being written survives the head being drawn again

function genreBio(name) {
  const slot = h("div", { class: "artist-extra genre-bio" });
  // Under the bio: the links to your own text, and on a phone the page's tools at the other end of the line (tools.js).
  const linkLine = h("p", { class: "genre-own-link" }), foot = h("div", { class: "genre-foot" }, linkLine);
  const key = `${name.toLowerCase()}\u001f${currentLanguage()}`;
  let editing = false;
  const fill = (d) => {
    if (editing) return;
    slot.classList.remove("bio-open");
    const own = d?.own || "";
    const wiki = d?.bio || null;
    const showOwn = !!own && !(d?.wiki && wiki); // yours, unless you switched back to Wikipedia's (and there is one)
    const bio = showOwn ? null : wiki;
    const text = showOwn ? own : (wiki?.text || "");
    const link = (label, run) => h("button", { class: "link-btn", type: "button", onclick: run }, label);
    const links = !own ? [link("Write your own text for this genre", () => edit(d))]
      : showOwn ? [link("Edit your text", () => edit(d)), wiki ? link("Switch back to Wikipedia", () => use(d, true)) : null]
      : [link("Switch to your own text", () => use(d, false)), link("Edit your text", () => edit(d))];
    setKids(slot,
      text ? h("div", { class: "artist-bio bio-card" },
        bioTop("About", !!bio),
        h("p", { class: `artist-bio-text${showOwn ? " own" : ""}`, dir: "auto", lang: bio ? bio.lang : null },
          descriptionParts(showOwn ? d.own_parts : bio.parts, text)),
        h("p", { class: "artist-bio-foot" },
          h("button", { class: "btn artist-bio-more", type: "button", "aria-expanded": "false", onclick: (e) => {
            const open = slot.classList.toggle("bio-open");
            e.currentTarget.textContent = open ? "Less" : "More";
            e.currentTarget.setAttribute("aria-expanded", String(open));
          } }, "More"),
          bio ? h("a", { href: bio.url, target: "_blank", rel: "noopener noreferrer" }, "From Wikipedia")
            : h("span", {}, "Your own text"))) : null);
    setKids(linkLine, ...links.filter(Boolean).flatMap((b, i) => (i ? [" · ", b] : [b])));
    // "More" only when the text is cut off (a short text of your own fits whole).
    requestAnimationFrame(() => {
      const p = slot.querySelector(".artist-bio-text");
      if (p && !slot.classList.contains("bio-open") && p.scrollHeight <= p.clientHeight + 1) {
        const more = slot.querySelector(".artist-bio-more");
        more?.remove(); // the text fits whole: nothing to open
        slot.classList.add("bio-open"); // shown whole, with your line breaks
      }
    });
  };
  /** Show Wikipedia's text (true) or yours (false); yours is kept either way. */
  const use = async (d, wiki) => {
    try {
      const r = await api("PUT", "/api/genres/info", { name, wiki });
      const next = { ...d, own: r.own, wiki: r.wiki };
      forgetGenre(name);
      bioCache.set(key, next);
      fill(next);
    } catch (err) { toast(err.message, "error"); }
  };
  const edit = (d, text = null) => {
    editing = true;
    const own = d?.own || "";
    const box = h("textarea", { class: "genre-own-input", rows: "6", maxlength: "5000", dir: "auto",
      "aria-label": `Your text for ${name}`, placeholder: "What this genre means to you, its history, artists to start with…" });
    box.value = text ?? (own || d?.bio?.text || "");
    draft = { name, text: box.value, d };
    box.addEventListener("input", () => { if (draft?.name === name) draft.text = box.value; });
    const done = () => { editing = false; draft = null; forgetGenre(name); genreInfo(name).then(fill); };
    const save = async (text, btn) => {
      btn.disabled = true;
      try {
        await api("PUT", "/api/genres/info", { name, text });
        toast(text.trim() ? "Saved your text" : "Removed your text", "success");
        done();
      } catch (err) { toast(err.message, "error"); btn.disabled = false; }
    };
    setKids(linkLine);
    setKids(slot, h("div", { class: "genre-own-edit" }, box, linkHelper(box),
      h("p", { class: "hint" }, "Everyone who uses your Codetta sees this. It's never sent anywhere."),
      h("div", { class: "inbox-settings-actions" },
        own ? h("button", { class: "btn", type: "button", onclick: (e) => save("", e.currentTarget) }, "Remove your text") : null,
        h("button", { class: "btn", type: "button", onclick: () => { editing = false; draft = null; fill(d); } }, "Cancel"),
        h("button", { class: "btn primary", type: "button", onclick: (e) => save(box.value, e.currentTarget) }, "Save"))));
    if (text == null) box.focus();
  };
  if (draft?.name === name) { edit(draft.d, draft.text); return [slot, foot]; }
  draft = null; // another genre: a text left unsaved is dropped
  const known = bioCache.get(key);
  if (known && !(known instanceof Promise)) fill(known);
  else {
    fill(null);
    slot.prepend(lookingFor("Looking for the genre on Wikipedia…"));
    genreInfo(name).then(fill);
  }
  return [slot, foot];
}

// ---- Albums and songs: grid (a streaming app's shelf) or list (easier to scan and search) -------------

const NO_ALBUMS = "Albums show up here once their songs have an album title and an album artist. Match on MusicBrainz fills those in.";
const NO_ARTISTS = "Artists show up here once their albums have an album title and an album artist. Match on MusicBrainz fills those in.";
const NO_SONGS = "Songs show up here once they have a title and an artist.";
const NO_GENRES = "Genres show up here once your songs have a genre tag. Match on MusicBrainz can fill it in.";
// Every shelf of covers can be a list instead; each remembers its own choice.
const VIEW_KEYS = { artists: "codetta-yours-artists", albums: "codetta-yours-albums", songs: "codetta-yours-songs", played: "codetta-yours-played-view",
  mixes: "codetta-yours-mixes-view", playlists: "codetta-yours-playlists-view", genres: "codetta-yours-genres-view", favartists: "codetta-yours-fav-artists-view",
  favalbums: "codetta-yours-fav-albums-view", genrealbums: "codetta-yours-genre-albums-view",
  // An artist's page: one choice for its three shelves (albums, singles and EPs, appears on)
  artistalbums: "codetta-yours-artist-view", artistsingles: "codetta-yours-artist-view", artistappears: "codetta-yours-artist-view" };

/** "grid" or "list" for one shelf (this browser remembers it). Songs start as a list, every other shelf as covers. */
export function yoursView(section) {
  try {
    const v = localStorage.getItem(VIEW_KEYS[section]);
    if (v === "grid" || v === "list") return v;
  } catch { /* private mode */ }
  if (isListener() && section !== "songs") return "grid"; // a music app shows covers
  return section === "albums" || section === "genrealbums" || section === "playlists" || section.startsWith("artist") ? "grid" : "list";
}

function setYoursView(section, v) {
  try { localStorage.setItem(VIEW_KEYS[section], v); } catch { /* private mode */ }
  renderFolderHead(); renderFolders(); renderTracks();
}

const LABELS = { albums: { grid: "Show albums as a grid", list: "Show albums as a list" },
  songs: { grid: "Show songs as a grid", list: "Show songs as a list" } };
const ANY_LABELS = { grid: "Show as a grid", list: "Show as a list" };

/** Two icons side by side, the chosen one lit in Codetta's colour. */
export function viewToggle(section) {
  const label = section === "albums" ? "Show albums as" : section === "songs" ? "Show songs as" : "Show as";
  return h("div", { class: "view-toggle", role: "group", "aria-label": label },
    ["grid", "list"].map((v) => h("button", {
      type: "button", class: "icon-btn", title: v === "grid" ? "Grid" : "List",
      "aria-label": (LABELS[section] || ANY_LABELS)[v],
      "aria-pressed": String(yoursView(section) === v), onclick: () => setYoursView(section, v),
    }, icon(v === "grid" ? "grid" : "rows"))));
}

export const artImg = (path, hash) => animateLater(fitCover(h("img", { src: `/api/art?path=${encodeURIComponent(path)}${hash ? `&v=${hash}` : ""}&size=${TILE}`,
  alt: "", loading: "lazy", decoding: "async", onerror: (e) => e.currentTarget.replaceWith(icon("note")) })), path);
const albumArt = (a) => (a.cover ? artImg(a.cover.path, a.cover.hash) : icon("note"));
const songArt = (t) => (t.art ? artImg(t.path, t.art.hash) : icon("note"));
/** Texts and elements with a dot between them; the empty ones left out. */
const dotted = (...parts) => parts.filter(Boolean).flatMap((x, i) => (i ? ["\u00a0· ", x] : [x]));
const albumMeta = (a) => dotted(a.stars ? "★".repeat(a.stars) : "", a.artist && artistName(a.artist, [a.artist]), a.year); // stars: only when sorted by them
const songTitle = (t) => first(t, "title") || t.name;
const songMeta = (t) => dotted(first(t, "artist") && artistName(first(t, "artist"), t.tags.artist), first(t, "album"));

// Albums open their own page in Your music (data-path keeps the folder, for the long-press menu).
const albumHref = (a) => (a.id ? hashFor(yoursKey("album", a.id)) : hashFor(a.folder));
export const albumCard = (a) => h("a", { class: "folder yours-card", href: albumHref(a), "data-path": a.folder, "data-album": a.id || null, "data-name": a.name, title: a.name },
  h("span", { class: "folder-cover" }, albumArt(a)),
  h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto", translate: "no" }, a.name),
    h("span", { class: "folder-meta", dir: "auto", translate: "no" }, albumMeta(a))));

export const albumRow = (a) => h("a", { class: "yours-row", href: albumHref(a), "data-path": a.folder },
  h("span", { class: "yours-thumb" }, albumArt(a)),
  h("span", { class: "yours-row-text" }, h("span", { class: "yours-row-name", dir: "auto", translate: "no" }, a.name),
    h("span", { class: "yours-row-meta", dir: "auto", translate: "no" }, artistName(a.artist, [a.artist]))),
  h("span", { class: "yours-row-end" }, [a.year, plural(a.songs, "song")].filter(Boolean).join("\u00a0· ")));

const songCard = (t, list) => h("button", { class: "folder yours-card yours-song", type: "button", "data-path": t.path,
  title: songTitle(t), onclick: () => togglePlay(t, list) },
  h("span", { class: "folder-cover" }, songArt(t), h("span", { class: "yours-play" }, icon("play"))),
  h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto", translate: "no" }, songTitle(t)),
    h("span", { class: "folder-meta", dir: "auto", translate: "no" }, artistName(first(t, "artist"), t.tags.artist))));

export const songRow = (t, list, meta = songMeta(t)) => h("button", { class: "yours-row yours-song", type: "button", "data-path": t.path, onclick: () => togglePlay(t, list) },
  h("span", { class: "yours-thumb" }, songArt(t), h("span", { class: "yours-play" }, icon("play"))),
  h("span", { class: "yours-row-text" }, h("span", { class: "yours-row-name", dir: "auto", translate: "no" }, songTitle(t)),
    h("span", { class: "yours-row-meta", dir: "auto", translate: "no" }, meta)),
  h("span", { class: "yours-row-end" }, phoneMark(t.path), t.duration ? fmtDuration(t.duration) : ""));

/** One shelf drawn the chosen way: covers swiped sideways, or a list (``rows`` at most, when given). */
export function shelfOf(section, items, card, row, { cls = "", rows = 0 } = {}) {
  const list = yoursView(section) === "list";
  const shown = list && rows ? items.slice(0, rows) : items;
  const build = list ? row : card;
  const box = h("div", { class: list ? "yours-rows" : ["yours-shelf", cls].filter(Boolean).join(" ") });
  if (shown.length > 120) drawInBatches(box, shown, build);
  else box.replaceChildren(...shown.map(build));
  return list ? box : dragScroll(box);
}

/** Where a tile on the Genres page leads: a family's page, or a genre's. */
const genreTarget = (g) => yoursKey(g.isFamily ? "family" : "genre", g.name);
/** Under its name: its songs and albums, and for a family the genres in it ("Trap, Drill and 3 more"). */
function genreMeta(g) {
  const counts = g.albums ? `${plural(g.songs, "song")} · ${plural(g.albums, "album")}` : plural(g.songs, "song");
  if (!g.isFamily) return counts;
  const names = g.members.slice(0, 2).map((m) => m.name).join(", ");
  return `${counts} · ${g.members.length > 2 ? tr("{names} and {n} more", { names, n: g.members.length - 2 }) : names}`;
}

const genreRow = (g) => {
  const cover = (g.covers || [])[0];
  return h("a", { class: "yours-row", href: hashFor(genreTarget(g)), "data-path": genreTarget(g) },
    h("span", { class: "yours-thumb genre-thumb", "data-tone": String(g.tone ?? 0) },
      cover ? h("img", { src: `/api/art?path=${encodeURIComponent(cover.path)}${cover.hash ? `&v=${cover.hash}` : ""}&size=${TILE}`,
        alt: "", loading: "lazy", decoding: "async", onerror: (e) => e.currentTarget.replaceWith(icon("tag")) }) : icon("tag")),
    h("span", { class: "yours-row-text" }, h("span", { class: "yours-row-name", dir: "auto", translate: "no" }, g.name),
      h("span", { class: "yours-row-meta" }, genreMeta(g))));
};

/** A genre: a coloured tile with its name, and one of its albums' covers tipped into the corner, so
 * genres don't look like albums. The server picks the colour (neighbours in the list always differ). */
const genreCard = (g) => {
  const cover = (g.covers || [])[0];
  return h("a", { class: `folder yours-card yours-genre${g.isFamily ? " genre-family" : ""}`, href: hashFor(genreTarget(g)),
    "data-path": genreTarget(g), title: g.name },
    h("span", { class: "folder-cover genre-tile", "data-tone": String(g.tone ?? 0) },
      h("span", { class: "genre-name", dir: "auto", translate: "no" }, g.name),
      cover ? h("img", { class: "genre-art", src: `/api/art?path=${encodeURIComponent(cover.path)}${cover.hash ? `&v=${cover.hash}` : ""}&size=${TILE}`,
        alt: "", loading: "lazy", decoding: "async", onerror: (e) => e.currentTarget.remove() }) : null),
    h("span", { class: "folder-text" },
      h("span", { class: "folder-meta" }, genreMeta(g))));
};

// ---- Renaming a genre (or merging it into another) ---------------------------------------------------

/** Rename a genre on every song that has it. Typing shows how many songs change, and whether the new
 * name is a genre that already exists (then the two become one). Undoable from Activity. */
async function renameGenre(name, button, spelledOtherWays = false) {
  const input = h("input", { type: "text", value: name, maxlength: "200", autocomplete: "off", spellcheck: "false", dir: "auto" });
  const note = h("p", { class: "hint rename-genre-note", "aria-live": "polite" });
  let timer = null, last = null;
  const preview = async () => {
    const want = input.value.trim();
    const ok = $("#confirm-ok");
    if (!want || (want === name && !spelledOtherWays)) { note.textContent = ""; ok.disabled = true; return; }
    try {
      const d = await api("POST", "/api/genres/rename", { name, new_name: want });
      if (input.value.trim() !== want) return; // typed on meanwhile
      last = d;
      note.replaceChildren(...[h("strong", {}, want === name ? tr("{n} spelled another way → “{x}”", { n: plural(d.songs, "song"), x: d.name }) : `${plural(d.songs, "song")}: “${name}” → “${d.name}”`),
        d.merging ? h("span", {}, ` ${tr("“{x}” already has {n}: they'll become one genre.", { x: d.name, n: plural(d.merging, "song") })}`) : null]
        .filter(Boolean));
      ok.disabled = !d.songs;
      ok.textContent = tr(d.merging ? "Merge" : "Rename");
    } catch (err) { note.textContent = err.message; ok.disabled = true; }
  };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(preview, 250); });
  setTimeout(() => { input.focus(); input.select(); if (spelledOtherWays) preview(); }, 80);
  const confirmed = await ask({ title: "Rename genre",
    message: "Every song with this genre gets the new name. Their other genres stay as they are, and Activity can undo it.",
    details: h("div", {}, h("label", { class: "field" }, h("span", { class: "field-label" }, "New name"), input), note),
    confirmLabel: "Rename" });
  clearTimeout(timer);
  $("#confirm-ok").disabled = false;
  const want = input.value.trim();
  if (!confirmed || !want || (want === name && !spelledOtherWays)) return;
  button.disabled = true;
  button.textContent = tr("Renaming…");
  try {
    const d = await api("POST", "/api/genres/rename", { name, new_name: want, dry_run: false });
    toast(d.failed ? `${plural(d.changed, "song")} renamed, ${d.failed} couldn't be changed`
      : (last?.merging ? `Merged into “${d.name}”: ${plural(d.changed, "song")}` : `Renamed “${name}” to “${d.name}”: ${plural(d.changed, "song")}`),
    d.failed ? "error" : "success");
    // Your music reads the files again in a moment: wait until it lists the new name and not the old one.
    const caughtUp = (list) => list.some((g) => g.name.toLowerCase() === d.name.toLowerCase())
      && (name.toLowerCase() === d.name.toLowerCase() || !list.some((g) => g.name.toLowerCase() === name.toLowerCase()));
    for (let i = 0; i < 30; i++) {
      try { if (caughtUp((await api("GET", "/api/yours?view=genres")).genres)) break; } catch { /* try again */ }
      await new Promise((r) => setTimeout(r, 500));
    }
    changed(null, { reload: false });
    navigate(yoursKey("genre", d.name));
  } catch (err) {
    toast(err.message, "error");
  } finally {
    button.disabled = false;
    setKids(button, icon("rename"), tr("Rename"));
  }
}

// ---- Sorting Albums and Songs: by artist (the default), title, date added, release date or plays -------
// The server sorts (routes/listening.py sort_albums, sort_songs); each page remembers its own choice.

const LIST_SORTS = {
  artist: { label: "Artist", order: "A to Z", turned: "Z to A", icon: "user" },
  title: { label: "Title", order: "A to Z", turned: "Z to A", icon: "note" },
  added: { label: "Date added", order: "Newest first", turned: "Oldest first", icon: "plus" },
  released: { label: "Release date", order: "Newest first", turned: "Oldest first", icon: "disc" },
  played: { label: "Most played", order: "Most played first", turned: "Least played first", icon: "plays" },
  rated: { label: "Highest rated", order: "Highest rated first", turned: "Lowest rated first", icon: "star" },
};
const SORTS_OF = { artists: ["artist", "played", "added"] }; // the ones that say something about an artist; every other list has them all
const sortsOf = (view) => Object.entries(LIST_SORTS).filter(([k]) => !SORTS_OF[view] || SORTS_OF[view].includes(k));
const listSortKey = (view) => `codetta-sort-${view}`; // "added", or "added:turned"

/** How ``view`` ("albums", "songs", or "genrealbums": the albums on a genre's page) is sorted: { by, turned }. */
function listSort(view) {
  let saved = "";
  try { saved = localStorage.getItem(listSortKey(view)) || ""; } catch { /* private mode */ }
  const [by, way] = saved.split(":");
  const ok = sortsOf(view).some(([k]) => k === by);
  return { by: ok ? by : "artist", turned: ok ? way === "turned" : false };
}

async function setListSort(view, by, turned) {
  try {
    if (by === "artist" && !turned) localStorage.removeItem(listSortKey(view));
    else localStorage.setItem(listSortKey(view), turned ? `${by}:turned` : by);
  } catch { /* private mode */ }
  folderCache.delete(state.path); // the list as it was
  await loadFolder(state.path, { keepScroll: true });
  if (view !== "genrealbums") els.browser.scrollTop = 0; // another order: from its top (a genre's albums are one part of its page)
}

/** One small chip that says how the page is sorted ("Date added ↓"); its menu picks another, or turns it round. */
export function listSortChip(view) {
  const { by, turned } = listSort(view), now = LIST_SORTS[by];
  const item = (label, on, run, mark, role = "menuitemradio") => h("button", { class: `tools-item${on ? " on" : ""}`, type: "button", role,
    "aria-checked": role === "menuitem" ? null : String(on), onclick: () => { menu.remove(); run(); } }, icon(mark), h("span", { class: "sort-label" }, label), on ? icon("check") : null);
  let menu;
  const open = (e) => {
    menu = h("div", { class: "tools-menu sort-menu", role: "menu" }, h("div", { class: "tools-head", role: "presentation" }, "Sort by"),
      sortsOf(view).map(([k, o]) => item(view === "artists" && k === "artist" ? "Name" : o.label, k === by, () => { if (k !== by) setListSort(view, k, false); }, o.icon)),
      h("div", { class: "ctx-sep", role: "separator" }),
      item(now.order, !turned, () => { if (turned) setListSort(view, by, false); }, "chevron"),
      item(now.turned, turned, () => { if (!turned) setListSort(view, by, true); }, "swap"));
    popMenu(e.currentTarget, menu);
  };
  return h("button", { class: "sort-chip", type: "button", "aria-haspopup": "menu", title: tr(turned ? now.turned : now.order), onclick: open },
    h("span", {}, view === "artists" && by === "artist" ? "Name" : now.label), h("span", { class: "sort-dir", "aria-hidden": "true" }, turned ? "↑" : "↓"));
}

// ---- Sorting genres: Most songs (the default), A to Z or Most played, and the other way round ----------

const GENRE_SORT_KEY = "codetta-genre-sort";
const GENRE_SORTS = {
  songs: { label: "Most songs", order: "Most songs first", reversed: "Fewest songs first" },
  az: { label: "A to Z", order: "A to Z", reversed: "Z to A" },
  played: { label: "Most played", order: "Most played first", reversed: "Least played first" },
};

/** How genres are sorted in this browser: { by, reversed, chosen } (chosen: picked from the menu at least once). */
const GENRE_GROUP_KEY = "codetta-genres-group"; // "families" (the default) or "all"

/** Genres grouped into families (Hip-Hop holding Trap and Drill), or every genre on its own. */
export function genreGroup() {
  try { return localStorage.getItem(GENRE_GROUP_KEY) === "all" ? "all" : "families"; } catch { return "families"; }
}

function setGenreGroup(v) {
  try { v === "families" ? localStorage.removeItem(GENRE_GROUP_KEY) : localStorage.setItem(GENRE_GROUP_KEY, v); } catch { /* private mode */ }
  renderFolderHead(); renderFolders();
}

/** The tiles to show: the families and the genres in none of them, or every genre. */
function grouped(genres, families) {
  if (genreGroup() === "all" || !families?.length) return genres;
  return [...families.map((f) => ({ ...f, isFamily: true })), ...genres.filter((g) => !g.family)];
}

function genreSort() {
  try {
    const v = JSON.parse(localStorage.getItem(GENRE_SORT_KEY) || "null");
    if (v && GENRE_SORTS[v.by]) return { by: v.by, reversed: !!v.reversed, chosen: true };
  } catch { /* private mode, or nothing saved */ }
  return { by: "songs", reversed: false, chosen: false };
}

function setGenreSort(by, reversed) {
  try { localStorage.setItem(GENRE_SORT_KEY, JSON.stringify({ by, reversed })); } catch { /* private mode */ }
  renderFolderHead(); renderFolders();
}

/** ``genres`` in the chosen order. */
function sortGenres(genres) {
  const { by, reversed } = genreSort();
  const bySongs = (a, b) => b.songs - a.songs || fold(a.name).localeCompare(fold(b.name));
  const cmp = by === "az" ? (a, b) => fold(a.name).localeCompare(fold(b.name))
    : by === "played" ? (a, b) => (b.plays || 0) - (a.plays || 0) || bySongs(a, b)
    : bySongs;
  const out = [...genres].sort(cmp);
  return reversed ? out.reverse() : out;
}

/** Each sort's own mark: # for Most songs, "A–Z", and a list with a play button for Most played. */
const sortMark = (by) => (by === "az" ? h("span", { class: "sort-az", "aria-hidden": "true" }, "A–Z") : icon(by === "songs" ? "hash" : "plays"));

/** One small chip that says how genres are sorted ("Most songs ↓"). Its menu picks the sort, turns the
 *  order round, and (on Home) shows them as a grid or a list: one control instead of five. */
function genreSortControls({ view = false } = {}) {
  const s = genreSort();
  const now = GENRE_SORTS[s.by];
  const item = (label, on, run, mark, role = "menuitemradio") => h("button", {
    class: `tools-item${on ? " on" : ""}`, type: "button", role, "aria-checked": role === "menuitem" ? null : String(on),
    onclick: () => { menu.remove(); run(); } }, mark, h("span", { class: "sort-label" }, label), on ? icon("check") : null);
  let menu;
  const open = (e) => {
    menu = h("div", { class: "tools-menu sort-menu", role: "menu" },
      h("div", { class: "tools-head", role: "presentation" }, "Sort by"),
      Object.entries(GENRE_SORTS).map(([by, o]) => item(o.label, s.by === by, () => setGenreSort(by, by === s.by ? s.reversed : false), sortMark(by))),
      item(tr(s.reversed ? now.order : now.reversed), false, () => setGenreSort(s.by, !s.reversed), icon("swap"), "menuitem"),
      h("div", { class: "tools-head", role: "presentation" }, "Group"),
      item("Families", genreGroup() === "families", () => setGenreGroup("families"), icon("layers")),
      item("Every genre", genreGroup() === "all", () => setGenreGroup("all"), icon("tag")),
      view ? h("div", { class: "tools-head", role: "presentation" }, "Show as") : null,
      view ? ["grid", "list"].map((v) => item(v === "grid" ? "Grid" : "List", yoursView("genres") === v,
        () => setYoursView("genres", v), icon(v === "grid" ? "grid" : "rows"))) : null);
    popMenu(e.currentTarget, menu);
  };
  return h("button", { class: "sort-chip", type: "button", "aria-haspopup": "menu",
    "aria-label": tr("Sort genres: {order}", { order: tr(s.reversed ? now.reversed : now.order) }), onclick: open },
  h("span", {}, now.label), h("span", { class: "sort-dir", "aria-hidden": "true" }, s.reversed ? "↑" : "↓"));
}

/** The overview's Genres: the first few in the chosen order (the biggest first unless you pick another), See all for every one. */
function genreSection(count, items, families = []) {
  return h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" },
      h("h2", { "data-place": "genres" }, "Genres"),
      count ? h("span", { class: "yours-sec-count" }, plural(count, "genre")) : null,
      h("span", { class: "spacer" }),
      count ? genreSortControls({ view: true }) : null,
      count ? h("a", { class: "yours-all", href: hashFor(yoursKey("genres")) }, "See all") : null),
    count ? shelfOf("genres", sortGenres(grouped(items, families)).slice(0, 12), genreCard, genreRow, { rows: 6 }) : h("p", { class: "hint yours-empty" }, NO_GENRES));
}

/** A favourite artist (starred in a music app): their picture and name. */
const artistHref = (a) => hashFor(a.page ? `${YOURS}artist:${a.page}` : a.folder || SEARCH_KEY(a.name)); // their page in Home first
const artistCard = (a) => {
  const href = artistHref(a);
  return h("a", { class: "folder yours-card yours-artist", href, "data-path": a.folder || "", title: a.name },
    h("span", { class: "folder-cover yours-artist-pic" }, artistAvatar({ name: a.name, folder: a.folder }, 160)),
    h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto", translate: "no" }, a.name),
      a.albums ? h("span", { class: "folder-meta" }, plural(a.albums, "album")) : null));
};
const artistRow = (a) => h("a", { class: "yours-row", href: artistHref(a), "data-path": a.folder || "" },
  h("span", { class: "yours-thumb yours-artist-thumb" }, artistAvatar({ name: a.name, folder: a.folder }, 88)),
  h("span", { class: "yours-row-text" }, h("span", { class: "yours-row-name", dir: "auto", translate: "no" }, a.name)),
  a.albums ? h("span", { class: "yours-row-end" }, [plural(a.albums, "album"), plural(a.songs, "song")].join("\u00a0· ")) : null);
const SEARCH_KEY = (name) => SEARCH + `artist: ${name.replace(/[,;]/g, " ").replace(/\s+/g, " ").trim()}`; // as an artist link does


/** Favourites: artists and albums on shelves of their own (the songs are ordinary rows below). */
export function renderYoursFavourites(f) {
  const q = fold(state.filter);
  const artists = q ? f.yours.artists.filter((a) => fold(a.name).includes(q)) : f.yours.artists;
  const albums = q ? f.yours.albums.filter((a) => fold(`${a.name} ${a.artist} ${a.year || ""}`).includes(q)) : f.yours.albums;
  const shelf = (key, title, n, word, items, card, row, cls) => h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, title), h("span", { class: "yours-sec-count" }, plural(n, word)),
      h("span", { class: "spacer" }), viewToggle(key)),
    shelfOf(key, items, card, row, { cls }));
  setKids(els.folders,
    artists.length ? shelf("favartists", "Artists", artists.length, "artist", artists, artistCard, artistRow, "yours-fav-artists") : null,
    albums.length ? shelf("favalbums", "Albums", albums.length, "album", albums, albumCard, albumRow, "yours-genre-albums") : null);
}

const ORDER_KEYS = { albums: "codetta-yours-albums-order", songs: "codetta-yours-songs-order" };
const PLAYED_KEY = "codetta-yours-played"; // Recently played shows "albums" or "songs"

/** "added" (new to the library) or "updated" (tags last changed) for Albums or Songs; this browser remembers it. */
function yoursOrder(section) {
  try { if (localStorage.getItem(ORDER_KEYS[section]) === "updated") return "updated"; } catch { /* private mode */ }
  return "added";
}

function setYoursOrder(section, v) {
  try { localStorage.setItem(ORDER_KEYS[section], v); } catch { /* private mode */ }
  renderFolders();
}

/** Recently added | Recently updated, under a section's title. */
function orderToggle(section) {
  const now = yoursOrder(section);
  return h("div", { class: "order-toggle", role: "group", "aria-label": section === "albums" ? "Which albums to show" : "Which songs to show" },
    [["added", "Recently added"], ["updated", "Recently updated"]].map(([v, label]) => h("button", {
      type: "button", "aria-pressed": String(now === v), onclick: () => { if (now !== v) setYoursOrder(section, v); } }, label)));
}

/** One part of the overview: a title, how many, See all and the view toggle on one line, then a few of the
 * newest: recently added (new files) or recently updated (tags changed), whichever is picked. */
function section(kind, title, count, added, updated, empty) {
  const items = yoursOrder(kind) === "updated" ? updated : added;
  const grid = yoursView(kind) === "grid";
  const build = kind === "albums" ? (grid ? albumCard : albumRow) : (t) => (grid ? songCard : songRow)(t, items);
  return h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" },
      h("h2", { "data-place": kind }, title),
      count ? h("span", { class: "yours-sec-count" }, plural(count, kind === "albums" ? "album" : "song")) : null,
      h("span", { class: "spacer" }),
      count ? h("a", { class: "yours-all", href: hashFor(yoursKey(kind)) }, "See all") : null,
      count ? viewToggle(kind) : null),
    count ? orderToggle(kind) : null,
    count ? (grid ? dragScroll : (x) => x)(h("div", { class: grid ? "yours-shelf" : "yours-rows" }, items.slice(0, grid ? 12 : 6).map(build)))
      : h("p", { class: "hint yours-empty" }, empty));
}

/** Recently played, at the top of the overview: the albums (or the songs) you last listened to, to
 *  pick up where you left off. Nothing until something has been played. */
function playedSection(y) {
  const albums = y.played_albums || [], songs = y.played_songs || [];
  if (!albums.length && !songs.length) return null;
  let want = "albums";
  try { if (localStorage.getItem(PLAYED_KEY) === "songs") want = "songs"; } catch { /* private mode */ }
  const kind = want === "albums" && !albums.length ? "songs" : want; // played songs with no proper album yet
  const pick = (v) => { try { localStorage.setItem(PLAYED_KEY, v); } catch { /* private mode */ } renderFolders(); };
  return h("section", { class: "yours-sec yours-played" },
    h("div", { class: "yours-sec-head" },
      h("h2", {}, "Recently played"),
      h("span", { class: "spacer" }),
      h("a", { class: "yours-all", href: hashFor(yoursKey("recent")) }, "See all"),
      kind === "albums" ? viewToggle("played") : null), // played songs are a list already
    albums.length && songs.length ? h("div", { class: "order-toggle", role: "group", "aria-label": "Show albums or songs" },
      [["albums", "Albums"], ["songs", "Songs"]].map(([v, label]) => h("button", {
        type: "button", "aria-pressed": String(kind === v), onclick: () => { if (kind !== v) pick(v); } }, label))) : null,
    // Albums are a shelf of covers. Songs are a short strip: three to a column, swiped sideways.
    kind === "albums" ? shelfOf("played", albums, albumCard, albumRow, { rows: 6 })
      : h("div", { class: "yours-strip" }, songs.map((t) => songRow(t, songs))));
}

/** Albums, or songs as cards: the "See all" pages (songs as a list are ordinary track rows). */
export function renderYoursLibrary(f) {
  const y = f.yours;
  if (y.view === "genres") {
    const q = fold(state.filter);
    const all = grouped(y.genres, y.families);
    const genres = sortGenres(q ? all.filter((g) => fold([g.name, ...(g.members || []).map((m) => m.name)].join(" ")).includes(q)) : all);
    els.folders.classList.add("yours-grid");
    els.folders.classList.remove("yours-list");
    drawInBatches(els.folders, genres, genreCard);
    const { by, reversed } = genreSort();
    scrubber(!q && by === "az" && !reversed ? genres.map((g) => ({ path: genreTarget(g), name: g.name })) : null);
    return;
  }
  if (y.view === "artists") {
    const q = fold(state.filter);
    const artists = q ? y.artists.filter((a) => fold(a.name).includes(q)) : y.artists;
    const { by, turned } = listSort("artists"), grid = yoursView("artists") === "grid";
    els.folders.classList.toggle("yours-grid", grid);
    els.folders.classList.toggle("yours-list", !grid);
    drawInBatches(els.folders, artists, grid ? artistCard : artistRow);
    scrubber(!q && by === "artist" && !turned ? artists.map((a) => ({ path: a.folder || "", name: a.sortname })) : null);
    return;
  }
  if (y.view === "albums") {
    const q = fold(state.filter);
    const found = q ? y.albums.filter((a) => fold(`${a.name} ${a.artist} ${a.year || ""}`).includes(q)) : y.albums;
    const { by, turned } = listSort("albums");
    const albums = by === "rated" ? found.map((a) => ({ ...a, stars: y.ratings?.[a.id] || 0 })) : found; // their stars show beside the artist then
    const grid = yoursView("albums") === "grid";
    els.folders.classList.toggle("yours-grid", grid);
    els.folders.classList.toggle("yours-list", !grid);
    drawInBatches(els.folders, albums, grid ? albumCard : albumRow);
    // Home Albums are ordered alphabetically by artist, so the A–Z scrubber jumps straight to an artist.
    // (By the artist's sort name, as the albums are ordered: "The Beatles" sits under B.)
    scrubber(!q && by === "artist" && !turned ? albums.map((a) => ({ path: a.folder, name: a.sortname || a.artist || a.name })) : null);
    return;
  }
  const songs = visibleTracks();
  els.folders.classList.add("yours-grid");
  els.folders.classList.remove("yours-list");
  drawInBatches(els.folders, songs, (t) => songCard(t, songs));
}

document.addEventListener("codetta:shown-changed", () => { if (state.path === YOURS && state.folder?.yours) renderFolders(); });

/** A listener's Library on a phone: the ways into the music, their playlists, and what's new. (Everyone else's
 *  Library is the folders, which are the last row here.) */
function renderListenerLibrary(y) {
  const place = (ico, label, view, n, path = yoursKey(view)) => h("a", { class: "lib-row", href: hashFor(path), "data-place": view || null, "data-path": path || null },
    h("span", { class: "lib-ico" }, icon(ico)), h("span", { class: "lib-name" }, label), h("span", { class: "lib-n" }, n ? n.toLocaleString() : ""), icon("chevron"));
  const hearts = (y.starred || 0) + (y.starred_albums || 0) + (y.starred_artists || 0);
  setKids(els.folders,
    h("nav", { class: "lib-rows", "aria-label": "Library" },
      place("heart", "Favourites", "starred", hearts), place("user", "Artists", "artists", y.artists), place("disc", "Albums", "albums", y.albums),
      place("note", "Songs", "songs", y.songs), place("tag", "Genres", "genres", y.genres), place("folder", "Folders", "", 0, "")),
    homePlaylists(y),
    section("albums", "New albums", y.albums || 0, y.recent_albums || [], y.updated_albums || y.recent_albums || [], NO_ALBUMS));
}

/** The overview: three lists, your albums and songs, then every playlist with the cover of its first song. */
export function renderYoursBody(f) {
  const y = f.yours;
  if (y.view === "library") { renderListenerLibrary(y); return; }
  const tile = (view, label, ico, sub) => h("a", { class: "yours-tile", "data-place": view, href: hashFor(yoursKey(view)), "data-path": yoursKey(view) },
    h("span", { class: "yours-ico", "data-kind": view }, icon(ico)), h("span", { class: "folder-text" },
      h("span", { class: "folder-name" }, label), h("span", { class: "folder-meta" }, sub)));
  // The listening layout: four buttons to the places you go most, each with a cover of yours, not the manager's tiles.
  const quick = (view, label, ico, sub) => {
    const c = y.quick?.[view];
    return h("a", { class: "yours-quick-btn", "data-kind": view, "data-place": view, href: hashFor(yoursKey(view)), "data-path": yoursKey(view) },
      h("span", { class: `yours-quick-art${c ? "" : " none"}` }, c ? h("img", { src: `/api/art?path=${encodeURIComponent(c.path)}${c.hash ? `&v=${c.hash}` : ""}&size=${TILE}`,
        alt: "", decoding: "async", onerror: (e) => { e.currentTarget.parentElement.classList.add("none"); e.currentTarget.remove(); } }) : null,
      h("span", { class: "yours-quick-ico" }, icon(ico))),
      h("span", { class: "yours-quick-text" }, h("span", { class: "yours-quick-name" }, label), h("span", { class: "yours-quick-sub" }, sub)));
  };
  const many = (n) => (n ? n.toLocaleString() : "Nothing yet");
  const app = appLook(), hero = app ? heroMix(y) : null;
  const parts = {
    quick: () => (appMode() || app ? h("div", { class: "yours-quick" },
      ...((a) => (app ? [a[2], a[3], a[0], a[1]] : a))([ // the app: what you love first
        quick("albums", "Albums", "disc", many(y.albums)), quick("songs", "Songs", "note", many(y.songs)),
        quick("starred", "Favourites", "heart", many((y.starred || 0) + (y.starred_albums || 0) + (y.starred_artists || 0))),
        quick("most", "Most played", "pulse", y.played ? "Your top 100" : "Nothing yet")]))
    : h("div", { class: "yours-tiles" },
      tile("starred", "Favourites", "heart", [[y.starred_artists, "artist"], [y.starred_albums, "album"], [y.starred, "song"]]
        .filter(([n]) => n).map(([n, w]) => plural(n, w)).join("\u00a0· ") || "Nothing yet"),
      tile("most", "Most played", "pulse", y.played ? "Your top 100" : "Nothing yet"),
      // Recently played has its own shelf once there's something in it; until then, its tile.
      ((y.played_albums || []).length || (y.played_songs || []).length) && shows("home:played") ? null
        : tile("recent", "Recently played", "undo", y.played ? "What you heard last" : "Nothing yet"),
      tile("stats", "Stats", "chart", "Your listening in numbers"))),
    played: () => playedSection(y),
    mixes: () => mixShelf((y.mixes || []).filter((m) => m.family !== "smart"), y.make_mix),
    smart: () => smartShelf((y.mixes || []).filter((m) => m.family === "smart")),
    albums: () => section("albums", "Albums", y.albums || 0, y.recent_albums || [], y.updated_albums || y.recent_albums || [], NO_ALBUMS),
    songs: () => section("songs", "Songs", y.songs || 0, y.recent_songs || [], y.updated_songs || y.recent_songs || [], NO_SONGS),
    artists: () => (y.top_artists?.length ? h("section", { class: "yours-sec" },
      h("div", { class: "yours-sec-head" }, h("h2", { "data-place": "artists" }, "Artists"), h("span", { class: "yours-sec-count" }, plural(y.artists, "artist")),
        h("span", { class: "spacer" }), viewToggle("artists"), h("a", { class: "yours-all", href: hashFor(yoursKey("artists")) }, "See all")),
      shelfOf("artists", y.top_artists, artistCard, artistRow, { rows: 6, cls: "yours-fav-artists" })) : null),
    genres: () => genreSection(y.genres || 0, y.top_genres || [], y.top_families || []),
    playlists: () => homePlaylists(y),
    shared: () => sharedShelf(y.shared),
  };
  if (app) { // the app's Home: the same kind of row for everything, your own music before the rest
    const played = y.played_albums?.length ? y.played_albums.map(albumCard) : (y.played_songs || []).map((t) => songCard(t, y.played_songs));
    Object.assign(parts, {
      played: () => lookShelf("Recently played", "recent", played),
      mixes: () => lookShelf("Mixes", "", [...(y.mixes || []).filter((m) => m.family !== "smart" && m !== hero).map(mixCard), ...(y.make_mix ? [makeMixCard()] : [])]),
      albums: () => lookShelf("Recently added", "albums", (y.recent_albums || []).slice(0, 12).map(albumCard)),
      songs: () => null, // a tap away at the top
      artists: () => lookShelf("Artists", "artists", (y.top_artists || []).map(artistCard)),
      genres: () => lookShelf("Genres", "genres", sortGenres(grouped(y.top_genres || [], y.top_families || [])).slice(0, 12).map(genreCard)),
    });
  }
  const arrange = () => import("./settings.js").then((m) => m.openSettings("shown", "set-shown-home"));
  // Your parts, in your order (Settings → What you see, or a right-click or hold on a part's title).
  const drawn = homeOrder().filter((id) => shows(`home:${id}`)).map((id) => {
    const el = parts[id]();
    if (el) el.dataset.part = id;
    return el;
  });
  setKids(els.folders,
    homeTasks(), // Library health and Auto-match, when they need you and you want them here
    deskMode() || hero || (isListener() && !y.played) ? null : heardCard("home"), // right under the greeting, until it's closed (a desktop has it in the sidebar)
    drawn,
    (hero || deskLook()) && !(isListener() && !y.played) ? heardCard("home") : null,
    h("div", { class: "home-arrange" }, drawn.some(Boolean) ? null : h("p", { class: "hint" }, "Every part of Home is hidden."),
      h("button", { class: "home-arrange-btn", type: "button", onclick: arrange }, icon("eye"), h("span", {}, "Arrange Home"))));
}

// ---- Adding to favourites and playlists ------------------------------------------------------------

export async function newPlaylist(paths) {
  const input = h("input", { type: "text", maxlength: "200", value: "", placeholder: "Road trip", autocomplete: "off" });
  setTimeout(() => input.focus(), 80);
  if (!await ask({ title: "New playlist", details: h("label", { class: "field" }, h("span", { class: "field-label" }, "Name"), input),
    confirmLabel: paths.length ? `Make it with ${plural(paths.length, "song")}` : "Make it" })) return;
  try {
    const d = await api("POST", "/api/playlists", { name: input.value.trim() || "New playlist", paths });
    toast(`Made “${input.value.trim() || "New playlist"}”`, "success");
    changed(d);
    if (!paths.length) navigate(yoursKey("playlist", d.id));
  } catch (err) { toast(err.message, "error"); }
}

export async function renamePlaylist(id, name) {
  const input = h("input", { type: "text", maxlength: "200", value: name, autocomplete: "off" });
  setTimeout(() => { input.focus(); input.select(); }, 80);
  if (!await ask({ title: "Rename playlist", details: h("label", { class: "field" }, h("span", { class: "field-label" }, "Name"), input),
    confirmLabel: "Rename" }) || !input.value.trim()) return;
  try { changed(await api("PUT", `/api/playlists/${id}`, { name: input.value.trim() })); } catch (err) { toast(err.message, "error"); }
}

export async function deletePlaylist(id, name) {
  if (!await ask({ title: `Delete “${name}”?`, message: "The playlist goes, in Codetta and your music apps. The songs stay in your library.",
    confirmLabel: "Delete playlist", danger: true })) return;
  try {
    const open = state.path === yoursKey("playlist", id);
    changed(await api("DELETE", `/api/playlists/${id}`), { reload: !open }); // it's gone: go to Your music, not back to it
    toast(`Deleted “${name}”`);
    if (open) navigate(YOURS);
  } catch (err) { toast(err.message, "error"); }
}

/** The selection bar's "Add to…": favourites, a playlist, a new one; in a list, take songs out of it. */
export async function openAddTo(anchor, given = null) {
  // In the order they're listed (not the order they were ticked), as a music app does.
  const order = new Map((state.folder?.tracks || []).map((t, i) => [t.path, i]));
  const paths = given || [...state.selected].sort((a, b) => (order.get(a) ?? 1e9) - (order.get(b) ?? 1e9));
  if (!paths.length) return;
  const s = await summary();
  const y = state.folder?.yours;
  const allStarred = y && (y.starred || []).length && paths.every((p) => y.starred.includes(p));
  const run = async (fn, done) => {
    try { const d = await fn(); toast(done, "success"); changed(d); } catch (err) { toast(err.message, "error"); }
  };
  openToolsMenu(anchor, [
    allStarred || y?.view === "starred"
      ? { icon: "heart", label: "Remove from favourites", run: () => run(() => api("POST", "/api/yours/star", { paths, on: false }).then((d) => { markSongs(paths, false); return d; }), `Took ${plural(paths.length, "song")} out of favourites`) }
      : { icon: "heart", label: "Favourites", run: () => run(() => api("POST", "/api/yours/star", { paths, on: true }).then((d) => { markSongs(paths, true); return d; }), `Added ${plural(paths.length, "song")} to favourites`) },
    ...given ? [] : selectedSongItems().map((t) => ({ ...t, group: "This playlist" })),
    ...s.playlists.filter((p) => !(y?.view === "playlist" && p.id === y.id)).map((p) => ({ icon: "note", label: p.name, group: "Playlists",
      run: () => addToPlaylist(p, paths) })),
    { icon: "plus", label: "New playlist…", group: "Playlists", run: () => newPlaylist(paths) },
  ].filter(Boolean));
}

// ---- The pill at the bottom of a phone's screen ------------------------------------------------------

let listenerTab = "yours";
/** Which tab the open page belongs to. A listener's Library and Home lead to the same pages: those stay with the tab they came from. */
function tabAt() {
  const home = state.path.startsWith(YOURS) && state.path !== yoursKey("activity");
  if (!isListener()) return home ? "yours" : "library";
  if (state.path === YOURS) listenerTab = "yours";
  else if (!home || state.path === yoursKey("library")) listenerTab = "library";
  return listenerTab;
}

export function syncTabbar() {
  const bar = $("#tabbar");
  if (!bar) return;
  const at = tabAt();
  document.documentElement.classList.toggle("at-home", state.path === YOURS || state.path === yoursKey("library")); // the listening layout's home has no way "back"
  document.dispatchEvent(new CustomEvent("codetta:navigated")); // the desktop sidebar marks where you are
  for (const b of bar.querySelectorAll("[data-tab]")) {
    b.classList.toggle("active", b.dataset.tab === at);
    b.setAttribute("aria-current", b.dataset.tab === at ? "page" : "false");
  }
  $("#yours-btn")?.setAttribute("aria-pressed", String(at === "yours")); // the top bar's heart shows where you are too
  syncSearchTab();
  const count = $("#inbox-count");
  const mirror = $("#tab-inbox-count");
  if (count && mirror) { mirror.hidden = count.hidden; mirror.textContent = count.textContent; }
}

/** The listening layout's Search: lit while the search bar is out, in place of Home or Library.
 *  Search results keep the bar out even when nobody's typing in it (a reload, a link to a search). */
function syncSearchTab() {
  const bar = $("#tabbar"), wrap = $("#search-wrap");
  if (!bar || !wrap) return;
  const searching = state.path.startsWith(SEARCH);
  if (wrap.classList.contains("shown") !== searching) wrap.classList.toggle("shown", searching);
  // Moved on from the results (opened one, went Home): the bar goes back once the box is empty and left alone.
  const moved = state.path !== syncSearchTab.at;
  syncSearchTab.at = state.path;
  if (!searching && wrap.classList.contains("active") && (moved || !searchStays())) {
    clearTimeout(syncSearchTab.timer);
    syncSearchTab.timer = setTimeout(() => {
      if (moved && searchStays() && !wrap.contains(document.activeElement)) { $("#search-cancel").click(); return; } // gone back, say, with words still in it
      if (!state.path.startsWith(SEARCH) && !els.filter.value && !wrap.contains(document.activeElement) && !$("#bang-chip:not([hidden])")) wrap.classList.remove("active");
    }, 200);
  }
  const out = searching || wrap.classList.contains("active");
  if (!out) closePanel();
  $("#tab-search").classList.toggle("active", out);
  const at = tabAt();
  for (const b of bar.querySelectorAll("[data-tab]")) b.classList.toggle("active", !out && b.dataset.tab === at);
}

export function setupYours() {
  setupPlaylistSongs();
  // Search is a screen over the page on a phone: another tab leaves it, also the tab you were on.
  for (const b of [$("#tab-library"), $("#tab-yours")]) b.addEventListener("click", () => { if (searchStays()) $("#search-cancel").click(); });
  $("#tab-library").addEventListener("click", () => navigate(isListener() ? yoursKey("library") : "", { fresh: true }));
  $("#tab-yours").addEventListener("click", () => navigate(YOURS, { fresh: true }));
  $("#yours-btn").addEventListener("click", () => navigate(YOURS));
  $("#tab-inbox").addEventListener("click", () => $("#inbox-btn").click());
  // The listening layout keeps the search bar put away: Search brings it out (and the keyboard up),
  // and a second tap with nothing typed puts it back.
  const wrap = $("#search-wrap");
  $("#tab-search").addEventListener("pointerdown", (e) => e.preventDefault()); // the tap shouldn't take focus from the box first
  $("#tab-search").addEventListener("click", () => {
    if (wrap.classList.contains("active") && !els.filter.value) { els.filter.blur(); wrap.classList.remove("active"); return; }
    wrap.classList.add("active"); // shown before it's focused, or iOS won't raise the keyboard
    els.filter.focus();
  });
  new MutationObserver(syncSearchTab).observe(wrap, { attributes: true, attributeFilter: ["class"] });
  onLayoutChange(() => { syncTabbar(); if (state.folder) { renderFolderHead(); renderFolders(); } });
  $("#sel-add").addEventListener("click", (e) => openAddTo(e.currentTarget));
  // The inbox count lives on the top bar's button; the pill shows the same number.
  const count = $("#inbox-count");
  if (count) new MutationObserver(syncTabbar).observe(count, { attributes: true, childList: true, characterData: true, subtree: true });
  syncTabbar();
}

// ---- Reordering a playlist: drag a song by its grip (mouse or finger), or use the arrow keys -----------

const ro = { on: false, id: 0 };

/** What a playlist's ⋯ menu starts with, before the tools for its songs. */
export function playlistTools(f, tagTools) {
  const y = f.yours, n = f.tracks.length, key = String(y.id), filtered = !!state.filter || state.tagFilters.length > 0;
  const tags = tagTools.filter((t) => !["inbox", "refresh", "shelf", "shelfFull"].includes(t.icon)).map((t) => ({ ...t, group: undefined })); // not about a playlist
  return [
    ...n ? [
      { icon: "next", label: "Play next", run: () => queueTracks(f.tracks, true) },
      { icon: "queue", label: "Add to queue", run: () => queueTracks(f.tracks) },
      ...keepItems((fn) => () => fn(f.tracks), f.tracks, { kind: "playlist" }), "-"] : [],
    n > 1 ? { icon: "rows", label: "Sort songs", items: SONG_SORTS.map(([id, label, ico]) => ({ icon: ico, label, run: () => sortSongs(f, id) })) } : null,
    n > 1 && !filtered ? { icon: "grip", label: "Reorder", run: () => setReorder(true), title: "Drag songs into a new order" } : null,
    "-",
    { icon: "rename", label: "Rename", run: () => renamePlaylist(y.id, f.name) },
    { icon: "pencil", label: y.comment ? "Edit description" : "Add a description", run: () => describePlaylist(f) },
    { icon: "note", label: "Change the cover…", run: () => coverMenu(document.querySelector(".pl-cover"), f) },
    "-",
    { icon: "more", label: "More", items: [
      n ? { icon: "copy", label: "Make a copy", run: () => copyPlaylist(f) } : null,
      listKnown(key) ? { ...folderItem([key]), items: undefined, run: () => openToolsMenu(document.querySelector(".pl-more"), folderItem([key]).items) } : null,
      ...n ? exportItem([key]).items.map((x) => ({ ...x, group: "Export" })) : []].filter(Boolean) },
    tags.length ? { icon: "tag", label: "Tags of these songs", items: tags } : null,
    "-",
    { icon: "trash", label: "Delete playlist", danger: true, run: () => deletePlaylist(y.id, f.name) },
  ].filter(Boolean);
}

const SONG_SORTS = [["title", "Title", "rows"], ["artist", "Artist", "people"], ["album", "Album", "disc"], ["new", "Newest release first", "history"], ["turn", "Turn the order round", "undo"]];

/** Put the playlist's songs in order, for good (music apps see it too), with an Undo. */
async function sortSongs(f, by) {
  const was = f.tracks.map((t) => t.path), url = `/api/playlists/${f.yours.id}`;
  const tag = (t, key) => first(t, key) || "", num = (t, key) => parseInt(tag(t, key), 10) || 0;
  const text = (a, b) => (a && b ? a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" }) : !!b - !!a); // no tag: last
  const inAlbum = (a, b) => text(tag(a, "album"), tag(b, "album")) || num(a, "discnumber") - num(b, "discnumber") || num(a, "tracknumber") - num(b, "tracknumber");
  const orders = {
    title: (a, b) => text(tag(a, "title") || a.name, tag(b, "title") || b.name),
    artist: (a, b) => text(tag(a, "artist"), tag(b, "artist")) || inAlbum(a, b),
    album: inAlbum,
    new: (a, b) => text(tag(b, "date"), tag(a, "date")) * (tag(a, "date") && tag(b, "date") ? 1 : -1) || inAlbum(a, b),
  };
  const order = (by === "turn" ? [...was].reverse() : [...f.tracks].sort(orders[by]).map((t) => t.path));
  if (order.join("\n") === was.join("\n")) { toast("They're in that order already"); return; }
  try {
    changed(await api("PUT", url, { order }));
    toast("Changed the order", "success", { label: "Undo", run: async () => { try { changed(await api("PUT", url, { order: was })); } catch (err) { toast(err.message, "error"); } } });
  } catch (err) { toast(err.message, "error"); changed(); }
}

async function copyPlaylist(f) {
  const paths = f.tracks.map((t) => t.path), PART = 1000; // the most the server takes at once
  try {
    let d = await api("POST", "/api/playlists", { name: tr("{name} (copy)", { name: f.name }).slice(0, 200), paths: paths.slice(0, PART) });
    const { id } = d;
    for (let i = PART; i < paths.length; i += PART) d = await api("PUT", `/api/playlists/${id}`, { add: paths.slice(i, i + PART) });
    if (f.yours.comment) d = await api("PUT", `/api/playlists/${id}`, { comment: f.yours.comment });
    changed(d, { reload: false });
    await navigate(yoursKey("playlist", id));
    toast("Made a copy. This is it.", "success");
  } catch (err) { toast(err.message, "error"); changed(); }
}

export function setReorder(on) {
  ro.on = on;
  ro.id = state.folder.yours.id;
  renderFolderHead(); renderTracks();
}

export const reordering = () => ro.on && state.folder?.yours?.view === "playlist" && state.folder.yours.id === ro.id
  && !state.filter && !state.tagFilters.length;

export const songRows = () => [...els.tracks.querySelectorAll(".track-row:not(.head)")];

/** The grip that takes the play button's place while reordering (null otherwise). */
export function reorderGrip(t) {
  if (!reordering()) return null;
  const grip = h("button", { class: "reorder-grip", type: "button", "aria-label": `Move “${t.tags?.title?.[0] || t.name}”`,
    title: "Drag to move it (or use the arrow keys)" }, icon("grip"));
  grip.addEventListener("pointerdown", (e) => { if (e.button === 0) { e.preventDefault(); startDrag(e, grip.closest(".track-row"), grip); } });
  grip.addEventListener("click", (e) => e.stopPropagation());
  grip.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.preventDefault(); e.stopPropagation();
    const from = songRows().indexOf(grip.closest(".track-row"));
    const to = from + (e.key === "ArrowUp" ? -1 : 1);
    if (from < 0 || to < 0 || to >= state.folder.tracks.length) return;
    commit(from, to, true);
  });
  return grip;
}

/** Drag ``row`` from where the pointer (``e``) is. ``held`` gets the pointer meanwhile: the grip, or the row itself
 *  (js/playlistsongs.js). ``over`` is told when it's let go. */
export function startDrag(e, row, held, over = null) {
  const rows = songRows();
  const from = rows.indexOf(row);
  if (from < 0) return;
  const before = row.getBoundingClientRect().top;
  row.classList.add("dragging");
  els.tracks.classList.add("drag-active"); // draws the rows off screen too (CSS), so all of them can be measured
  els.browser.scrollTop += row.getBoundingClientRect().top - before; // and the one you hold stays under your finger
  const rects = rows.map((r) => r.getBoundingClientRect()); // where everything was when the drag began
  const mids = rects.map((r) => r.top + r.height / 2);
  const step = rows.length > 1 ? rects[1].top - rects[0].top : rects[from].height; // rows are all one height
  const scroller = els.browser;
  const scroll0 = scroller.scrollTop;
  const y0 = e.clientY;
  let y = y0, to = from, frame = 0;
  try { held.setPointerCapture(e.pointerId); } catch { /* let go already */ }
  const update = () => {
    const dy = y - y0 + (scroller.scrollTop - scroll0);
    row.style.setProperty("transform", `translateY(${dy}px)`);
    const mid = mids[from] + dy;
    to = from;
    for (let i = 0; i < rows.length; i++) {
      if (i < from && mid < mids[i]) to = Math.min(to, i);
      if (i > from && mid > mids[i]) to = Math.max(to, i);
    }
    rows.forEach((r, i) => {
      if (i === from) return;
      const shift = from < to && i > from && i <= to ? -step : from > to && i >= to && i < from ? step : 0;
      r.style.setProperty("transform", shift ? `translateY(${shift}px)` : "");
    });
  };
  // Near the top or bottom of the list: scroll, faster the closer the finger gets to the edge.
  const edge = () => {
    const box = scroller.getBoundingClientRect();
    const zone = 80;
    const top = Math.max(box.top, 0) + zone, bottom = Math.min(box.bottom, window.innerHeight) - zone - 60;
    const v = y < top ? -(top - y) / 5 : y > bottom ? (y - bottom) / 5 : 0;
    if (v) { scroller.scrollTop += v; update(); }
    frame = requestAnimationFrame(edge);
  };
  frame = requestAnimationFrame(edge);
  const move = (ev) => { if (ev.pointerId === e.pointerId) { y = ev.clientY; update(); } };
  const esc = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); end(null); } };
  const end = (ev) => {
    if (ev && ev.pointerId !== e.pointerId) return;
    cancelAnimationFrame(frame);
    document.removeEventListener("pointermove", move);
    document.removeEventListener("pointerup", end);
    document.removeEventListener("pointercancel", end);
    document.removeEventListener("keydown", esc, true);
    for (const r of rows) r.style.removeProperty("transform");
    const at = row.getBoundingClientRect().top;
    els.tracks.classList.remove("drag-active");
    els.browser.scrollTop += row.getBoundingClientRect().top - at;
    row.classList.remove("dragging"); // last: from here on it would slide, and measure wrong
    over?.();
    if (ev?.type === "pointerup" && to !== from && row.isConnected) commit(from, to, false); // Escape, or the phone took over: back where it was
  };
  document.addEventListener("pointermove", move);
  document.addEventListener("pointerup", end);
  document.addEventListener("pointercancel", end);
  document.addEventListener("keydown", esc, true);
}

/** Move song ``from`` to place ``to``: on screen at once, then saved (the same order music apps see). */
async function commit(from, to, keyboard) {
  const f = state.folder;
  const tracks = f.tracks;
  const [moved] = tracks.splice(from, 1);
  tracks.splice(to, 0, moved);
  f.positions = null; // the numbers follow
  // Only the row moves: drawing a long list again would lose your place in it.
  const rows = songRows(), row = rows[from], { scrollTop } = els.browser;
  if (to > from) rows[to].after(row); else rows[to].before(row);
  songRows().forEach((r, i) => { const n = r.querySelector(".col-num"); if (n) n.textContent = String(i + 1); });
  els.browser.scrollTop = scrollTop; // the browser would follow the row that moved
  if (keyboard) songRows()[to]?.querySelector(".reorder-grip")?.focus();
  try {
    const d = await api("PUT", `/api/playlists/${f.yours.id}`, { order: tracks.map((t) => t.path) });
    yours.summary = d;
    for (const key of [...folderCache.keys()]) if (key.startsWith(YOURS) && key !== state.path) folderCache.delete(key);
  } catch (err) {
    toast(err.message, "error");
    changed(); // show the playlist as it really is now
  }
}
