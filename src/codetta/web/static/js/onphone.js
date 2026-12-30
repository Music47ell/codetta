// Songs on the phone itself, in Codetta's iPhone app (version 3 of ``window.codettaNative``): the ones coming
// up are saved while you listen, and any can be kept. The app does the saving; this shows which are there
// (the two shelves: an outline for saved, solid for kept) and has the menu entries and Settings.
// In a browser there's none of it, and nothing here draws anything.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, setKids } from "./dom.js";
import { first, plural, toast } from "./state.js";
import { artUrlFor } from "./editor.js";
import { songHearted } from "./hearts.js";
import { t as tr } from "./i18n.js";
import { phonePlays } from "./nativeaudio.js";

const bridge = window.codettaNative || null;
export const canKeep = (bridge?.version || 0) >= 3;

const SAVED = 1, KEPT = 2, COMING = 3;
const here = new Map(); // path -> one of these

/** A song as the app wants it: what the lock screen shows, and how loud it is. */
export function forPhone(t) {
  const db = (key) => { const v = parseFloat(first(t, key)); return Number.isFinite(v) ? v : null; };
  return { path: t.path, title: first(t, "title") || t.name, artist: (t.tags?.artist || []).join(", "), album: first(t, "album") || "",
    albumArtist: first(t, "albumartist") || "", disc: parseInt(first(t, "discnumber"), 10) || 0, number: parseInt(first(t, "tracknumber"), 10) || 0,
    duration: Number(t.duration) || 0, art: t.art ? artUrlFor(t, 600) : null, liked: songHearted(t.path),
    gain: db("replaygain_track_gain"), albumGain: db("replaygain_album_gain") };
}

const LOOKS = { [SAVED]: ["shelf", "Saved while you listened"], [KEPT]: ["shelfFull", "Downloaded"] };

function draw(el) {
  const state = here.get(el.dataset.phone), look = LOOKS[state];
  if (state === COMING) { // on its way
    if (el.dataset.shows === "coming" && el.firstChild) return;
    el.hidden = false; el.dataset.shows = "coming"; el.title = "Downloading";
    setKids(el, h("span", { class: "spinner", "aria-hidden": "true" }), h("span", { class: "visually-hidden" }, "Downloading"));
    return;
  }
  el.hidden = !look;
  if (!look) { setKids(el, null); return; }
  if (el.dataset.shows === look[0] && el.firstChild) return;
  el.dataset.shows = look[0];
  el.title = look[1];
  setKids(el, icon(look[0]), h("span", { class: "visually-hidden" }, look[1]));
}

/** The mark for a song's row, or null in a browser. It follows by itself as songs come and go. */
export function phoneMark(path) {
  if (!canKeep) return null;
  const el = h("span", { class: "phone-mark", "data-phone": path });
  draw(el);
  return el;
}

/** What stands before the format in the player: on the phone, or streaming. */
export function sourceIcon(path) {
  const look = LOOKS[here.get(path)] || ["wifi", "Streaming from your server"];
  return h("span", { class: "ps-fmt-ico", title: look[1] }, icon(look[0]));
}

/** "Download song" for a menu; for a song already downloaded, taking it off. None in a browser. */
export function keepItem(t) {
  if (!canKeep || !phonePlays(t.path)) return null;
  const state = here.get(t.path);
  return state === KEPT || state === COMING
    ? { icon: "shelfFull", label: state === KEPT ? "Remove download" : "Stop downloading", run: () => bridge.remove([t.path]) }
    : { icon: "download", label: "Download song", run: () => keepSongs([t]) };
}

const GET = { album: "Download album", playlist: "Download playlist", mix: "Download mix", songs: "Download songs" };

/** The same for an album or a playlist (``run``: hands the function its songs; ``list``: its songs, when they're known). */
export function keepItems(run, list = null, { folder = null, kind = "album" } = {}) {
  if (!canKeep) return [];
  const states = list ? list.map((t) => here.get(t.path) || 0)
    : folder ? [...here].filter(([path]) => path.startsWith(`${folder}/`)).map(([, state]) => state) : [];
  const some = states.some((s) => s === KEPT || s === COMING);
  const all = list?.length && states.every((s, i) => s === KEPT || !phonePlays(list[i].path));
  return [
    all ? null : { icon: "download", label: GET[kind], run: run(keepSongs) },
    some ? { icon: "shelfFull", label: "Remove download", run: run((songs) => bridge.remove(songs.map((t) => t.path))) } : null,
  ].filter(Boolean);
}

