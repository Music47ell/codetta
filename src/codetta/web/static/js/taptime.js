// "Lyrics & timing": the words of one song, pasted or already there, timed by playing it and tapping as each line
// starts. Then listen back, and move a line that's early or late. It plays the song by itself: the player pauses.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, closeDialog, h, icon, openDialog, reducedMotion, setKids } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { first, fmtDuration, toast } from "./state.js";
import { geniusUrl, lineAt, lyricsSave, readTimed, sungLines, writeTimed } from "./lyrics.js";
import { pausePlayback } from "./player.js";
import { refreshActivity } from "./activity.js";

const REACT = 0.12; // seconds between hearing a line start and the finger landing
const SPEEDS = [1, 0.75, 0.5];
const tt = { song: null, use: null, head: [], rows: [], next: 0, pick: -1, words: "", changed: false, saved: false, at: -1, speed: 1, el: {}, audio: null, frame: 0, drafts: new Map() };

const timing = () => tt.next < tt.rows.length;
const timed = () => tt.rows.length > 0 && !timing();

/** The song's details for the window: a track from any list, or just {path, title, artist}. */
const about = (t) => ({ path: t.path, title: t.title || (t.tags ? first(t, "title") : "") || t.name || "", artist: t.artist || (t.tags?.artist || []).join(", ") });

/** Open it for a song. ``text``: its words when they're known already (the editor's box); ``use(lrc)``: hand the
 *  result over instead of saving it. */
export async function openTapTime(track, { text = null, use = null } = {}) {
  const song = about(track), draft = tt.drafts.get(song.path);
  if (text == null && !draft) {
    try { text = (await api("GET", `/api/lyrics?path=${encodeURIComponent(song.path)}`)).lyrics; } catch (err) { toast(err.message, "error"); return; }
  }
  pausePlayback();
  Object.assign(tt, { song, use, head: [], rows: [], next: 0, pick: -1, words: "", changed: false, saved: false, at: -1, speed: 1 });
  if (draft) { Object.assign(tt, draft); tt.drafts.delete(song.path); } else load(text || "");
  tt.audio = new Audio(`/api/stream?path=${encodeURIComponent(song.path)}`);
  tt.audio.preload = "auto";
  for (const ev of ["play", "pause", "ended"]) tt.audio.addEventListener(ev, playState);
  tt.audio.addEventListener("error", () => { if (tt.audio?.error) toast("This song can't be played in your browser.", "error"); });
  if (tt.rows.length) drawLines(); else drawWords();
  openDialog($("#tap-dialog"));
}

function load(text) {
  const got = readTimed(text);
  tt.head = got.head;
  tt.rows = got.rows;
  tt.next = got.rows.length;
  tt.words = got.rows.length ? got.rows.map((r) => r.text).join("\n") : text;
  if (!got.rows.length) { tt.rows = sungLines(text).map((l) => ({ t: 0, was: 0, text: l, raw: "" })); tt.next = 0; }
}

// ---- The words ----------------------------------------------------------------------------------------

function drawWords() {
  tt.audio?.pause();
  const box = h("textarea", { rows: "12", class: "tt-words", dir: "auto", "aria-label": "The words", placeholder: "Paste the words here, one line for each line that's sung." });
  box.value = tt.words;
  const go = h("button", { class: "btn primary", type: "button", disabled: !box.value.trim(), onclick: () => {
    const was = tt.rows, lines = box.value.trim(), got = readTimed(lines);
    tt.words = lines;
    if (got.rows.length > 1) { tt.head = got.head; tt.rows = got.rows; tt.next = got.rows.length; tt.changed = true; } else {
      const fresh = sungLines(lines);
      if (!fresh.length) { toast("There are no words to time in that."); return; }
      if (fresh.join("\n") !== was.map((r) => r.text).join("\n")) { keepTimes(was, fresh); tt.changed = true; }
    }
    tt.pick = -1;
    drawLines();
  } }, "Next");
  box.addEventListener("input", () => { go.disabled = !box.value.trim(); });
  setKids($("#tap-body"), h("p", { class: "tt-song", dir: "auto", translate: "no" }, [tt.song.title, tt.song.artist].filter(Boolean).join(" · ")), box,
    h("div", { class: "tt-find" },
      h("a", { class: "btn small", href: geniusUrl(tt.song.artist, tt.song.title), target: "_blank", rel: "noopener noreferrer" }, icon("search"), "Search on Genius"),
      h("span", { class: "hint" }, "Copy the words there and paste them here. Labels like [Chorus] are left out.")));
  setKids($("#tap-foot"), h("span", { class: "spacer" }), h("button", { class: "btn", type: "button", "data-close": true }, "Cancel"), go);
  if (!matchMedia("(pointer: coarse)").matches) setTimeout(() => box.focus(), 80);
}

