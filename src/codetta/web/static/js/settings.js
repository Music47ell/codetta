// Settings: every setting in one place. Sections down the left on a computer, a list you tap into
// on a phone, and a search box that finds any setting by name.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { appLook } from "./applook.js";
import { inIphoneApp } from "./nativeaudio.js";
import { canKeep, levelling, openPhoneSongs, setLevelling } from "./onphone.js";
import { $, closeDialog, h, icon, openDialog, setKids } from "./dom.js";
import { api } from "./api.js";
import { plural, state, toast, isListener, isPerson } from "./state.js";
import { LYRICS_FOUND, LYRICS_SAVE, lyricsFound, lyricsSave, setLyricsFound, setLyricsSave } from "./lyrics.js";
import { t as tr } from "./i18n.js";
import { getTheme, pureBlack, setPureBlack, setTheme } from "./theme.js";
import { ALBUM_BG, PLAYER_BG, albumBgChoice, playerBgChoice, setAlbumBg, setPlayerBg } from "./albumbg.js";
import { deskLook, layoutChoice, newDesign, setDesign, setLayout } from "./appmode.js";
import { setYoursMenu, yoursMenu } from "./files.js";
import { azBar, setAzBar } from "./scrubber.js";
import { EXTRA_COLS, isPhone, folderView, setFolderView } from "./tools.js";
import { setAdvanced, stopLogPolling } from "./editor.js";
import { consoleLook, openConsole, setConsoleLook } from "./console.js";
import { ALBUM_COVERS, ALBUM_TAGS, albumCover, setAlbumCover, HOME_PARTS, MARK_PLACES, homeOrder, lookNow, markPlace, setHomeOrder, setLook, setMarkPlace, setShows, setTasksAtHome, shows, tasksAtHome } from "./shown.js";
import { qualityBadge } from "./yours.js";
import { folderCache } from "./browse.js";
import { AUTOPLAY_MODES, NEXT_MODES, autoplayMode, autoplayModes, autoplayOn, bitPerfect, bringBackPlays, nextUpMode, setAutoplay, setAutoplayMode, setBitPerfect, setBringBackPlays, setNextUpMode } from "./player.js";
import { MOTION_MODES, motionMode, motionModes, setMotionMode } from "./motion.js";
import { syncAccountSettings, syncAccountTiles } from "./account.js";
import { confidenceChooser, connectionOn, loadConnections, renderConnections } from "./setup.js";
import { autoActionSettings, careSettings, healthSettings, artistFolderSettings, patternSettings, taggerSettings } from "./library.js";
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
import { bankOn, festiveOn, setBank, setFestive, setSnow, snowOn } from "./festive.js";
import { openMixMaker } from "./mixmaker.js";
import { SIDE_PLACES, quickActions, setQuickActions } from "./sidemenu.js";