function keepSongs(list) {
  const songs = list.filter((t) => !t.error && phonePlays(t.path));
  if (!songs.length) { toast("The iPhone can't play these files by itself, so they can't be downloaded to it.", "error"); return; }
  bridge.keep(songs.map(forPhone));
  toast(songs.length === 1 ? "Downloading to this iPhone" : `Downloading ${plural(songs.length, "song")} to this iPhone`, "success");
}

/** An album page's own button: download it all; while it comes, a ✕ in a turning ring to stop it, over a line that
 *  fills as its songs land; then a tick, and a tap takes it off. */
export function downloadButton(list) {
  if (!canKeep || !list.length) return null;
  const btn = h("button", { class: "btn look-get", type: "button" });
  const paint = () => {
    const can = list.filter((t) => phonePlays(t.path)), all = can.length && can.every((t) => here.get(t.path) === KEPT);
    const coming = can.some((t) => here.get(t.path) === COMING);
    const label = all ? "Remove download" : coming ? "Stop downloading" : "Download album";
    const got = can.filter((t) => here.get(t.path) === KEPT).length;
    btn.classList.toggle("coming", coming && !all);
    btn.style.setProperty("--got", can.length ? String(got / can.length) : "0");
    if (coming && !all) btn.title = tr("{n} of {all} downloaded", { n: got, all: can.length });
    if (btn.dataset.label === label) return;
    btn.dataset.label = label;
    if (!coming || all) btn.title = label;
    btn.setAttribute("aria-label", tr(label));
    btn.onclick = () => (all ? bridge.remove(can.map((t) => t.path)) : coming ? bridge.remove(can.filter((t) => here.get(t.path) === COMING).map((t) => t.path)) : keepSongs(list));
    setKids(btn, icon(all ? "downloaded" : coming ? "close" : "download"), h("i", { class: "get-ring", "aria-hidden": "true" }), h("i", { class: "get-line", "aria-hidden": "true" }));
  };
  paint();
  const follow = () => { if (btn.isConnected) paint(); else if (btn.dataset.seen) document.removeEventListener("codetta:on-phone", follow); btn.dataset.seen = "1"; };
  document.addEventListener("codetta:on-phone", follow);
  return btn;
}

// ---- Settings → Listening

const LEVEL_KEY = "codetta-levelling";
export const levelling = () => { try { return localStorage.getItem(LEVEL_KEY) === "1"; } catch { return false; } };
export function setLevelling(on) {
  try { localStorage.setItem(LEVEL_KEY, on ? "1" : "0"); } catch { /* private mode: until the page closes */ }
  bridge?.setLevelling?.(on);
}
export const openPhoneSongs = () => bridge.openPhone();

if (canKeep) {
  bridge.on("stored", ({ songs, all }) => {
    if (all) here.clear();
    for (const [path, state] of Object.entries(songs)) { if (state) here.set(path, state); else here.delete(path); }
    for (const el of document.querySelectorAll(".phone-mark")) if (all || el.dataset.phone in songs) draw(el);
    document.dispatchEvent(new CustomEvent("codetta:on-phone")); // the player's own mark
  });
  bridge.on("returned", () => document.dispatchEvent(new CustomEvent("codetta:phone-returned")));
  bridge.stored();
  // The whole library, or what's on the phone: the app shows that one itself, so it's there with no connection too.
  const toggle = document.querySelector("#lib-toggle");
  if (toggle) { toggle.hidden = false; toggle.addEventListener("click", openPhoneSongs); setKids(toggle, h("span", {}, icon("cloud")), h("span", {}, icon("shelf"))); }
  // Bit-perfect (js/player.js) turns levelling off: it changes the sound's samples.
  let bp = false;
  try { bp = localStorage.getItem("codetta-bit-perfect") === "1"; } catch { /* private mode */ }
  bridge.setLevelling(levelling() && !bp);
}
