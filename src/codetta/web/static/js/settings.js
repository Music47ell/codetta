// Settings: every setting in one place. Sections down the left on a computer, a list you tap into
// on a phone, and a search box that finds any setting by name.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, closeDialog, h, icon, openDialog, setKids } from "./dom.js";
import { api } from "./api.js";
import { plural, state, toast, isListener, isPerson } from "./state.js";
import { LYRICS_FOUND, LYRICS_SAVE, lyricsFound, lyricsSave, setLyricsFound, setLyricsSave } from "./lyrics.js";
import { t as tr } from "./i18n.js";
import { getTheme, pureBlack, setPureBlack, setTheme } from "./theme.js";
import { ALBUM_BG, PLAYER_BG, albumBgChoice, playerBgChoice, setAlbumBg, setPlayerBg } from "./albumbg.js";
import { layoutChoice, setLayout } from "./appmode.js";
import { setYoursMenu, yoursMenu } from "./files.js";
import { azBar, setAzBar } from "./scrubber.js";
import { isPhone, folderView, setFolderView } from "./tools.js";
import { setAdvanced, stopLogPolling } from "./editor.js";
import { MARK_PLACES, badgesOn, markPlace, setBadgesOn, setMarkPlace } from "./yours.js";
import { folderCache } from "./browse.js";
import { AUTOPLAY_MODES, autoplayMode, autoplayModes, autoplayOn, setAutoplay, setAutoplayMode } from "./player.js";
import { MOTION_MODES, motionMode, motionModes, setMotionMode } from "./motion.js";
import { syncAccountSettings, syncAccountTiles } from "./account.js";
import { confidenceChooser, connectionOn, loadConnections, renderConnections } from "./setup.js";
import { autoActionSettings, careSettings, healthSettings, patternSettings, taggerSettings } from "./library.js";
import { editionSettings } from "./musicbrainz.js";
import { matchRulesSettings } from "./matchrules.js";
import { missingSettings } from "./missing.js";
import { inboxSettings } from "./inbox.js";
import { playlistFileSettings } from "./playlistfiles.js";
import { smartSettings } from "./smartlists.js";
import { navidromeSettings } from "./navidrome.js";
import { backupSettings, exportSettings } from "./backup.js";
import { favsyncSettings } from "./favsync.js";
import { myMusicApps, peopleSettings } from "./people.js";
import { bellChanged, pushSettings } from "./push.js";
import { festiveOn, setFestive, setSnow, snowOn } from "./festive.js";
import { openMixMaker } from "./mixmaker.js";
import { quickActions, setQuickActions } from "./sidemenu.js";

// In groups: yours, the music's, what Codetta works with, and Codetta itself. The line under each name
// is short enough for a phone: it says what's in there, whole.
const ALL_SECTIONS = [
  { id: "general", group: "You", title: "General", icon: "gear", sub: "Theme, language, layout, account" },
  { id: "listening", group: "You", title: "Listening", icon: "autoplay", sub: "Autoplay, lyrics, mixes, scrobbling" },
  { id: "notifications", group: "You", title: "Notifications", icon: "bell", sub: "What Codetta tells you about" },
  { id: "library", group: "Your music", title: "Library", icon: "folder", sub: "File names, matching, health" },
  { id: "inbox", group: "Your music", title: "Inbox", icon: "inbox", sub: "Where new music lands" },
  { id: "connections", group: "Works with", title: "Connections", icon: "spark", sub: "MusicBrainz, covers, lyrics, Soulseek" },
  { id: "apps", group: "Works with", title: "Music apps & server", icon: "note", sub: "Phone apps, Navidrome, Plex" },
  { id: "people", group: "Works with", title: "People", icon: "user", sub: "Accounts for your household" },
  { id: "backup", group: "Codetta", title: "Backup", icon: "download", sub: "Save or restore your data" },
  { id: "about", group: "Codetta", title: "About", icon: "info", sub: "Version, updates, help" },
];
// A listener has their own account, listening and music-app sign-in; the rest is the owner's.
const LISTENER_SECTIONS = new Set(["general", "listening", "apps", "about"]);
let SECTIONS = ALL_SECTIONS;
const sectionOf = (id) => ALL_SECTIONS.find((s) => s.id === id);

