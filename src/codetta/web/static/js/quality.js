// Check quality: is a lossless song really lossless, or made from an MP3 or an AAC? One song, a selection,
// an album or an artist (routes/quality.py). It goes song by song, so closing the window stops it, and what's
// been checked is remembered. Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, h, icon, openDialog, setKids } from "./dom.js";
import { api } from "./api.js";
import { apiInParts } from "./inparts.js";
import { t as tr } from "./i18n.js";
import { plural, toast } from "./state.js";

const AT_ONCE = 2;
const cq = { songs: [], open: null, token: 0, left: 0, label: "" };

const WORD = {
  clean: ["check", "Nothing suspicious"],
  maybe: ["alert", "Might be from a lossy copy"],
  likely: ["alert", "Very likely from a lossy copy"],
  unsure: ["info", "Can't tell"],
};

/** What a cut-off at this height is typical of. */
const like = (at) => (at < 17 ? "an MP3 at about 128 kbps" : at < 18.2 ? "an MP3 at about 160 kbps" : at < 19.1 ? "an MP3 at about 192 kbps"
  : at < 19.8 ? "an MP3 at about 256 kbps" : "an MP3 at 320 kbps, or an Opus file");

function why(s) {
  const r = s.result;
  if (!s.lossless) return tr("It's a lossy format already, so there's nothing to find out.");
  if (!r) return "";
  if (r.why === "grid") return tr("It carries the pattern of blocks that AAC leaves behind.");
  if (r.why === "cliff") return tr("The sound stops dead at about {at} kHz, like {what}.", { at: r.at, what: tr(like(r.at)) });
  if (r.why === "short") return tr("It's too short to tell.");
  if (r.why === "quiet") return tr("It's too quiet to tell.");
  if (r.verdict === "unsure") return tr("Codetta couldn't read its sound.");
  return tr("No sign of a lossy copy.");
}

const flagged = (s) => !s.fine && ["maybe", "likely"].includes(s.result?.verdict);

function chip(s) {
  if (!s.lossless) return h("span", { class: "cq-chip" }, "Lossy");
  if (s.error) return h("span", { class: "cq-chip" }, "Couldn't check");
  if (!s.result) return h("span", { class: "cq-chip waiting" }, s.busy ? h("span", { class: "spinner", "aria-hidden": "true" }) : null, s.busy ? "Checking…" : "Waiting");
  if (s.fine) return h("span", { class: "cq-chip clean" }, icon("check"), "You said it's fine");
  const [ico, word] = WORD[s.result.verdict];
  return h("span", { class: `cq-chip ${s.result.verdict}` }, icon(ico), word);
}

/** The song's spectrum: time across, low sounds at the bottom. A line marks where it stops. */
function picture(s) {
  const top = s.rate / 2000, step = top > 30 ? 10 : 5;
  const img = h("img", { src: `/api/quality/picture?path=${encodeURIComponent(s.path)}`, width: 1200, height: 480,
    alt: tr("The sound of “{x}”, from low at the bottom to high at the top.", { x: s.title }) });
  const plot = h("div", { class: "cq-plot loading" }, img);
  img.addEventListener("load", () => plot.classList.remove("loading"));
  img.addEventListener("error", () => setKids(plot, h("p", { class: "hint" }, "Couldn't draw this song.")));
  const mark = (khz, cls, text) => {
    const el = h("span", { class: cls, translate: "no" }, text);
    el.style.setProperty("--at", `${(khz / top) * 100}%`);
    return el;
  };
  if (s.result?.at && !s.fine) plot.append(mark(s.result.at, "cq-line", `${s.result.at} kHz`));
  const ticks = [];
  for (let k = step; k < top - step * 0.2; k += step) ticks.push(mark(k, "cq-tick", `${k} kHz`));
  return h("div", { class: "cq-picture" }, h("div", { class: "cq-axis", "aria-hidden": "true" }, ticks), plot);
}

async function setFine(s, fine) {
  try { Object.assign(s, await api("POST", "/api/quality/fine", { path: s.path, fine })); draw(); }
  catch (err) { toast(err.message, "error"); }
}

const details = (s) => h("div", { class: "cq-details" },
  h("p", {}, s.error || why(s)),
  picture(s),
  flagged(s) ? h("button", { class: "btn small", type: "button", onclick: () => setFine(s, true) }, icon("check"), "This one's fine")
    : s.fine ? h("button", { class: "btn small", type: "button", onclick: () => setFine(s, false) }, "Take that back") : null);