// In groups: yours, the music's, what Codetta works with, and Codetta itself. The line under each name
// is short enough for a phone: it says what's in there, whole.
const ALL_SECTIONS = [
  { id: "general", group: "You", title: "General", icon: "gear", sub: "Theme, language, layout, account" },
  { id: "shown", group: "You", title: "What you see", icon: "eye", sub: "Home, sidebar, player, badges" },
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
const LISTENER_SECTIONS = new Set(["general", "shown", "listening", "apps", "about"]);
let SECTIONS = ALL_SECTIONS;
const sectionOf = (id) => ALL_SECTIONS.find((s) => s.id === id);

const set = { current: null, depth: 0, drawn: new Set() };
const dialog = () => $("#settings-dialog");

// ---- Small pieces ----------------------------------------------------------------------------------

export function row(title, sub, control, { keys = "" } = {}) {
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

export function toggle(on, onChange) {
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
      inIphoneApp ? null : row("Design", "New has the big mix on Home, album pages in their cover's colour, and glass. Classic is how it looked before.",
        pickOne("Design", [["new", "New"], ["classic", "Classic"]], newDesign() ? "new" : "classic", setDesign),
        { keys: "design look style redesign new classic old glass phone theme appearance" }),
      row("Album colours", "Album pages in the colours of their cover. Off is the plain theme background. Fluid moves and uses a little more battery.",
        pickOne("Album colours", ALBUM_BG, albumBgChoice(), (v) => {
          setAlbumBg(v);
          if (v === "fluid") toast("Fluid moves while an album is open: it uses a little more battery. Reduce Motion turns the movement off.");
        }), { keys: "album colours colors background gradient solid fluid cover adaptive home library" }),
      row("Player colours", "The full player in the colours of the song's cover. Off is plain dark grey. Fluid moves and uses a little more battery.",
        pickOne("Player colours", PLAYER_BG, playerBgChoice(), setPlayerBg),
        { keys: "player colours colors now playing background gradient solid fluid cover" })),
    group("Layout",
      isListener() ? null : row("On a phone", "What opens first. Automatic picks Listening, or Library in a browser tab with the Classic design.",
        pickOne("Layout on a phone", [["auto", "Automatic"], ["app", "Listening"], ["library", "Library"]], layoutChoice(), setLayout),
        { keys: "layout phone app home screen listening mode installed pwa" }),
      row("Folders", "How the Library shows them.",
        pickOne("Folders", [["list", "List"], ["grid", "Grid"]], folderView(), setFolderView),
        { keys: "view list grid folders layout" }),
      row("A–Z bar", "The letters beside a long list. They can appear as you scroll, or stay.",
        pickOne("A–Z bar", [["scroll", "While scrolling"], ["always", "Always"]], azBar(), setAzBar),
        { keys: "alphabet letters az a-z scrubber index jump scroll sidebar" }),
      isListener() ? null : row("Menus in Home", "Player keeps them short: playing, queueing, and the way to the Library.",
        pickOne("Menus in Home", [["player", "Player"], ["full", "Everything"]], yoursMenu(), setYoursMenu),
        { keys: "menu context right click long press your music player simple full" }),
      row("Quick actions", "Right-click a place, like Songs or Library, for shortcuts. On a phone, press and hold it.",
        toggle(quickActions(), setQuickActions),
        { keys: "quick actions right click context menu long press hold sidebar shortcuts places play all" }),
      isListener() ? null : row("Advanced", "Shows how each tag is stored, the server log (under About) and the console.",
        toggle(state.advanced, (on) => { setAdvanced(on); syncAccountTiles(); drawGeneral(); toast(on ? "Advanced mode on" : "Advanced mode off"); }),
        { keys: "advanced raw tags native names log debug console terminal" })),
    state.advanced && !isPerson() ? group("Console",
      row("Console", isPhone() ? "The live log, and commands. Or pull down with two fingers." : "The live log, and commands. On a keyboard, press ~ anywhere.",
        h("button", { class: "btn small", type: "button", onclick: openConsole }, "Open"), { keys: "console terminal log commands developer tilde refresh reload gesture two fingers" }),
      row("Console look", "Codetta's own, or a plain black terminal.",
        pickOne("Console look", [["original", "Original"], ["terminal", "Terminal"]], consoleLook(), setConsoleLook),
        { keys: "console terminal look theme debian black" })) : null);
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
    state.auth?.desktop ? h("div", { class: "org-pattern-row" },
      h("button", { class: "btn small", type: "button", onclick: async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true;
        try {
          const d = await api("POST", "/api/desktop/music-folder", {});
          if (d.changed) toast(tr("Music folder set to {path}. Close Codetta and open it again to use it.", { path: d.path }), "success");
        } catch (err) { toast(err.message, "error"); }
        finally { btn.disabled = false; }
      } }, "Change music folder…")) : null,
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
    isPerson() ? null : fill("#set-artist-folders", artistFolderSettings),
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
  const perfect = bitPerfect();
  const levelSwitch = toggle(levelling() && !perfect, setLevelling);
  levelSwitch.disabled = perfect;
  setKids($("#set-listening"),
    group("Playback",
      row("Bit-perfect audio", "Play each song as it is in the file: no converting and no volume changes. Use the volume on your device.",
        toggle(perfect, (on) => { setBitPerfect(on); drawListening(); }),
        { keys: "bit perfect bit-perfect untouched original lossless exclusive dac flac wav resample convert volume" })),
    group("When the queue ends",
      row("Autoplay", "Similar songs keep playing, found with AudioMuse-AI, ListenBrainz or Deezer, whichever is on.",
        toggle(autoplayOn(), setAutoplay), { keys: "autoplay similar radio keep playing queue" }),
      row("How Autoplay picks", "Codetta Mix weighs artist, era and genre together. Smart shuffle picks the same way.",
        pickOne("How Autoplay picks", autoplayModes().map((m) => [m, AUTOPLAY_MODES[m]]), autoplayMode(), setAutoplayMode),
        { keys: "autoplay mode codetta mix audiomuse same artist same genre smart shuffle radio" })),
    group("Queue",
      row("Next up", "Standard replaces what plays next each time. Smart keeps the order you chose songs in: first chosen plays first.",
        pickOne("Next up", Object.entries(NEXT_MODES), nextUpMode(), setNextUpMode),
        { keys: "next up play next queue order standard smart click replace fifo lifo" })),
    appLook() ? group("The small player",
      row("Play when it's brought back", "Swipe the player down to close it, and up from the bar at the bottom to bring it back. It comes back paused.",
        toggle(bringBackPlays(), setBringBackPlays), { keys: "swipe up down close bring back resume pill mini player paused" })) : null,
    canKeep ? group("This iPhone",
      row("Downloads", "The next songs are saved while you listen, and any song, album or playlist can be downloaded from its menu.",
        h("button", { class: "btn small", type: "button", onclick: openPhoneSongs }, "Open"), { keys: "offline download cache saved kept storage iphone app" }),
      row("Volume levelling", perfect ? "Off while Bit-perfect is on." : "Every song about as loud as the next, for files with ReplayGain tags.",
        levelSwitch, { keys: "replaygain volume loudness normalise normalize even iphone" })) : null,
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
    h("h3", { class: "set-group" }, "Mixes"),
    h("div", { class: "set-card", id: "set-mixes", "data-keys": "mixes mix playlists automatic morning afternoon evening night rediscover on repeat essentials new gems genre artist covers discovery daily weekly monthly yearly make a mix custom own length songs hours" }));
  return Promise.all([fill("#set-mixes", mixSettings),
    isPerson() ? null : fill("#set-playlist-files", playlistFileSettings), // the owner's playlists, as files
    fill("#set-smart", smartSettings), // everyone's own, and the library's .nsp files
    fill("#set-favsync", favsyncSettings), // everyone's own account there
    fill("#set-navidrome", navidromeSettings)]); // everyone's own, from Navidrome
}