const set = { current: null, depth: 0, drawn: new Set() };
const dialog = () => $("#settings-dialog");

// ---- Small pieces ----------------------------------------------------------------------------------

function row(title, sub, control, { keys = "" } = {}) {
  // A switch's row is its label: the whole row toggles it (a big target on phones) and names it for screen readers.
  const tag = control?.tagName === "INPUT" ? "label" : "div";
  return h(tag, { class: "switch-row set-row", "data-keys": keys },
    h("span", { class: "switch-text" },
      h("span", { class: "switch-title" }, title),
      sub ? h("span", { class: "switch-sub" }, sub) : null),
    control);
}

/** One choice of a few: up to three side by side, four or more in a menu (they'd wrap on a phone). */
function pickOne(name, options, value, onPick) {
  if (options.length > 3) {
    const pick = h("select", { "aria-label": name }, options.map(([id, label]) => h("option", { value: id, selected: id === value }, label)));
    pick.addEventListener("change", () => onPick(pick.value));
    return pick;
  }
  const box = h("div", { class: "segmented set-seg", role: "radiogroup", "aria-label": name });
  const draw = (v) => setKids(box, options.map(([id, label]) => h("button", {
    type: "button", role: "radio", "aria-checked": String(id === v), class: id === v ? "active" : "",
    onclick: () => { draw(id); onPick(id); } }, label)));
  draw(value);
  return box;
}

function toggle(on, onChange) {
  const input = h("input", { type: "checkbox", role: "switch", checked: on });
  input.addEventListener("change", () => onChange(input.checked));
  return input;
}

// ---- What each section draws (the rest is markup in index.html, filled by its own module) -------------

/** A named group of rows, in a card of its own. */
const group = (title, ...rows) => (rows.some(Boolean) ? [title ? h("h3", { class: "set-group" }, title) : null, h("div", { class: "set-card" }, rows)] : null);

function drawGeneral() {
  setKids($("#set-general"),
    group("Appearance",
      row("Theme", "Automatic follows your device.",
        pickOne("Theme", [["system", "Automatic"], ["light", "Light"], ["dark", "Dark"]], getTheme(),
          (v) => { setTheme(v); syncAccountTiles(); }), { keys: "theme dark light mode appearance" }),
      row("Pure black", "Dark turns truly black and flat, for OLED screens.",
        toggle(pureBlack(), setPureBlack), { keys: "theme dark black oled amoled flat true pure appearance" }),
      row("Album colours", "Album pages in the colours of their cover. Fluid moves, and uses a little more battery.",
        pickOne("Album colours", ALBUM_BG, albumBgChoice(), (v) => {
          setAlbumBg(v);
          if (v === "fluid") toast("Fluid moves while an album is open: it uses a little more battery. Reduce Motion turns the movement off.");
        }), { keys: "album colours colors background gradient solid fluid cover adaptive home" }),
      row("Player colours", "The full player in the colours of the song's cover. Off is dark grey.",
        pickOne("Player colours", PLAYER_BG, playerBgChoice(), setPlayerBg),
        { keys: "player colours colors now playing background gradient solid fluid cover" })),
    group("Layout",
      row("On a phone", "What opens first. Automatic picks Listening on your Home Screen.",
        pickOne("Layout on a phone", [["auto", "Automatic"], ["app", "Listening"], ["library", "Library"]], layoutChoice(), setLayout),
        { keys: "layout phone app home screen listening mode installed pwa" }),
      row("Folders", "How the Library shows them.",
        pickOne("Folders", [["list", "List"], ["grid", "Grid"]], folderView(), setFolderView),
        { keys: "view list grid folders layout" }),
      row("A–Z bar", "The letters beside a long list. They can appear as you scroll, or stay.",
        pickOne("A–Z bar", [["scroll", "While scrolling"], ["always", "Always"]], azBar(), setAzBar),
        { keys: "alphabet letters az a-z scrubber index jump scroll sidebar" }),
      row("Menus in Home", "Player keeps them short: playing, queueing, and the way to the Library.",
        pickOne("Menus in Home", [["player", "Player"], ["full", "Everything"]], yoursMenu(), setYoursMenu),
        { keys: "menu context right click long press your music player simple full" }),
      row("Quick actions", "On a computer, right-click a place in the sidebar for shortcuts, like Play all on Songs.",
        toggle(quickActions(), setQuickActions),
        { keys: "quick actions right click context menu sidebar shortcuts places play all" }),
      row("Advanced", "Shows how each tag is stored, and the server log (under About).",
        toggle(state.advanced, (on) => { setAdvanced(on); syncAccountTiles(); toast(on ? "Advanced mode on" : "Advanced mode off"); }),
        { keys: "advanced raw tags native names log debug" })));
  syncAccountSettings();
}

