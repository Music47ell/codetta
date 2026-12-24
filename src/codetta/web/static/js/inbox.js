// The inbox and Soulseek through slskd.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, ask, closeDialog, h, icon, openDialog, restoreWorking, setKids, working } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { plural, toast, isListener } from "./state.js";
import { folderCache, navigate } from "./browse.js";
import { openSoulseek } from "./search.js";
import { folderCovers, openToolsMenu } from "./tools.js";
import { refreshActivity } from "./activity.js";
import { connectionOn, inboxLabel, inboxSettingsFields, readInboxFields } from "./setup.js";
import { mbMeta, mbThumb, openMusicBrainzFor } from "./musicbrainz.js";
import { pollNotifications } from "./notifications.js";
import { pickImport } from "./files.js";
import { openSettings } from "./settings.js";
import { openQuality } from "./quality.js";

// ---- Inbox: new music waiting to be filed -------------------------------------------------------------

const inboxState = { data: null, timer: null, settingsOpen: false, open: new Set() }; // open: albums whose songs are shown
const INBOX_LABELS = {
  downloading: "Arriving", waiting: "Waiting", matching: "Looking up…", ready: "Ready to file", review: "Check match", nomatch: "Not found",
  local: "Files by its tags", filed: "Filed", skipped: "Skipped", error: "Problem",
};
const inboxPending = (d) => (d?.groups || []).filter((g) => !["filed", "skipped"].includes(g.status)).length;

export async function refreshInboxBadge(data = null) {
  if (isListener()) return; // the inbox is the owner's
  try { data = data || await api("GET", "/api/inbox"); } catch { return; }
  inboxState.data = data;
  const n = inboxPending(data);
  $("#inbox-btn").hidden = false; // always reachable: with no folder yet, it opens the setup
  $("#inbox-count").hidden = !n;
  $("#inbox-count").textContent = n > 99 ? "99+" : String(n);
}

export async function openInbox() {
  openDialog($("#inbox-dialog"));
  setKids($("#inbox-body"), h("p", { class: "loading" }, "Looking in your inbox…"));
  setKids($("#inbox-foot"));
  await loadInbox();
}

/** Settings → Inbox: the folder, automatic filing, watching and moving, saved with a button. */
export async function inboxSettings() {
  let d, root;
  try { [d, root] = await Promise.all([api("GET", "/api/inbox"), api("GET", "/api/browse?path=").catch(() => ({ folders: [] }))]); }
  catch (err) { return h("p", { class: "error-box" }, err.message); }
  const form = h("form", { class: "inbox-settings set-pad" },
    h("p", { class: "hint set-lead" }, "Where new music lands. Codetta finds each album online and files it into your music folder."),
    inboxSettingsFields(d.settings, root.folders, d.external),
    h("div", { class: "set-actions" }, h("button", { class: "btn primary", type: "submit" }, "Save")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      inboxState.data = await api("PUT", "/api/inbox/settings", readInboxFields(form));
      refreshInboxBadge(inboxState.data);
      toast("Saved", "success");
    } catch (err) { toast(err.message, "error"); }
  });
  return form;
}

export async function loadInbox() {
  clearTimeout(inboxState.timer);
  try {
    inboxState.data = await api("GET", "/api/inbox");
  } catch (err) {
    setKids($("#inbox-body"), h("div", { class: "error-box" }, err.message));
    return;
  }
  // Only redraw when something changed: a redraw rebuilds the list under your finger.
  const seen = inboxShape(inboxState.data);
  if (seen !== inboxState.drawn || $("#inbox-body .loading")) renderInbox();
  else updateArriving(inboxState.data);
  // Keep it fresh while lookups run (and, more slowly, while downloads arrive) and the sheet is open.
  if ($("#inbox-dialog").open && (inboxState.data.running || inboxState.data.downloading)) {
    const live = inboxState.data.groups.some((g) => g.transfer); // a progress bar to keep moving
    inboxState.timer = setTimeout(loadInbox, inboxState.data.running ? 1500 : live ? 2000 : 15000);
  }
}

async function inboxAction(url, body, done, el = null) {
  try {
    const res = await working(el, () => api("POST", url, body));
    if (!res) return;
    inboxState.data = res.inbox || res;
    if (done) done(res);
    renderInbox();
    folderCache.clear(); folderCovers.clear();
    refreshActivity();
    if (inboxState.data.running) inboxState.timer = setTimeout(loadInbox, 1500);
    setTimeout(pollNotifications, 2000);
  } catch (err) {
    toast(err.message, "error");
  }
}