/** New words over the old: a line that's still there keeps its time. A line put right, or a new one, goes where it
 *  belongs between its neighbours (move it from there); new lines at the end are the next to tap. */
function keepTimes(was, lines) {
  const done = was.slice(0, tt.next), sameCount = done.length === was.length && was.length === lines.length;
  let from = 0;
  const rows = lines.map((text, n) => {
    const i = done.findIndex((r, k) => k >= from && r.text === text);
    if (i >= 0) { from = i + 1; return done[i]; }
    return { t: sameCount ? was[n].t : null, was: sameCount ? was[n].t : 0, text, raw: "" };
  });
  for (let i = 0; i < rows.length; i++) {
    if (rows[i].t != null) continue;
    let to = i;
    while (to < rows.length && rows[to].t == null) to += 1;
    if (to === rows.length) break;
    const start = i ? rows[i - 1].t : 0, step = (rows[to].t - start) / (to - i + 1);
    for (let k = i; k < to; k++) rows[k].t = rows[k].was = start + step * (k - i + 1);
  }
  const gap = rows.findIndex((r) => r.t == null);
  for (const r of rows) if (r.t == null) r.t = 0;
  tt.rows = rows;
  tt.next = gap < 0 ? rows.length : gap;
}

// ---- The lines ------------------------------------------------------------------------------------------

function drawLines() {
  const e = tt.el;
  e.list = h("ol", { class: "tt-lines" }, tt.rows.map((r, i) => h("li", { class: "tt-line", dataset: { i: String(i) } },
    h("button", { class: "tt-pick", type: "button", onclick: () => pick(i) }, h("span", { class: "tt-t" }), h("span", { class: "tt-text", dir: "auto", translate: "no" }, r.text || "♪")))));
  e.seek = h("input", { type: "range", class: "np-seek tt-seek", min: "0", max: "1000", value: "0", "aria-label": "Position in the song" });
  e.seek.addEventListener("input", () => { const a = tt.audio; if (a?.duration) { a.currentTime = (e.seek.value / 1000) * a.duration; tick(); } });
  e.time = h("span", { class: "tt-time" });
  e.play = h("button", { class: "ps-btn tt-play", type: "button", onclick: toggle });
  e.back = h("button", { class: "btn small", type: "button", onclick: backALine }, icon("undo"), "Back a line");
  e.speed = h("button", { class: "btn small tt-speed", type: "button", title: "How fast the song plays", onclick: () => {
    tt.speed = SPEEDS[(SPEEDS.indexOf(tt.speed) + 1) % SPEEDS.length];
    tt.audio.playbackRate = tt.speed;
    showControls();
  } });
  e.tap = h("button", { class: "tt-tap", type: "button" });
  // The moment the finger lands, not when it lifts. Starting the song waits for the click: an iPhone only lets
  // a finished tap start sound. A click without a pointer (a screen reader) counts too.
  let landed = false;
  e.tap.addEventListener("pointerdown", (ev) => { landed = ev.button === 0 && !tt.audio.paused; if (landed) tap(); });
  e.tap.addEventListener("click", () => { if (!landed) tap(); landed = false; });
  e.say = h("p", { class: "hint tt-say", "aria-live": "polite" });
  e.nudge = h("div", { class: "tt-nudge" });
  setKids($("#tap-body"), h("p", { class: "tt-song", dir: "auto", translate: "no" }, [tt.song.title, tt.song.artist].filter(Boolean).join(" · ")), e.say, e.list,
    h("div", { class: "tt-bar" }, e.play, e.seek, e.time, e.speed), h("div", { class: "tt-row" }, e.back, e.nudge), e.tap);
  e.save = h("button", { class: "btn primary", type: "button", onclick: save }, tt.use ? "Use these" : "Save");
  e.again = h("button", { class: "btn", type: "button", onclick: startOver }, "Start over");
  setKids($("#tap-foot"), h("button", { class: "btn", type: "button", onclick: drawWords }, "Edit words"), h("span", { class: "spacer" }), e.again, e.save);
  tt.at = -1;
  tt.audio.playbackRate = tt.speed;
  showControls();
  playState();
}

