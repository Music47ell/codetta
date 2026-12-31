// The player: a quick listen, the now-playing pill and the full player.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, closeDialog, h, icon, onSwipe, ownShape, openDialog, playOut, reducedMotion, replay, setKids } from "./dom.js";
import { api } from "./api.js";
import { THUMB, els, first, fmtDuration, plural, state, toast, modeToast, isListener } from "./state.js";
import { YOURS, discInfo, navigate, visibleTracks } from "./browse.js";
import { artUrlFor, openEditor } from "./editor.js";
import { aimAtArtist, artistButton, artistName } from "./artists.js";
import { heartButton, markSongs, songHearted } from "./hearts.js";
import { NativeAudio, inIphoneApp, phonePlays, phoneStatus } from "./nativeaudio.js";
import { forPhone, levelling, sourceIcon } from "./onphone.js";
import { lineAt, lyricsFound, lyricsSave, parseLrc, wordAt } from "./lyrics.js";
import { coverColour, coverTone } from "./theme.js";
import { coverPalette, luminanceOf, onPlayerBgChange, playerBgChoice } from "./albumbg.js";

// Gradient and Fluid: how bright the cover's colours may be behind the player's white text (6:1 or
// better), and how dark before they're lifted to show as colour at all.
const PS_MAX_L = 0.1, PS_MIN_L = 0.03;
import { openCoverView } from "./coverview.js";
import { animate } from "./motion.js";
import { favouritesChanged, newPlaylist, openAddTo } from "./yours.js";
import { openPlayingMenu } from "./files.js";
import { setupHoldDrag } from "./holddrag.js";
import { setupQueueSwipes } from "./swiperows.js";
import { openToolsMenu } from "./tools.js";
import { glide, setupSongCards, showSongCards } from "./songcards.js";
import { t as tr } from "./i18n.js";
import { showPill } from "./multiselect.js";
import { openTapTime } from "./taptime.js";
import { pillLyric } from "./pilllyric.js";
import { easeIn, feels, glideViews, swapIcon } from "./glide.js";
import { shows } from "./shown.js";

/** Is Autoplay on (in this browser)? */
export const autoplayOn = () => player.autoplay;

// ---- Player: a quick listen, straight from the file -------------------------------------------
//
// One shared <audio>, streaming /api/stream (the server sends the file as-is
// and supports seeking). Formats the browser can't decode get no button.

const STREAM_TYPES = {
  flac: "audio/flac", mp3: "audio/mpeg", mp2: "audio/mpeg", m4a: "audio/mp4", wav: "audio/wav", aiff: "audio/aiff",
  ogg: 'audio/ogg; codecs="vorbis"', opus: 'audio/ogg; codecs="opus"', oggflac: 'audio/ogg; codecs="flac"',
};
const playable = new Map();
const BIT_PERFECT_KEY = "codetta-bit-perfect";
/** Play each song as it is in the file: no converting, no volume changes from the page (Settings → Listening). */
export const bitPerfect = () => { try { return localStorage.getItem(BIT_PERFECT_KEY) === "1"; } catch { return false; } };
const isDolby = (codec) => /^(ec-3|ac-3|ac-4)$/.test(codec || "");
/** Why a song won't play here, said once. */
const cantPlay = (t) => toast(isDolby(t.codec) ? "This browser can't play Dolby files. Safari and iPhones can."
  : bitPerfect() && converted(t) ? "Bit-perfect is on, so this song won't be converted. Turn it off in Settings → Listening to play it."
  : "This browser can't play that file.");
/** Can this browser play the song? Dolby files (Atmos among them) are .m4a too, but few browsers read them. */
const playsAsIs = ({ format, codec }) => {
  const key = isDolby(codec) || codec === "alac" ? codec : format;
  if (!playable.has(key)) {
    const type = key === format ? STREAM_TYPES[format] : `audio/mp4; codecs="${codec}"`;
    playable.set(key, !!type && document.createElement("audio").canPlayType(type) !== "");
  }
  return playable.get(key);
};
/** What the server can turn into FLAC for a browser that can't play it (core/playable.py). */
const CONVERTS = new Set(["dsf", "dff", "wma", "wavpack", "tta", "ape", "mpc", "mp2", "aiff", "ogg", "opus", "oggflac"]);
const NAMED = { wv: "wavpack", aif: "aiff", aifc: "aiff", oga: "ogg", "mp+": "mpc", m4b: "m4a" };
function converted(t) {
  if (!state.status?.converts) return false;
  const ext = t.path?.split(".").at(-1).toLowerCase(); // a song known only by its path
  const song = t.format ? t : { ...t, format: NAMED[ext] || ext };
  return !playsAsIs(song) && (song.codec === "alac" || (CONVERTS.has(song.format) && !/lossless|voice/i.test(song.codec || "")));
}
export const canPlay = (t) => playsAsIs(t) || (!bitPerfect() && converted(t));

export const player = {
  handoff: null, // the device a waiting song was picked up from (the resume pill shows), or null
  audio: null, spare: null, resumeAt: 0, wantPlay: null, reloading: 0, path: null, folder: null, folderName: "", track: null, seeking: false, restored: false,
  queue: [], order: [], pos: -1, // what plays (folder order), the play order (shuffled or not), where we are in it
  shuffle: (() => { try { return localStorage.getItem("codetta-shuffle") === "1"; } catch { return false; } })(),
  // Smart shuffle: your list in random order with songs that fit woven in (picked the way Autoplay picks).
  // A preference: it applies whenever shuffle is on.
  smart: (() => { try { return localStorage.getItem("codetta-smart-shuffle") === "1"; } catch { return false; } })(),
  smartGen: 0, // bumped whenever the queue is rebuilt or smart shuffle goes off: late answers are dropped
  // Autoplay: when the queue runs out, similar songs from the library keep playing (on unless switched off).
  autoplay: (() => { try { return localStorage.getItem("codetta-autoplay") !== "0"; } catch { return true; } })(),
  played: [], // paths played this visit, oldest first: Autoplay's seeds, and what it won't repeat
  extending: null, // the Autoplay request on its way
  autoplayGen: 0, // bumped when Autoplay is switched off: an answer for an older generation is dropped
  reported: null, // the path whose play was already counted (once per start)
  because: "", source: "", // what the latest Autoplay songs are like, and who picked them
};
const shuffled = (list) => { const a = [...list]; for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };

/** The folder a song is in ("" for the top of the library; null when there's no song). */
const trackFolder = (t) => (t?.path ? t.path.split("/").slice(0, -1).join("/") : null);

/** Play ``t`` with the rest of what's on screen queued after it (shuffled, if shuffle is on). */
function buildQueue(t, from = null, page = null) {
  const list = (from || visibleTracks()).filter((x) => !x.error && canPlay(x));
  // By where the file is, not by being the very same object: a page redrawn since holds fresh copies
  // of its songs, and the one tapped must still find its place among them (or it would play alone).
  const at = list.findIndex((x) => x === t || x.path === t.path);
  player.queue = at >= 0 ? list : [t];
  const start = Math.max(0, at);
  const rest = player.queue.map((_, i) => i).filter((i) => i !== start);
  player.order = player.shuffle ? [start, ...shuffled(rest)] : player.queue.map((_, i) => i);
  player.pos = player.shuffle ? 0 : start;
  player.folder = page ? page.path : state.path;
  player.folderName = page ? page.name : state.folder?.name || "";
  if (list.length > 1) document.dispatchEvent(new CustomEvent("codetta:list-played", { detail: player.folder })); // sidemenu.js counts it
}

function playPos(pos) {
  if (pos < 0 || pos >= player.order.length) return;
  if (bitPerfect()) { // songs that would be converted are skipped, never converted
    const backward = player.pos >= 0 && pos < player.pos;
    const step = backward ? -1 : 1;
    let skipped = null;
    while (pos >= 0 && pos < player.order.length && !canPlay(player.queue[player.order[pos]])) {
      skipped ||= player.queue[player.order[pos]];
      pos += step;
    }
    if (skipped) cantPlay(skipped);
    if (pos < 0 || pos >= player.order.length) { if (!backward) stopPlayer(); return; }
  }
  player.pos = pos;
  startTrack(player.queue[player.order[pos]]);
}

async function playNext() {
  if (player.pos + 1 < player.order.length) { playPos(player.pos + 1); return; }
  if (player.autoplay && await extendQueue()) { playPos(player.pos + 1); return; }
  stopPlayer(); // the end of the queue
}

const canGoOn = () => player.pos + 1 < player.order.length || (player.autoplay && !!player.track);

/** Autoplay: add similar songs from the library to the end of the queue. True if any came. */
function extendQueue() {
  if (player.extending) return player.extending;
  const queued = new Set(player.queue.map((x) => x.path));
  const body = { seeds: player.played.slice(-3), avoid: [...new Set([...player.played, ...queued])].slice(-2000), n: 10, mode: autoplayMode() };
  const gen = player.autoplayGen;
  player.extending = api("POST", "/api/autoplay/next", body).then((d) => {
    if (gen !== player.autoplayGen || !player.autoplay) return false; // switched off while it was on its way
    const fresh = (d.tracks || []).filter((x) => !x.error && canPlay(x) && !queued.has(x.path));
    for (const x of fresh) {
      x.auto = true;
      player.queue.push(x);
      player.order.push(player.queue.length - 1);
    }
    if (fresh.length) { player.because = d.because || ""; player.source = d.source_name || ""; player.picked = d.mode || "mix"; }
    return fresh.length > 0;
  }).catch(() => false).finally(() => {
    player.extending = null;
    phoneQueue();
    renderPlayerSheet();
    npRender(!!(player.audio && !player.audio.paused));
  });
  return player.extending;
}

// ---- How Autoplay (and smart shuffle) picks songs ---------------------------------------------------
// "mix" is Codetta's own blend; the others go by one thing only (server: core/autoplay.py MODES).
// AudioMuse is only offered while it's connected. Remembered in this browser.
export const NEXT_MODES = { standard: "Standard", smart: "Smart" };
export function nextUpMode() {
  try { return localStorage.getItem("codetta-next-up") === "smart" ? "smart" : "standard"; } catch { return "standard"; }
}
export function setNextUpMode(mode) {
  const m = mode === "smart" ? "smart" : "standard";
  if (m === nextUpMode()) return;
  try { localStorage.setItem("codetta-next-up", m); } catch { /* private mode */ }
}

export const AUTOPLAY_MODES = { mix: "Codetta Mix", audiomuse: "AudioMuse", artist: "Same artist", genre: "Same genre" };
export const AUTOPLAY_MODE_NOTES = {
  mix: "Artist, everyone featured, similar artists, era and genre together.",
  audiomuse: "Only what your AudioMuse-AI server says sounds alike.",
  artist: "More by the artist playing, and songs they feature on.",
  genre: "Songs in the same genre, the nearest in years first.",
};
export const autoplayModes = () => (state.status?.autoplay_modes || ["mix", "artist", "genre"]).filter((m) => AUTOPLAY_MODES[m]);
export function autoplayMode() {
  let m = "mix";
  try { m = localStorage.getItem("codetta-autoplay-mode") || "mix"; } catch { /* private mode */ }
  return autoplayModes().includes(m) ? m : "mix";
}
export function setAutoplayMode(m) {
  if (!AUTOPLAY_MODES[m] || m === autoplayMode()) return;
  try { localStorage.setItem("codetta-autoplay-mode", m); } catch { /* private mode: until the page closes */ }
  // What Autoplay had lined up was picked the old way: let it go, and pick again.
  player.autoplayGen += 1;
  player.extending = null;
  player.order = player.order.filter((qi, k) => k <= player.pos || !player.queue[qi].auto);
  if (player.autoplay && player.track && player.pos + 1 >= player.order.length) extendQueue();
  queueChanged();
}

/** Smart shuffle: ask for songs that fit what's queued and put one in after every three of yours.
 *  They're marked in Up next and can be removed like any other. */
async function weaveIn() {
  const gen = ++player.smartGen;
  if (!player.track) return;
  const mine = waiting().filter((qi) => !player.queue[qi].auto && !player.queue[qi].added);
  const want = Math.min(30, Math.floor(mine.length / 3));
  if (!want) return;
  const queued = new Set(player.queue.map((x) => x.path));
  const pool = [player.track, ...mine.map((qi) => player.queue[qi])];
  const got = [];
  for (let round = 0; round < 3 && got.length < want; round++) {
    // Each batch goes on two songs from the list, so what's added follows the whole list and not one song.
    const seeds = [pool[Math.floor(Math.random() * pool.length)].path, pool[Math.floor(Math.random() * pool.length)].path];
    let d;
    try {
      d = await api("POST", "/api/autoplay/next", { seeds, n: Math.min(10, want - got.length), mode: autoplayMode(),
        avoid: [...new Set([...player.played, ...queued, ...got.map((x) => x.path)])].slice(-2000) });
    } catch { break; } // no answer: plain shuffle it is
    const fresh = (d.tracks || []).filter((x) => !x.error && canPlay(x) && !queued.has(x.path) && !got.some((y) => y.path === x.path));
    if (!fresh.length) break;
    got.push(...fresh);
  }
  if (gen !== player.smartGen || !player.shuffle || !player.smart || !got.length) return; // changed your mind meanwhile
  const out = [];
  let count = 0;
  for (const qi of waiting()) {
    out.push(qi);
    if (player.queue[qi].auto || player.queue[qi].added) continue;
    count += 1;
    if (count % 3 === 0 && got.length) {
      const x = got.shift();
      x.added = true;
      player.queue.push(x);
      out.push(player.queue.length - 1);
    }
  }
  player.order = [...player.order.slice(0, player.pos + 1), ...out];
  queueChanged();
}

/** Take out what smart shuffle added and hasn't played yet. */
function unweave() {
  player.smartGen += 1;
  player.order = player.order.filter((qi, k) => k <= player.pos || !player.queue[qi].added);
}

export function setAutoplay(on) {
  player.autoplay = on;
  try { localStorage.setItem("codetta-autoplay", on ? "1" : "0"); } catch { /* private mode */ }
  if (!on) { // drop the Autoplay songs that haven't played yet (and any still on their way)
    player.autoplayGen += 1;
    const keep = player.order.filter((qi, k) => k <= player.pos || !player.queue[qi].auto);
    player.order = keep;
  } else if (player.track && player.pos + 1 >= player.order.length) {
    extendQueue();
  }
  phoneQueue();
  renderPlayerSheet();
  npRender(!!(player.audio && !player.audio.paused));
  if (on) modeToast("autoplay", "Autoplay enabled:", "similar songs come next");
  else modeToast("autoplay", "Autoplay off:", "stops when the queue ends");
}

function playPrev() {
  const a = player.audio;
  if (a && a.currentTime > 3) { a.currentTime = 0; return; } // like every player: first back to the start
  if (player.pos > 0) playPos(player.pos - 1);
  else if (a) a.currentTime = 0;
}

/** The shuffle button goes round: off, shuffle, smart shuffle, off. */
function nextShuffle() {
  if (!player.shuffle) setShuffle(true, false);
  else if (!player.smart) setShuffle(true, true);
  else setShuffle(false, false);
}