function reviewInboxGroup(g) {
  const top = $("#inbox-body").scrollTop;
  closeDialog($("#inbox-dialog"));
  openMusicBrainzFor({ body: { paths: g.paths }, label: `“${g.title || g.key.split("/").pop()}”` }, {
    release: g.release?.id, recordings: g.recordings,
    // Written, or backed out of: the Inbox comes back where you left it, for the next album.
    onClose: async () => { await openInbox(); $("#inbox-body").scrollTop = top; },
    onWritten: (release) => inboxAction("/api/inbox/accept", { key: g.key, release, tagged: true }, (res) => {
      toast(res.moved_to ? `Filed in ${res.moved_to}` : "Tagged", res.status === "filed" ? "success" : "error");
    }),
  });
}

/** How "File all" went. Some may be left for another try (MusicBrainz had a hiccup): that's said, with why. */
export function toastFiled(res) {
  const filed = plural(res.filed, "album"), left = res.waiting || 0, look = res.total - res.filed - left;
  if (left) toast(tr("Filed {filed}. {left} left to try again: {why}", { filed, left: left.toLocaleString(), why: res.why }), res.filed ? undefined : "error");
  else toast(look <= 0 ? `Filed ${filed}` : look === 1 ? `Filed ${filed} (1 needs a look)` : `Filed ${filed} (${look} need a look)`, "success");
}

function renderInbox() {
  const d = inboxState.data;
  inboxState.drawn = inboxShape(d);
  const body = $("#inbox-body");
  refreshInboxBadge(d);
  if (!d.settings.folder || !d.folder_exists || inboxState.settingsOpen) {
    api("GET", "/api/browse?path=").catch(() => ({ folders: [] })).then((root) => {
      const form = h("form", { class: "inbox-settings" },
        h("p", { class: "mb-lead" }, d.settings.folder && !d.folder_exists
          ? `The inbox folder (${inboxLabel(d.settings.folder)}) isn't there any more${d.settings.folder.startsWith("@") ? ": is it still mounted?" : "."} Choose another.`
          : "Pick the folder new music lands in (downloads, rips). Codetta finds each album and files it into your music folder with your folder pattern."),
        inboxSettingsFields(d.settings, root.folders, d.external),
        h("div", { class: "inbox-settings-actions" },
          d.settings.folder && d.folder_exists ? h("button", { class: "btn", type: "button", onclick: () => { inboxState.settingsOpen = false; renderInbox(); } }, "Cancel") : null,
          h("button", { class: "btn primary", type: "submit", disabled: !d.settings.folder }, "Save")));
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          inboxState.data = await api("PUT", "/api/inbox/settings", readInboxFields(form));
          inboxState.settingsOpen = false;
          renderInbox();
          if (inboxState.data.running) inboxState.timer = setTimeout(loadInbox, 1500);
        } catch (err) { toast(err.message, "error"); }
      });
      setKids(body, form);
      setKids($("#inbox-foot"), h("span", { class: "spacer" }), h("button", { class: "btn", type: "button", "data-close": true }, "Close"));
    });
    return;
  }
  const ready = d.groups.filter((g) => g.status === "ready");
  // One entry that can't be drawn must never hide the rest of the inbox (#4): show it plainly instead.
  const safeItem = (g) => {
    try { return inboxItem(g, d); } catch (err) {
      console.error("Inbox: couldn't show", g.key, err);
      return h("div", { class: `inbox-item ${g.status}` }, h("div", { class: "inbox-main" },
        h("div", { class: "inbox-title", dir: "auto" }, g.title || inboxLabel(g.key)),
        h("div", { class: "mb-cand-meta" }, plural(g.files, "file"))));
    }
  };
  const section = (title, list, extra = null) => (list.length ? h("section", { class: "inbox-section" },
    h("div", { class: "inbox-section-head" }, h("h3", {}, title, h("span", { class: "inbox-n" }, String(list.length))), extra),
    h("div", { class: "inbox-list" }, list.map(safeItem))) : null);
  const is = (...statuses) => d.groups.filter((g) => statuses.includes(g.status));
  const filed = is("filed");
  setKids(body,
    h("div", { class: "inbox-head" },
      d.groups.length ? null : h("p", { class: "mb-lead" }, `Nothing new in ${inboxLabel(d.settings.folder)}. When an album lands there, it shows up here.`),
      h("div", { class: "inbox-tools" },
        h("button", { class: "btn small with-icon", type: "button", onclick: () => pickImport() }, icon("upload"), "Import"),
        skReady() ? h("button", { class: "btn small with-icon", type: "button", onclick: () => { closeDialog($("#inbox-dialog")); openSoulseek(); } },
          icon("slskd"), "Soulseek") : null,
        h("button", { class: "btn small with-icon", type: "button", onclick: () => { closeDialog($("#inbox-dialog")); openSettings("inbox"); } },
          icon("gear"), "Settings"))),
    section("On the way", is("downloading", "waiting", "matching")),
    section("Needs you", [...ready, ...is("review", "nomatch", "local", "error")],
      d.settings.auto ? h("span", { class: "hint" }, "Confident matches are filed automatically.") : null),
    section("Filed", filed, filed.length > 1 ? h("button", { class: "link-btn", type: "button", "data-act": "dismiss-all",
      onclick: (e) => inboxAction("/api/inbox/dismiss-all", {}, () => toast(`Dismissed ${plural(filed.length, "filed album")}`, "success"), e.currentTarget) }, "Dismiss all") : null),
    section("Skipped", is("skipped")));
  setKids($("#inbox-foot"),
    h("button", { class: "btn", type: "button", "data-act": "check-inbox", onclick: (e) => working(e.currentTarget, loadInbox) }, "Check again"),
    h("span", { class: "spacer" }),
    ready.length ? h("button", { class: "btn primary", type: "button", "data-act": "accept-ready", onclick: (e) => inboxAction("/api/inbox/accept-ready", {}, (res) =>
      toastFiled(res), e.currentTarget) },
      `File ${plural(ready.length, "confident match", "confident matches")}`) : h("button", { class: "btn", type: "button", "data-close": true }, "Close"));
  restoreWorking(body, $("#inbox-foot"));
}