function showControls() {
  const e = tt.el, busy = timing(), begun = tt.next > 0 || !tt.audio.paused || tt.audio.currentTime > 0;
  e.say.textContent = busy ? tr(begun ? "Tap as each line starts. {n} of {all} done." : "Press Start, then tap as each line starts.", { n: tt.next, all: tt.rows.length })
    : tr("Every line has its time. Play it to check, and tap a line to hear or move it.");
  e.tap.hidden = !busy;
  e.tap.textContent = begun ? tr("Tap") : tr("Start");
  e.back.hidden = !busy;
  e.back.disabled = tt.next === 0;
  e.speed.textContent = `${tt.speed}×`;
  e.speed.setAttribute("aria-label", tr("Speed: {n}×", { n: tt.speed }));
  e.save.disabled = busy || !tt.changed;
  e.again.hidden = !tt.next;
  const r = tt.rows[tt.pick];
  setKids(e.nudge, busy ? null : [
    h("button", { class: "btn small", type: "button", "aria-label": r ? "This line earlier" : "Every line earlier", onclick: () => move(-0.1) }, "−0.1 s"),
    h("span", { class: "tt-what" }, r ? "This line" : "Every line"),
    h("button", { class: "btn small", type: "button", "aria-label": r ? "This line later" : "Every line later", onclick: () => move(0.1) }, "+0.1 s"),
    r ? h("button", { class: "btn small", type: "button", onclick: () => fromHere(tt.pick) }, "Time from here") : null]);
  for (const li of e.list.children) showLine(li);
}

function showLine(li) {
  const i = Number(li.dataset.i), r = tt.rows[i];
  li.classList.toggle("done", i < tt.next);
  li.classList.toggle("next", i === tt.next);
  li.classList.toggle("picked", i === tt.pick);
  li.firstChild.firstChild.textContent = i < tt.next ? fmtTenths(r.t) : "";
}

const fmtTenths = (t) => `${Math.floor(t / 60)}:${(Math.floor((t % 60) * 10) / 10).toFixed(1).padStart(4, "0")}`;

function intoView(i) {
  const list = tt.el.list, li = list?.children[i];
  if (li) list.scrollTo({ top: Math.max(0, li.offsetTop - (list.clientHeight - li.offsetHeight) / 2), behavior: reducedMotion() ? "auto" : "smooth" });
}

function tap() {
  const a = tt.audio, e = tt.el;
  if (!timing()) return;
  if (a.paused) { // Start, or go on after a pause
    if (a.ended) a.currentTime = Math.max(0, (tt.next ? tt.rows[tt.next - 1].t : 0) - 1.5); // the song ran out first
    play();
    return;
  }
  const least = tt.next ? tt.rows[tt.next - 1].t + 0.05 : 0;
  const t = Math.max(least, a.currentTime - REACT * tt.speed);
  Object.assign(tt.rows[tt.next], { t, was: t, raw: "" });
  tt.next += 1;
  tt.changed = true;
  showLine(e.list.children[tt.next - 1]);
  if (timing()) { showLine(e.list.children[tt.next]); intoView(tt.next); e.back.disabled = false; e.say.textContent = tr("Tap as each line starts. {n} of {all} done.", { n: tt.next, all: tt.rows.length }); return; }
  a.pause();
  a.currentTime = Math.max(0, tt.rows[0].t - 2); // done: from the top, to listen back
  tt.at = -1;
  showControls();
}

/** Missed it: the last line isn't timed any more, and the song goes back to just before it. */
function backALine() {
  if (!tt.next) return;
  tt.next -= 1;
  tt.audio.currentTime = Math.max(0, (tt.next ? tt.rows[tt.next - 1].t : tt.rows[0].t) - 1.5);
  showControls();
  intoView(tt.next);
}

function fromHere(i) {
  for (const li of tt.el.list.querySelectorAll(".now")) li.classList.remove("now");
  tt.next = i; tt.pick = -1; tt.changed = true;
  tt.audio.currentTime = Math.max(0, tt.rows[i].t - 3);
  showControls();
  intoView(i);
  play();
}

function startOver() {
  for (const li of tt.el.list.querySelectorAll(".now")) li.classList.remove("now");
  tt.next = 0; tt.pick = -1;
  tt.audio.pause(); tt.audio.currentTime = 0;
  showControls();
  intoView(0);
}