function setShuffle(on, smart = player.smart) {
  const was = player.shuffle && player.smart;
  player.shuffle = on;
  if (on) player.smart = smart; // off keeps the preference for the next Shuffle button
  try {
    localStorage.setItem("codetta-shuffle", on ? "1" : "0");
    if (on) localStorage.setItem("codetta-smart-shuffle", smart ? "1" : "0");
  } catch { /* private mode */ }
  if (was) unweave();
  if (player.pos >= 0) {
    // Only what's still queued: songs removed from Up next (or Autoplay's, once it's off) stay gone.
    const current = player.order[player.pos];
    const rest = player.order.filter((i) => i !== current);
    player.order = on ? [current, ...shuffled(rest)] : [...player.order].sort((x, y) => x - y);
    player.pos = player.order.indexOf(current);
  }
  if (on && player.smart) {
    modeToast("spark", "Smart shuffle enabled:", "adds songs that fit");
    weaveIn();
  } else if (on) modeToast("shuffle", "Shuffle enabled:", "songs in random order");
  else modeToast("queue", "Normal enabled:", "songs play in order");
  phoneQueue();
  renderPlayerSheet();
  npRender(!!(player.audio && !player.audio.paused));
}

// Up next, by hand. A waiting song is named by ``qi``, its place in player.queue: that stays the same
// while the list is reordered and as songs finish, so a menu opened a moment ago still means the same song.
const waiting = () => player.order.slice(player.pos + 1);
const queueChanged = () => { phoneQueue(); renderPlayerSheet(); npRender(!!(player.audio && !player.audio.paused)); saveQueue(); };

export const queueSong = (qi) => (waiting().includes(qi) ? player.queue[qi] : null);
export const playingSong = () => player.track;
export const queueSelecting = () => !!qs.picked;

/** Skip ahead to a waiting song. */
export function queueJump(qi) {
  const pos = player.order.indexOf(qi, player.pos + 1);
  if (pos > player.pos) playPos(pos);
}

/** Where Play next puts songs: straight after the one playing (Standard), or after the songs
 *  already lined up with Play next, in the order they were chosen (Smart). */
function nextInsertIndex() {
  if (nextUpMode() !== "smart") return player.pos + 1;
  let k = player.pos + 1;
  while (k < player.order.length && player.queue[player.order[k]].nxt) k++;
  return k;
}

/** Bring waiting songs up so they play straight after this one (Standard), or after the songs
 *  already queued with Play next in the order they were chosen (Smart). */
export function queueToNext(qis) {
  const want = new Set(qis);
  const picked = waiting().filter((qi) => want.has(qi));
  if (!picked.length) return;
  const rest = waiting().filter((qi) => !want.has(qi));
  let at = 0;
  if (nextUpMode() === "smart") while (at < rest.length && player.queue[rest[at]].nxt) at++;
  for (const qi of picked) {
    player.queue[qi].auto = false; // chosen by you now, not by Autoplay
    player.queue[qi].nxt = true;
  }
  player.order = [...player.order.slice(0, player.pos + 1), ...rest.slice(0, at), ...picked, ...rest.slice(at)];
  queueChanged();
}

const dropped = { queue: null, batches: [], toast: null }; // what left Up next while its Undo still shows

/** Take waiting songs out of the queue, with an Undo. Several in a row share one. */
export function queueDrop(qis) {
  const gone = new Set(qis), { order } = player;
  const batch = order.flatMap((qi, k) => (k > player.pos && gone.has(qi) ? [{ qi, after: order[k - 1] }] : []));
  if (!batch.length) return;
  if (dropped.queue !== player.queue || !dropped.toast?.isConnected) dropped.batches = [];
  dropped.queue = player.queue;
  dropped.batches.push(batch);
  player.order = order.filter((qi, k) => k <= player.pos || !gone.has(qi));
  queueChanged();
  dropped.toast?.remove();
  const seek = ps.els?.seek.parentElement.getBoundingClientRect(); // the message sits just above it on a phone
  if (seek?.height) $("#player-dialog").style.setProperty("--above-seek", `${Math.round(window.innerHeight - seek.top + 4)}px`);
  const n = dropped.batches.flat().length, one = player.queue[batch[0].qi];
  dropped.toast = toast(n === 1 ? tr("Took “{name}” out", { name: first(one, "title") || one.name }) : `Took ${plural(n, "song")} out`, "success", { label: "Undo", run: queueUndrop });
}

/** Back where they were: each after the song it came after, or straight after the one playing if that has gone. */
function queueUndrop() {
  if (dropped.queue !== player.queue) return; // something else is playing since
  for (const batch of dropped.batches.reverse()) {
    for (const { qi, after } of batch) if (!waiting().includes(qi)) player.order.splice(Math.max(player.pos, player.order.indexOf(after)) + 1, 0, qi);
  }
  dropped.batches = [];
  queueChanged();
}

/** Move one waiting song to another place among them (both counted from the top of Up next). */
function queueMove(from, to) {
  const list = waiting();
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return;
  const [qi] = list.splice(from, 1);
  list.splice(to, 0, qi);
  // Dropped among your own songs (one of yours comes after it): it's yours now, and Autoplay leaves it be.
  if (player.queue[qi].auto && list.slice(to + 1).some((x) => !player.queue[x].auto)) player.queue[qi].auto = false;
  player.order = [...player.order.slice(0, player.pos + 1), ...list];
  queueChanged();
}

/** Two of them: the one you hear (``player.audio``) and a spare that loads the next song ahead and
 *  takes over as this one ends (see "No gap between songs" below). Each only speaks while it's the one playing. */
function makeAudio(phone = false) {
  const a = phone ? new NativeAudio(PHONE) : new Audio();
  a.preload = "none";
  const on = (ev, fn) => a.addEventListener(ev, (e) => { if (a === player.audio) fn(e); });
  on("play", () => { player.handoff = null; }); // it's starting: the resume pill gives way to the player (before it's drawn)
  for (const ev of ["play", "pause", "ended", "emptied"]) on(ev, syncPlayer);
  on("timeupdate", npProgress);
  on("timeupdate", reportPlay);
  on("timeupdate", gaplessTick);
  if (phone) on("timeupdate", phoneHeart);
  // Pick up where you left off: what's playing is saved as it changes, and now and then while it plays.
  for (const ev of ["play", "pause", "seeked"]) on(ev, () => { if (ev === "play") player.restored = false; saveQueue(); });
  on("timeupdate", () => { if (!a.paused && Date.now() - saved.at > 20000) saveQueue(true); });
  on("loadedmetadata", npProgress);
  on("playing", resumeSeek);
  // Coming back from a pause on an iPhone (see resumePlaying).
  on("pause", () => { pause.at = Date.now(); pause.slept = false; });
  on("playing", () => {
    const nudge = pause.nudge;
    pause.at = 0; pause.slept = false; pause.nudge = false;
    if (nudge && !player.resumeAt && !onPhone()) { try { a.currentTime = a.currentTime; } catch { /* plays on as it is */ } } // eslint-disable-line no-self-assign
  });
  // Only ever one of the two is heard: a spare that starts sounding outside a hand-over is stopped.
  a.addEventListener("playing", () => { if (a !== player.audio && gap.handing !== a) a.pause(); });
  on("ended", () => (sleep.endOfSong ? stopAtSongEnd() : playNext()));
  on("timeupdate", sleepTick); // the sleep timer keeps time while the page is asleep too
  on("error", songFailed);
  on("playing", () => { trouble.tries = 0; trouble.skipped = 0; trouble.at = 0; }); // it's sounding: whatever went wrong is over
  // Told to play but no sound coming (no error either: a dropped connection, a phone that let go of the
  // download): the watchdog notices and starts it again where it was.
  // (Data still arriving counts as alive: a slow connection is left to finish, not started over.)
  for (const ev of ["play", "playing", "timeupdate", "progress"]) on(ev, () => { stall.moved = Date.now(); stall.at = a.currentTime; });
  on("play", watchStall);
  // What you want: playing, or paused. A retry after a dropped connection or a stall plays again only if
  // you still want it playing (one that came due after you pressed pause started the song by itself).
  // A reload's own pause, as the song is swapped in again, isn't yours.
  on("play", () => { if (a === player.audio) player.wantPlay = true; });
  on("pause", () => { if (a === player.audio && Date.now() > player.reloading) player.wantPlay = false; });
  return a;
}

// ---- A song that says it's playing but makes no sound ---------------------------------------------------
// The browser sends no error when the download just stops (Wi-Fi to mobile data, a phone suspending the
// app, a busy connection): the player would sit at 0:00 with its pause button showing, for good. While
// it should be playing, the clock is watched; stuck for a while, the song is loaded again at its place
// (as after an error). Three tries, then it waits, paused, for a tap.
const stall = { timer: 0, moved: 0, at: 0, tries: 0, path: null };
const STALL_START_MS = 7000, STALL_MID_MS = 12000;
const STALL_CONVERT_MS = 60000; // the server is making a copy this browser can play
const STALL_PHONE_MS = 20000; // the phone's own player waits out a slow connection by itself: give it longer

function watchStall() {
  clearInterval(stall.timer);
  stall.timer = setInterval(() => {
    const a = player.audio, t = player.track;
    if (!a || !t || a.paused || a.ended || player.seeking || document.hidden && a.currentTime > 0) {
      if (!a || a.paused || a.ended) clearInterval(stall.timer);
      return;
    }
    if (stall.path !== t.path) { stall.path = t.path; stall.tries = 0; }
    if (onPhone() && window.codettaNative.version > 1) return; // the app gets a stuck song back by itself
    if (a.currentTime !== stall.at) { stall.at = a.currentTime; stall.moved = Date.now(); stall.tries = 0; return; }
    const limit = converted(t) && a.currentTime < 0.5 ? STALL_CONVERT_MS : onPhone() ? STALL_PHONE_MS : a.currentTime < 0.5 ? STALL_START_MS : STALL_MID_MS;
    if (Date.now() - stall.moved < limit) return;
    stall.moved = Date.now();
    if (stall.tries >= 3) {
      clearInterval(stall.timer);
      a.pause();
      toast("This song isn't coming through. Press play to try again.", "error");
      return;
    }
    stall.tries += 1;
    reloadAt(t, a.currentTime || player.resumeAt || 0);
  }, 1000);
}

function playerAudio() {
  if (player.audio) return player.audio;
  player.audio = makeAudio(inIphoneApp);
  player.spare = makeAudio();
  return player.audio;
}

// ---- The iPhone app's own player (nativeaudio.js) --------------------------------------------------------

/** Is the phone's own player the one with this song? (Not in a browser, nor for a file only the page can play.) */
const onPhone = () => inIphoneApp && player.audio?.native === true;
const phoneQueue = () => { if (inIphoneApp) player.audio?.sync(); };

const PHONE = {
  /** The songs around the one playing, for as far as the phone's player can read them. */
  around() {
    const reads = (pos) => pos >= 0 && pos < player.order.length && phonePlays(player.queue[player.order[pos]].path);
    let start = player.pos, end = player.pos + 1;
    while (player.pos - start < 20 && reads(start - 1)) start -= 1;
    while (!sleep.endOfSong && end - player.pos <= 200 && reads(end)) end += 1;
    return { list: player.order.slice(start, end).map((qi) => ({ qi, path: player.queue[qi].path })), at: player.pos - start };
  },
  describe: (qi) => forPhone(player.queue[qi]),
  duration: (path) => Number((player.track?.path === path ? player.track : player.queue.find((x) => x.path === path))?.duration) || 0,
  /** The phone went on to another song: follow it. */
  moved(qi, { natural, step }) {
    if (natural && sleep.endOfSong) { player.audio.pause(); stopAtSongEnd(); return; }
    const pos = player.order.indexOf(qi);
    // Up next changed since an older app was given its songs: the one you chose, not the one it had.
    if (pos < 0 || (step === 1 && pos !== player.pos + 1)) { playNext(); return; }
    player.pos = pos;
    nowPlaying(player.queue[qi]);
    coversAhead(nextUp());
    saveQueue();
    syncPlayer();
  },
  /** Songs that played while the page was asleep. */
  heard(paths) {
    for (const path of paths) {
      if (path === player.reported) continue;
      if (path === player.path) player.reported = path;
      api("POST", "/api/played", { path }).catch(() => { /* as in reportPlay */ });
    }
  },
};

/** The lock screen's heart shows what Codetta's does. */
const liked = { path: null, on: null };
function phoneHeart() {
  const on = songHearted(player.path);
  if (!onPhone() || (liked.path === player.path && liked.on === on)) return;
  liked.path = player.path; liked.on = on;
  window.codettaNative.setLiked?.(player.path, on);
}
if (inIphoneApp) {
  window.codettaNative.on("like", ({ path, on }) => { // tapped on the lock screen: the app has saved it
    if (path === player.path) { liked.path = path; liked.on = on; }
    markSongs([path], on);
    favouritesChanged();
  });
}

/** The app keeps the sleep timer too: the page's own stands still while a locked phone puts it to sleep. */
const phoneSleep = () => window.codettaNative?.setSleep?.(sleep.until);

/** Autoplay asks for more when the queue is down to this many songs. The phone may put the page to sleep
 *  while it plays on, so there it asks early. */
const runningLow = () => player.order.length - player.pos - 1 <= (inIphoneApp ? 5 : 0);

export const streamUrl = (t) => `/api/stream?path=${encodeURIComponent(t.path)}${converted(t) && !bitPerfect() ? "&as=flac" : ""}${bitPerfect() ? "&original=1" : ""}`;

/** Converting takes a few seconds, the first time: have the next song's copy made while this one plays. */
function convertAhead() {
  if (bitPerfect()) return;
  const next = nextUp();
  if (next && converted(next)) fetch(streamUrl(next), { headers: { Range: "bytes=0-0" } }).catch(() => {});
}

const rateText = (rate) => (rate ? `${(rate / 1000).toFixed(1).replace(/\.0$/, "")} kHz` : "");
/** What's coming down the line: the file's own format and bitrate; in bit-perfect mode its format, bit
 *  depth and sample rate; or what it's converted to. */
const streamFacts = (t) => {
  const kind = (t.format || "").toUpperCase();
  if (converted(t)) return [`${kind} → FLAC`, "converted"];
  if (bitPerfect()) return [kind, t.bits ? `${t.bits}-bit` : "", rateText(t.sample_rate),
    t.bits || t.sample_rate ? "" : t.bitrate ? `${Math.round(t.bitrate / 1000)} kbps` : "", "Bit-perfect"].filter(Boolean);
  return [kind, t.bitrate ? `${Math.round(t.bitrate / 1000)} kbps` : ""].filter(Boolean);
};

// ---- No gap between songs ------------------------------------------------------------------------------
// A few seconds into a song, the spare player starts loading the one after it, so it's ready before
// it's needed. As the song reaches its last moment the spare starts, and the two change places: no
// wait for the network, and no pause while the browser opens the next file. Albums that run on from
// song to song (live sets, mixes, classical) stay in one piece. It's as tight as a browser's own
// players allow (a few hundredths of a second), not exact to the sample.
// A browser that won't let a second player start by itself (it says so once) keeps the usual way:
// the same player loads the next song when this one ends.
// Phones and tablets always keep the usual way. With the screen locked an iPhone won't start a second
// player, and trying leaves the lock screen paused on the next song with the music stopped; with the
// screen on, the second player takes a moment to be heard there, so there was a pause either way.
// Android in the background is untried, and stopping music is worse than a short gap.