/** What to call an album: its title, a lone song's file name, or when it was imported. Never "Import 20261223102957-f3ni". */
function inboxName(g) {
  if (g.title) return g.title;
  if (g.paths.length === 1 && !(g.transfer?.files > 1)) return g.paths[0].split("/").pop().replace(/\.[^.]+$/, "");
  const leaf = g.key.split("/").pop();
  const m = leaf.match(/^Import (\d{4})(\d\d)(\d\d)(\d\d)(\d\d)(\d\d)-\w+$/);
  if (!m) return leaf;
  if (g.status === "downloading") return tr("New music");
  const when = new Date(Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +m[6]));
  return tr("Imported {when}", { when: when.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) });
}

const SONG_STATES = { done: "Done", waiting: "Waiting", failed: "Didn't arrive" };

/** What's in the album, song by song (with how far each is, while it arrives), and where it is. */
function inboxSongs(g) {
  const songs = g.transfer?.songs || g.paths.map((p) => ({ name: p.split("/").pop() }));
  return [h("ul", {}, songs.map((s) => h("li", { class: s.state || "" },
    h("span", { class: "inbox-song", dir: "auto" }, s.name.replace(/\.[^.]+$/, "")),
    s.state ? h("span", { class: "inbox-song-state" }, SONG_STATES[s.state] || `${Math.round(s.progress * 100)}%`) : null))),
  h("p", { class: "hint inbox-where", dir: "auto" }, inboxLabel(g.key))];
}

const arrivingText = (t) => [`${t.finished} of ${plural(t.files, "song")}`, etaText(t.eta)].filter(Boolean).join("\u00a0· ");
const arrivingHint = (t) => (t.kind !== "import" ? "" : t.paused
  ? "Paused: nothing is coming in. Open Codetta on the device that's sending it."
  : "Keep Codetta open on the device that's sending it.");