/** Draw one part of a section. If the server can't be reached (offline, a tab left on an old address),
 *  it says so with a Try again button, never an endless "Loading…". */
/** ``build()``, or an error once it has taken ``ms``. A request caught by the server restarting (an update)
 *  can wait on its dead connection for good on a phone, and never fail. */
const within = (ms, build) => new Promise((done, fail) => {
  const late = setTimeout(() => fail(Object.assign(new Error("The Codetta server is taking too long to answer. Try again in a moment."), { late: true })), ms);
  Promise.resolve().then(build).then(done, fail).finally(() => clearTimeout(late));
});

async function fill(sel, build) {
  const box = $(sel);
  setKids(box, h("p", { class: "loading set-pad" }, "Loading…"));
  try {
    setKids(box, await within(6000, build).catch((err) => { if (!err.late) throw err; return within(20000, build); })); // once more by itself
  } catch (err) {
    setKids(box, h("div", { class: "set-pad set-failed" },
      h("p", {}, err?.message || "Couldn't load this."),
      h("button", { class: "btn small", type: "button", onclick: () => fill(sel, build) }, "Try again")));
  }
}

/** Settings → Library → Music folders: where Codetta reads, and every library of its own inside it
 *  (another drive or share, or a link). More than one library = more than one folder in here. */
async function foldersSettings() {
  const s = await api("GET", "/api/status");
  const own = s.music_folders || [];
  return h("div", { class: "set-pad set-folders" },
    h("p", {}, "Codetta reads your music from ", h("code", { translate: "no" }, s.music_dir), s.music_dir_writable ? "." : ", and can't save changes there."),
    s.music_dir_writable && s.music_root_writable === false
      ? h("p", { class: "hint" }, "Codetta can save in your libraries, but can't make new folders at the top of the music folder, so Organize can't file music into new artist folders there. Make the music folder writable for Codetta's user, or set your Organize pattern to start with one of your libraries.") : null,
    own.length ? h("ul", { class: "set-folder-list" }, own.map((f) => h("li", {},
      h("strong", { dir: "auto", translate: "no" }, f.name),
      h("span", { class: "hint" }, f.kind === "link" ? tr("a link to a folder elsewhere") : tr("its own drive or share"),
        f.writable ? null : tr(" · read-only: Codetta plays it but can't change it"))))) : null,
    h("p", { class: "hint" }, own.length
      ? "Each is its own library inside the music folder: search, Home and Organize see them all, and Organize can move albums between them."
      : "More than one library? Put each one inside the music folder and Codetta sees them as one.",
    " ", h("a", { href: "https://github.com/gavndev/codetta/blob/main/docs/install.md#more-than-one-music-folder", target: "_blank", rel: "noopener noreferrer" }, "How")));
}

function drawLibrary() {
  return Promise.all([
    fill("#set-folders", foldersSettings),
    fill("#set-pattern", patternSettings),
    isPerson() ? null : fill("#set-tagger", taggerSettings),
    isPerson() ? null : fill("#set-auto-actions", autoActionSettings),
    fill("#set-care", careSettings),
    fill("#set-confidence", () => h("div", { class: "set-pad" }, confidenceChooser("settings"))),
    fill("#set-missing", missingSettings),
    fill("#set-rules", matchRulesSettings),
    fill("#set-editions", editionSettings),
    fill("#set-health", healthSettings),
  ]);
}