const HANDHELD = /iPhone|iPad|iPod|Android/.test(navigator.userAgent)
  || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1); // an iPad calling itself a Mac

const LEAD = 0.04; // seconds before the end to start the next one: about what a loaded player takes to be heard
const gap = { timer: 0, armed: null, off: HANDHELD || inIphoneApp, handing: null }; // handing: the spare, while it's being started
/** When this song ends, in seconds. A browser sometimes only estimates a file's length (MP3s without a
 *  length table) and can fall short; the length read from the file itself counts when the browser's
 *  is clearly under it, so the next song never starts over the end of this one. */
function songEnd(a) {
  const known = Number(player.track?.duration) || 0;
  return known - a.duration > 1 ? known : a.duration;
}

/** The full player's cover: as wide as a phone's screen at 3x, never the original (often 3,000 px and
 *  several MB). It shows once it's whole. */
const BIG = 1000;
function bigCover(t) {
  const img = ownShape(h("img", { src: artUrlFor(t, BIG), alt: "", decoding: "async" }));
  if (!(img.complete && img.naturalWidth)) {
    img.classList.add("waiting");
    const show = () => img.classList.remove("waiting");
    img.decode().then(show, show);
  }
  return img;
}

/** The full player in the playing song's colours (the song's own, not the page behind's), as chosen
 *  in Settings → General → Player colours: Solid is the cover's colour, darkened so white text reads
 *  on any cover; Gradient and Fluid blend up to four of its colours; Off is a plain dark grey. */
function colourSheet(d, t) {
  const choice = playerBgChoice();
  d.style.removeProperty("--ps-wash");
  for (const k of ["--ps-c1", "--ps-c2", "--ps-c3"]) d.style.removeProperty(k);
  d.classList.remove("ps-gradient", "ps-fluid");
  if (!t?.art || choice === "off") return;
  const url = artUrlFor(t, THUMB); // 32 pixels are read from it: the small copy does
  coverColour(url).then((rgb) => rgb || coverTone(url)).then((rgb) => {
    if (ps.washFor !== t.path || !rgb) return;
    // A dark cover would give a black screen: lift its colour so the wash still shows it.
    const lift = Math.max(1, 150 / Math.max(1, ...rgb));
    d.style.setProperty("--ps-wash", `rgb(${rgb.map((v) => Math.min(255, Math.round(v * lift))).join(" ")})`);
  });
  if (choice !== "gradient" && choice !== "fluid") return;
  coverPalette(url).then((p) => {
    if (ps.washFor !== t.path || !p?.colours?.length) return;
    // The cover's own colours, the biggest first (as album pages have them); a grey or cream is left out
    // when there's real colour to blend, so a white sleeve doesn't wash the player out.
    const sat = ([r, g, b]) => { const mx = Math.max(r, g, b); return mx ? (mx - Math.min(r, g, b)) / mx : 0; };
    const coloured = p.colours.filter((c) => sat(c) > 0.18);
    // The cover's main colour leads, and its accents (small but strong: red lettering, green hair) join
    // it, so a mostly white or brown cover still brings its real colours to the blend.
    const main = coloured[0] || p.colours[0];
    // The others, the most vivid first (a green jacket before a brown wall), each clearly unlike the rest.
    const others = [];
    for (const c of [...(p.accents || []), ...coloured.slice(1)].sort((x, y) => sat(y) - sat(x))) {
      if ([main, ...others].every((o) => Math.hypot(c[0] - o[0], c[1] - o[1], c[2] - o[2]) > 60)) others.push(c);
    }
    const [c1, c2 = c1, c3 = c2] = [main, ...others];
    // Each only as deep as white text needs (its brightness, not its colour, is what changes), and a
    // near-black lifted a little so it still shows as its colour.
    const tone = (c) => {
      const L = luminanceOf(c);
      const want = L > PS_MAX_L ? PS_MAX_L : L < PS_MIN_L ? PS_MIN_L : L;
      let k = L > 0 ? (want / L) ** (1 / 2.2) : 1; // brightness goes roughly as the 2.2 power
      k = Math.min(k, 255 / Math.max(1, ...c));
      return c.map((v) => Math.round(Math.min(255, v * k)));
    };
    [c1, c2, c3].forEach((c, i) => d.style.setProperty(`--ps-c${i + 1}`, `rgb(${tone(c).join(" ")})`));
    d.classList.add(choice === "fluid" && !reducedMotion() ? "ps-fluid" : "ps-gradient");
  });
}

/** The next song's covers, fetched with its sound, so they're there the moment it starts. */
function coversAhead(t) {
  if (!t?.art) return;
  for (const size of [THUMB, BIG]) { const img = new Image(); img.decoding = "async"; img.src = artUrlFor(t, size); }
}

const nextUp = () => (player.pos + 1 < player.order.length ? player.queue[player.order[player.pos + 1]] : null);

function gaplessTick() {
  const a = player.audio, s = player.spare, next = nextUp();
  if (!a || !s || gap.off || player.restored || sleep.endOfSong || !next || !Number.isFinite(a.duration) || !a.duration) return;
  const left = (songEnd(a) - a.currentTime) / (a.playbackRate || 1);
  if (s.dataset.path !== next.path) { // what's next changed (or nothing's loaded yet): load it, once this song is under way
    if (a.currentTime < 5 && left > 15) return;
    clearTimeout(gap.timer); gap.armed = null;
    s.dataset.path = next.path;
    s.preload = "auto";
    s.src = streamUrl(next);
    s.load();
    coversAhead(next);
    return;
  }
  if (left > 1.5) { if (gap.armed) { clearTimeout(gap.timer); gap.armed = null; } return; } // not the end (or you went back)
  if (gap.armed === next.path || a.paused || s.readyState < 3) return;
  gap.armed = next.path;
  gap.timer = setTimeout(() => handOver(next), Math.max(0, (left - LEAD) * 1000));
}

function handOver(next) {
  const a = player.audio, s = player.spare, from = player.path;
  if (gap.armed !== next.path || !a || a.paused || sleep.endOfSong || nextUp() !== next || s.dataset.path !== next.path) { gap.armed = null; return; }
  const left = (songEnd(a) - a.currentTime) / (a.playbackRate || 1);
  if (left > 1.5) { gap.armed = null; return; }
  if (left > LEAD + 0.012) { gap.timer = setTimeout(() => handOver(next), (left - LEAD) * 1000); return; } // woke early: wait out the rest
  s.volume = a.volume;
  gap.handing = s;
  s.play().then(() => {
    gap.handing = null;
    // Meanwhile the song may have ended and moved on the usual way, or you skipped: then this start wasn't needed.
    if (player.audio !== a || player.path !== from || nextUp() !== next) { if (player.audio !== s) s.pause(); return; }
    takeOver(next, from);
  }).catch((err) => {
    gap.handing = null; gap.armed = null;
    if (err?.name !== "AbortError") gap.off = true; // not allowed here: the usual way from now on (a start cut short by a skip isn't that)
  });
}

/** The spare is playing the next song: it becomes the player, and the old one plays out its last moment. */
function takeOver(t, from) {
  const old = player.audio;
  player.audio = player.spare;
  player.spare = old;
  gap.armed = null;
  player.pos += 1;
  nowPlaying(t);
  // The old one has a moment left to play out. Then it's silenced whatever it thinks: if its clock and
  // its sound had drifted apart, it could otherwise carry on under the new song.
  const free = () => { if (player.spare === old && old.dataset.path === from) { old.pause(); delete old.dataset.path; old.removeAttribute("src"); old.load(); } };
  old.addEventListener("ended", free, { once: true });
  setTimeout(free, 400);
  saveQueue();
  syncPlayer();
}

// ---- Sleep timer ---------------------------------------------------------------------------------------
// Music to fall asleep to: after 15 minutes to an hour, the music fades out and pauses; or it stops at the
// end of the song that's playing. The clock is the wall clock, checked every second and as the song plays,
// so a phone that slept the page in between still stops on time. The queue stays as it was, so play picks
// up again in the morning. (An iPhone doesn't let a page change the volume: there it just pauses.)

const SLEEP_FADE = 10; // seconds the music takes to fade out
const sleep = { until: 0, endOfSong: false, timer: 0, base: null };
const sleepOn = () => sleep.endOfSong || sleep.until > 0;

function sleepLeft() {
  if (!sleep.until) return "";
  const s = Math.max(0, Math.round((sleep.until - Date.now()) / 1000));
  return s >= 60 ? `${Math.ceil(s / 60)} min` : `${s} s`;
}

/** Start the sleep timer: ``minutes``, "song" (the end of this song), or 0 to switch it off. */
export function setSleepTimer(minutes) {
  clearInterval(sleep.timer);
  restoreVolume();
  sleep.until = typeof minutes === "number" && minutes > 0 ? Date.now() + minutes * 60_000 : 0;
  sleep.endOfSong = minutes === "song";
  if (sleep.until) sleep.timer = setInterval(sleepTick, 1000);
  if (sleep.endOfSong) { clearTimeout(gap.timer); gap.armed = null; } // no hand-over to the next song
  phoneQueue();
  phoneSleep();
  showSleep();
  if (minutes === "song") toast("Sleep timer: the music stops at the end of this song.");
  else if (sleep.until) toast(`Sleep timer: the music stops in ${minutes >= 60 ? "1 hour" : `${minutes} minutes`}.`);
  else toast("Sleep timer off.");
}

function restoreVolume() {
  if (sleep.base == null) return;
  for (const a of [player.audio, player.spare]) if (a) a.volume = sleep.base;
  player.audio?.fade?.(1);
  sleep.base = null;
}

function sleepTick() {
  if (!sleep.until) return;
  const left = (sleep.until - Date.now()) / 1000;
  const a = player.audio;
  if (left <= 0) {
    sleep.until = 0;
    clearInterval(sleep.timer);
    if (a && !a.paused) a.pause();
    restoreVolume(); // for the morning: paused, at the volume it had
    showSleep();
    return;
  }
  if (left <= SLEEP_FADE && a && !a.paused && !bitPerfect()) {
    if (sleep.base == null) sleep.base = a.volume;
    a.volume = Math.max(0, sleep.base * (left / SLEEP_FADE));
    a.fade?.(left / SLEEP_FADE);
  }
  showSleep();
}

/** The song ended with "End of this song" set: stop there, ready on the next song for a tap on play. */
function stopAtSongEnd() {
  sleep.endOfSong = false;
  showSleep();
  if (player.pos + 1 < player.order.length) {
    player.pos += 1;
    const t = player.queue[player.order[player.pos]];
    const a = player.audio;
    a.dataset.path = t.path;
    a.src = streamUrl(t);
    nowPlaying(t);
  }
  saveQueue();
  syncPlayer();
}

function sleepMenu(btn) {
  const choices = [[15, "15 minutes"], [30, "30 minutes"], [45, "45 minutes"], [60, "1 hour"], ["song", "End of this song"]];
  const group = sleep.until ? `Stops in ${sleepLeft()}` : sleep.endOfSong ? "Stops at the end of this song" : "Stop the music after";
  openToolsMenu(btn, [
    ...choices.map(([m, label]) => ({ group, icon: "moon", label, run: () => setSleepTimer(m) })),
    ...(sleepOn() ? [{ group, icon: "close", label: "Turn off the sleep timer", run: () => setSleepTimer(0) }] : []),
  ]);
}

/** The moon buttons (the player and the desktop bar): lit while the timer runs, with the time left. */
function showSleep() {
  const label = sleep.until ? `Sleep timer: stops in ${sleepLeft()}` : sleep.endOfSong ? "Sleep timer: stops at the end of this song" : "Sleep timer";
  for (const b of [ps.els?.sleep, np.els?.sleep]) {
    if (!b) continue;
    b.classList.toggle("on", sleepOn());
    b.setAttribute("aria-label", label);
    b.title = label;
    const text = b.querySelector(".sleep-left");
    if (text) { text.textContent = sleepLeft(); text.hidden = !sleep.until; }
  }
}

const sleepButton = (cls) => {
  const b = h("button", { class: cls, type: "button", "aria-haspopup": "menu", "aria-label": "Sleep timer", title: "Sleep timer" },
    icon("moon"), h("span", { class: "sleep-left", hidden: true }));
  b.addEventListener("click", () => sleepMenu(b));
  return b;
};

/** Count a play once it's really been listened to (half the song, or 4 minutes), as scrobblers do. */
function reportPlay() {
  const a = player.audio;
  if (!a || !player.path || player.reported === player.path || !a.duration) return;
  if (a.currentTime >= Math.min(a.duration / 2, 240)) {
    player.reported = player.path;
    api("POST", "/api/played", { path: player.path }).catch(() => { /* a missed count isn't worth a message */ });
  }
}

/** Pause whatever is playing (or trying to: a browser with no sound device never gets past starting). */
export function pausePlayback() {
  player.audio?.pause();
  syncPlayer();
}

/** Play / Shuffle on an album page: the whole list from the top, or shuffled from a random song
 * (Play turns shuffle off, Shuffle turns it on, like a music app). ``page`` ({path, name}): where the
 * songs are from, when that isn't the page open. */
export async function playAll(list, shuffle = false, page = null) {
  const playable = list.filter((x) => !x.error && canPlay(x));
  if (!playable.length) { const t = list.find((x) => !x.error); if (t) cantPlay(t); return; }
  player.shuffle = shuffle;
  try { localStorage.setItem("codetta-shuffle", shuffle ? "1" : "0"); } catch { /* private mode */ }
  const t = shuffle ? playable[Math.floor(Math.random() * playable.length)] : playable[0];
  buildQueue(t, playable, page);
  player.smartGen += 1;
  if (shuffle && player.smart) weaveIn();
  await startTrack(t);
}

/** Play this song now and let Autoplay build what follows from it (a "radio" from one song):
 *  the queue is just the song, Autoplay is switched on, and the songs like it arrive before it ends. */
export async function playNow(t) {
  if (t.error || !canPlay(t)) { cantPlay(t); return; }
  if (!player.autoplay) setAutoplay(true);
  player.played = []; // what follows is like this song, not like what was playing before
  buildQueue(t, [t]);
  await startTrack(t);
}

/** Add songs to the queue: straight after the one playing (``next``), or after everything you queued
 *  yourself (and before the songs Autoplay added). With nothing playing, they just start. */
export function queueTracks(list, next = false) {
  const fresh = list.filter((x) => !x.error && canPlay(x));
  if (!fresh.length) { const t = list.find((x) => !x.error); if (t) cantPlay(t); return; }
  if (!player.track) { playAll(fresh); return; }
  let at = next ? nextInsertIndex() : player.order.length;
  if (!next) {
    for (let k = player.pos + 1; k < player.order.length; k++) if (player.queue[player.order[k]].auto) { at = k; break; }
  }
  for (const x of fresh) {
    player.queue.push({ ...x, auto: false, nxt: next });
    player.order.splice(at++, 0, player.queue.length - 1);
  }
  queueChanged();
  toast(next ? (fresh.length === 1 ? "Playing next" : `${fresh.length} songs play next`) : (fresh.length === 1 ? "Added to the queue" : `Added ${fresh.length} songs to the queue`), "success");
}