function summary() {
  const known = cq.songs.filter((s) => s.lossless && s.result && s.result.verdict !== "unsure"), odd = known.filter(flagged);
  if (cq.songs.every((s) => !s.lossless)) return "These songs are in a lossy format already, so there's nothing to find out.";
  if (cq.left && !odd.length) return "";
  if (!odd.length) return known.length ? "Nothing suspicious here." : "";
  if (odd.length === known.length && known.length > 2) return tr("All {n} songs look made from a lossy copy, so it's most likely the whole album. A better copy is worth finding.", { n: odd.length });
  if (odd.length * 2 >= known.length && known.length > 2) return tr("{n} of {all} songs look made from a lossy copy. That many usually means the whole album.", { n: odd.length, all: known.length });
  return tr("{n} of {all} songs may come from a lossy copy. One or two can be how the album was made.", { n: odd.length, all: known.length });
}

function row(s) {
  const open = cq.open === s.path;
  return h("li", { class: `cq-song${open ? " open" : ""}` },
    h("button", { class: "cq-row", type: "button", "aria-expanded": String(open), onclick: () => { cq.open = open ? null : s.path; draw(); } },
      h("span", { class: "cq-name" }, h("span", { class: "cq-title", dir: "auto" }, s.title), h("span", { class: "cq-quality", translate: "no" }, s.quality)),
      chip(s), icon("chevron")),
    open ? details(s) : null);
}

function draw() {
  const body = $("#cq-body");
  const one = cq.songs.length === 1 ? cq.songs[0] : null;
  const kept = body.querySelector(".cq-picture img"); // a redraw (another song done) doesn't fetch the picture again
  const text = one ? "" : summary();
  setKids(body,
    one ? h("div", { class: "cq-one" },
      h("div", { class: "cq-name" }, h("strong", { class: "cq-title", dir: "auto" }, one.title), h("span", { class: "cq-quality", translate: "no" }, [one.artist, one.quality].filter(Boolean).join(" · "))),
      chip(one), details(one))
      : [text ? h("p", { class: "cq-summary", role: "status" }, text) : null, h("ul", { class: "cq-list" }, cq.songs.map(row))],
    h("p", { class: "hint cq-note" }, "A strong hint, not proof. Some songs are released with an MP3 in them, and a very good lossy copy can leave no trace."));
  const now = body.querySelector(".cq-picture img");
  if (kept && now && kept.getAttribute("src") === now.getAttribute("src")) {
    if (kept.complete) now.closest(".cq-plot").classList.remove("loading");
    now.replaceWith(kept);
  }
  const total = cq.songs.filter((s) => s.lossless).length;
  setKids($("#cq-foot"),
    cq.left ? h("span", { class: "cq-progress", role: "status" }, h("span", { class: "spinner", "aria-hidden": "true" }),
      total > 1 ? tr("Checking song {n} of {all}", { n: Math.min(total, total - cq.left + 1), all: total }) : tr("Listening to it, a few seconds…")) : null,
    h("span", { class: "spacer" }), h("button", { class: "btn", type: "button", "data-close": true }, "Close"));
}

async function work(token, waiting) {
  while (waiting.length && token === cq.token) {
    const s = waiting.shift();
    s.busy = true; draw();
    try { Object.assign(s, await api("POST", "/api/quality/check", { path: s.path })); }
    catch (err) { s.error = err.message; }
    s.busy = false;
    if (token !== cq.token) return;
    cq.left--;
    draw();
  }
}

/** ``target``: {paths} or {folder}, as the other tools take it. ``after`` runs when the window closes. */
export async function openQuality(target, after = null) {
  const token = ++cq.token;
  Object.assign(cq, { songs: [], open: null, left: 0 });
  const dialog = $("#cq-dialog");
  openDialog(dialog);
  dialog.addEventListener("close", () => { if (token === cq.token) cq.token++; after?.(); }, { once: true });
  setKids($("#cq-body"), h("p", { class: "loading" }, "Loading…"));
  setKids($("#cq-foot"), h("span", { class: "spacer" }), h("button", { class: "btn", type: "button", "data-close": true }, "Close"));
  let d;
  try { d = await apiInParts("POST", "/api/quality/songs", target, { stopped: () => token !== cq.token }); }
  catch (err) { if (token === cq.token) setKids($("#cq-body"), h("div", { class: "error-box" }, err.message)); return; }
  if (!d || token !== cq.token) return;
  cq.songs = d.songs;
  const waiting = cq.songs.filter((s) => s.lossless && !s.result);
  cq.left = waiting.length;
  draw();
  await Promise.all(Array.from({ length: AT_ONCE }, () => work(token, waiting)));
}