/** Two made-up songs wearing their marks as you've set them: what a choice does, seen where you make it. */
function sampleSongs() {
  const song = (title, time, quality, { popular = false, hearted = false } = {}) => {
    const marks = [["badge", qualityBadge(quality)],
      ["heart", h("span", { class: "heart-btn in-row", "aria-pressed": String(hearted) }, icon("heart"))],
      ["star", popular ? h("span", { class: "pop-star" }, icon("star")) : h("span", {})]];
    const at = (place) => marks.filter(([kind]) => markPlace(kind) === place);
    const right = at("right").filter(([kind]) => kind !== "badge" || shows("quality") || shows("surround"));
    return h("div", { class: "sample-row" },
      h("span", { class: "sample-title" }, h("span", { class: "sample-name" }, title), at("title").map(([, el]) => el)),
      h("span", { class: "row-marks" }, right.map(([kind, el]) => h("span", { class: `mark-slot mark-${kind}` }, el))),
      h("span", { class: "sample-time" }, time));
  };
  return [song("First song", "3:42", { tier: "hires", label: "Hi-Res", detail: "" }, { popular: true, hearted: true }),
    song("Second song", "4:05", { tier: "lossless", label: "Lossless", detail: "", sound: "Dolby Atmos" })];
}

const LOOK_CARDS = [["player", "Player", "play", "Just the music, no file details."],
  ["manager", "Library manager", "folder", "Files first, with more columns."],
  ["everything", "Everything", "eye", "How Codetta comes, with all of it showing."]];