/** Play ``t`` right now, in the middle of the queue: what was waiting comes after it. */
export function playHere(t) {
  if (t.error || !canPlay(t)) { cantPlay(t); return; }
  if (!player.track) { playNow(t); return; }
  player.queue.push({ ...t, auto: false });
  player.order.splice(player.pos + 1, 0, player.queue.length - 1);
  playPos(player.pos + 1);
}

/** Play ``t`` (or pause it, if it's playing), with the songs on screen (or ``from``) as the queue. */
export async function togglePlay(t, from = null) {
  if (!canPlay(t)) { cantPlay(t); return; }
  const a = playerAudio();
  if (player.path === t.path) {
    if (a.paused) resumePlaying(); else a.pause();
    return;
  }
  // Tapping a song plays the list from there, in its order, like the Play button: only the Shuffle
  // button (or the player's shuffle, once it's playing) mixes it up.
  if (player.shuffle) {
    player.shuffle = false;
    try { localStorage.setItem("codetta-shuffle", "0"); } catch { /* private mode */ }
  }
  buildQueue(t, from);
  await startTrack(t);
}

/** ``t`` is the song playing now: the rows, the lock screen, lyrics and Autoplay follow from here. */
function nowPlaying(t) {
  player.resumeAt = 0;
  player.path = t.path;
  player.track = t;
  player.reported = null;
  if (player.played.at(-1) !== t.path) player.played.push(t.path);
  if (player.played.length > 2000) player.played.splice(0, player.played.length - 2000);
  lyr.path = null; // fetched again for the new track when shown
  player.restored = false;
  lockScreen(t);
  if (player.autoplay && runningLow()) extendQueue(); // ready before this one ends
  setTimeout(() => { if (player.path === t.path) convertAhead(); }, 4000);
}

async function startTrack(t) {
  const a = playerAudio();
  clearTimeout(gap.timer); gap.armed = null;
  if (player.spare && !player.spare.paused) player.spare.pause(); // a hand-over that was just starting
  a.dataset.path = t.path;
  a.src = streamUrl(t);
  nowPlaying(t);
  clearTimeout(trouble.timer);
  if (!bitPerfect() && converted(t)) setTimeout(() => { if (player.path === t.path && !a.paused && !a.currentTime) toast("Converting this song so it can play here. Only the first time takes a moment."); }, 1500);
  try {
    await a.play();
  } catch { /* a file that won't load is the "error" event's (songFailed); a start the browser didn't allow
               (a phone in the background) leaves the song there, paused, for a tap */ }
  syncPlayer();
}

// ---- When a song won't load --------------------------------------------------------------------------
// A phone moves between Wi-Fi and mobile data, a server restarts, a file turns out to be one this browser
// can't read. None of them should end the listening: the queue and the place in the song are kept.
// - The server can't be reached: try again for about a minute, from where the song had got to, then
//   wait, paused, for a tap on play.
// - The server answers and the file is there, but it won't play (or the file is gone): say so once and
//   move on to the next song. Three in a row and it stops trying, paused.

const trouble = { tries: 0, skipped: 0, timer: 0, at: 0, path: null };
const WAITS = [1, 2, 4, 8, 15, 30]; // seconds between tries while the server can't be reached

/** Load the song again from ``at`` seconds in, and play. */
function reloadAt(t, at) {
  const a = player.audio;
  if (!a || player.track !== t) return;
  player.reloading = Date.now() + 1500; // the pause the new src brings isn't yours
  a.dataset.path = t.path;
  a.src = streamUrl(t) + (at > 1 ? `#t=${Math.floor(at)}` : "");
  player.resumeAt = at > 1 ? at : 0;
  if (at > 1) a.addEventListener("loadedmetadata", () => { try { a.currentTime = at; } catch { /* from the top */ } }, { once: true });
  if (player.wantPlay === false) { syncPlayer(); return; } // paused since it went wrong: ready where it was, not playing
  a.play().catch(() => { /* still not loading: the "error" event comes back here; not allowed: paused for a tap */ }).finally(syncPlayer);
}

/** Songs just moved (an album filed from the Inbox while you listen to it): the queue follows, and the one that's
 *  playing goes on from the same place. ``moves``: { old path: new path }. */
export function songsMoved(moves = {}) {
  const to = (p) => (Object.hasOwn(moves, p) ? moves[p] : p);
  for (const x of player.queue) x.path = to(x.path);
  player.played = player.played.map(to);
  const t = player.track;
  if (!t || to(player.path) === player.path) return;
  t.path = player.path = to(player.path);
  if (player.audio?.getAttribute("src")) { player.wantPlay = !player.audio.paused; reloadAt(t, player.audio.currentTime || 0); }
}

async function songFailed() {
  const a = player.audio, t = player.track;
  if (!a?.error || !t || !player.path) return; // an old song's failure arriving late
  const code = a.error.code; // 2: the connection, 3: the file's contents, 4: can't open it (or couldn't fetch it)
  trouble.at = Math.max(trouble.at && player.path === trouble.path ? trouble.at : 0, a.currentTime || player.resumeAt || 0);
  trouble.path = t.path;
  clearTimeout(trouble.timer);
  let reach = "down";
  try {
    const res = await fetch(streamUrl(t), { headers: { Range: "bytes=0-1" }, cache: "no-store" });
    reach = res.ok ? "ok" : res.status === 401 ? "signed-out" : res.status === 404 ? "gone" : "down";
  } catch { /* no answer at all */ }
  if (player.track !== t || !a.error) return; // you moved on meanwhile
  if (reach === "signed-out") { stopPlayer(); return; }
  // The server and the file are fine, and it failed part-way or on the connection: a blip. Straight back in.
  if (reach === "ok" && (code === 2 || trouble.at > 1) && trouble.tries < 3) { trouble.tries += 1; reloadAt(t, trouble.at); return; }
  if (reach === "ok" || reach === "gone") { // this file itself
    toast(reach === "gone" ? "That song's file isn't there any more." : "This browser can't play that file.", "error");
    trouble.tries = 0; trouble.at = 0; trouble.skipped += 1;
    if (trouble.skipped < 3 && canGoOn()) playNext(); else { trouble.skipped = 0; syncPlayer(); }
    return;
  }
  if (trouble.tries < WAITS.length) { // can't reach the server: wait a little longer each time
    const wait = WAITS[trouble.tries];
    trouble.tries += 1;
    trouble.timer = setTimeout(() => { if (player.track === t) reloadAt(t, trouble.at); }, wait * 1000);
    return;
  }
  trouble.tries = 0;
  toast("Can't reach your Codetta server. Press play to try again.", "error");
  syncPlayer();
}

// On an iPhone (and Safari), a player that has sat paused can come back with its clock running and
// no sound: the phone let go of the sound while nothing was playing, and "play" alone doesn't always
// get it back. Two things do, and both were already how a restored song starts:
// - after a short pause, set the place again as the sound starts (a seek to where it already is);
// - after a long one (two minutes), or when the app was put away while paused, load the song again
//   at its place: a fresh start for the phone's player, which costs a moment and can't come back silent.
// Other browsers just play.
const WEBKIT = /AppleWebKit/.test(navigator.userAgent) && !/Chrome|Chromium|Edg\//.test(navigator.userAgent);
const pause = { at: 0, slept: false, nudge: false }; // when it was paused; whether the app was put away meanwhile
const LONG_PAUSE = 2 * 60 * 1000, SHORT_PAUSE = 3000;

/** Play, from a pause or from a song that had stopped loading. */
function resumePlaying() {
  const a = player.audio;
  if (!a || !player.track) return;
  if (a.error || !a.getAttribute("src")) { trouble.tries = 0; reloadAt(player.track, trouble.path === player.path ? trouble.at : 0); return; }
  const idle = pause.at ? Date.now() - pause.at : 0;
  if (WEBKIT && !onPhone() && !player.restored && a.currentTime > 1 && (pause.slept || idle > LONG_PAUSE)) { reloadAt(player.track, a.currentTime); return; }
  pause.nudge = WEBKIT && idle > SHORT_PAUSE;
  a.play().catch(() => {});
}

/** The lock screen and headphone controls for the song that's loaded. */
function lockScreen(t) {
  const a = player.audio;
  if (onPhone()) return; // the app does its own
  if ("mediaSession" in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({
      title: first(t, "title") || t.name, artist: (t.tags.artist || []).join(", "), album: first(t, "album"),
      artwork: t.art ? [{ src: artUrlFor(t, 512), sizes: "512x512" }] : [],
    });
    navigator.mediaSession.setActionHandler("play", resumePlaying);
    navigator.mediaSession.setActionHandler("pause", () => a.pause());
    navigator.mediaSession.setActionHandler("seekto", (d) => { if (d.seekTime != null) a.currentTime = d.seekTime; });
    try {
      navigator.mediaSession.setActionHandler("nexttrack", canGoOn() ? playNext : null);
      navigator.mediaSession.setActionHandler("previoustrack", playPrev);
    } catch { /* older browsers */ }
  }
}

// ---- Pick up where you left off -----------------------------------------------------------------------
// What's playing (the queue, the song, how far in) is saved on the server, in the same place music apps
// save theirs. Open Codetta on another device, or come back to this one, and it's there, paused where
// it was: press play to carry on. Nothing is kept in step live: it's saved, and read when you arrive.

const SAVED_KEY = "codetta-queue-saved"; // the server's stamp of this browser's last save: "that one was mine"
const CLOSED_KEY = "codetta-queue-closed"; // the stamp of a queue closed here with ×: it stays closed on this device
const saved = { at: 0, timer: 0, closing: null };

/** × means "I'm done with this": note which saved queue that was, so coming back to the app doesn't
 *  put it on screen again. It returns once something newer has played, here or anywhere else. */
function closeSaved() {
  clearTimeout(saved.timer);
  const note = (d) => { try { localStorage.setItem(CLOSED_KEY, String(d.changed)); } catch { /* private mode */ } };
  saved.closing = api("GET", "/api/queue").then(note).catch(() => { /* it may come back once; × closes it again */ });
}

function deviceName() {
  const ua = navigator.userAgent;
  const what = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Android/.test(ua) ? "Android"
    : /Windows/.test(ua) ? "Windows" : /Macintosh|Mac OS/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "";
  return what ? `Codetta on ${what}` : "Codetta";
}

function saveQueue(now = false) {
  if (!player.track || player.restored) return; // nothing playing, or only shown: the saved one stands
  const run = () => {
    if (!player.track) return;
    saved.at = Date.now();
    const start = Math.max(0, player.pos - 100); // up to a thousand songs, from a little before the one playing
    const order = player.order.slice(start, start + 1000);
    api("PUT", "/api/queue", { paths: order.map((qi) => player.queue[qi].path), current: player.pos - start,
      position: Math.floor(player.audio?.currentTime || 0), device: deviceName(),
      playing: !!player.audio && !player.audio.paused })
      .then((d) => {
        try {
          localStorage.setItem(SAVED_KEY, String(d.changed));
          if (!player.track) localStorage.setItem(CLOSED_KEY, String(d.changed)); // closed while this was on its way
        } catch { /* private mode */ }
      })
      .catch(() => { /* saved again in a moment */ });
  };
  clearTimeout(saved.timer);
  if (now) run(); else saved.timer = setTimeout(run, 1200);
}

/** Bring back what was last playing (here or on another device), paused where it was. Only when
 *  nothing is playing here; a queue brought back but not yet played is refreshed the same way. */
export async function resumeQueue({ closed = false } = {}) {
  const busy = () => !!player.audio && !player.audio.paused; // playing here: nothing to pick up
  if (busy()) return;
  await saved.closing; // a × pressed a moment ago is noted first
  let d;
  try { d = await api("GET", "/api/queue"); } catch { return; }
  if (busy() || !d.tracks?.length) return;
  let mine = false;
  try {
    mine = localStorage.getItem(SAVED_KEY) === String(d.changed);
    if (!closed && localStorage.getItem(CLOSED_KEY) === String(d.changed)) return; // closed here, and nothing has played since
  } catch { /* private mode */ }
  if (player.track && !player.restored && mine) return; // paused here, and nothing has played elsewhere since
  if (Date.now() / 1000 - d.changed > 14 * 86400) return; // a fortnight old: not "where you left off" any more
  const tracks = d.tracks.filter((x) => canPlay(x));
  const wanted = d.tracks[d.current];
  const at = Math.max(0, tracks.indexOf(wanted));
  const t = tracks[at];
  if (!t) return;
  const position = t === wanted ? d.position : 0;
  if (player.restored && player.path === t.path && Math.abs((player.audio?.currentTime || 0) - position) < 2) return; // already showing it
  playerAudio();
  const live = inIphoneApp && !closed ? await phoneStatus() : null; // the app plays on while its page is loaded again
  if (live && (live.playing || live.tracks) && carryOn(live, live.tracks ? live.tracks.map(fromPhone) : tracks)) return;
  // From another device: one small pill ("Resume playing from Narjo") stands in for the player until
  // it plays. Brought back on this same device: the paused player, as it was.
  showPaused(tracks, tracks.map((_, i) => i), at, t, position, inIphoneApp && countedBy(t, position) ? t.path : null, mine || closed ? null : (d.device || "another device"));
}

/** This queue in the player, paused at ``position`` in ``t``, its song number ``pos``. */
function showPaused(queue, order, pos, t, position, reported, from = null) {
  const a = playerAudio();
  player.queue = queue; player.order = order; player.pos = pos;
  player.track = t; player.path = t.path; player.reported = reported; player.played = [t.path]; player.restored = true;
  if (lyr.path !== t.path) lyr.path = null; // same song back from a swipe: keep its lines; another song: load them
  a.preload = "metadata";
  a.dataset.path = t.path;
  // The place is part of the address ("#t=" starts the file there), set again once the file's length is
  // known, and once more as the sound starts (resumeSeek): each alone has failed on some browser.
  a.src = streamUrl(t) + (position > 0 ? `#t=${position}` : "");
  player.resumeAt = position > 0 ? position : 0;
  if (position > 0) a.addEventListener("loadedmetadata", () => { try { a.currentTime = position; } catch { /* starts from the top */ } }, { once: true });
  lockScreen(t);
  syncPlayer();
  renderPlayerSheet();
  player.handoff = from;
  npRender(false);
}
/** A song picked up this far in was counted before the page was closed. */
const countedBy = (t, position) => Number(t.duration) > 0 && position >= Math.min(t.duration / 2, 240);

/** A song as the app knows it (it was started from the phone's own library), as the page's player wants it. */
const fromPhone = (t) => ({ path: t.path, name: t.path.split("/").pop(), duration: t.duration, art: t.art ? { hash: new URL(t.art, location.href).searchParams.get("v") || "" } : null,
  tags: Object.fromEntries(Object.entries({ title: t.title, artist: t.artist, album: t.album, albumartist: t.albumArtist }).filter(([, v]) => v).map(([k, v]) => [k, [v]])) });

// Back from the app's Downloads, where something else was put on: show that.
if (inIphoneApp) document.addEventListener("codetta:phone-returned", async () => {
  const live = await phoneStatus();
  if (!live?.tracks) return;
  playerAudio();
  player.restored = false; player.handoff = null;
  carryOn(live, live.tracks.map(fromPhone));
});