function pick(i) {
  if (timing()) return;
  tt.pick = tt.pick === i ? -1 : i;
  if (tt.pick >= 0) { tt.audio.currentTime = Math.max(0, tt.rows[i].t - 0.6); play(); }
  showControls();
}

/** The picked line, or all of them when none is, a little earlier or later. A line never passes its neighbours. */
function move(by) {
  const rows = tt.rows;
  if (tt.pick >= 0) {
    const r = rows[tt.pick], lo = tt.pick ? rows[tt.pick - 1].t : 0, hi = rows[tt.pick + 1]?.t ?? Infinity;
    r.t = Math.min(hi, Math.max(lo, r.t + by));
  } else {
    const step = Math.max(by, -rows[0].t);
    for (const r of rows) r.t += step;
  }
  tt.changed = true;
  tt.at = -1;
  tt.el.save.disabled = false;
  for (const li of tt.el.list.children) showLine(li);
  if (tt.pick >= 0) { tt.audio.currentTime = Math.max(0, rows[tt.pick].t - 0.6); play(); }
}

// ---- The song ----------------------------------------------------------------------------------------------

const play = () => tt.audio?.play().catch(() => {});
const toggle = () => { if (tt.audio.paused) play(); else tt.audio.pause(); };

function playState() {
  const { play: b } = tt.el;
  if (!b || !tt.audio) return;
  const on = !tt.audio.paused;
  setKids(b, icon(on ? "pause" : "play"));
  b.setAttribute("aria-label", on ? "Pause" : "Play");
  if (timing()) showControls();
  tick();
}

function tick() {
  clearTimeout(tt.frame);
  const a = tt.audio, e = tt.el;
  if (!a || !e.list?.isConnected) return;
  if (a.duration) { e.seek.value = String((a.currentTime / a.duration) * 1000); e.seek.style.setProperty("--pos", `${(a.currentTime / a.duration) * 100}%`); }
  e.time.textContent = `${fmtDuration(a.currentTime)}${a.duration ? ` / ${fmtDuration(a.duration)}` : ""}`;
  if (timed()) {
    const i = lineAt(tt.rows, a.currentTime + 0.05);
    if (i !== tt.at) {
      for (const li of e.list.querySelectorAll(".now")) li.classList.remove("now");
      e.list.children[i]?.classList.add("now");
      tt.at = i;
      if (!a.paused && i >= 0) intoView(i);
    }
  }
  if (!a.paused) tt.frame = setTimeout(tick, 60);
}

async function save() {
  const lrc = writeTimed(tt), { song } = tt;
  if (tt.use) { tt.saved = true; tt.use(lrc); closeDialog($("#tap-dialog")); return; }
  const where = lyricsSave() === "txt" ? "lrc" : lyricsSave(); // a .txt is for words without times
  tt.el.save.disabled = true;
  try {
    await api("POST", "/api/lyrics/save", { path: song.path, lyrics: lrc, where });
    tt.saved = true;
    closeDialog($("#tap-dialog"));
    toast(tr("Lyrics saved for “{name}”. Activity can undo it.", { name: song.title }), "success");
    document.dispatchEvent(new CustomEvent("codetta:lyrics-changed", { detail: { paths: [song.path] } }));
    refreshActivity();
  } catch (err) { toast(err.message, "error"); tt.el.save.disabled = false; }
}

export function setupTapTime() {
  const d = $("#tap-dialog");
  // However it's closed (X, a swipe, Escape), nothing you timed is lost: it's there to go on with.
  d.addEventListener("close", () => {
    clearTimeout(tt.frame);
    if (tt.audio) { tt.audio.pause(); tt.audio.removeAttribute("src"); tt.audio.load(); tt.audio = null; }
    if (!tt.changed || tt.saved) return;
    const { song, use, head, rows, next, words } = tt;
    tt.drafts.set(song.path, { head, rows, next, words, changed: true });
    toast(tr("The timing of “{name}” isn't saved yet.", { name: song.title }), "", { label: "Carry on", run: () => openTapTime(song, { use }) });
  });
  d.addEventListener("keydown", (e) => {
    if (e.key !== " " || e.target.matches("textarea, input, button:not(.tt-tap)") || !tt.el.list?.isConnected) return;
    e.preventDefault(); // Space taps, or plays and pauses once every line has its time
    if (e.repeat) return;
    if (timing()) tap(); else toggle();
  });
  d.addEventListener("keyup", (e) => { if (e.key === " " && e.target.matches(".tt-tap")) e.preventDefault(); });
}