function inboxItem(g, d) {
  const name = inboxName(g);
  const t = g.transfer;
  const btn = (label, onclick, primary = false, act = null) => h("button", { class: `btn small${primary ? " primary" : ""}`, type: "button", onclick,
    "data-act": act ? `${act}:${g.key}` : null }, label);
  const accept = (el) => inboxAction("/api/inbox/accept", { key: g.key }, (res) =>
    toast(res.status === "filed" ? `Filed in ${res.moved_to || "your library"}` : res.note, res.status === "filed" ? "success" : "error"), el);
  const again = (el) => inboxAction("/api/inbox/rematch", { key: g.key }, null, el);
  const review = () => reviewInboxGroup(g);
  // One clear thing to do, and the rest behind ⋯.
  const main = {
    ready: () => btn("File", (e) => accept(e.currentTarget), true, "accept"),
    local: () => btn("File", (e) => accept(e.currentTarget), true, "accept"),
    review: () => btn("Review", review, true),
    nomatch: () => btn("Search", review, true),
    error: () => btn("Try again", (e) => again(e.currentTarget), true, "rematch"),
    skipped: () => btn("Look again", (e) => again(e.currentTarget), false, "rematch"),
    filed: () => (g.dest ? btn("Open", () => { closeDialog($("#inbox-dialog")); navigate(g.dest); }) : null),
  }[g.status]?.();
  const remove = async (el) => {
    if (await ask({ title: `Remove “${name}” from the inbox?`, danger: true, confirmLabel: "Move to Recently deleted",
      message: g.files === 1 ? "Its 1 file goes to Recently deleted for 30 days. Activity can put it back."
        : `Its ${plural(g.files, "file")} go to Recently deleted for 30 days. Activity can put them back.` })) {
      inboxAction("/api/inbox/remove", { key: g.key }, () => toast(`Removed “${name}”. Undo is in Activity.`, "success"), el);
    }
  };
  const more = (el) => [
    g.status === "ready" || (g.status === "error" && d.online) ? { icon: "search", label: "Review", run: review } : null,
    g.status === "review" ? { icon: "check", label: "Use this match", run: () => accept(el) } : null,
    g.status === "nomatch" ? { icon: "tag", label: "Keep its own tags", run: () => accept(el) } : null,
    g.owned ? { icon: "folder", label: "Open the one in your library", run: () => { closeDialog($("#inbox-dialog")); navigate(g.owned.folder); } } : null,
    ["ready", "review", "nomatch", "local", "error"].includes(g.status)
      ? { icon: "next", label: "Skip", title: "Leave it where it is", run: () => inboxAction("/api/inbox/skip", { key: g.key }, null, el) } : null,
    g.status === "filed" ? { icon: "close", label: "Dismiss", title: "Take it off this list (the album stays in your library)",
      run: () => inboxAction("/api/inbox/dismiss", { key: g.key }, null, el) } : null,
    // Not while its songs are still being sent: they'd go on arriving.
    !["filed", "matching"].includes(g.status) && g.files && !(t?.kind === "import" && !t.paused)
      ? { icon: "trash", label: "Remove", danger: true, run: () => remove(el) } : null,
  ].filter(Boolean);
  const extras = more(null).length;
  const rel = g.release;
  // The release's cover, or (still in the inbox) the one in the files themselves.
  const own = g.status !== "filed" && g.paths.length ? `/api/art?path=${encodeURIComponent(g.paths[0])}&size=250` : null; // a thumbnail, not the original
  const n = t?.files || g.files;
  const songs = h("div", { class: "inbox-songs", hidden: !inboxState.open.has(g.key) }, inboxState.open.has(g.key) ? inboxSongs(g) : null);
  const facts = rel ? mbMeta(rel) : plural(n, "song");
  const showSongs = g.status === "filed" ? null : h("button", { class: "link-btn inbox-toggle", type: "button", "aria-expanded": String(!songs.hidden),
    onclick: (e) => {
      const on = songs.hidden;
      inboxState.open[on ? "add" : "delete"](g.key);
      setKids(songs, on ? inboxSongs(inboxState.data.groups.find((x) => x.key === g.key) || g) : null);
      songs.hidden = !on;
      e.currentTarget.setAttribute("aria-expanded", String(on));
      e.currentTarget.textContent = on ? tr("Hide songs") : tr("Show songs");
    } }, songs.hidden ? "Show songs" : "Hide songs");
  const note = t ? "" : g.status === "filed" ? (g.dest ? tr("In {folder}", { folder: g.dest }) : g.note) : g.note;
  return h("div", { class: `inbox-item ${g.status}`, "data-key": g.key },
    rel?.id && d.online ? mbThumb(rel.id, 250, own) : mbThumb(null, 250, own),
    h("div", { class: "inbox-main" },
      h("div", { class: "inbox-title", dir: "auto" }, name),
      g.artist ? h("div", { class: "inbox-artist", dir: "auto" }, g.artist) : null,
      t ? null : h("div", { class: "mb-cand-meta" }, facts),
      t ? h("div", { class: "inbox-arriving" }, progressBar(t.progress, arrivingText(t)), h("p", { class: "hint inbox-hint" }, arrivingHint(t)))
        : g.status === "filed" ? null : h("div", { class: "inbox-status" },
          h("span", { class: `inbox-chip ${g.status}` }, INBOX_LABELS[g.status] || g.status, g.score != null && !["skipped", "error"].includes(g.status) ? ` · ${g.score}%` : ""),
          g.owned ? h("button", { class: "inbox-chip owned", type: "button", title: `Open ${g.owned.folder}`,
            onclick: () => { closeDialog($("#inbox-dialog")); navigate(g.owned.folder); } },
          `Already in your library (${plural(g.owned.tracks, "song")})`) : null,
          g.lossy ? h("button", { class: "inbox-chip owned", type: "button", title: "See why",
            onclick: () => openQuality({ paths: g.paths }, loadInbox) }, "May not be really lossless") : null),
      note ? h("p", { class: "inbox-note", dir: g.status === "filed" ? "auto" : null }, note) : null,
      showSongs),
    h("div", { class: "inbox-actions" }, main, extras ? h("button", { class: "icon-btn inbox-more", type: "button", "aria-label": tr("More for {name}", { name }), "data-act": `more:${g.key}`,
      onclick: (e) => openToolsMenu(e.currentTarget, more(e.currentTarget)) }, icon("more")) : null),
    songs);
}