/** The app is already playing one of these: show that, playing, instead of bringing back a paused one. */
function carryOn(live, tracks) {
  const at = tracks.findIndex((x) => x.path === live.path);
  if (at < 0) return false;
  const a = player.audio, t = tracks[at];
  player.queue = tracks; player.order = tracks.map((_, i) => i); player.pos = at;
  a.dataset.path = t.path;
  a.src = streamUrl(t);
  nowPlaying(t);
  if (countedBy(t, live.position)) player.reported = t.path;
  a.adopt(live, (path) => tracks.findIndex((x) => x.path === path));
  syncPlayer();
  return true;
}

/** A song brought back part-way starts to sound. On iPhone and Safari, a place set before the first
 *  play moves the clock (the time, the lyrics) but not always the sound, which starts from the top:
 *  seeking again now, while it's playing, moves both. Other browsers don't need the extra seek. */
function resumeSeek() {
  const at = player.resumeAt, a = player.audio;
  if (!at || !a) return;
  player.resumeAt = 0;
  if (onPhone()) return; // it starts where it was told to
  const now = a.currentTime;
  if (Math.abs(now - at) > 5) { try { a.currentTime = at; } catch { /* plays from where it is */ } }
  else if (WEBKIT) { try { a.currentTime = now; } catch { /* plays from where it is */ } }
}

document.addEventListener("visibilitychange", () => {
  if ($("#app")?.hidden !== false) return; // not signed in yet
  // Going to the background: only a device that's playing saves (a paused one saved when it paused, and
  // saving again later would put its old place over what another device has played since).
  if (document.hidden) {
    if (player.audio?.paused && pause.at) pause.slept = true; // put away while paused: the phone may let the sound go
    if (player.track && !player.restored && player.audio && !player.audio.paused) saveQueue(true);
    return;
  }
  // Coming back with nothing playing here: see whether there's something newer to pick up.
  if (player.audio?.paused !== false) resumeQueue();
});

let putAway = null; // what was in the player when it was closed: a swipe up on the bar at the bottom brings it back

const BRING_KEY = "codetta-bring-back-play";
export const bringBackPlays = () => { try { return localStorage.getItem(BRING_KEY) === "1"; } catch { return false; } };
export const setBringBackPlays = (on) => { try { on ? localStorage.setItem(BRING_KEY, "1") : localStorage.removeItem(BRING_KEY); } catch { /* private mode */ } };

/** The player you closed, back where it was: the same song, queue and place. Paused, unless you'd rather it played
 *  (Settings → Listening). After a reload it's the queue the server kept. */
export async function bringBack() {
  if (player.track) return;
  const reopen = () => { try { localStorage.removeItem(CLOSED_KEY); } catch { /* private mode */ } };
  reopen();
  saved.closing?.then(reopen); // closed a moment ago: that may still be on its way
  $("#now-playing").classList.add("by-swipe"); // it rises out of the bar (app.css)
  const was = putAway;
  if (was) showPaused(was.queue, was.order, was.pos, was.track, was.at, was.reported);
  else await resumeQueue({ closed: true });
  if (!player.track) $("#now-playing").classList.remove("by-swipe"); // nothing to bring back
  if (player.track && bringBackPlays() && player.audio.paused) togglePlay(player.track);
}

function stopPlayer() {
  if (!player.audio) return;
  clearTimeout(gap.timer); gap.armed = null; player.resumeAt = 0;
  clearTimeout(trouble.timer); trouble.tries = 0; trouble.at = 0;
  const at = player.audio.currentTime || 0, long = player.audio.duration || 0;
  if (player.track) putAway = { queue: player.queue, order: player.order, pos: player.pos, track: player.track, reported: player.reported, at: long && at > long - 3 ? 0 : at };
  if (sleepOn()) { clearInterval(sleep.timer); restoreVolume(); sleep.until = 0; sleep.endOfSong = false; phoneSleep(); showSleep(); } // nothing left to stop
  for (const a of [player.audio, player.spare]) { a.pause(); delete a.dataset.path; a.removeAttribute("src"); a.load(); }
  player.path = null;
  player.track = null;
  player.queue = []; player.order = []; player.pos = -1;
  if (np.built) np.els.sing.show(null); // no old line on it when it comes back
  if ($("#player-dialog").open) closeDialog($("#player-dialog"));
  syncPlayer();
  closeSaved();
}

/** Reflect what's playing on the rows (button, progress line, spinning disc). */
let litRows = []; // the row lit up as playing ({row, track}), to put back when another song plays

function lightRow(row, track, current, on) {
  row.classList.toggle("is-current", current);
  row.classList.toggle("playing", current && on);
  const btn = $(".play-btn", row);
  const shown = current && on ? "pause" : "play";
  if (!btn || btn.dataset.shows === shown) return;
  btn.dataset.shows = shown;
  btn.replaceChildren(icon(current && on ? "pause" : "play"), h("span", { class: "play-label" }, current && on ? "Pause" : "Play"));
  btn.setAttribute("aria-label", `${current && on ? "Pause" : "Play"} ${first(track, "title") || track.name}`);
}

export function syncPlayer() {
  document.dispatchEvent(new CustomEvent("codetta:player")); // the Inbox's play buttons follow it
  const playing = player.audio && !player.audio.paused && !player.audio.ended;
  if ("mediaSession" in navigator) { // the lock screen's play/pause button shows the right one
    try { navigator.mediaSession.playbackState = !player.track ? "none" : playing ? "playing" : "paused"; } catch { /* older browsers */ }
  }
  // Only two rows ever change: the one that was playing and the one that is. Every play, pause and
  // new song used to look over every row on the page (5,000 in Songs: over a second on a phone).
  const cur = player.path ? state.rows.get(player.path) : null;
  for (const lit of litRows) if (lit.row !== cur?.row && lit.row.isConnected) lightRow(lit.row, lit.track, false, false);
  litRows = [];
  let disc = null;
  if (cur) {
    lightRow(cur.row, cur.track, true, !!playing);
    litRows.push(cur);
    disc = discInfo()?.discOf(cur.track) ?? null;
  }
  for (const head of els.tracks.querySelectorAll(".disc-head")) {
    head.classList.toggle("spinning", !!playing && head.dataset.disc === String(disc) && player.folder === state.path);
  }
  npRender(!!playing);
  renderPlayerSheet();
}

// ---- Swipes (touch screens) ------------------------------------------------------------------------

const SWIPE = 60; // how far sideways counts as "next" or "previous"

function swipeSkip(dx) {
  if (dx < 0) { if (canGoOn()) playNext(); } else playPrev();
}

/** The pill: up opens the player, sideways skips. Not on the desktop's docked bar. */
function npSwipes(box) {
  onSwipe(box, {
    take: (s) => !document.documentElement.classList.contains("desk") && (s.axis === "x" || s.dy < 0),
    end: (s, { cancelled }) => {
      if (cancelled) return;
      if (s.axis === "y") { if (s.dy < -30) openPlayerSheet(); } else if (Math.abs(s.dx) > SWIPE) swipeSkip(s.dx);
    },
  });
}

/** The player: pull it down to close it (it follows your finger); sideways on the cover skips.
 *  A list that's scrolled keeps the pull for itself until it's back at its top. */
function psSwipes(d) {
  const rest = () => { d.style.removeProperty("translate"); d.style.removeProperty("transition"); };
  onSwipe(d, {
    take: (s) => {
      if (d.querySelector(".ctx-menu, .drag-active")) return false; // held: a song is being moved, not the player
      if (s.axis === "x") return ps.tab === "now" && !s.target.closest?.(".ps-cards"); // the shelf of songs scrolls sideways itself
      if ($("#player-body").scrollTop > 0) return false; // down among the cards: that's scrolling
      const list = s.target.closest?.(".ps-panel");
      return s.dy > 0 && !(list && list.scrollTop > 0);
    },
    move: (s) => {
      if (s.axis !== "y") return;
      d.style.transition = "none";
      d.style.translate = `0 ${Math.max(0, s.dy)}px`;
    },
    end: (s, { speed, cancelled }) => {
      if (s.axis === "x") { if (!cancelled && Math.abs(s.dx) > SWIPE) swipeSkip(s.dx); return; }
      const away = !cancelled && (s.dy > 120 || (s.dy > 30 && speed > 0.5));
      if (reducedMotion()) { rest(); if (away) d.close(); return; }
      d.style.transition = "translate 190ms ease-out";
      d.style.translate = away ? `0 ${d.offsetHeight}px` : "0 0";
      setTimeout(() => { if (away && d.open) d.close(); rest(); }, 200);
    },
  });
}

// ---- Now playing: a pill that grows out of a circle at the bottom centre ----------------------------

/** A press on a slider moves it and is done: it doesn't stay the thing the keyboard talks to, ringed as such. */
const letGo = (slider) => slider.addEventListener("pointerup", () => setTimeout(() => slider.blur())); // once its "change" is out

const np = { built: false, els: {} };

const savedVolume = () => {
  try { return Math.min(100, Math.max(0, Number(localStorage.getItem("codetta-volume") ?? 100))); } catch { return 100; }
};

/** Settings → Listening → Bit-perfect audio: remember it, and apply it now (volume, facts, phone leveling). */
export function setBitPerfect(on) {
  try { on ? localStorage.setItem(BIT_PERFECT_KEY, "1") : localStorage.removeItem(BIT_PERFECT_KEY); } catch { /* private mode */ }
  applyBitPerfect();
}

function applyBitPerfect() {
  const on = bitPerfect(), v = on ? 100 : savedVolume();
  const vol = np.els.vol;
  if (vol) {
    vol.disabled = on;
    vol.value = String(v);
    vol.title = on ? "Bit-perfect: use your device's volume" : "";
    vol.style.setProperty("--pos", `${v}%`);
  }
  for (const a of [player.audio, player.spare]) if (a) a.volume = v / 100;
  if (sleep.base != null) sleep.base = v / 100;
  if (inIphoneApp) window.codettaNative?.setLevelling?.(on ? false : levelling());
  const t = player.track;
  if (on && t && converted(t)) {
    if (player.audio && !player.audio.paused) player.audio.pause();
    toast("Bit-perfect is on, so this song won't be converted. Turn it off in Settings → Listening to play it.", "error");
  }
  if (t) syncPlayer();
}

function npBuild() {
  if (np.built) return;
  const box = $("#now-playing");
  const e = np.els;
  e.art = h("span", { class: "np-art", "aria-hidden": "true" });
  e.title = h("span", { class: "np-title", dir: "auto" });
  e.artist = h("span", { class: "np-artist", dir: "auto" });
  e.info = h("button", { class: "np-info", type: "button", title: "Open the player (queue, lyrics)", onclick: openPlayerSheet }, e.title, e.artist);
  e.time = h("span", { class: "np-time" });
  e.play = h("button", { class: "np-play", type: "button", onclick: () => player.track && togglePlay(player.track) });
  e.close = h("button", { class: "np-close", type: "button", "aria-label": "Stop", title: "Stop", onclick: stopPlayer }, icon("close"));
  e.next = h("button", { class: "np-next", type: "button", "aria-label": "Next song", title: "Next", onclick: playNext }, icon("next"));
  e.art.addEventListener("click", openPlayerSheet);
  // On a desktop: show the cover big at the foot of the sidebar instead (desk.js), and back.
  e.expand = h("button", { class: "np-expand", type: "button", "aria-label": "Show the cover in the sidebar", title: "Expand",
    onclick: () => document.dispatchEvent(new CustomEvent("codetta:side-art", { detail: true })) }, icon("chevron"));
  e.seek = h("input", { class: "np-seek", type: "range", min: "0", max: "1000", value: "0", step: "1", "aria-label": "Position in the song" });
  e.seek.addEventListener("input", () => {
    player.seeking = true;
    const a = player.audio;
    if (a?.duration) e.time.textContent = `${fmtDuration((e.seek.value / 1000) * a.duration)} / ${fmtDuration(a.duration)}`;
  });
  e.seek.addEventListener("change", () => {
    const a = player.audio;
    if (a?.duration) a.currentTime = (e.seek.value / 1000) * a.duration;
    player.seeking = false;
  });
  letGo(e.seek);
  e.heart = h("span", { class: "np-heart" }); // a quick favourite, without opening the player
  // For the bar docked along the bottom of a desktop (CSS shows these there): the rest of the controls,
  // what's streaming, the panel's switch and the volume. The line of progress runs along the bar's top edge.
  e.prev = h("button", { class: "np-more np-prev", type: "button", "aria-label": "Previous song", title: "Previous", onclick: playPrev }, icon("prev"));
  e.shuffle = h("button", { class: "np-more np-toggle", type: "button", "aria-label": "Shuffle", title: "Shuffle", onclick: nextShuffle }, icon("shuffle"));
  e.auto = h("button", { class: "np-more np-toggle np-auto", type: "button", "aria-label": "Autoplay", title: "Autoplay: keep playing similar songs when the queue ends",
    onclick: () => setAutoplay(!player.autoplay) }, icon("autoplay"));
  e.fmt = h("span", { class: "np-more np-fmt" });
  e.panel = h("button", { class: "np-more np-toggle np-panel-btn", type: "button", "aria-label": "Up next and lyrics", title: "Up next and lyrics",
    onclick: () => document.dispatchEvent(new CustomEvent("codetta:toggle-panel")) }, icon("queue"));
  e.sleep = sleepButton("np-more np-toggle np-sleep");
  e.vol = h("input", { class: "np-more np-vol", type: "range", min: "0", max: "100", step: "1", "aria-label": "Volume" });
  const bp = bitPerfect(), volume = bp ? 100 : savedVolume();
  e.vol.value = String(volume);
  e.vol.disabled = bp;
  e.vol.title = bp ? "Bit-perfect: use your device's volume" : "";
  e.vol.style.setProperty("--pos", `${volume}%`);
  playerAudio().volume = volume / 100;
  e.vol.addEventListener("input", () => {
    if (bitPerfect()) return;
    player.audio.volume = e.vol.value / 100;
    player.spare.volume = e.vol.value / 100;
    if (sleep.base != null) sleep.base = e.vol.value / 100; // moved during the sleep timer's fade: the morning's volume
    e.vol.style.setProperty("--pos", `${e.vol.value}%`);
    try { localStorage.setItem("codetta-volume", e.vol.value); } catch { /* private mode */ }
  });
  e.sing = pillLyric(() => { openPlayerSheet(); if (ps.tab !== "lyrics") showTab("lyrics"); }); // the line being sung, above the pill
  // Clipped to the bar's round ends here, not on the bar itself: snow can sit on top of that (festive.js).
  box.replaceChildren(h("div", { class: "np-clip" }, h("div", { class: "np-inner" },
    h("div", { class: "np-left" }, e.expand, e.art, e.info, e.heart),
    h("div", { class: "np-mid" }, e.shuffle, e.prev, e.play, e.next, e.auto, e.time),
    h("div", { class: "np-right" }, e.fmt, e.sleep, e.panel, h("span", { class: "np-more np-volico", "aria-hidden": "true" }, icon("volume")), e.vol, e.close)), e.seek), e.sing.el);
  feels(e.prev, -1); feels(e.next, 1);
  for (const b of [e.shuffle, e.auto, e.panel]) feels(b);
  box.setAttribute("role", "region");
  box.setAttribute("aria-label", "Now playing");
  npSwipes(box);
  np.built = true;
  showSleep();
}

