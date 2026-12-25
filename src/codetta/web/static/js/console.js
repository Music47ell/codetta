// The console (Advanced mode): the ~ key drops it down over the page. Codetta's live log, and commands of
// its own. It is not a shell: it knows the words in COMMANDS and nothing else, and each one does what a
// button in the app does, through the same API.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, closeDialog, h, icon, setKids, stackWindow } from "./dom.js";
import { api, requests } from "./api.js";
import { baseName, fmtDuration, isPerson, plural, state, toast } from "./state.js";
import { closeEditor, confirmDiscard } from "./editor.js";
import { copyText } from "./account.js";
import { trackByPath } from "./browse.js";
import { openInbox } from "./inbox.js";
import { openSoulseek } from "./search.js";
import { openHealth } from "./library.js";
import { openSettings } from "./settings.js";
import { refreshLibrary } from "./tools.js";
import { pausePlayback, playAll, queueTracks } from "./player.js";
import { reportText } from "./files.js";

const LOOK = "codetta-console-look";
const LOOKS = ["original", "terminal"];
const MAX_LINES = 600;
const con = { box: null, out: null, input: null, last: 0, timer: null, show: "all", past: [], at: 0, greeted: false, follow: true };

export function consoleLook() {
  try { const v = localStorage.getItem(LOOK); return LOOKS.includes(v) ? v : "original"; } catch { return "original"; }
}

export function setConsoleLook(look) {
  try { localStorage.setItem(LOOK, look); } catch { /* private mode: this visit only */ }
  if (con.box) con.box.dataset.look = look;
}

/** For whoever runs this Codetta, with Advanced mode on: the log is the server's. */
const allowed = () => state.advanced && !isPerson() && $("#auth").hidden;

// ---- What a command works on: the songs you ticked, or the page you're on -------------------------------

function scope() {
  const ticked = [...state.selected].map(trackByPath).filter(Boolean);
  if (ticked.length) return { name: "", songs: ticked };
  const f = state.folder;
  return { name: f?.name || baseName(state.path) || "Library", songs: (f?.tracks || []).filter((t) => !t.error) };
}

function drawScope() {
  const { name, songs } = scope(), count = songs.length ? plural(songs.length, "song") : "";
  $(".con-scope", con.box).textContent = [name, count].filter(Boolean).join(" · ");
  $(".con-user", con.box).textContent = `${state.auth?.username || "you"}@codetta`;
  $(".con-path", con.box).textContent = `~/${name || count}`;
}

// ---- Lines ----------------------------------------------------------------------------------------------

const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });

function add(...els) {
  con.out.append(...els);
  while (con.out.childElementCount > MAX_LINES) con.out.firstElementChild.remove();
  if (con.follow) toEnd(); // unless you scrolled up to read something
}
function toEnd() { con.follow = true; con.out.scrollTop = con.out.scrollHeight; }

const line = (kind, time, level, text) => h("div", { class: `con-line ${kind}` },
  h("span", { class: "con-time" }, clock(time)), h("span", { class: "con-level" }, level), h("span", { class: "con-text" }, text));
const say = (text, kind = "") => add(h("div", { class: `con-say ${kind}` }, text));

/** Columns that line up: two, or three where the last is a quieter detail (under the second on a phone). */
function table(rows, kind = "") {
  const three = rows.some((r) => r.length > 2);
  add(h("div", { class: `con-say con-table ${three ? "three" : ""} ${kind}` }, rows.flatMap(([a, b, c = ""]) => [
    h("span", { class: "con-key" }, a), h("span", {}, b), three ? h("span", { class: "con-more" }, c) : null])));
}

async function poll() {
  clearTimeout(con.timer);
  if (!con.box.open) return;
  try {
    const r = await api("GET", `/api/logs?after=${con.last}`);
    if (r.last < con.last) con.last = 0; // Codetta restarted: its log starts over
    else {
      con.last = r.last;
      if (r.lines.length) add(...r.lines.map((l) => line(`log ${l.level}`, l.time * 1000, l.level === "warning" ? "warn" : l.level, l.message)));
    }
  } catch { /* offline or restarting: again in a moment */ }
  if (con.box.open) con.timer = setTimeout(poll, 1500);
}

const requestLine = (r) => line(`request${r.status >= 400 || !r.status ? " error" : ""}`, r.time, String(r.status || "lost"), `${r.method} ${r.url}  ${r.ms} ms`);