function drawListening() {
  setKids($("#set-listening"),
    group("When the queue ends",
      row("Autoplay", "Similar songs keep playing, found with AudioMuse-AI, ListenBrainz or Deezer, whichever is on.",
        toggle(autoplayOn(), setAutoplay), { keys: "autoplay similar radio keep playing queue" }),
      row("How Autoplay picks", "Codetta Mix weighs artist, era and genre together. Smart shuffle picks the same way.",
        pickOne("How Autoplay picks", autoplayModes().map((m) => [m, AUTOPLAY_MODES[m]]), autoplayMode(), setAutoplayMode),
        { keys: "autoplay mode codetta mix audiomuse same artist same genre smart shuffle radio" })),
    group("Covers",
      row("Animated covers", motionModes().includes("hover")
        ? "Big covers: the player and album pages. Everywhere adds grids and lists. On hover: where your pointer rests."
        : "Big covers: the player and album pages. Everywhere adds grids and lists.",
        pickOne("Animated covers", motionModes().map((m) => [m, MOTION_MODES[m]]), motionMode(), setMotionMode),
        { keys: "animated covers motion video moving artwork apple music cover.mp4 everywhere hover scrolling off" })),
    // Saving lyrics writes files: for whoever looks after the music (the owner, library managers).
    isListener() ? null : group("Lyrics",
      row("Lyrics found online", "Save them only saves when it's surely the same recording. Anything less certain still asks.",
        pickOne("Lyrics found online", LYRICS_FOUND, lyricsFound(), setLyricsFound),
        { keys: "lyrics lrclib save automatically found online synced embed" }),
      row("Save lyrics", "Inside the song, or as a file beside it, which Navidrome and most players read.",
        pickOne("Save lyrics", LYRICS_SAVE, lyricsSave(), setLyricsSave),
        { keys: "lyrics lrc txt elrc enhanced sidecar file embed tag save" })),
    // Each mark on its own: beside the title (Apple Music's way) or lined up on the right by the time.
    group("Song lists",
      row("Audio quality badges", "Hi-Res, Lossless or the bitrate, on album pages.",
        toggle(badgesOn(), setBadgesOn), { keys: "audio quality badges hi-res hires lossless bitrate flac mp3 format" }),
      row("Quality badges in song lists", "",
        pickOne("Quality badges in song lists", MARK_PLACES, markPlace("badge"), (v) => setMarkPlace("badge", v)),
        { keys: "quality badge lossless hi-res song row position right column title align" }),
      row("Hearts in song lists", "",
        pickOne("Hearts in song lists", MARK_PLACES, markPlace("heart"), (v) => setMarkPlace("heart", v)),
        { keys: "heart favourite song row position right column title align" }),
      row("Popular stars", "",
        pickOne("Popular stars", MARK_PLACES, markPlace("star"), (v) => setMarkPlace("star", v)),
        { keys: "popular star song row position right column title align" }),
      h("div", { id: "set-share-ratings", "data-keys": "share album ratings stars household family people average" })),
    h("h3", { class: "set-group" }, "Mixes"),
    h("div", { class: "set-card", id: "set-mixes", "data-keys": "mixes mix playlists automatic morning afternoon evening night rediscover on repeat essentials new gems genre artist covers discovery daily weekly monthly yearly make a mix custom own length songs hours" }));
  return Promise.all([fill("#set-mixes", mixSettings), fill("#set-share-ratings", shareRatings),
    isPerson() ? null : fill("#set-playlist-files", playlistFileSettings), // the owner's playlists, as files
    fill("#set-smart", smartSettings), // everyone's own, and the library's .nsp files
    fill("#set-favsync", favsyncSettings), // everyone's own account there
    fill("#set-navidrome", navidromeSettings)]); // everyone's own, from Navidrome
}