/** The three looks. One tap sets every switch below; what you had is an Undo away. */
function lookCards(redraw) {
  const now = lookNow();
  return h("div", { class: "look-cards", role: "group", "aria-label": "Looks", "data-keys": "look preset player library manager everything simple reset default customise customize" },
    LOOK_CARDS.map(([id, name, ico, sub]) => h("button", { class: "look-card", type: "button", "aria-pressed": String(now === id), onclick: () => {
      if (lookNow() === id) return;
      const back = setLook(id);
      redraw();
      toast(tr("Now showing: {look}", { look: tr(name) }), "success", { label: "Undo", run: () => { back(); redraw(); } });
    } }, h("span", { class: "look-ico" }, icon(ico)), h("span", { class: "look-text" }, h("b", {}, name), h("span", {}, sub)),
    now === id ? icon("check") : null)));
}

/** Home's parts: each with its switch, and a grip to move it (drag, or the arrow keys). */
function homeParts(after) {
  const box = h("div", { class: "part-rows" });
  const order = () => [...box.children].map((r) => r.dataset.id);
  const keep = () => { setHomeOrder(order()); after(); };
  for (const id of homeOrder()) {
    const name = HOME_PARTS.find(([x]) => x === id)[1];
    const grip = h("button", { class: "part-grip", type: "button", "aria-label": tr("Move {name}", { name: tr(name) }), title: "Drag to move it (or use the arrow keys)" }, icon("grip"));
    const line = h("div", { class: "part-row", dataset: { id } }, grip,
      row(name, "", toggle(shows(`home:${id}`), (on) => { setShows(`home:${id}`, on); after(); }), { keys: "home section part shelf show hide order arrange move" }));
    grip.addEventListener("click", (e) => e.preventDefault());
    grip.addEventListener("keydown", (e) => {
      const to = e.key === "ArrowUp" ? line.previousElementSibling : e.key === "ArrowDown" ? line.nextElementSibling : null;
      if (!to) return;
      e.preventDefault();
      if (e.key === "ArrowUp") to.before(line); else to.after(line);
      grip.focus();
      keep();
    });
    grip.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      grip.setPointerCapture(e.pointerId);
      const was = order().join();
      let from = e.clientY;
      line.classList.add("dragging");
      const move = (ev) => {
        const next = line.nextElementSibling, prev = line.previousElementSibling, high = line.offsetHeight;
        let by = ev.clientY - from;
        // Past half of a neighbour: they change places, and the row stays under the finger.
        if (by > high / 2 && next) { next.after(line); from += next.offsetHeight; by = ev.clientY - from; }
        else if (by < -high / 2 && prev) { prev.before(line); from -= prev.offsetHeight; by = ev.clientY - from; }
        line.style.transform = `translateY(${by}px)`;
      };
      const drop = () => {
        for (const [ev, fn] of [["pointermove", move], ["pointerup", drop], ["pointercancel", drop]]) document.removeEventListener(ev, fn);
        line.classList.remove("dragging");
        line.style.transform = "";
        if (order().join() !== was) keep();
      };
      for (const [ev, fn] of [["pointermove", move], ["pointerup", drop], ["pointercancel", drop]]) document.addEventListener(ev, fn);
    });
    box.append(line);
  }
  return box;
}

let foldsOpen = new Set(); // which parts of What you see are unfolded, while Settings is open