function show(what) {
  con.show = what;
  con.box.dataset.show = what;
  for (const b of con.box.querySelectorAll(".con-tabs button")) b.setAttribute("aria-pressed", String(b.dataset.show === what));
  toEnd();
}

// ---- Commands -------------------------------------------------------------------------------------------

const leave = (fn) => { closeDialog(con.box); fn(); };
const PLACES = { inbox: () => openInbox(), soulseek: () => openSoulseek(), health: () => openHealth(), settings: () => openSettings() };
const VIEWS = { log: "all", warnings: "warnings", errors: "errors", requests: "requests" };

async function found(words) {
  const r = await api("GET", `/api/search?q=${encodeURIComponent(words)}&limit=50`);
  if (!r.tracks.length) say(`Nothing in your library matches "${words}".`, "error");
  return r;
}
const song = (t) => [t.tags.title?.[0] || baseName(t.path), t.tags.artist?.[0]].filter(Boolean).join(" · ");
const uptime = (s) => (s < 3600 ? `${Math.floor(s / 60)} min` : s < 86400 ? `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min` : `${Math.floor(s / 86400)} d ${Math.floor(s % 86400 / 3600)} h`);

const COMMANDS = {
  help: { about: "what you can type", run: () => table(Object.entries(COMMANDS).filter(([, c]) => !c.same).map(([k, c]) => [`${k}${c.takes ? ` ${c.takes}` : ""}`, c.about])) },
  status: { about: "this Codetta at a glance", run: () => status() },
  play: { takes: "[words]", about: "play what matches, or this page", run: async (words) => {
    const songs = words ? (await found(words)).tracks : scope().songs;
    if (!songs.length) return words ? null : say("No songs here. Try: play and a name", "error");
    say(`Playing ${song(songs[0])}${songs.length > 1 ? `, then ${songs.length - 1} more` : ""}`);
    return playAll(songs);
  } },
  queue: { takes: "[words]", about: "add the best match to the queue, or this page", run: async (words) => {
    const songs = words ? (await found(words)).tracks.slice(0, 1) : scope().songs;
    if (!songs.length) return words ? null : say("No songs here. Try: queue and a name", "error");
    say(`Queued ${songs.length > 1 ? `${songs.length} songs` : song(songs[0])}`);
    return queueTracks(songs);
  } },
  pause: { about: "stop the music", run: () => pausePlayback() },
  find: { takes: "<words>", about: "search the library", run: async (words) => {
    if (!words) return say("Find what? Try: find genre: jazz", "error");
    const r = await found(words), n = r.search?.total ?? r.tracks.length;
    if (r.tracks.length) table([...r.tracks.slice(0, 12).map((t) => [fmtDuration(t.duration), song(t), t.path]), ...(n > 12 ? [["", `… ${n - 12} more`]] : [])]);
    return null;
  } },
  tags: { about: "a song's tags, exactly as its file has them", run: async () => {
    const t = scope().songs[0];
    if (!t) return say("Open an album, or tick a song, first.", "error");
    const r = await api("GET", `/api/track/raw?path=${encodeURIComponent(t.path)}`);
    say(`${t.path}\n${r.system}`);
    return table(r.entries.map((e) => [String(e.key ?? e.name ?? ""), String(e.value ?? (e.values || []).join("; ")).slice(0, 300)]));
  } },
  rescan: { about: "look at the music folder again", run: () => { say("Looking at your music folder…"); return refreshLibrary(); } },
  inbox: { about: "what's in the Inbox", run: async () => {
    const groups = (await api("GET", "/api/inbox")).groups || [];
    if (!groups.length) return say("The Inbox is empty.");
    return table(groups.slice(0, 30).map((g) => [g.status, [g.title, g.artist].filter(Boolean).join(" · ")]));
  } },
  soulseek: { about: "what Soulseek is doing", run: async () => {
    const d = await api("GET", "/api/slskd");
    if (!d.enabled) return say("Soulseek is off. It's in Settings → Connections.");
    if (!d.jobs.length) return say("Nothing under way.");
    return table(d.jobs.slice(0, 20).map((j) => [j.status, `${j.query}${j.status === "downloading" ? ` ${Math.round(j.progress * 100)}%` : ""}${j.note ? `  ${j.note}` : ""}`]));
  } },
  open: { takes: Object.keys(PLACES).join("|"), about: "go there", run: (where) => (PLACES[where] ? leave(PLACES[where]) : say(`Open what? ${Object.keys(PLACES).join(", ")}`, "error")) },
  show: { takes: Object.keys(VIEWS).join("|"), about: "which lines you see", run: (what) => (VIEWS[what] ? show(VIEWS[what]) : say(`Show what? ${Object.keys(VIEWS).join(", ")}`, "error")) },
  look: { takes: LOOKS.join("|"), about: "how the console looks", run: (look) => (LOOKS.includes(look) ? setConsoleLook(look) : say(`Which look? ${LOOKS.join(", ")}`, "error")) },
  devrefresh: { about: "load the newest version of the page, once the server answers", run: devRefresh },
  devrestart: { about: "the same as devrefresh", same: true, run: devRefresh },
  report: { about: "copy the version and recent warnings, for a bug report", run: copyReport },
  clear: { about: "empty the console", run: () => setKids(con.out) },
  exit: { about: "close the console", run: () => closeDialog(con.box) },
};