/** Sharing album ratings with the people here: only offered when there's someone to share with. */
async function shareRatings() {
  const d = await api("GET", "/api/yours/rating/sharing");
  return d.others ? row("Share your album ratings", "With the people on this Codetta, as an average: nobody sees who gave what, and it only shows once enough people have rated an album.",
    toggle(d.on, async (on) => {
      try { await api("PUT", `/api/yours/rating/sharing?on=${on}`); folderCache.clear(); } catch (err) { toast(err.message, "error"); }
    })) : null;
}

const MIX_FAMILIES = {
  morning: ["Morning Mix", "What you play in the morning."],
  afternoon: ["Afternoon Mix", "What you play in the afternoon."],
  evening: ["Evening Mix", "What you play in the evening."],
  night: ["Night Mix", "What you play at night."],
  onrepeat: ["On Repeat", "What you've played again and again lately."],
  rediscover: ["Discovery", "Songs you've hardly played, close to what you've been playing."],
  essentials: ["Essentials", "Your most played of all time."],
  new: ["New in Your Library", "The newest music in your library."],
  gems: ["Forgotten Gems", "Songs you played once or twice, then left alone."],
  genre: ["Genre mixes", "Your strongest genres, a new three every Monday."],
  artist: ["Artist mixes", "Your top artists, a new three every Monday."],
  daily: ["Daily Mix", "A bit of everything you love, with some you haven't played. New every day."],
  weekly: ["Weekly Mix", "What you played most last week."],
  monthly: ["Monthly Mix", "What you played most last month."],
  yearly: ["Yearly Mix", "What you've played most this year."],
  custom: ["Your own mixes", "The ones you make with Make a mix in Home."],
};
const MIX_LENGTHS = [["s25", "25 songs"], ["s50", "50 songs"], ["s100", "100 songs"], ["s200", "200 songs"],
  ["m60", "About 1 hour"], ["m120", "About 2 hours"], ["m180", "About 3 hours"]];

/** Settings → Listening → Mixes: on or off, in music apps or not, how long, which ones get made, and
 *  the listener's own mixes. Each person's own. */
async function mixSettings() {
  let cfg = await api("GET", "/api/mixes/settings");
  let own = { recipes: [], slots: 3 };
  try { own = await api("GET", "/api/mixes/custom"); } catch { /* listed without them */ }
  const save = async (change) => {
    try { cfg = await api("PUT", "/api/mixes/settings", change); toast("Saved", "success"); folderCache.clear(); }
    catch (err) { toast(err.message, "error"); }
  };
  const fam = (id) => row(MIX_FAMILIES[id][0], MIX_FAMILIES[id][1],
    toggle(!cfg.off.includes(id), (on) => save({ off: on ? cfg.off.filter((x) => x !== id) : [...cfg.off, id] })));
  const lengthNow = cfg.length.minutes ? `m${cfg.length.minutes}` : `s${cfg.length.songs}`;
  const lengthPick = h("select", { "aria-label": "Length of mixes" }, MIX_LENGTHS.map(([v, l]) => h("option", { value: v, selected: v === lengthNow }, l)));
  if (!MIX_LENGTHS.some(([v]) => v === lengthNow)) lengthPick.prepend(h("option", { value: lengthNow, selected: true }, plural(cfg.length.songs, "song")));
  lengthPick.addEventListener("change", () => {
    const v = lengthPick.value;
    save({ length: v[0] === "m" ? { minutes: +v.slice(1) } : { songs: +v.slice(1) } });
  });
  const name = (r) => r.name || tr("Custom Mix {n}", { n: r.slot });
  const ownRow = (r) => h("div", { class: "switch-row set-row set-own-mix" },
    h("span", { class: "switch-text" }, h("span", { class: "switch-title", dir: "auto", translate: "no" }, name(r))),
    h("button", { class: "btn small", type: "button", onclick: () => { closeDialog(dialog()); openMixMaker(r); } }, "Edit"),
    toggle(r.on !== false, async (on) => {
      try { own = await api("PUT", `/api/mixes/custom/${r.slot}/on?on=${on}`); toast("Saved", "success"); folderCache.clear(); }
      catch (err) { toast(err.message, "error"); }
    }));
  const mine = h("div", { class: "set-rows" },
    h("h4", { class: "set-subgroup" }, "Your own mixes"),
    own.recipes.map(ownRow),
    own.recipes.length < own.slots ? row(own.recipes.length ? "Make another" : "Make a mix",
      tr("Pick years, genres, artists and a tempo. Up to {n} of your own.", { n: own.slots }),
      h("button", { class: "btn small", type: "button", onclick: () => { closeDialog(dialog()); openMixMaker(); } }, icon("plus"), "Make a mix")) : null);
  const which = h("div", { class: "set-mix-list set-rows", hidden: !cfg.on },
    row("Length of mixes", "Codetta's own mixes. Each of yours has its own length.", lengthPick),
    mine,
    h("h4", { class: "set-subgroup" }, "Which mixes to make"),
    cfg.families.filter((id) => MIX_FAMILIES[id]).map(fam));
  return h("div", { class: "set-rows" },
    row("Mixes", "Playlists that make themselves from how you listen. Everything stays on your server.",
      toggle(cfg.on, (on) => { which.hidden = !on; save({ on }); })),
    row("Show mixes in music apps", "As playlists you can play but not change.",
      toggle(cfg.apps, (apps) => save({ apps }))),
    which);
}