/** Settings → What you see: three looks to start from, then every part, badge, star and name with its own switch. */
function drawShown() {
  const owner = !isPerson();
  const sample = h("div", { class: "sample-songs", inert: true, "aria-hidden": "true" });
  const looks = h("div", {});
  const counts = [];
  const again = () => {
    setKids(sample, sampleSongs());
    where.hidden = !shows("quality") && !shows("surround");
    setKids(looks, lookCards(drawShown));
    for (const tell of counts) tell();
  };
  const sw = (what, title, sub, keys = "") => row(title, sub, toggle(shows(what), (on) => { setShows(what, on); again(); }), { keys: `show hide ${keys}` });
  const place = (kind, title, sub, keys) => row(title, sub,
    pickOne(title, MARK_PLACES, markPlace(kind), (v) => { setMarkPlace(kind, v); again(); }), { keys: `show hide off song row position right column title align ${keys}` });
  /** A part of the page, folded: its name, and how many things in it are hidden. ``off()`` counts them (none: the tags, which say how many are on). */
  const fold = (id, title, off, ...rows) => {
    const says = h("span", { class: "switch-sub" });
    counts.push(() => {
      if (!off) { says.textContent = shows("tags") ? tr("{n} of {total} on", { n: ALBUM_TAGS.filter(([t]) => shows(`tag:${t}`)).length, total: ALBUM_TAGS.length }) : tr("Off"); return; } // most of these are extras
      const n = off(); says.textContent = n ? tr("{n} hidden", { n }) : tr("All showing");
    });
    return h("details", { class: "set-card see-fold", id: `set-shown-${id}`, open: foldsOpen.has(id),
      ontoggle: (e) => { if (e.currentTarget.open) foldsOpen.add(id); else foldsOpen.delete(id); } },
    h("summary", {}, h("span", { class: "switch-text" }, h("span", { class: "switch-title" }, title), says), icon("chevron")), rows);
  };
  const hidden = (...what) => () => what.filter((w) => !shows(w)).length;
  const marksOff = () => ["badge", "heart", "star"].filter((k) => markPlace(k) === "off").length;
  const where = place("badge", "Badges", "In an album's song list.", "quality badge lossless hi-res atmos"); // no badges at all: nowhere to put them
  const sides = SIDE_PLACES.filter(([id]) => owner || !["inbox", "activity"].includes(id));
  const players = [["format", "Format and bitrate", "The line under the song's progress.", "flac kbps wifi"], ["lyrics", "Lyrics under the title", "The line being sung. The Lyrics button stays.", "lyric line"],
    ...appLook() ? [["pill", "Lyrics above the small player", "The line being sung, when the lyrics are timed.", "lyric line mini pill synced"]] : [],
    ["learn", "Learn more", "Who made the song, below the player.", "credits story arrow"], ["heart", "Heart", "", "favourite"], ["shuffle", "Shuffle button", "", "shuffle"], ["from", "Album name", "The line that says which album it's from.", "from album"],
    ["autoplay", "Autoplay button", "Autoplay itself keeps its setting in Listening.", "infinity"], ["sleep", "Sleep timer", "While one is running, it stays in sight.", "moon"]];
  const albums = [["facts", "Year, songs and length", "The line under the artist.", "date runtime duration"], ["heart", "Heart", "Beside the album's name.", "favourite"],
    ...appLook() ? [["shuffle", "Shuffle button", "", "shuffle"], ...canKeep ? [["download", "Download button", "", "download offline"]] : [], ...isListener() ? [] : [["edit", "Edit tags button", "", "edit pencil"], ["library", "Show in Library button", "Under the songs. It's in the ⋯ menu too.", "library folder files"]]]
      : [["edit", "Show in Library button", "", "library folder"]],
    ["numbers", "Track numbers", "", "number"], ["times", "Song lengths", "", "time duration"], ["bio", "About the album", "The text under the songs.", "bio about wikipedia"]];
  const listener = isListener(); // the looks weigh files against music, and the last part is all about files
  setKids($("#set-shown"),
    listener ? null : looks,
    h("p", { class: "hint set-lead" }, listener ? "Show only what you want. It's the same on all your devices."
      : "Start from a look, then change anything below. It's the same on all your devices."),
    fold("home", "Home", hidden(...appLook() ? ["home:hero"] : [], ...HOME_PARTS.map(([id]) => `home:${id}`)),
      appLook() ? sw("home:hero", "Big mix at the top", "The mix for this time of day. Hidden, it's with the other mixes.", "home hero mix large top") : null,
      owner ? row("Library health and Auto-match", "On Home while something needs you or is running. Once it's clear, it's back in the Library.",
        toggle(tasksAtHome(), (on) => { setTasksAtHome(on); again(); }), { keys: "home health match care card move library tasks" }) : null, homeParts(again)),
    fold("side", "Sidebar", hidden(...sides.map(([id]) => `side:${id}`)),
      sides.map(([id, name]) => sw(`side:${id}`, name, id === "inbox" ? "On a phone, from the bar at the bottom too." : "", "sidebar place menu navigation"))),
    fold("player", "Player", hidden(...players.map(([id]) => `player:${id}`)), players.map(([id, name, sub, keys]) => sw(`player:${id}`, name, sub, `player button ${keys}`))),
    fold("songs", "Songs in Home", () => hidden("quality", "surround")() + marksOff(),
      sample,
      sw("quality", "Audio quality badges", "Hi-Res, Lossless or the bitrate, on album pages.", "audio quality hi-res hires lossless bitrate flac mp3 format"),
      sw("surround", "Dolby Atmos and surround", "On music that has it: Atmos, 5.1 or 7.1.", "dolby atmos spatial audio surround 5.1 7.1 badge"),
      where,
      place("heart", "Hearts", "When off, you can still favourite from a song's menu.", "heart favourite"),
      place("star", "Popular stars", "On an album's most played songs.", "popular star")),
    fold("albums", "Album pages in Home", hidden("ratings", ...albums.map(([id]) => `album:${id}`)),
      appLook() ? row("Cover", deskLook() ? "Big, in the middle, or small beside the title with the songs under it." : "Big, or in the middle with round corners.",
        pickOne("Cover", deskLook() ? ALBUM_COVERS : ALBUM_COVERS.slice(0, 2), !deskLook() && albumCover() === "beside" ? "center" : albumCover(), (v) => { setAlbumCover(v); again(); }), { keys: "album page cover art style layout classic standard streaming beside center rounded edge" }) : null,
      sw("ratings", "Your star ratings", appLook() ? "In the ⋯ menu of an album or a song. Hidden, they're still kept." : "In song menus too. Hidden, they're still kept.", "rate rating stars five"),
      albums.map(([id, name, sub, keys]) => sw(`album:${id}`, name, sub, `album page ${keys}`)),
      h("div", { id: "set-share-ratings", "data-keys": "share album ratings stars household family people average" })),
    fold("tags", "Tags on album pages", null,
      sw("tags", "Show the row of tags", "Under an album's name, in Home and the Library. An album only shows the tags it has.", "tags chips row carousel"),
      ALBUM_TAGS.map(([id, name]) => sw(`tag:${id}`, name, "", `tags chips album ${id}`))),
    listener ? null : fold("library", "Library and song lists", hidden("filenames", "formats", ...owner ? ["library:health", "library:match"] : []),
      owner ? sw("library:health", "Library health", "The card at the top of the Library.", "health check card") : null,
      owner ? sw("library:match", "Auto-match", "Its card, while it's on. It goes on working.", "care card") : null,
      sw("filenames", "File names", "Under each song's title.", "file name path"),
      sw("formats", "Format column", "On a computer, when a list has both FLAC and MP3.", "formats flac mp3 column"),
      EXTRA_COLS.map(([id, name]) => sw(`column:${id}`, tr("{name} column", { name: tr(name) }), id === "changed" ? "When the file last changed." : "", "columns extra computer list")),
      h("p", { class: "hint" }, "Columns need the room of a computer's screen.")));
  again();
  return fill("#set-share-ratings", shareRatings);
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
    row("Library health", "When it finds something new worth fixing.",
      pick("health"), { keys: "notifications library health issues fix covers duplicates damaged alert" }),
    row("Auto-match", "When a run is done, and which albums need you.",
      pick("tidy"), { keys: "notifications auto-match tidy up albums review alert" }),
    row("Finished jobs", "Lyrics, credits and history imports: what came of them.",
      pick("done"), { keys: "notifications finished done jobs lyrics credits import alert" }),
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
      snowOn() ? h("button", { class: "link-btn", type: "button", title: "Snow on the player", onclick: () => { setBank(!bankOn()); redraw(); } }, bankOn() ? "Shovel the player" : "Let it settle") : null,
      h("button", { class: "link-btn", type: "button", onclick: () => { setFestive(false); redraw(); toast("Packed away until next year"); } }, "Put it away")));
}