// ---- Picked up from another device: one pill until it plays ---------------------------------------
// "Resume playing from Narjo", centred above the tab bar, in the tab bar's own look. A tap plays, and
// the player takes its place. Anything else that starts the music (the lock screen, another song) does
// the same.

function showHandoff(from) {
  const pill = $("#resume-pill");
  if (pill.dataset.from !== from) {
    pill.dataset.from = from;
    setKids(pill,
      h("button", { class: "resume-go", type: "button", "aria-label": tr("Resume playing from {from}", { from }), onclick: () => { if (player.track) togglePlay(player.track); } },
        h("span", { class: "resume-dot", "aria-hidden": "true" }),
        h("span", { class: "resume-text" }, tr("Resume playing from "), h("b", { class: "resume-from", dir: "auto", translate: "no" }, from)),
        h("span", { class: "resume-play", "aria-hidden": "true" }, icon("play"))),
      // Not now: gone from this device until something newer plays. The other one keeps its place.
      h("button", { class: "resume-close", type: "button", "aria-label": "Dismiss", title: "Dismiss", onclick: () => stopPlayer() }, icon("close")));
  }
  pill.classList.remove("resume-leave");
  if (pill.hidden) { pill.hidden = false; replay(pill, "resume-enter"); }
}

/** The pill goes; true when it was showing (the player then crossfades in where it was). */
function hideHandoff() {
  const pill = $("#resume-pill");
  if (pill.hidden) return false;
  delete pill.dataset.from;
  playOut(pill, "resume-leave", () => { pill.hidden = true; });
  return true;
}

function npRender(playing) {
  const box = $("#now-playing");
  const t = player.track;
  if (!t) player.handoff = null;
  if (t && player.handoff) { // waiting to carry on from another device: the pill, not the player
    showHandoff(player.handoff);
    if (!box.hidden) { box.hidden = true; document.dispatchEvent(new CustomEvent("codetta:player")); }
    return;
  }
  player.handoff = null;
  const swapping = hideHandoff();
  if (!t) {
    if (!box.hidden && !box.classList.contains("np-leave")) box.classList.remove("np-enter", "np-swap"); // or what faded in with it can't fade out
    if (!box.hidden && !box.classList.contains("np-leave")) playOut(box, "np-leave", () => { box.classList.remove("dragged"); if (player.track) return; box.hidden = true; box.classList.remove("by-swipe"); document.dispatchEvent(new CustomEvent("codetta:player")); });
    if (np.path) { np.path = null; document.dispatchEvent(new CustomEvent("codetta:track", { detail: null })); }
    return;
  }
  npBuild();
  const e = np.els;
  e.title.textContent = first(t, "title") || t.name;
  e.artist.textContent = (t.tags.artist || []).join(", ") || first(t, "album");
  aimAtArtist(e.artist, t.tags.artist, { home: true });
  setKids(e.art, t.art ? h("img", { src: artUrlFor(t, THUMB), alt: "" }) : icon("note"));
  animate(e.art, t.path); // with Animated covers set to Everywhere
  if (np.path !== t.path) { if (np.path) easeIn(e.title, e.artist); np.path = t.path; document.dispatchEvent(new CustomEvent("codetta:track", { detail: t })); } // the sidebar's big cover follows
  if (e.heart.dataset.path !== t.path) { // the same button while the song plays, so its pop isn't cut short
    e.heart.dataset.path = t.path;
    setKids(e.heart, heartButton("song", t.path, first(t, "title") || t.name, { cls: "in-bar" }));
  }
  swapIcon(e.play, playing ? "pause" : "play");
  e.play.setAttribute("aria-label", playing ? "Pause" : "Play");
  e.next.disabled = !canGoOn();
  e.shuffle.classList.toggle("on", player.shuffle); e.shuffle.setAttribute("aria-pressed", String(player.shuffle));
  shuffleLook(e.shuffle);
  e.auto.classList.toggle("on", player.autoplay); e.auto.setAttribute("aria-pressed", String(player.autoplay));
  e.panel.classList.toggle("on", document.documentElement.classList.contains("panel-open"));
  const facts = streamFacts(t);
  setKids(e.fmt, facts.length ? [sourceIcon(t.path), ...facts.flatMap((f) => [" \u00b7 ", f])] : null);
  box.classList.toggle("is-playing", playing);
  if (box.hidden || box.classList.contains("np-leave")) {
    box.classList.remove("np-leave");
    box.hidden = false;
    replay(box, swapping ? "np-swap" : "np-enter"); // from the pill: a quick crossfade, not the grow
    document.dispatchEvent(new CustomEvent("codetta:player")); // the desktop layout makes room (and opens its panel)
  }
  if (ps.host) renderPlayerSheet(); // the panel's Up next and lyrics follow the song
  npProgress();
}

/** The small player has room for the line being sung above it: the new design on a phone, unless switched off. */
const pillSings = () => { const c = document.documentElement.classList; return c.contains("look") && !c.contains("desk") && shows("player:pill"); };

/** The strip above the small player: up from just before the first line until the last one is sung. */
function npLyric() {
  const t = player.track, a = player.audio;
  if (!np.built || !t || !a) return;
  const on = pillSings();
  if (on && !a.paused) loadLyrics();
  // Found online: only when it's surely this recording, or the lines come at the wrong time.
  const mine = on && lyr.path === t.path && lyr.lines.length && (!lyr.data?.unsaved || lyr.found.get(t.path)?.exact);
  const lines = lyr.lines, at = a.currentTime + 0.15;
  if (!mine || at < lines[0].t - 3 || at > (lines[lines.length - 1].end ?? Infinity) + 3) { np.els.sing.show(null); return; }
  const i = lineAt(lines, at), start = lines[i]?.t ?? at, end = lines[i + 1]?.t ?? at + 5;
  np.els.sing.show({ key: `${t.path}:${i}`, text: lines[i]?.text || "", secs: end - start, elapsed: at - start });
}

function npProgress() {
  const a = player.audio;
  psProgress();
  npLyric();
  if (!np.built || !a || player.seeking) return;
  const d = a.duration;
  np.els.seek.value = d ? String(Math.round((a.currentTime / d) * 1000)) : "0";
  np.els.seek.style.setProperty("--pos", d ? `${(a.currentTime / d) * 100}%` : "0%");
  np.els.time.textContent = d ? `${fmtDuration(a.currentTime)} / ${fmtDuration(d)}` : "";
  if (ps.host) psLyricsTick(); // the desktop panel's lyrics follow along with the player closed
}

// ---- The full player: big cover, controls, Up next and (synced) lyrics -------------------------------

// The player shows "now" (the cover, big); Lyrics and Up next open beside it on a desktop, and take the
// screen over on a phone. A second tap on their button closes them again.
const ps = { tab: "now", els: null, washFor: null, host: null }; // host: the desktop panel's two boxes
const lyr = { path: null, data: null, lines: [], current: -1, word: -1, frame: 0, userScroll: 0,
  found: new Map(), declined: new Set() }; // what LRCLIB had for a song this visit, and the songs you said "not now" for

/** The lyrics are on screen: the player's Lyrics view, or the desktop panel. */
const lyricsShowing = () => ($("#player-dialog")?.open ? ps.tab === "lyrics" : !!ps.host);

async function loadLyrics() {
  const t = player.track;
  if (!t || lyr.path === t.path) return;
  lyr.path = t.path; lyr.data = null; lyr.lines = []; lyr.current = -1;
  renderLyrics();
  try {
    const d = await api("GET", `/api/lyrics?path=${encodeURIComponent(t.path)}`);
    if (lyr.path !== t.path) return; // the track changed meanwhile
    lyr.data = d;
    lyr.lines = d.synced ? parseLrc(d.lyrics) : [];
  } catch { lyr.data = { lyrics: "", synced: false, error: true }; }
  renderLyrics();
  findLyrics();
}

/** A song with no lyrics of its own, with the lyrics (or the line above the small player) on screen: ask LRCLIB (when that's switched on)
 *  and show what it has. Nothing is written until you say so. */
async function findLyrics() {
  const t = player.track, d = lyr.data;
  if (t && d && lyr.path === t.path) keepFound(d, t); // found for the small player earlier
  if (!t || !d || lyr.path !== t.path || d.lyrics || d.error || d.looking || d.looked || !state.status?.lyrics_lookup || !(lyricsShowing() || pillSings())) return;
  let r = lyr.found.get(t.path);
  if (r === undefined) {
    d.looking = true;
    renderLyrics();
    try {
      const res = await api("GET", `/api/lyrics/lookup?path=${encodeURIComponent(t.path)}`);
      r = res.found ? res.result : null;
      lyr.found.set(t.path, r);
    } catch { r = null; } // offline, or a song without an artist and title: the usual message
    d.looking = false;
  }
  d.looked = true;
  const text = r?.synced || r?.plain || "";
  if (text) {
    d.lyrics = text; d.synced = !!r.synced; d.unsaved = true;
    if (lyr.data === d) lyr.lines = d.synced ? parseLrc(text) : [];
  } else d.instrumental = !!r?.instrumental;
  if (lyr.data === d) renderLyrics();
  keepFound(d, t);
}

/** Settings → Listening → Lyrics found online: Save them. Only a sure match (the same artist, title and length);
 *  anything less certain still asks. And only once you open the lyrics: the line above the small player looks
 *  them up too, but playing a song never writes to its file by itself. */
function keepFound(d, t) {
  if (!d.unsaved || d.saving || !lyricsShowing() || !lyr.found.get(t.path)?.exact || lyricsFound() !== "auto" || isListener() || lyr.declined.has(t.path)) return;
  d.saving = true;
  saveFound(d, t, lyricsSave(), { auto: true }).catch(() => { /* the note stays: Save lyrics by hand */ });
}

/** Keep lyrics found on LRCLIB: where Settings → Listening → Save lyrics says, or where you picked. */
async function saveFound(d, t, where, { auto = false } = {}) {
  const res = await api("POST", "/api/lyrics/save", { path: t.path, lyrics: d.lyrics, where });
  delete d.unsaved; d.source = res.source;
  lyr.found.delete(t.path);
  const how = { tag: "in the song", lrc: "as a .lrc file", txt: "as a .txt file", both: "in the song and as a .lrc file" }[where];
  toast(tr(auto ? "Lyrics found and saved {how}. Activity can undo it." : "Lyrics saved {how}. Activity can undo it.", { how: tr(how) }), "success");
  if (lyr.data === d) renderLyrics();
}

/** Above lyrics that came from LRCLIB and aren't in the file: keep them, or not. */
function foundNote(d) {
  const t = player.track;
  if (!d.unsaved || !t) return null;
  if (isListener() || lyr.declined.has(t.path) || lyricsFound() === "show") return h("p", { class: "ps-found-from" }, "Lyrics from LRCLIB");
  const pick = (where) => async () => {
    save.disabled = true;
    try { await saveFound(d, t, where); } catch (err) { toast(err.message, "error"); save.disabled = false; }
  };
  const save = h("button", { class: "ps-found-btn primary", type: "button", onclick: pick(lyricsSave()) }, "Save lyrics");
  const no = h("button", { class: "ps-found-btn", type: "button", onclick: () => { lyr.declined.add(t.path); if (lyr.data === d) renderLyrics(); } }, "Not now");
  const other = h("button", { class: "ps-found-btn ps-found-more", type: "button", "aria-label": "Save as…", title: "Save as…",
    onclick: () => openToolsMenu(other, [
      { group: "Save lyrics", icon: "tag", label: "In the song", run: pick("tag") },
      { icon: "note", label: "As a .lrc file", run: pick("lrc") },
      { icon: "note", label: "As a .txt file", run: pick("txt") },
      { icon: "copy", label: "In the song and as .lrc", run: pick("both") },
    ]) }, icon("more"));
  return h("div", { class: "ps-found", role: "status" },
    h("span", { class: "ps-found-text" }, d.synced ? "Synced lyrics found on LRCLIB. Save them with this song?" : "Lyrics found on LRCLIB. Save them with this song?"),
    h("span", { class: "ps-found-actions" }, save, other, no));
}

/** For whoever looks after the music: add the words, or time them. */
const timeButton = (label) => h("div", { class: "ps-time-it" }, h("button", { class: "ps-found-btn", type: "button", onclick: () => player.track && openTapTime(player.track) }, label));

document.addEventListener("codetta:lyrics-changed", (e) => { // saved for the song playing: show them at once
  const { paths } = e.detail || {};
  if (!player.track || (paths && !paths.includes(player.track.path))) return;
  lyr.path = null;
  lyr.found.delete(player.track.path);
  if (ps.els) loadLyrics(); else npLyric();
});

function renderLyrics() {
  if (!ps.els) return;
  showLyricLine();
  const box = ps.els.lyrics;
  const d = lyr.data;
  if (!d) { setKids(box, h("p", { class: "ps-empty" }, h("span", { class: "spinner", "aria-hidden": "true" }), " Loading lyrics…")); return; }
  if (d.looking) { setKids(box, h("p", { class: "ps-empty" }, h("span", { class: "spinner", "aria-hidden": "true" }), " Looking for lyrics…")); return; }
  if (!d.lyrics) {
    const none = d.error ? "Couldn't load the lyrics."
      : d.instrumental ? "LRCLIB lists this song as instrumental."
      : d.looked && lyr.found.has(lyr.path) ? "No lyrics in this file, and none found on LRCLIB."
      : isListener() ? "No lyrics for this song yet."
      : "No lyrics for this song yet.";
    setKids(box, h("p", { class: "ps-empty" }, none), !d.error && !d.instrumental && !isListener() ? timeButton("Add lyrics") : null);
    return;
  }
  const note = foundNote(d) || (!lyr.lines.length && !isListener() ? timeButton("Tap to time") : null);
  const kids = (el) => (note ? [note, el] : [el]);
  if (!lyr.lines.length) { setKids(box, kids(h("div", { class: "ps-plain", dir: "auto" }, d.lyrics.replace(/\[[a-z]+:[^\]]*\]\s*/gi, "").replace(/<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>/g, "")))); return; }
  setKids(box, kids(h("ol", { class: "ps-lines" }, lyr.lines.map((l, i) => h("li", {
    class: `ps-line${l.words.length ? " by-word" : ""}`, dataset: { i: String(i) }, dir: "auto",
    onclick: () => { if (player.audio) player.audio.currentTime = l.t + 0.01; },
  }, l.words.length ? l.words.map((w) => h("span", { class: "ps-word" }, w.text)) : "♪")))));
  lyr.current = -1; lyr.word = -1;
  psLyricsTick();
}

/** The one line under the title: there only for lyrics that follow the song. */
function showLyricLine() {
  const line = ps.els?.lyricLine;
  if (line) line.hidden = !lyr.lines.length;
}

/** Highlight the line being sung, and the word within it, and keep the line in view (unless
 *  you've just scrolled yourself). Called as the song moves on; while it plays with the lyrics
 *  open, it keeps itself going every frame so the words fill smoothly. */