async function notificationSettings() {
  const { on } = await api("GET", "/api/notifications/settings");
  const pick = (kind) => toggle(on[kind], async (v) => {
    try {
      Object.assign(on, (await api("PUT", "/api/notifications/settings", { on: { [kind]: v } })).on);
      bellChanged(on);
    } catch (err) { toast(err.message, "error"); }
  });
  return [
    row("Inbox", "When new albums are ready to file, or need a look.",
      pick("inbox"), { keys: "notifications inbox albums ready review alert" }),
    connectionOn("slskd") ? row("Soulseek downloads", "When a download is ready to check, needs you to pick a source, or didn't work.",
      pick("soulseek"), { keys: "notifications soulseek slskd downloads alert" }) : null,
    row("When something stops working", "Your music server, Lidarr or ListenBrainz can't be reached. Once, until it works again.",
      pick("problem"), { keys: "notifications problems errors broken connection music server lidarr listenbrainz alert" }),
  ];
}

/** The bottom of About: a little wreath that says "Click me!" and switches on the holiday look (lights
 *  around the search, a wreath by the logo, candy-cane bars, a greeting), with snow a tap further. Kept
 *  out of the way on purpose; What's new says where it is. */
function drawFestiveEgg() {
  const box = $("#festive-egg");
  if (!box) return;
  const wreath = () => h("img", { class: "festive-egg-wreath", src: new URL("../icons/wreath.svg", import.meta.url).href, alt: "", width: "28", height: "28" });
  const redraw = () => drawFestiveEgg();
  if (!festiveOn()) {
    setKids(box, h("button", { class: "festive-egg-btn", type: "button", title: "Something for the holidays",
      onclick: () => { setFestive(true); redraw(); toast("Applied. Happy holidays!", "success"); } }, wreath(), "Click me!"));
    return;
  }
  setKids(box, h("span", { class: "festive-egg-on" }, wreath(), "Happy holidays!"),
    h("span", { class: "festive-egg-links" },
      h("button", { class: "link-btn", type: "button", onclick: () => { setSnow(!snowOn()); redraw(); } }, snowOn() ? "Stop the snow" : "Let it snow"),
      h("button", { class: "link-btn", type: "button", onclick: () => { setFestive(false); redraw(); toast("Packed away until next year"); } }, "Put it away")));
}

const DRAW = {
  general: drawGeneral,
  notifications: () => Promise.all([fill("#set-notifications", notificationSettings), fill("#set-push", pushSettings)]),
  library: drawLibrary,
  inbox: () => fill("#set-inbox", inboxSettings),
  listening: drawListening,
  people: () => fill("#set-people", peopleSettings),
  apps: () => (isPerson() ? myMusicApps() : null),
  backup: () => Promise.all([fill("#set-backup", backupSettings), fill("#set-export", exportSettings)]),
  about: drawFestiveEgg,
};