const DRAW = {
  general: drawGeneral,
  notifications: () => Promise.all([fill("#set-notifications", notificationSettings), fill("#set-push", pushSettings)]),
  library: drawLibrary,
  inbox: () => fill("#set-inbox", inboxSettings),
  shown: drawShown,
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
  // On a phone the results sit under the search box: a setting opened from them slides over, and Back finds them again.
  if (!isPhone() || !$("#set-search").value.trim()) hideResults();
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
  if (!isPhone()) $("#set-search").value = "";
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
    foldsOpen = new Set();
    set.current = null;
    set.depth = 0;
    $("#set-search").value = "";
    $("#set-clear").hidden = true;
    hideResults();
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

function hideResults() {
  $("#set-results").hidden = true;
  setKids($("#set-results"));
  dialog().classList.remove("searching");
}

const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const wordsOf = (text) => plain(text).split(/[^\p{L}\p{N}]+/u).filter(Boolean);

/** Whether two words are one slip apart: a letter wrong, missing, extra, or two swapped. */
function nearly(a, b) {
  if (Math.abs(a.length - b.length) > 1) return false;
  let i = 0;
  while (i < a.length && a[i] === b[i]) i++;
  const rest = (x, y) => a.slice(i + x) === b.slice(i + y);
  return rest(1, 1) || rest(1, 0) || rest(0, 1) || (a[i] === b[i + 1] && a[i + 1] === b[i] && rest(2, 2));
}

/** How well a setting fits what was typed: 0 not at all, 3 in its name, 2 in the words people use for it,
 *  1 only somewhere in its text. Every word has to fit, at the start of a word ("art" isn't in "start"). */
function fits(typed, name, keys, text, loose) {
  const at = (w, words) => words.some((x) => x.startsWith(w) || (loose && w.length > 3 && (nearly(w, x) || nearly(w, x.slice(0, w.length)))));
  let score = 3;
  for (const w of typed) {
    const s = at(w, name) ? 3 : at(w, keys) ? 2 : at(w, text) ? 1 : 0;
    if (!s) return 0;
    score = Math.min(score, s);
  }
  return score + (score === 3 && name[0]?.startsWith(typed[0]) ? 1 : 0); // its name starts with it: first of all
}

/** The name with the letters that were typed marked. */
function marked(name, typed) {
  const out = [];
  for (const part of name.split(/([^\p{L}\p{N}]+)/u)) {
    const w = typed.filter((x) => plain(part).startsWith(x)).sort((a, b) => b.length - a.length)[0];
    if (w && plain(part).length === part.length) out.push(h("mark", {}, part.slice(0, w.length)), part.slice(w.length));
    else out.push(part);
  }
  return out;
}

let searching = 0;
async function search(q) {
  const typed = wordsOf(q), mine = ++searching;
  const results = $("#set-results");
  const d = dialog();
  if (!typed.length) {
    hideResults();
    if (!isPhone()) showSection(set.current || "general");
    return;
  }
  await Promise.all(SECTIONS.map((s) => draw(s.id)));
  if (mine !== searching) return; // more was typed meanwhile
  const titleOf = (el) => {
    const head = el.dataset.keys && el.previousElementSibling?.matches("h3.set-group") ? el.previousElementSibling : null;
    if (head) return head.textContent;
    const own = el.querySelector(".switch-title, .field-label, .conn-name");
    if (own) return own.textContent.replace(tr("This browser"), "").trim();
    let prev = el.previousElementSibling;
    while (prev && !prev.matches("h3.set-group")) prev = prev.previousElementSibling;
    return prev?.textContent || tr(sectionOf(el.closest(".set-section").dataset.section).title);
  };
  const ids = new Set(SECTIONS.map((x) => x.id));
  const all = [...d.querySelectorAll(".set-section")].filter((x) => ids.has(x.dataset.section)).flatMap((sec) =>
    [...sec.querySelectorAll("[data-keys], .switch-row, .conn-row, label.field")]
      .filter((el) => !el.closest("[hidden]:not(.set-section)") && el.textContent.trim())
      .map((el) => { const name = titleOf(el); return { section: sec.dataset.section, el, name, words: [wordsOf(name), wordsOf(el.dataset.keys || ""), wordsOf(el.textContent)] }; }));
  const find = (loose) => {
    const hit = all.map((x) => ({ ...x, score: fits(typed, ...x.words, loose) })).filter((x) => x.score);
    return hit.filter((x) => !hit.some((o) => o !== x && x.el.contains(o.el) && o.score >= x.score)) // the most specific match only
      .sort((a, b) => b.score - a.score); // equals stay in the order of the pages
  };
  let found = find(false);
  if (!found.length) found = find(true); // a slip of the finger
  if (found.some((x) => x.score > 1)) found = found.filter((x) => x.score > 1); // named that way: not every text that mentions it
  // A whole page of settings by its name comes first ("listen": Listening).
  const pages = SECTIONS.map((x) => ({ page: true, section: x.id, name: tr(x.title), sub: tr(x.sub || "") })).filter((x) => fits(typed, wordsOf(x.name), [], [], false));
  found = [...pages, ...found];
  // On a phone they take the place of the sections, right under the box you're typing in.
  const phone = isPhone(), host = phone ? $(".set-nav") : $("#set-body");
  if (results.parentElement !== host) host[phone ? "append" : "prepend"](results);
  if (!phone) {
    for (const sec of d.querySelectorAll(".set-section")) sec.hidden = true;
    $("#set-title").textContent = tr("Search");
  }
  d.classList.add("searching");
  results.hidden = false;
  results.scrollTop = 0;
  setKids(results, found.length ? h("div", { class: "set-card" }, found.slice(0, 30).map((f) => h("button", {
    type: "button", class: "set-result", onclick: () => go(f.section, f.el || null) },
  h("span", { class: "switch-text" }, h("span", { class: "switch-title" }, marked(f.name, typed)),
    h("span", { class: "switch-sub" }, f.page ? f.sub : tr((SECTIONS.find((x) => x.id === f.section) || sectionOf(f.section)).title))), icon("chevron"))))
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
  const box = $("#set-search"), clear = $("#set-clear");
  let timer = null;
  box.addEventListener("focus", () => SECTIONS.forEach((s) => draw(s.id))); // ready before the first letter
  box.addEventListener("input", () => { clear.hidden = !box.value; clearTimeout(timer); timer = setTimeout(() => search(box.value.trim()), 80); });
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && isPhone()) box.blur(); // puts the keyboard away
    if (e.key === "Escape" && box.value) { e.preventDefault(); e.stopPropagation(); clear.click(); }
  });
  clear.addEventListener("click", () => { box.value = ""; clear.hidden = true; clearTimeout(timer); search(""); box.focus(); });
  // Scrolling the results puts the keyboard away, and until then the list ends above it.
  $("#set-results").addEventListener("touchmove", () => { if (document.activeElement === box) box.blur(); }, { passive: true });
  const vv = window.visualViewport;
  vv?.addEventListener("resize", () => { if (d.open) d.style.setProperty("--keyboard", `${Math.max(0, Math.round(window.innerHeight - vv.height))}px`); });
  $("#open-settings").addEventListener("click", () => openSettings());
  $("#cc-update").addEventListener("click", () => openSettings("about"));
}