function psLyricsTick() {
  if (!ps.els || !lyr.lines.length || !player.audio) return;
  const t = player.audio.currentTime;
  const idx = lineAt(lyr.lines, t + 0.15);
  const items = ps.els.lyrics.querySelectorAll(".ps-line");
  if (idx !== lyr.current && ps.els.lyricLine) {
    ps.els.lyricLine.querySelector("span").textContent = lyr.lines[idx]?.text || "\u266a";
  }
  if (idx !== lyr.current) {
    const was = items[lyr.current];
    if (was) { was.classList.remove("current"); for (const w of was.children) { w.classList.remove("sung", "singing"); w.style.removeProperty("--p"); } }
    lyr.current = idx; lyr.word = -1;
    const el = items[idx];
    if (el) {
      el.classList.add("current");
      if ((ps.tab === "lyrics" || ps.host) && Date.now() - lyr.userScroll > 2500) {
        // Scroll the lyrics panel only (scrollIntoView would move the whole sheet too).
        const panel = ps.els.lyrics;
        const top = el.offsetTop - (panel.clientHeight - el.offsetHeight) / 2; // the panel is the lines' offsetParent
        panel.scrollTo({ top: Math.max(0, top), behavior: lyr.jump || reducedMotion() ? "auto" : "smooth" });
        lyr.jump = false;
      }
    }
  }
  const line = lyr.lines[idx], el = items[idx];
  if (line?.words.length && el) {
    const { word, part } = wordAt(line, t);
    const spans = el.children;
    if (word !== lyr.word) { // only touch the page when the word changes
      for (let i = 0; i < spans.length; i++) {
        spans[i].classList.toggle("sung", i < word);
        spans[i].classList.toggle("singing", i === word);
        if (i !== word) spans[i].style.removeProperty("--p");
      }
      lyr.word = word;
    }
    // The word fills as it's sung, in steps of a tenth: smooth to the eye, and the page is only
    // touched when the step changes. With reduced motion it just lights up whole.
    const fill = reducedMotion() ? "100%" : `${Math.round(part * 10) * 10}%`;
    if (spans[word] && spans[word].style.getPropertyValue("--p") !== fill) spans[word].style.setProperty("--p", fill);
  }
  clearTimeout(lyr.frame);
  lyr.frame = 0;
  const following = lyricsShowing() && !player.audio.paused && !document.hidden;
  // About 20 looks a second while a song plays with its lyrics open; nothing at all otherwise.
  if (following && lyr.lines.some((l) => l.words.length)) lyr.frame = setTimeout(psLyricsTick, 50);
}

function psBuild() {
  if (ps.els) return;
  const e = {};
  e.cover = h("div", { class: "ps-cover" }); // a tap shows the cover by itself, full size
  e.cover.addEventListener("click", () => { const t = player.track; if (t?.art) openCoverView(artUrlFor(t), { title: first(t, "album"), preview: artUrlFor(t, BIG) }); });
  e.title = h("strong", { class: "ps-title", dir: "auto" });
  e.artist = h("span", { class: "ps-artist", dir: "auto" });
  e.from = h("button", { class: "link-btn ps-from", type: "button", onclick: async () => {
    const t = player.track;
    if (!t) return;
    let id = null;
    try { id = (await api("GET", `/api/yours/album-of?song=${encodeURIComponent(t.path)}`)).id; } catch { /* use its folder */ }
    closeDialog($("#player-dialog"));
    if (id) navigate(`${YOURS}album:${id}`);
    else { const folder = trackFolder(t); if (folder != null) navigate(folder); }
  } });
  e.seek = h("input", { class: "np-seek ps-seek", type: "range", min: "0", max: "1000", value: "0", step: "1", "aria-label": "Position in the song" });
  e.seek.addEventListener("input", () => { player.seeking = true; });
  e.seek.addEventListener("change", () => {
    const a = player.audio;
    if (a?.duration) a.currentTime = (e.seek.value / 1000) * a.duration;
    player.seeking = false;
  });
  letGo(e.seek);
  e.now = h("span", { class: "ps-time" });
  e.left = h("span", { class: "ps-time" });
  e.shuffle = h("button", { class: "ps-btn ps-shuffle", type: "button", "aria-label": "Shuffle", onclick: nextShuffle }, icon("shuffle"));
  e.autoplay = h("button", { class: "ps-btn ps-autoplay", type: "button", "aria-label": "Autoplay", title: "Autoplay: keep playing similar songs when the queue ends",
    onclick: () => setAutoplay(!player.autoplay) }, icon("autoplay"));
  e.prev = h("button", { class: "ps-btn", type: "button", "aria-label": "Previous song", onclick: playPrev }, icon("prev"));
  e.play = h("button", { class: "ps-btn ps-play", type: "button", onclick: () => player.track && togglePlay(player.track) });
  e.next = h("button", { class: "ps-btn", type: "button", "aria-label": "Next song", onclick: playNext }, icon("next"));
  const rest = "now"; // where a second tap on Lyrics (or Up next) goes back to
  e.lyricsBtn = h("button", { class: "ps-btn ps-tabbtn", type: "button", "aria-label": "Lyrics", onclick: () => psTab(ps.tab === "lyrics" ? rest : "lyrics") }, icon("lyrics"));
  e.queueBtn = h("button", { class: "ps-btn ps-tabbtn", type: "button", "aria-label": "Up next", onclick: () => psTab(ps.tab === "queue" ? rest : "queue") }, icon("queue"));
  e.sleep = sleepButton("ps-btn ps-tabbtn ps-sleep");
  e.more = h("button", { class: "ps-btn ps-tabbtn ps-more", type: "button", "aria-label": "More for this song", title: "More for this song", "aria-haspopup": "menu",
    onclick: () => player.track && openPlayingMenu(e.more) }, icon("more"));
  // The line being sung, under the title: tap it for the full lyrics.
  e.lyricLine = h("button", { class: "ps-lyricline", type: "button", hidden: true, "aria-label": "Open the lyrics", onclick: () => psTab("lyrics") },
    h("b", { "aria-hidden": "true" }, "\u266a"), h("span", { dir: "auto" }));
  e.fmt = h("span", { class: "ps-fmt" });
  e.queue = h("div", { class: "ps-panel ps-queue" });
  setupQueueSwipes(e.queue);
  setupHoldDrag(e.queue, { rows: ".ps-item[data-qi]", can: () => !qs.picked && waiting().length > 1, skip: ".ps-grip, .ps-remove", begin: (start, row, over) => queueDrag(start, row, row, over) });
  e.lyrics = h("div", { class: "ps-panel ps-lyrics" });
  for (const ev of ["wheel", "touchmove"]) e.lyrics.addEventListener(ev, () => { lyr.userScroll = Date.now(); }, { passive: true });
  // The cover's own box takes the height the rest leaves (see app.css), so the spare room goes to the cover.
  const top = h("div", { class: "ps-top" }, h("div", { class: "ps-coverbox" }, e.cover),
    h("div", { class: "ps-meta" }, h("div", { class: "ps-title-row" }, e.title, e.heart = h("span", { class: "ps-heart" })), e.artist, e.from));
  // The player itself fills the window; Learn more is below it, with an arrow at the bottom (songcards.js).
  e.cards = h("div", { class: "ps-cards" });
  setKids($("#player-body"), h("div", { class: "ps-screen" }, top, e.lyricLine, e.queue, e.lyrics,
    h("div", { class: "ps-seekrow" }, e.now, e.seek, e.left, e.fmt),
    // Everything about what plays next on one row; the two panels below.
    h("div", { class: "ps-controls" }, e.shuffle, e.prev, e.play, e.next, e.autoplay),
    h("div", { class: "ps-foot" }, e.lyricsBtn, e.queueBtn, e.sleep, e.more)), e.cards);
  // Scrolled down to the cards: the song and Play, in the bar at the top.
  e.miniArt = h("span", { class: "ps-mini-art" });
  e.miniTitle = h("b", { dir: "auto", translate: "no" });
  e.miniArtist = h("span", { dir: "auto", translate: "no" });
  e.miniPlay = h("button", { class: "ps-btn", type: "button", onclick: () => player.track && togglePlay(player.track) });
  $("#player-dialog .ps-grabber").after(h("div", { class: "ps-mini" },
    h("button", { class: "ps-mini-main", type: "button", title: "Back to the player",
      onclick: () => glide(false) }, e.miniArt, h("span", { class: "ps-mini-text" }, e.miniTitle, e.miniArtist)),
    e.miniPlay));
  $(".ps-screen", $("#player-body")).append(setupSongCards(e.cards, $("#player-body")));
  // Closing the player hands the two lists back to the desktop panel.
  $("#player-dialog").addEventListener("close", () => { dockPanel(); renderPlayerSheet(); });
  psSwipes($("#player-dialog"));
  feels(e.prev, -1); feels(e.next, 1);
  for (const b of [e.shuffle, e.autoplay, e.lyricsBtn, e.queueBtn, e.sleep, e.more]) feels(b);
  ps.els = e;
  if (lyr.path) renderLyrics(); // loaded already, for the line above the small player
  showSleep();
}

/** The desktop's right panel: ``{queue, lyrics}`` to show Up next and the lyrics in while the player
 *  is closed (the same two lists the player shows: they move between the two), or null. */
export function hostPanel(host) {
  ps.host = host;
  if (host && player.track) psBuild();
  dockPanel();
  renderPlayerSheet();
}

/** Put the two lists where they belong: in the player while it's open, else in the panel. */
function dockPanel() {
  const e = ps.els;
  if (!e) return;
  const open = $("#player-dialog")?.open;
  if (ps.host && !open) {
    if (e.queue.parentElement !== ps.host.queue) ps.host.queue.append(e.queue);
    if (e.lyrics.parentElement !== ps.host.lyrics) ps.host.lyrics.append(e.lyrics);
    e.queue.hidden = false; e.lyrics.hidden = false;
    lyr.current = -1; // drawn in a new place: find the line again
  } else if (e.queue.parentElement !== e.lyricLine.parentElement) {
    e.lyricLine.after(e.queue, e.lyrics);
  }
}

/** Another view, with the player open: it glides there (js/glide.js). */
const psTab = (tab) => glideViews(ps.els, () => showTab(tab));

function showTab(tab) {
  ps.tab = tab;
  $("#player-body").scrollTop = 0;
  renderPlayerSheet();
  if (tab === "lyrics") {
    lyr.jump = true; // straight to the line being sung, not scrolling down to it
    loadLyrics();
    findLyrics(); // already loaded with nothing in the file: now that they're on screen, look them up
    lyr.current = -1; lyr.userScroll = 0; // now that the panel shows, bring the line being sung into view
    psLyricsTick();
  }
}

function openPlayerSheet() {
  if (!player.track) return;
  psBuild();
  openDialog($("#player-dialog"));
  dockPanel();
  renderPlayerSheet();
}

function renderPlayerSheet() {
  const d = $("#player-dialog");
  if (ps.host && player.track && !ps.els) { psBuild(); dockPanel(); }
  if (!ps.els || !player.track) return;
  if (!d?.open) { // the player is closed: only the desktop panel (if there is one) shows the lists
    if (ps.host) { dockPanel(); drawQueue(ps.els); loadLyrics(); findLyrics(); psLyricsTick(); }
    return;
  }
  const e = ps.els;
  const t = player.track;
  const playing = player.audio && !player.audio.paused;
  // The cover at its own shape. The shape stays while the same cover is redrawn, so it doesn't jump.
  if (!t.art) { e.cover.classList.remove("cover-shape"); e.cover.style.removeProperty("--ar"); }
  // The same cover stays put (a pause redraws the sheet): only a new one is swapped in.
  const shown = e.cover.querySelector("img")?.getAttribute("src");
  if (!t.art || shown !== artUrlFor(t, BIG)) setKids(e.cover, t.art ? bigCover(t) : icon("note"));
  // While the big one comes, the small one the mini player already has, filling the box: never an
  // empty square, or a picture drawn top to bottom.
  if (t.art) e.cover.style.setProperty("--ps-thumb", `url("${artUrlFor(t, THUMB)}")`); else e.cover.style.removeProperty("--ps-thumb");
  animate(e.cover, t.path, { main: true }); // the album's animated cover, if it has one
  e.cover.classList.toggle("has-art", !!t.art);
  e.cover.classList.toggle("playing", !!playing);
  e.title.textContent = first(t, "title") || t.name;
  if (e.heart.dataset.path !== t.path) { // the same button while the song plays, so its pop isn't cut short
    if (e.heart.dataset.path) easeIn(e.title, e.artist, e.from);
    e.heart.dataset.path = t.path;
    setKids(e.heart, heartButton("song", t.path, first(t, "title") || t.name));
  }
  const credit = (t.tags.artist || []).join(", ");
  setKids(e.artist, credit ? artistButton(credit, t.tags.artist || [], { before: () => closeDialog($("#player-dialog")), plain: true, home: true, pictures: 20, faces: t.tags.artists }) : "");
  // The album of the song that's playing, not of the one the queue started from: Autoplay and
  // playlists move from album to album.
  const from = player.track ? first(player.track, "album") || (trackFolder(player.track) || "").split("/").pop() : "";
  e.from.textContent = from ? `From ${from}` : "";
  e.from.hidden = !from;
  swapIcon(e.play, playing ? "pause" : "play");
  e.play.setAttribute("aria-label", playing ? "Pause" : "Play");
  swapIcon(e.miniPlay, playing ? "pause" : "play");
  e.miniPlay.setAttribute("aria-label", playing ? "Pause" : "Play");
  e.miniTitle.textContent = first(t, "title") || t.name;
  e.miniArtist.textContent = credit;
  setKids(e.miniArt, t.art ? h("img", { src: artUrlFor(t, THUMB), alt: "" }) : icon("note"));
  e.shuffle.classList.toggle("on", player.shuffle);
  e.shuffle.setAttribute("aria-pressed", String(player.shuffle));
  shuffleLook(e.shuffle);
  e.autoplay.classList.toggle("on", player.autoplay);
  e.autoplay.setAttribute("aria-pressed", String(player.autoplay));
  e.next.disabled = !canGoOn();
  e.lyricsBtn.classList.toggle("on", ps.tab === "lyrics");
  e.lyricsBtn.setAttribute("aria-pressed", String(ps.tab === "lyrics"));
  e.queueBtn.classList.toggle("on", ps.tab === "queue");
  e.queueBtn.setAttribute("aria-pressed", String(ps.tab === "queue"));
  d.classList.add("ps-app");
  d.classList.toggle("now-mode", ps.tab === "now");
  d.classList.toggle("queue-mode", ps.tab === "queue");
  d.classList.toggle("lyrics-mode", ps.tab === "lyrics");
  const facts = streamFacts(t);
  setKids(e.fmt, facts.length ? [sourceIcon(t.path), ...facts.flatMap((f) => [" \u00b7 ", f])] : null);
  showSongCards(t);
  loadLyrics(); // the line being sung shows under the title
  if (ps.washFor !== t.path) {
    ps.washFor = t.path;
    colourSheet(d, t);
  }
  e.queue.hidden = ps.tab !== "queue";
  e.lyrics.hidden = ps.tab !== "lyrics";
  drawQueue(e);
  psProgress();
}

// ---- Up next -------------------------------------------------------------------------------------------

const qs = { picked: null }; // while selecting: the chosen songs (their ``qi``); null otherwise

function queueSelect(on) {
  qs.picked = on ? new Set() : null;
  renderPlayerSheet();
}

const chosenSongs = () => waiting().filter((qi) => qs.picked?.has(qi));