async function draw(id) {
  if (set.drawn.has(id) || !DRAW[id]) return;
  set.drawn.add(id);
  await DRAW[id]();
}

// ---- Showing a section --------------------------------------------------------------------------------

function renderNav() {
  const item = (s) => h("button", {
    type: "button", class: "set-nav-item", "data-section": s.id,
    "aria-current": set.current === s.id ? "page" : null, onclick: () => go(s.id) },
  h("span", { class: "set-nav-ico", "aria-hidden": "true" }, icon(s.icon)),
  h("span", { class: "set-nav-text" }, h("span", { class: "set-nav-title" }, s.title), h("span", { class: "set-nav-sub" }, s.sub)),
  icon("chevron"));
  // A listener's few sections need no headings.
  const groups = isPerson() ? [null] : [...new Set(SECTIONS.map((s) => s.group))];
  setKids($("#set-nav-list"), groups.map((g) => h("div", { class: "set-nav-group", role: "group", "aria-label": g },
    g ? h("h3", { class: "set-nav-head-line" }, g) : null,
    h("div", { class: "set-nav-items" }, SECTIONS.filter((s) => !g || s.group === g).map(item)))));
}

function flash(el) {
  if (!el) return;
  for (let d = el.closest("details"); d; d = d.parentElement?.closest("details")) d.open = true;
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  el.classList.remove("set-flash");
  void el.offsetWidth;
  el.classList.add("set-flash");
  setTimeout(() => el.classList.remove("set-flash"), 1800);
}

async function showSection(id, target = null) {
  set.current = id;
  const d = dialog();
  d.classList.toggle("in-section", !!id);
  $("#set-results").hidden = true;
  for (const sec of d.querySelectorAll(".set-section")) sec.hidden = sec.dataset.section !== id;
  $("#set-title").textContent = id ? tr((SECTIONS.find((s) => s.id === id) || sectionOf(id)).title) : "";
  for (const b of $("#set-nav-list").querySelectorAll(".set-nav-item")) b.setAttribute("aria-current", b.dataset.section === id ? "page" : "false");
  if (!id) return;
  $("#set-body").scrollTop = 0;
  await draw(id);
  if (target) flash(typeof target === "string" ? $(`#${target}`) : target);
}

/** Open a section: on a phone it's a step you can go Back from. */
function go(id, target = null) {
  if (isPhone() && set.current !== id) {
    history.pushState({ settings: id }, "");
    set.depth += 1;
  }
  $("#set-search").value = "";
  // A search result inside a folded group (like Library health's checks): unfold it first.
  for (let el = target?.closest?.("details"); el; el = el.parentElement?.closest("details")) el.open = true;
  showSection(id, target);
}

/** Open Settings, at a section (and a setting in it) if given. Closes whatever dialog is open first. */
export async function openSettings(section = null, target = null) {
  const d = dialog();
  const others = [...document.querySelectorAll("dialog[open]")].filter((x) => x !== d);
  if (others.length) {
    others.forEach(closeDialog);
    await new Promise((r) => setTimeout(r, 250));
  }
  if (!d.open) {
    SECTIONS = isPerson() ? ALL_SECTIONS.filter((s) => LISTENER_SECTIONS.has(s.id)).map((s) => (s.id === "apps"
      ? { ...s, title: "Music apps", sub: "Listen in Subsonic apps like Symfonium" }
      : s.id === "listening" ? { ...s, sub: "Autoplay, mixes, scrobbling" } : s)) : ALL_SECTIONS;
    set.drawn.clear();
    set.current = null;
    set.depth = 0;
    $("#set-search").value = "";
    renderNav();
    renderConnections();
    loadConnections().then(renderConnections); // pick up changes from other devices
    openDialog(d);
    history.pushState({ settings: "root" }, "");
    set.depth = 1;
  }
  const wanted = section && SECTIONS.some((s) => s.id === section) ? section : null;
  const id = wanted || (isPhone() ? null : set.current || "general");
  if (id && isPhone() && set.current !== id) {
    history.pushState({ settings: id }, "");
    set.depth += 1;
  }
  await showSection(id, target);
}