/** Only the progress moved: move the bars, and leave the rest (an open menu, where you've scrolled) alone. */
function updateArriving(d) {
  for (const g of d.groups.filter((x) => x.transfer)) {
    const el = $("#inbox-body").querySelector(`.inbox-item[data-key="${CSS.escape(g.key)}"]`);
    if (!el) continue;
    const pct = Math.round(g.transfer.progress * 100), bar = el.querySelector(".sk-progress");
    bar.setAttribute("aria-valuenow", String(pct));
    bar.firstChild.style.width = `${Math.max(2, pct)}%`;
    el.querySelector(".dl-progress-text").textContent = [`${pct}%`, arrivingText(g.transfer)].join("\u00a0· ");
    el.querySelector(".inbox-hint").textContent = arrivingHint(g.transfer);
    if (inboxState.open.has(g.key)) setKids(el.querySelector(".inbox-songs"), inboxSongs(g));
  }
}
// The inbox without what moves while an album arrives: the same as before means only the bars moved.
const inboxShape = (d) => JSON.stringify(d, (k, v) => (k === "transfer" && v ? true : v));

// ---- Soulseek through slskd ---------------------------------------------------------------------------
//
// "!slskd" in the search bar turns into a chip; Enter then asks the user's own slskd.
// Codetta downloads the best copy into the inbox, and the Soulseek sheet asks
// whether to keep it (or blocklist it and try the next one).

export const sk = { data: null, timer: null, focus: null, picking: null, form: null, shown: {}, sel: {} };
export const SK_LABELS = {
  searching: "Searching", choosing: "Pick a source", downloading: "Downloading", fetched: "Downloaded", arrived: "Matching", imported: "Imported",
  nothing: "Nothing found", failed: "Couldn't get it", cancelled: "Cancelled",
};
export const SK_ACTIVE = ["searching", "choosing", "downloading", "fetched"];
export const skReady = () => connectionOn("slskd") && !!sk.data?.configured;
/** "about 3 min left" from seconds (null: not known yet). */
export const etaText = (s) => {
  if (s == null) return "";
  if (s < 60) return "less than a minute left";
  const m = Math.round(s / 60); // whole minutes first: never "1 h 60 min"
  if (m < 60) return `about ${m} min left`;
  return m % 60 ? `about ${Math.floor(m / 60)} h ${m % 60} min left` : `about ${m / 60} h left`;
};

/** A thin download bar with "62% · about 3 min left" under it. */
export function progressBar(fraction, extra = "") {
  const pct = Math.round(fraction * 100);
  const bar = h("div", { class: "sk-progress", role: "progressbar", "aria-label": "Download progress",
    "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(pct) }, h("span", {}));
  bar.firstChild.style.width = `${Math.max(2, pct)}%`;
  return h("div", { class: "dl-progress" }, bar, h("span", { class: "dl-progress-text" }, [`${pct}%`, extra].filter(Boolean).join("\u00a0· ")));
}

export const skSize = (b) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`);

export async function loadSlskd() {
  try { sk.data = await api("GET", "/api/slskd"); } catch { sk.data = null; }
  return sk.data;
}
