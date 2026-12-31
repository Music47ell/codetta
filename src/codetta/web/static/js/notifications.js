// Notifications (the bell) and the status banner.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, ask, h, icon, playOut, replay, setKids } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { els, plural, state, toast } from "./state.js";
import { folderCache, navigate } from "./browse.js";
import { refreshActivity } from "./activity.js";
import { openCare, openHealth } from "./library.js";
import { checkLyrics, findAllLyrics } from "./findlyrics.js";
import { openSoulseek } from "./search.js";
import { isPhone, openToolsMenu } from "./tools.js";
import { flatRow, rowCovers } from "./flatrow.js";
import { openNews } from "./setup.js";
import { etaText, openInbox } from "./inbox.js";
import { yoursKey } from "./yours.js";
import { openSettings } from "./settings.js";

// ---- Notifications: the bell -------------------------------------------------------------------------
//
// Three things: what Codetta is working on right now (with how far it is, and a way to pause or stop it),
// what came of it, and what needs you. What can be done about it is on the notification itself: fix it,
// file it, ignore it, undo it. Which kinds show is up to you (Settings → Notifications).
// New ones pop out of the bell for a few seconds; the panel keeps the list.
//
// A pop-up is a moment, not a reminder: each notification pops once, only while it's fresh, and
// leaves by itself. Anything older waits in the panel (the bell's number says how many).

const POP_FOR = 5000; // ms a pop-up stays
const POP_FRESH = 10 * 60; // s: older than this, it's only in the panel
const notif = { lastId: null, items: [], unread: 0, timer: null, live: [], follow: null, drawn: "" };
const ICON_OF = { inbox: "inbox", update: "spark", soulseek: "slskd", warning: "alert", problem: "alert", health: "pulse", tidy: "wand" };
const notifIcon = (kind) => icon(ICON_OF[kind] || "check");