export function closeSettings() {
  if (set.depth > 0) { history.go(-set.depth); return; } // the popstate below closes it
  closeDialog(dialog());
}

function onPop() {
  const d = dialog();
  if (!d.open) return;
  const where = history.state?.settings;
  if (!where) { set.depth = 0; stopLogPolling(); closeDialog(d); return; }
  set.depth = Math.max(0, set.depth - 1);
  showSection(where === "root" ? (isPhone() ? null : set.current || "general") : where);
}

// ---- Search ----------------------------------------------------------------------------------------------

async function search(q) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const results = $("#set-results");
  const d = dialog();
  if (!words.length) { showSection(set.current || (isPhone() ? null : "general")); return; }
  await Promise.all(SECTIONS.map((s) => draw(s.id)));
  const found = [];
  const mine = new Set(SECTIONS.map((x) => x.id));
  for (const sec of [...d.querySelectorAll(".set-section")].filter((x) => mine.has(x.dataset.section))) {
    const cands = [...sec.querySelectorAll("[data-keys], .switch-row, .conn-row, label.field")]
      .filter((el) => !el.closest("[hidden]:not(.set-section)") && el.textContent.trim());
    const hit = cands.filter((el) => {
      const text = `${el.textContent} ${el.dataset.keys || ""}`.toLowerCase();
      return words.every((w) => text.includes(w));
    });
    for (const el of hit) {
      if (hit.some((o) => o !== el && el.contains(o))) continue; // the most specific match only
      found.push({ section: sec.dataset.section, el });
    }
  }
  const titleOf = (el) => {
    const head = el.dataset.keys && el.previousElementSibling?.matches("h3.set-group") ? el.previousElementSibling : null;
    if (head) return head.textContent;
    const own = el.querySelector(".switch-title, .field-label, .conn-name");
    if (own) return own.textContent.replace(tr("This browser"), "").trim();
    let prev = el.previousElementSibling;
    while (prev && !prev.matches("h3.set-group")) prev = prev.previousElementSibling;
    return prev?.textContent || tr(sectionOf(el.closest(".set-section").dataset.section).title);
  };
  for (const sec of d.querySelectorAll(".set-section")) sec.hidden = true;
  d.classList.add("in-section");
  $("#set-title").textContent = tr("Search");
  results.hidden = false;
  setKids(results, found.length ? h("div", { class: "set-card" }, found.slice(0, 30).map((f) => h("button", {
    type: "button", class: "set-result", onclick: () => { $("#set-search").value = ""; go(f.section, f.el); } },
  h("span", { class: "switch-text" }, h("span", { class: "switch-title" }, titleOf(f.el)),
    h("span", { class: "switch-sub" }, tr((SECTIONS.find((x) => x.id === f.section) || sectionOf(f.section)).title))), icon("chevron"))))
    : h("p", { class: "hint set-lead" }, `Nothing in Settings matches “${q}”.`));
}

// ---- Wiring ---------------------------------------------------------------------------------------------

export function setupSettings() {
  const d = dialog();
  d.addEventListener("click", (e) => {
    if (e.target.closest("[data-close]") || e.target === d) closeSettings();
  });
  d.addEventListener("cancel", (e) => { e.preventDefault(); closeSettings(); });
  d.addEventListener("close", stopLogPolling);
  window.addEventListener("popstate", onPop);
  $("#set-back").addEventListener("click", () => {
    if (set.depth > 1) history.back();
    else showSection(null);
  });
  let timer = null;
  $("#set-search").addEventListener("input", (e) => { clearTimeout(timer); timer = setTimeout(() => search(e.target.value.trim()), 120); });
  $("#open-settings").addEventListener("click", () => openSettings());
  $("#cc-update").addEventListener("click", () => openSettings("about"));
}