function queuePill() {
  const done = (run) => () => { run(chosenSongs()); queueSelect(false); };
  return { count: qs.picked.size, clear: () => queueSelect(false),
    actions: [["next", "Play next", done(queueToNext), { main: true }],
      ["plus", "Add to…", (at) => openAddTo(at, chosenSongs().map((qi) => player.queue[qi].path))],
      ["trash", "Remove from the queue", done(queueDrop)]],
    more: () => [{ icon: "selectall", label: "Select all", run: () => { qs.picked = new Set(waiting()); renderPlayerSheet(); } },
      { icon: "heart", label: "Add to favourites", run: async () => {
        const paths = chosenSongs().map((qi) => player.queue[qi].path);
        try { favouritesChanged(await api("POST", "/api/yours/star", { paths, on: true })); markSongs(paths, true); toast("Added to favourites", "success"); }
        catch (err) { toast(err.message, "error"); }
      } }] };
}

/** Ctrl-click (or Select) on a waiting song: a function that chooses it, or null. */
export function queuePick(el) {
  const row = el.closest?.(".ps-queue .ps-item[data-qi]");
  if (!row) return null;
  const qi = Number(row.dataset.qi);
  return (range) => {
    qs.picked ||= new Set();
    const list = waiting(), from = list.indexOf(qs.last), to = list.indexOf(qi);
    if (range && from >= 0 && to >= 0) for (const x of list.slice(Math.min(from, to), Math.max(from, to) + 1)) qs.picked.add(x);
    else if (qs.picked.has(qi)) qs.picked.delete(qi); else qs.picked.add(qi);
    qs.last = qi;
    if (!qs.picked.size) qs.picked = null;
    renderPlayerSheet();
  };
}

/** What decides the queue right now: how your songs play, and how Autoplay goes on after them (unless its songs
 *  are in the list already, under a heading that says the same). */
function modeLine(autoBelow = false) {
  const smart = player.shuffle && player.smart;
  const part = (ico, ...text) => h("span", { class: "ps-mode" }, icon(ico), h("span", {}, ...text));
  return h("div", { class: "ps-modes" },
    part(smart ? "spark" : player.shuffle ? "shuffle" : "queue", h("span", {}, smart ? "Smart shuffle" : player.shuffle ? "Shuffle" : "Normal")),
    autoBelow ? null : player.autoplay ? part("autoplay", h("span", {}, "Autoplay"), ": ", h("span", {}, AUTOPLAY_MODES[autoplayMode()])) : part("autoplay", h("span", {}, "Autoplay off")));
}

/** The line above the list: Select, or (while selecting) how many are chosen and what to do with them. */
function queueHead(upcoming, inPanel, autoBelow) {
  if (!qs.picked) {
    return h("div", { class: "ps-qhead" }, h("div", { class: "ps-qname" }, h("span", { class: "ps-qtitle" }, "Up next"), modeLine(autoBelow)),
      h("button", { class: "ps-qbtn", type: "button", onclick: () => queueSelect(true) }, "Select"), queueMore());
  }
  const n = qs.picked.size, all = n === upcoming.length;
  const chosen = () => [...qs.picked];
  const act = (label, ico, run) => h("button", { class: "ps-qbtn ps-qact", type: "button", disabled: !n, onclick: run }, icon(ico), label);
  return h("div", { class: "ps-qhead selecting" },
    h("span", { class: "ps-qtitle", "aria-live": "polite" }, `${n} selected`),
    h("button", { class: "ps-qbtn", type: "button", onclick: () => { qs.picked = new Set(all ? [] : upcoming); renderPlayerSheet(); } }, all ? "Select none" : "Select all"),
    h("button", { class: "ps-qbtn strong", type: "button", onclick: () => queueSelect(false) }, "Done"),
    inPanel ? null : h("div", { class: "ps-qacts" },
      act("Play next", "next", () => { queueToNext(chosen()); queueSelect(false); }),
      act("Add to…", "plus", (ev) => openAddTo(ev.currentTarget, waiting().filter((qi) => qs.picked.has(qi)).map((qi) => player.queue[qi].path))),
      act("Remove", "close", () => { queueDrop(chosen()); queueSelect(false); })));
}

/** Up next's ⋯: the whole list at once. */
function queueMore() {
  const btn = h("button", { class: "icon-btn ps-qmore", type: "button", "aria-label": "More for Up next", title: "More for Up next", "aria-haspopup": "menu" }, icon("more"));
  btn.addEventListener("click", () => openToolsMenu(btn, [
    { icon: "plus", label: "Save as a playlist…", title: "The song playing and everything after it", run: () => newPlaylist([player.track.path, ...waiting().map((qi) => player.queue[qi].path)]) },
    { icon: "takeout", label: "Clear Up next", run: () => queueDrop(waiting()) }]));
  return btn;
}

/** Up next: what plays after this song. Tap one to jump there, drag it by its grip to move it, × to
 *  take it out; a long press (or right-click) has the rest, or moves it if you keep holding, and Select works on several at once.
 *  Autoplay's songs are marked. */
function drawQueue(e) {
  if (e.queue.querySelector(".drag-active")) return; // a song is being moved: drawn again when it's let go
  const upcoming = waiting();
  if (qs.picked) { // songs that have played or gone since are no longer chosen
    for (const qi of [...qs.picked]) if (!upcoming.includes(qi)) qs.picked.delete(qi);
    if (!upcoming.length) qs.picked = null;
  }
  const inPanel = !!ps.host && !$("#player-dialog")?.open; // beside the page: the pill has the buttons (js/multiselect.js)
  const firstAuto = upcoming.findIndex((qi) => player.queue[qi].auto);
  showPill("queue", inPanel && qs.picked?.size ? queuePill() : null);
  const picked = player.picked || "mix";
  const autoHead = () => h("li", { class: "ps-auto-head" },
    h("span", { class: "ps-auto-title" }, icon("autoplay"), "Autoplay"),
    modeButton(),
    h("span", { class: "ps-auto-sub" },
      !player.because ? null
        : picked === "artist" ? h("span", {}, tr("More by {x}", { x: player.because }))
          : picked === "genre" ? h("span", {}, tr("The same genre as {x}", { x: player.because }))
            : h("span", {}, `Similar to ${player.because}`),
      player.because && player.source && picked !== "artist" && picked !== "genre" ? " · " : null,
      player.source && picked !== "artist" && picked !== "genre" ? h("span", {}, `from ${player.source}`) : null));
  const empty = player.autoplay
    ? (player.extending ? "Finding similar songs…" : "Autoplay picks similar songs from your library when this one ends.")
    : "Nothing after this one. Play a song in another album to queue it up, or turn on Autoplay.";
  const row = (qi, k) => {
    const x = player.queue[qi];
    const name = first(x, "title") || x.name;
    const mark = x.added ? h("span", { class: "ps-added-mark", title: "Added by smart shuffle" }, icon("sparkle"), h("span", { class: "visually-hidden" }, "Added by smart shuffle")) : null;
    const text = [h("span", { class: "ps-item-name" }, h("span", { class: "ps-item-title", dir: "auto" }, name), mark), artistName((x.tags.artist || []).join(", "), qs.picked ? [] : x.tags.artist, "ps-item-artist")];
    if (qs.picked) {
      const on = qs.picked.has(qi);
      return h("li", { class: `ps-item picking${on ? " picked" : ""}`, dataset: { qi: String(qi) } },
        h("button", { class: "ps-item-main", type: "button", "aria-pressed": String(on),
          onclick: () => { if (on) qs.picked.delete(qi); else qs.picked.add(qi); renderPlayerSheet(); } },
          h("span", { class: "ps-tick", "aria-hidden": "true" }, on ? icon("check") : null), h("span", { class: "ps-item-text" }, text)));
    }
    const grip = h("button", { class: "ps-grip", type: "button", "aria-label": `Move ${name}`, title: "Drag to move it (or use the arrow keys)" }, icon("grip"));
    grip.addEventListener("pointerdown", (ev) => { if (ev.button === 0) { ev.preventDefault(); queueDrag(ev, grip.closest(".ps-item"), grip); } });
    grip.addEventListener("keydown", (ev) => {
      if (ev.key !== "ArrowUp" && ev.key !== "ArrowDown") return;
      ev.preventDefault();
      const to = k + (ev.key === "ArrowUp" ? -1 : 1);
      queueMove(k, to);
      e.queue.querySelector(`.ps-item[data-qi="${qi}"] .ps-grip`)?.focus(); // the list was redrawn: stay on this song
    });
    return h("li", { class: x.added ? "ps-item ps-added" : "ps-item", dataset: { qi: String(qi) } },
      h("button", { class: "ps-item-main", type: "button", onclick: () => queueJump(qi) }, text),
      h("button", { class: "icon-btn ps-remove", type: "button", "aria-label": `Remove ${name} from the queue`, onclick: () => queueDrop([qi]) }, icon("close")),
      grip);
  };
  setKids(e.queue, upcoming.length
    ? [queueHead(upcoming, inPanel, firstAuto >= 0), h("ol", { class: "ps-list" }, upcoming.flatMap((qi, k) => (k === firstAuto ? [autoHead(), row(qi, k)] : [row(qi, k)])))]
    : [h("div", { class: "ps-qhead" }, h("div", { class: "ps-qname" }, h("span", { class: "ps-qtitle" }, "Up next"), modeLine())), h("p", { class: "ps-empty" }, empty)]);
}

/** The shuffle button's look and name: plain, or smart (a small spark on it). */
function shuffleLook(btn) {
  const smart = player.shuffle && player.smart;
  btn.classList.toggle("smart", smart);
  if (!btn.querySelector(".smart-spark")) btn.append(h("span", { class: "smart-spark", "aria-hidden": "true" }, icon("sparkle")));
  const name = smart ? "Smart shuffle" : "Shuffle";
  btn.setAttribute("aria-label", name);
  btn.title = smart ? "Smart shuffle: your list in random order, with songs that fit mixed in" : name;
}

/** In Up next's Autoplay heading: how it's picking, and a menu to pick another way. */
function modeButton() {
  const btn = h("button", { class: "ps-auto-mode", type: "button", "aria-haspopup": "menu", title: "How Autoplay picks songs" },
    h("span", {}, AUTOPLAY_MODES[autoplayMode()]), icon("chevron"));
  btn.addEventListener("click", () => openToolsMenu(btn, autoplayModes().map((m) => ({
    icon: m === autoplayMode() ? "check" : "autoplay", label: AUTOPLAY_MODES[m], title: AUTOPLAY_MODE_NOTES[m], run: () => setAutoplayMode(m) }))));
  return btn;
}

/** Drag a waiting song (mouse or finger; ``held``, its grip or the row itself, gets the pointer): it follows the pointer, the others make room,
 *  and the list scrolls when the pointer nears its top or bottom. */
function queueDrag(ev, row, held, over = null) {
  const list = row.closest(".ps-list"), was = waiting().join();
  // Whichever box around the list is the one that scrolls (the player's panel, or the desktop's).
  const boxes = [row.closest(".ps-panel"), row.closest(".rpanel-queue")].filter(Boolean);
  const scroller = boxes.find((b) => b.scrollHeight > b.clientHeight + 1) || boxes[0] || list;
  const rows = [...list.querySelectorAll(".ps-item")];
  const from = rows.indexOf(row);
  if (from < 0) return;
  const rects = rows.map((r) => r.getBoundingClientRect()); // where everything was when the drag began
  const mids = rects.map((r) => r.top + r.height / 2);
  const step = rects[from].height;
  const scroll0 = scroller.scrollTop, y0 = ev.clientY;
  let y = y0, to = from, frame = 0;
  row.classList.add("dragging");
  list.classList.add("drag-active");
  try { held.setPointerCapture(ev.pointerId); } catch { /* the pointer has gone already */ }
  const update = () => {
    const dy = y - y0 + (scroller.scrollTop - scroll0);
    row.style.transform = `translateY(${dy}px)`;
    const mid = mids[from] + dy;
    to = from;
    for (let i = 0; i < rows.length; i++) {
      if (i < from && mid < mids[i]) to = Math.min(to, i);
      if (i > from && mid > mids[i]) to = Math.max(to, i);
    }
    rows.forEach((r, i) => {
      if (i === from) return;
      const shift = from < to && i > from && i <= to ? -step : from > to && i >= to && i < from ? step : 0;
      r.style.transform = shift ? `translateY(${shift}px)` : "";
    });
  };
  const edge = () => {
    const box = scroller.getBoundingClientRect();
    const zone = 56;
    const v = y < box.top + zone ? -(box.top + zone - y) / 5 : y > box.bottom - zone ? (y - (box.bottom - zone)) / 5 : 0;
    if (v) { scroller.scrollTop += v; update(); }
    frame = requestAnimationFrame(edge);
  };
  frame = requestAnimationFrame(edge);
  const move = (e2) => { if (e2.pointerId === ev.pointerId) { y = e2.clientY; update(); } };
  const esc = (e2) => { if (e2.key === "Escape") { e2.preventDefault(); e2.stopPropagation(); end(null); } };
  const end = (e2) => {
    if (e2 && e2.pointerId !== ev.pointerId) return;
    cancelAnimationFrame(frame);
    for (const [type, fn] of [["pointermove", move], ["pointerup", end], ["pointercancel", end]]) document.removeEventListener(type, fn);
    document.removeEventListener("keydown", esc, true);
    list.classList.remove("drag-active");
    for (const r of rows) { r.style.transform = ""; r.classList.remove("dragging"); }
    over?.();
    // Unless another song started meanwhile: the list isn't the one it was picked up from.
    if (e2?.type === "pointerup" && to !== from && waiting().join() === was) queueMove(from, to); else renderPlayerSheet();
  };
  document.addEventListener("pointermove", move);
  document.addEventListener("pointerup", end);
  document.addEventListener("pointercancel", end);
  document.addEventListener("keydown", esc, true);
}

function psProgress() {
  const a = player.audio;
  if (!ps.els || !$("#player-dialog")?.open || !a) return;
  const d = a.duration;
  if (!player.seeking) {
    ps.els.seek.value = d ? String(Math.round((a.currentTime / d) * 1000)) : "0";
    ps.els.seek.style.setProperty("--pos", d ? `${(a.currentTime / d) * 100}%` : "0%");
  }
  ps.els.now.textContent = fmtDuration(a.currentTime || 0);
  ps.els.left.textContent = d ? `-${fmtDuration(Math.max(0, d - a.currentTime))}` : "";
  psLyricsTick();
}

export function openTrack(track) {
  if (track.error) { toast(`Can't read this file: ${track.error}`, "error"); return; }
  if (isListener()) { togglePlay(track); return; } // nothing to edit: play it
  // On a phone, Your music is for listening: a tap on a song plays it (Edit tags is in its long-press menu).
  // With "Menus in Your music" set to the full ones, a tap opens the editor as it does in the Library.
  let listening = true;
  try { listening = localStorage.getItem("codetta-yours-menu") !== "full"; } catch { /* private mode */ }
  if (listening && state.folder?.yours && window.matchMedia("(max-width: 760px)").matches && canPlay(track)) { togglePlay(track); return; }
  openEditor([track.path]);
}

// A song was saved on the phone, or left it: the mark by its format follows.
document.addEventListener("codetta:on-phone", () => { if (player.track) syncPlayer(); });

// Settings → General → Player colours: the open player changes at once.
onPlayerBgChange(() => { ps.washFor = null; renderPlayerSheet(); });