const relTime = (secs) => {
  const d = Math.max(0, Date.now() / 1000 - secs);
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.floor(d / 60)} min ago`;
  if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
  return new Date(secs * 1000).toLocaleDateString([], { day: "numeric", month: "short" });
};

export async function pollNotifications() {
  clearTimeout(notif.timer);
  try {
    // Pop what's new since this browser last looked, at most 3. A browser that doesn't remember
    // (first visit, private mode, cleared storage) pops nothing: it would be the whole backlog,
    // again, every time Codetta is opened.
    let remembered = notif.lastId !== null;
    if (notif.lastId === null) {
      try {
        const seen = localStorage.getItem("codetta-notif-seen");
        remembered = seen !== null;
        notif.lastId = Number(seen) || 0;
      } catch { notif.lastId = 0; }
    }
    const res = await api("GET", `/api/notifications?after_id=${notif.lastId}`);
    const fresh = Date.now() / 1000 - POP_FRESH;
    if (remembered && $("#notif-panel").hidden) for (const n of res.items.filter((x) => !x.read && x.time >= fresh).slice(0, 3).reverse()) popNotification(n);
    notif.lastId = res.last_id;
    try { localStorage.setItem("codetta-notif-seen", String(res.last_id)); } catch { /* private mode */ }
    notif.unread = res.unread;
    notif.live = res.live || [];
    renderNotifBadge();
    if (!$("#notif-panel").hidden) openNotifications(true);
  } catch { /* offline or signed out: try again later */ }
  // Something you started is under way: the ring around the bell keeps up with it.
  if (!document.hidden) notif.timer = setTimeout(pollNotifications, notif.live.some((j) => !j.quiet) ? 6000 : 20000);
}

function renderNotifBadge() {
  $("#notif-count").hidden = !notif.unread;
  $("#notif-count").textContent = notif.unread > 99 ? "99+" : String(notif.unread);
  const busy = notif.live.filter((j) => !j.quiet), known = busy.filter((j) => j.percent != null), btn = $("#notif-btn");
  btn.toggleAttribute("data-busy", !!busy.length);
  btn.toggleAttribute("data-unsure", !!busy.length && !known.length); // how far isn't known: the ring turns instead
  btn.style.setProperty("--at", String(known.length ? Math.max(4, Math.round(known.reduce((n, j) => n + j.percent, 0) / known.length)) : 25));
}

function go(a) {
  if (a.open === "inbox") openInbox();
  else if (a.open === "soulseek") openSoulseek(a.job || null);
  else if (a.open === "about" || a.open === "account") openSettings("about");
  else if (a.open === "settings") openSettings(a.section || null);
  else if (a.open === "news") openNews();
  else if (a.open === "health") openHealth();
  else if (a.open === "care") openCare();
  else if (a.open === "stats") navigate(yoursKey("stats"));
  else if (a.open === "folder" && a.path != null) navigate(a.path);
}

const markRead = (n) => api("POST", "/api/notifications/read", { ids: [n.id] }).then((res) => { notif.unread = res.unread; renderNotifBadge(); }).catch(() => {});

function runNotifAction(n) {
  closeNotifications();
  go(n.action || {});
  markRead(n);
}

/** What a notification's buttons do. ``away``: it opens something, so the panel makes room for it. */
const DO = {
  health: { away: true, run: () => openHealth() },
  care: { away: true, run: () => openCare() },
  inbox: { away: true, run: () => openInbox() },
  soulseek: { away: true, run: (b) => openSoulseek(b.job) },
  folder: { away: true, run: (b) => navigate(b.path) },
  "lyrics-check": { away: true, run: () => checkLyrics() },
  lyrics: { run: () => findAllLyrics() },
  credits: { run: () => api("POST", "/api/credits-fill") },
  "health-fix": { run: async (b) => {
    const res = await api("POST", "/api/library-health/fix", { id: b.issue });
    folderCache.clear(); refreshActivity();
    if (res.failed) throw new Error(res.errors[0]?.error || "Some songs couldn't be changed.");
    toast("Fixed. Activity can undo it.", "success");
  } },
  "health-ignore": { run: async (b) => {
    await api("POST", "/api/library-health/ignore", { id: b.issue });
    toast("Ignored. It's under Ignored in Library health.", "", { label: "Undo", run: () => api("POST", "/api/library-health/ignore", { id: b.issue, ignore: false }).catch((err) => toast(err.message, "error")) });
  } },
  "health-fix-all": { run: async (b, n) => {
    const all = n.fixable || [];
    if (!(await ask({ title: tr("Fix {things}?", { things: plural(all.length, "thing") }), confirmLabel: "Fix them",
      message: "Only the ones with a one-tap fix, in the background. Nothing is deleted, and one Undo takes them all back." }))) return false;
    await api("POST", "/api/library-health/fix-all", { ids: all });
    return true;
  } },
  "care-ignore": { run: async (b) => {
    await api("POST", "/api/library-care/ignore", { folder: b.path, ignore: true });
    toast("Dismissed. Auto-match leaves it alone.", "", { label: "Undo", run: () => api("POST", "/api/library-care/ignore", { folder: b.path, ignore: false }).catch((err) => toast(err.message, "error")) });
  } },
  "inbox-file": { run: async (b) => { await api("POST", "/api/inbox/accept", { key: b.key }); filed(1); } },
  "inbox-file-ready": { run: async () => {
    const res = await api("POST", "/api/inbox/accept-ready");
    if (res.filed) filed(res.filed);
    if (res.why) toast(res.why, "error");
  } },
  "soulseek-import": { run: async (b) => { await api("POST", `/api/slskd/jobs/${encodeURIComponent(b.job)}/import`); filed(1); } },
};

function filed(n) {
  folderCache.clear(); refreshActivity();
  toast(tr("Filed {albums} in your library", { albums: plural(n, "album") }), "success");
}

async function undoRun(n) {
  const res = await api("POST", `/api/notifications/${n.id}/undo`);
  folderCache.clear(); refreshActivity();
  document.dispatchEvent(new CustomEvent("codetta:lyrics-changed", { detail: {} }));
  toast(res.skipped ? tr("Undone. {songs} changed since, so they were left as they are.", { songs: plural(res.skipped, "song") }) : "Undone. Every song is as it was.", "success");
}

/** Do what one of a notification's buttons says. ``btn`` (when it was a button, not a menu line) waits for it. */
async function doIt(n, b, btn = null) {
  const what = b.do === "undo" ? { run: () => undoRun(n) } : DO[b.do];
  if (what.away) { closeNotifications(); what.run(b, n); if (b.do !== "folder") markRead(n); return; }
  if (btn) btn.disabled = true;
  try { await what.run(b, n); } catch (err) { toast(err.message, "error"); }
  if (btn) btn.disabled = false;
  pollNotifications();
}
const known = (list) => (list || []).filter((b) => b.do === "undo" || DO[b.do]); // others: from a newer Codetta
const MENU_ICON = { undo: "undo", folder: "folder", "health-ignore": "close", "care-ignore": "close", inbox: "inbox", soulseek: "slskd", health: "pulse", care: "wand" };
const menuLine = (n, b) => ({ icon: MENU_ICON[b.do] || "check", label: b.label, run: () => doIt(n, b) });

async function dismiss(n, el) {
  el.classList.add("leaving");
  try {
    const res = await api("DELETE", `/api/notifications/${n.id}`);
    notif.unread = res.unread; renderNotifBadge();
    setTimeout(() => openNotifications(true), 180);
  } catch (err) { el.classList.remove("leaving"); toast(err.message, "error"); }
}

/** A finger can push a notification off to the left, too. */
function pushable(el, away) {
  let from = null, dx = 0;
  const end = () => {
    if (!from) return;
    const gone = dx < -80;
    from = null; el.classList.remove("pushing");
    el.style.transform = "";
    if (gone) away();
  };
  el.addEventListener("touchstart", (e) => { from = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY, on: false } : null; dx = 0; }, { passive: true });
  el.addEventListener("touchmove", (e) => {
    if (!from) return;
    const x = e.touches[0].clientX - from.x, y = e.touches[0].clientY - from.y;
    if (!from.on) {
      if (Math.abs(y) > 10) { from = null; return; } // it's a scroll
      if (x > -12) return;
      from.on = true; el.classList.add("pushing");
    }
    dx = Math.min(0, x);
    el.style.transform = `translateX(${dx}px)`;
  }, { passive: true });
  el.addEventListener("touchend", end);
  el.addEventListener("touchcancel", () => { dx = 0; end(); });
}

const bodyOf = (n) => (n.counts?.length
  ? [...n.counts.slice(0, 3).map((c) => `${tr(c.label)} (${c.n})`), n.counts.length > 3 ? tr("and {n} more", { n: n.counts.length - 3 }) : ""].filter(Boolean).join(" · ") : n.body);

/** One row, like the Inbox's (js/flatrow.js): what happened, one soft button, and the rest under ⋯. What it
 *  found follows as rows of the same kind, with their covers. */
function notifCard(n) {
  const [main, ...rest] = known([...(n.buttons || []), ...(n.can_undo ? [{ label: "Undo", do: "undo" }] : [])]);
  const items = n.items || [], more = (n.left || 0) - items.length;
  const el = h("li", { class: `notif-card${n.read ? "" : " unread"}` },
    h("div", { class: "notif-row" },
      h("button", { class: `notif-item${n.read ? "" : " unread"}`, type: "button", onclick: () => runNotifAction(n) },
        h("span", { class: `notif-icon ${n.kind}` }, notifIcon(n.kind)),
        h("span", { class: "notif-text" }, h("strong", {}, n.title), n.body ? h("span", {}, bodyOf(n)) : null,
          h("time", {}, relTime(n.time)))),
      h("div", { class: "inbox-actions" },
        main ? h("button", { class: "btn small", type: "button", onclick: (e) => doIt(n, main, e.currentTarget) }, main.label) : null,
        h("button", { class: "icon-btn inbox-more", type: "button", "aria-label": tr("More for {name}", { name: tr(n.title) }),
          onclick: (e) => openToolsMenu(e.currentTarget, [...rest.map((b) => menuLine(n, b)), { icon: "close", label: "Dismiss", run: () => dismiss(n, el) }]) }, icon("more")))),
    items.length ? h("div", { class: "notif-things" }, items.map((it) => {
      const [first, ...others] = known(it.buttons);
      return flatRow({ folder: it.folder || "", title: it.title, says: it.note,
        main: first && { label: first.label, run: (e) => doIt(n, first, e.currentTarget) }, more: others.map((b) => menuLine(n, b)) });
    }), more > 0 ? h("button", { class: "link-btn notif-rest", type: "button", onclick: () => runNotifAction(n) }, tr("{n} more", { n: more })) : null) : null);
  pushable(el, () => dismiss(n, el));
  return el;
}

// ---- What's under way --------------------------------------------------------------------------------

function liveText(j) {
  if (j.paused) return "Paused";
  const word = { fix: "thing" }[j.unit] || j.unit;
  const count = j.done != null && j.total ? tr("{n} of {all}", { n: j.done, all: plural(j.total, word) }) : j.done ? plural(j.done, word) : j.total ? tr("and {n} more", { n: j.total }) : "";
  return [count, etaText(j.eta)].filter(Boolean).join("\u00a0· ");
}

function liveRow(j) {
  const label = { stop: "Stop", pause: "Pause", resume: "Resume" }[j.can];
  return h("li", { class: `notif-live${j.paused ? " paused" : ""}` },
    h("button", { class: "notif-live-main", type: "button", disabled: !j.open, onclick: () => { closeNotifications(); go(j.open || {}); } },
      h("span", { class: "notif-live-top" }, h("strong", {}, j.title), j.percent != null ? h("span", { class: "notif-pct" }, `${j.percent}%`) : null),
      j.now ? h("span", { class: "notif-now", dir: "auto", translate: "no" }, j.now) : null,
      bar(j),
      h("span", { class: "notif-live-sub" }, liveText(j))),
    label ? h("button", { class: "notif-x", type: "button", "aria-label": `${tr(label)}: ${tr(j.title)}`, title: label, onclick: async (e) => {
      e.currentTarget.disabled = true;
      try { notif.live = (await api("POST", `/api/notifications/live/${encodeURIComponent(j.id)}`, { do: j.can })).live; drawLive(); } catch (err) { toast(err.message, "error"); }
    } }, icon({ stop: "stop", pause: "pause", resume: "play" }[j.can])) : null);
}

function bar(j) {
  const fill = h("span", {});
  if (j.percent != null) fill.style.width = `${Math.max(1, j.percent)}%`;
  return h("span", { class: `notif-bar${j.percent == null && !j.paused ? " unsure" : ""}`, role: "progressbar", "aria-label": j.title, "aria-valuemin": "0", "aria-valuemax": "100",
    "aria-valuenow": j.percent != null ? String(j.percent) : null }, fill);
}

function drawLive() {
  renderNotifBadge();
  const box = $("#notif-live");
  if (!box) return;
  // Under a finger or the keyboard, the buttons stay what they are until it's gone.
  if (box.contains(document.activeElement) && document.activeElement.matches(":focus-visible")) return;
  const part = (title, jobs) => (jobs.length ? [h("h3", { class: "notif-part" }, title), h("ul", { class: "notif-lives" }, jobs.map(liveRow))] : []);
  setKids(box, part("Happening now", notif.live.filter((j) => !j.quiet)), part("In the background", notif.live.filter((j) => j.quiet)));
}

/** While the panel is open, what's under way is kept up to date; something new ends up in the list. */
async function followLive() {
  clearTimeout(notif.follow);
  if ($("#notif-panel").hidden || document.hidden) return;
  try {
    const res = await api("GET", "/api/notifications/live");
    notif.live = res.live;
    drawLive();
    if (res.last_id !== notif.lastId) { pollNotifications(); }
  } catch { /* offline: the next round */ }
  notif.follow = setTimeout(followLive, notif.live.length ? 2000 : 8000);
}

/** Position the panel and pop-ups under the bell, their corner pointing at it. */
function placeUnderBell(el) {
  const r = $("#notif-btn").getBoundingClientRect();
  // Line its right edge up with the bell, but never past the screen's left edge. On a phone it's in the middle,
  // as wide as the screen allows.
  const gutter = 12;
  const width = Math.min(isPhone() ? 460 : 380, window.innerWidth - 2 * gutter); // as in app.css
  const right = isPhone() ? (window.innerWidth - width) / 2 : Math.max(gutter, Math.min(window.innerWidth - r.right - 8, window.innerWidth - width - gutter));
  el.style.setProperty("--notif-bell-bottom", `${r.bottom}px`);
  el.style.right = `${right}px`;
  el.style.setProperty("--origin-x", `${Math.max(16, window.innerWidth - right - (r.left + r.width / 2))}px`);
}

function popNotification(n) {
  const box = $("#notif-pops");
  placeUnderBell(box);
  const card = h("button", { class: `notif-pop ${n.kind}`, type: "button", onclick: () => { card.remove(); runNotifAction(n); } },
    h("span", { class: "notif-icon" }, notifIcon(n.kind)),
    h("span", { class: "notif-text" }, h("strong", {}, n.title), n.body ? h("span", {}, n.body) : null));
  box.prepend(card);
  while (box.children.length > 3) box.lastChild.remove();
  replay($("#notif-btn"), "ring");
  setTimeout(() => playOut(card, "notif-out", () => card.remove()), POP_FOR);
}

// Left the tab or locked the phone: timers stop there, so a pop-up would still be sitting on the
// screen when you come back. It's in the panel; take it down.
document.addEventListener("visibilitychange", () => { if (document.hidden) $("#notif-pops")?.replaceChildren(); });

export function openNotifications(refreshOnly = false) {
  const panel = $("#notif-panel");
  if (!refreshOnly) $("#notif-pops").replaceChildren(); // the panel has them all
  api("GET", "/api/notifications").then((res) => {
    notif.items = res.items;
    notif.unread = res.unread;
    renderNotifBadge();
    notif.live = res.live || [];
    const drawn = JSON.stringify(res.items);
    if (refreshOnly && !panel.hidden && drawn === notif.drawn) { drawLive(); return; } // nothing new: nothing moves under your finger
    notif.drawn = drawn;
    const at = panel.scrollTop;
    setKids(panel,
      h("div", { class: "notif-head" },
        h("strong", {}, "Notifications"),
        res.items.length ? h("span", { class: "notif-tools" },
          res.unread ? h("button", { class: "link-btn", type: "button", onclick: async () => {
            const r = await api("POST", "/api/notifications/read", {}); notif.unread = r.unread; renderNotifBadge(); openNotifications(true);
          } }, "Mark all read") : null,
          h("button", { class: "link-btn", type: "button", onclick: async () => {
            await api("DELETE", "/api/notifications"); notif.unread = 0; renderNotifBadge(); openNotifications(true);
          } }, "Clear")) : null),
      h("div", { id: "notif-live" }),
      res.items.length ? [h("h3", { class: "notif-part notif-earlier" }, "Latest"), h("ul", { class: "notif-list" }, res.items.map(notifCard))]
        : h("p", { class: "notif-empty" }, "Nothing needs you. What Codetta finds, finishes or gets stuck on shows up here."));
    drawLive();
    rowCovers(panel);
    panel.scrollTop = at;
    if (!refreshOnly && panel.hidden) {
      placeUnderBell(panel);
      $("#notif-backdrop").hidden = false;
      panel.hidden = false;
      replay(panel, "notif-in");
      $("#notif-btn").setAttribute("aria-expanded", "true");
      notif.follow = setTimeout(followLive, 2000);
    }
  }).catch((err) => toast(err.message, "error"));
}

export function closeNotifications() {
  const panel = $("#notif-panel");
  if (panel.hidden) return;
  $("#notif-btn").setAttribute("aria-expanded", "false");
  $("#notif-backdrop").hidden = true;
  clearTimeout(notif.follow);
  playOut(panel, "notif-out", () => { panel.hidden = true; });
}

// ---- Status banner -------------------------------------------------------------------------------------------

export function showStatus(status) {
  state.status = status;
  showPreview(status.preview);
  if (!status.music_dir_found) {
    els.banner.replaceChildren(
      h("strong", {}, "Music folder not found"),
      "Codetta is looking for your music at ", h("code", {}, status.music_dir), ". ",
      "Set ", h("code", {}, "CODETTA_MUSIC_DIR"), " to your library, or mount it at ", h("code", {}, "/music"), " in Docker.");
    els.banner.hidden = false;
  } else if (!status.music_dir_writable) {
    els.banner.replaceChildren(
      h("strong", {}, "Read-only library"),
      "Codetta can read your music but can't save changes. Check the folder's permissions (or remove ", h("code", {}, ":ro"), " from the Docker volume).");
    els.banner.hidden = false;
  }
}

/** A build of unreleased code (``preview``, e.g. "preview 1a2b3c4"): a "Preview" tag beside the logo and
 *  after the version, so it's never mistaken for a release. An official build shows neither. */
function showPreview(preview) {
  document.documentElement.toggleAttribute("data-preview", !!preview);
  let tag = $(".preview-tag");
  if (!preview) { tag?.remove(); return; }
  if (!tag) {
    tag = h("span", { class: "preview-tag" }, "Preview");
    $(".brand").after(tag);
  }
  tag.title = `${preview[0].toUpperCase()}${preview.slice(1)}: a build of unreleased changes, not an official release`;
}