async function status(kind = "") {
  const [r, s] = await Promise.all([api("GET", "/api/report"), api("GET", "/api/status")]);
  table([["version", `Codetta ${r.version}${s.preview ? ` (${s.preview})` : ""}, ${r.install}, Python ${r.python}`], ["up for", uptime(r.uptime)],
    ["library", `${r.tracks.toLocaleString()} songs in ${s.music_dir}${s.music_dir_writable ? "" : " (read-only)"}`],
    ["connections", r.connections.join(", ") || "none"], ["warnings", `${r.log.length} in the log`]], kind);
}

// ---- Refreshing: an installed app has no reload button -----------------------------------------------------

const REFRESHED = "codetta-refreshed";
const WAIT = 90_000; // ms: how long a restarting server is waited for
const stampIn = (text) => text.match(/\/static\/v-(\w+)\//)?.[1] || "";

/** Load the page again, from the server and not from what the phone kept. A server that's restarting is waited
 *  for: reloading without it would leave an installed app on an empty screen, with no way back. */
async function devRefresh() {
  if (con.refreshing || !(await confirmDiscard())) return;
  con.refreshing = true;
  try {
    let page = "", told = false;
    for (const until = Date.now() + WAIT; !page && con.box.open; ) {
      try {
        const r = await fetch("/", { cache: "reload", signal: AbortSignal.timeout(8000) }); // also replaces the kept copy
        if (r.ok) page = await r.text();
      } catch { /* restarting, or no connection: again in a moment */ }
      if (stampIn(page)) break;
      page = "";
      if (Date.now() > until) { say("Codetta still isn't answering, so nothing was reloaded.", "error"); return; }
      if (!told) { say("Codetta isn't answering yet. Refreshing as soon as it does (close the console to stop)…"); told = true; }
      await new Promise((r) => setTimeout(r, 1500));
    }
    if (!page) return; // closed meanwhile
    const fresh = stampIn(page) !== stampIn(import.meta.url);
    say(fresh ? "There's a newer page. Refreshing…" : "The page hasn't changed. Refreshing anyway…");
    try { sessionStorage.setItem(REFRESHED, fresh ? "new" : "same"); } catch { /* private mode: no message after */ }
    if (state.editor) closeEditor(true);
    location.reload();
  } finally { con.refreshing = false; }
}

/** Back from a refresh: say so, since a page that hardly changed looks as if nothing happened. */
function sayRefreshed() {
  let was = null;
  try { was = sessionStorage.getItem(REFRESHED); sessionStorage.removeItem(REFRESHED); } catch { /* private mode */ }
  if (was) toast(was === "new" ? "Refreshed to the newest version" : "Refreshed. The page hadn't changed.", "success");
}

async function copyReport() {
  await copyText(await reportText());
  say("Copied. File and folder names can be in it: look it over before you post it.");
}

async function run(text) {
  const typed = text.trim();
  if (!typed) return;
  if (con.past.at(-1) !== typed) con.past.push(typed);
  con.at = con.past.length;
  add(h("div", { class: "con-say typed" }, h("span", { class: "con-mark" }), typed));
  toEnd();
  const [, name, rest] = typed.match(/^(\S+)\s*(.*)$/s), c = Object.hasOwn(COMMANDS, name.toLowerCase()) ? COMMANDS[name.toLowerCase()] : null;
  if (!c) { say(`${name}: not a command. Type help for the list.`, "error"); return; }
  try { await c.run(c.takes ? rest.trim() : ""); } catch (err) { say(err.message, "error"); }
  drawScope();
}

/** What the word being typed could become: a command, or one of the words it takes. */
function options(text) {
  const [, name, gap, rest] = text.match(/^\s*(\S*)(\s*)(.*)$/s);
  if (!gap) return Object.keys(COMMANDS).filter((k) => k.startsWith(name.toLowerCase()) && !COMMANDS[k].same);
  const takes = Object.hasOwn(COMMANDS, name) ? COMMANDS[name].takes || "" : "";
  return takes.includes("|") ? takes.split("|").filter((w) => w.startsWith(rest)).map((w) => `${name} ${w}`) : [];
}

function complete() {
  const all = options(con.input.value);
  if (!all.length) return;
  let same = all[0];
  while (!all.every((o) => o.startsWith(same))) same = same.slice(0, -1);
  if (same.length > con.input.value.length) con.input.value = all.length === 1 ? `${same} ` : same;
  else if (all.length > 1) say(all.join("  "));
  suggest();
}

function suggest() {
  const typed = con.input.value;
  const some = typed ? options(typed).slice(0, 6) : ["help", "devrefresh", "status", "play", "find", "inbox", "rescan"];
  setKids($(".con-tips", con.box), some.map((o) => h("button", { type: "button", tabindex: "-1", onclick: () => {
    if (COMMANDS[o]?.takes?.startsWith("<")) { con.input.value = `${o} `; con.input.focus(); suggest(); } else { con.input.value = ""; run(o); suggest(); }
  } }, h("b", {}, o), COMMANDS[o] ? h("span", {}, COMMANDS[o].about) : null)));
}

// ---- The window -----------------------------------------------------------------------------------------

function build() {
  const tab = (what, label) => h("button", { type: "button", "data-show": what, "aria-pressed": String(what === con.show), onclick: () => show(what) }, label);
  con.out = h("div", { class: "con-out", role: "log", "aria-live": "off", tabindex: "0", translate: "no" });
  con.input = h("input", { type: "text", "aria-label": "Command", autocomplete: "off", autocapitalize: "none", autocorrect: "off", spellcheck: "false", enterkeyhint: "go", translate: "no" });
  con.box = h("dialog", { class: "con", "aria-label": "Console", "data-look": consoleLook(), "data-show": con.show },
    h("div", { class: "con-in" },
      h("div", { class: "con-head" }, h("h2", {}, "Console"),
        h("div", { class: "con-tabs" }, tab("all", "All"), tab("warnings", "Warnings"), tab("errors", "Errors"), tab("requests", "Requests")),
        h("button", { class: "con-copy", type: "button", onclick: () => copyReport().catch((err) => say(err.message, "error")) }, "Copy report"),
        h("button", { class: "con-x", type: "button", "aria-label": "Close", onclick: () => closeDialog(con.box) }, icon("close"))),
      con.out,
      h("div", { class: "con-tips", translate: "no" }),
      h("form", { class: "con-type", translate: "no", onsubmit: (e) => { e.preventDefault(); const v = con.input.value; con.input.value = ""; run(v); suggest(); } },
        h("span", { class: "con-scope" }),
        h("span", { class: "con-prompt", "aria-hidden": "true" }, h("span", { class: "con-user" }), h("span", { class: "con-colon" }, ":"), h("span", { class: "con-path" }), "$"),
        h("span", { class: "con-mark", "aria-hidden": "true" }), con.input)));
  con.input.addEventListener("input", suggest);
  con.out.addEventListener("scroll", () => { con.follow = con.out.scrollTop + con.out.clientHeight >= con.out.scrollHeight - 12; }, { passive: true });
  new ResizeObserver(() => { if (con.follow) toEnd(); }).observe(con.out); // a phone's keyboard makes it shorter
  con.input.addEventListener("keydown", (e) => {
    if (e.key === "Tab" && !e.shiftKey && con.input.value) { e.preventDefault(); complete(); }
    if ((e.key === "ArrowUp" || e.key === "ArrowDown") && con.past.length) {
      e.preventDefault();
      con.at = Math.max(0, Math.min(con.past.length, con.at + (e.key === "ArrowUp" ? -1 : 1)));
      con.input.value = con.past[con.at] || "";
      suggest();
    }
    if (e.key.toLowerCase() === "l" && e.ctrlKey) { e.preventDefault(); setKids(con.out); }
  });
  con.box.addEventListener("cancel", (e) => { e.preventDefault(); closeDialog(con.box); });
  con.box.addEventListener("click", (e) => { if (e.target === con.box) closeDialog(con.box); });
  con.box.addEventListener("close", () => clearTimeout(con.timer));
  document.addEventListener("codetta-request", (e) => { if (con.box.open) add(requestLine(e.detail)); });
  // A phone's keyboard covers the page instead of making it smaller: keep the command line above it.
  const fit = () => { if (con.box.open) { con.box.style.setProperty("--con-room", `${visualViewport.height}px`); con.box.style.setProperty("--con-top", `${visualViewport.offsetTop}px`); } };
  window.visualViewport?.addEventListener("resize", fit);
  window.visualViewport?.addEventListener("scroll", fit);
  document.body.append(con.box);
}

/** What a server says when you sign in to it (the Terminal look only). */
function greet() {
  say("This is Codetta's own console, not a shell: it runs Codetta's commands and nothing else.\nType help for the list.", "hello");
  status("hello").catch(() => { /* offline: the log says so */ });
}

export function openConsole() {
  if (!allowed()) return;
  if (!con.box) build();
  if (con.box.open) return;
  con.box.style.removeProperty("--con-room");
  con.box.style.removeProperty("--con-top");
  con.box.dataset.look = consoleLook();
  con.box.showModal();
  stackWindow(con.box, true);
  drawScope();
  suggest();
  if (!con.greeted) {
    con.greeted = true;
    add(...requests.map(requestLine));
    greet();
  }
  toEnd();
  if (matchMedia("(hover: hover) and (pointer: fine)").matches) con.input.focus(); // on a phone the keyboard waits for a tap
  else { con.out.focus({ preventScroll: true }); }
  poll();
}

const PULL = 70; // px both fingers go before it counts

/** On a touch screen: two fingers pulled down from the top half bring it down, and pushed up send it away.
 *  Two that move apart or together are a pinch, and that stays the browser's. */
function setupPull() {
  let s = null;
  const apart = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
  const move = (e) => {
    if (!s || e.touches.length !== 2) { stop(); return; }
    const dy = [0, 1].map((i) => (e.touches[i].clientY - s.y[i]) * (s.open ? -1 : 1)), least = Math.min(...dy);
    if (Math.abs(apart(e.touches) - s.apart) > 45 || Math.max(...dy) < -20) { stop(); return; }
    if (least > 4 && e.cancelable) e.preventDefault(); // ours: the page doesn't scroll or zoom under it
    if (least < PULL) return;
    const { open } = s;
    stop();
    if (open) closeDialog(con.box); else openConsole();
  };
  const stop = () => {
    s = null;
    document.removeEventListener("touchmove", move);
    document.removeEventListener("touchend", stop);
    document.removeEventListener("touchcancel", stop);
  };
  document.addEventListener("touchstart", (e) => {
    stop();
    const t = [...e.touches], open = !!con.box?.open;
    if (t.length !== 2 || !allowed() || (!open && t.some((p) => p.clientY > innerHeight / 2))) return;
    s = { y: t.map((p) => p.clientY), apart: apart(t), open };
    document.addEventListener("touchmove", move, { passive: false }); // only now: one always there would slow scrolling
    document.addEventListener("touchend", stop);
    document.addEventListener("touchcancel", stop);
  }, { passive: true });
}

/** ~ (or ` : the same key, wherever the keyboard puts it) opens and closes it, never while you're typing. */
export function setupConsole() {
  sayRefreshed();
  setupPull();
  document.addEventListener("keydown", (e) => {
    if (!(e.code === "Backquote" || e.key === "`" || e.key === "~") || e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
    if (con.box?.open) { e.preventDefault(); closeDialog(con.box); return; }
    if (e.target.closest?.("input:not([type=checkbox], [type=radio], [type=range], [type=button]), textarea, select, [contenteditable]") || !allowed()) return;
    e.preventDefault();
    openConsole();
  });
}
