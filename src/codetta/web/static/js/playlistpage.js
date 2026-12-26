// A playlist's page in Home, as an album's: its cover up front (a mosaic of the albums inside, or a
// picture of your own), its name and description, Play and Shuffle, and everything else in the ⋯ menu.
// Server: routes/listening.py (playlists), core/playlistcovers.py.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { ask, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { TILE, plural, state, toast } from "./state.js";
import { canvasToBlob, decodeImage } from "./account.js";
import { playAll } from "./player.js";
import { popMenu } from "./tools.js";
import { t as tr } from "./i18n.js";
import { favouritesChanged } from "./yours.js";
import { openAddSongs } from "./addsongs.js";

const COVER_SIZE = 1000; // px: what the server keeps

export const playlistCoverUrl = (id, key, size) => `/api/playlists/${id}/cover?size=${size}&v=${encodeURIComponent(key)}`;

/** A playlist's cover as an image (a note when it has none), for cards, lists and its page. */
export function playlistCover(p, size) {
  return p.cover ? h("img", { src: playlistCoverUrl(p.id, p.cover, size), alt: "", loading: "lazy", decoding: "async",
    onerror: (e) => e.currentTarget.replaceWith(icon("note")) }) : icon("note");
}

/** "Updated today", "Updated 3 days ago", then the date. */
export function updated(at) {
  if (!at) return "";
  const days = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(at * 1000).setHours(0, 0, 0, 0)) / 86400000);
  if (days <= 0) return tr("Updated today");
  if (days === 1) return tr("Updated yesterday");
  if (days < 30) return tr("Updated {n} days ago", { n: days });
  return tr("Updated {date}", { date: new Date(at * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) });
}

export function lengthOf(tracks) {
  const mins = Math.round(tracks.reduce((n, t) => n + (t.duration || 0), 0) / 60);
  if (!mins) return "";
  return mins < 60 ? tr("{n} min", { n: mins }) : tr("{h} hr {m} min", { h: Math.floor(mins / 60), m: mins % 60 });
}

/** The top of the page. */
export function playlistHead(f) {
  const y = f.yours, n = f.tracks.length;
  const cover = h("button", { class: "yours-album-cover pl-cover", type: "button", "aria-label": "Change the cover", title: "Change the cover",
    onclick: (e) => coverMenu(e.currentTarget, f) }, playlistCover({ id: y.id, cover: y.cover }, 1000));
  return h("div", { class: "yours-album-head yours-pl-page" }, cover,
    h("div", { class: "yours-album-text" },
      h("h1", { dir: "auto", translate: "no" }, f.name),
      state.auth?.username ? h("p", { class: "yours-pl-by" }, tr("By {name}", { name: state.auth.username })) : null,
      y.comment ? h("p", { class: "yours-mix-note", dir: "auto", translate: "no" }, y.comment) : null,
      h("p", { class: "yours-album-meta" }, n ? [plural(n, "song"), lengthOf(f.tracks), updated(y.changed)].filter(Boolean).join("\u00a0· ")
        : "Nothing in it yet."),
      !n ? h("div", { class: "yours-album-actions pl-start" }, h("button", { class: "btn primary", type: "button", onclick: () => openAddSongs(f) }, icon("plus"), "Add songs")) :
      h("div", { class: "yours-album-actions" },
        h("button", { class: "btn primary", type: "button", disabled: !n, onclick: () => playAll(f.tracks) }, icon("play"), "Play"),
        h("button", { class: "btn", type: "button", disabled: n < 2, onclick: () => playAll(f.tracks, true) }, icon("shuffle"), "Shuffle"))));
}

// ---- Its cover -----------------------------------------------------------------------------------------

async function save(run, said) {
  try { favouritesChanged(await run()); toast(said, "success"); } catch (err) { toast(err.message, "error"); }
}

export function coverMenu(anchor, f) {
  const item = (ico, label, run) => h("button", { class: "tools-item", type: "button", role: "menuitem", onclick: () => { menu.remove(); run(); } }, icon(ico), label);
  const menu = h("div", { class: "tools-menu", role: "menu" }, h("div", { class: "tools-head", role: "presentation" }, "Cover"),
    item("upload", "Choose a photo…", () => choosePhoto(f)),
    f.tracks.some((t) => t.art) ? item("note", "Use a song's cover…", () => chooseSong(f)) : null,
    f.yours.own_cover ? item("grid", "Back to the mosaic", () => save(() => api("DELETE", `/api/playlists/${f.yours.id}/cover`), "Back to the albums inside")) : null);
  popMenu(anchor, menu);
}

/** A photo from this device, cropped to its middle square and shrunk here, so only that is sent.
 *  ``send`` gets the JPEG. (An artist's picture is chosen the same way: artistpage.js.) */
export function pickPhoto(send) {
  const input = h("input", { type: "file", accept: "image/*", hidden: true });
  input.addEventListener("change", async () => {
    const file = input.files[0];
    input.remove();
    if (!file) return;
    let image;
    try { image = await decodeImage(file); } catch { toast("That file isn't an image Codetta can open. Try JPEG, PNG or WebP.", "error"); return; }
    const w = image.width || image.naturalWidth, tall = image.height || image.naturalHeight, side = Math.min(w, tall);
    const canvas = h("canvas", { width: COVER_SIZE, height: COVER_SIZE });
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(image, (w - side) / 2, (tall - side) / 2, side, side, 0, 0, COVER_SIZE, COVER_SIZE);
    await send(await canvasToBlob(canvas, "image/jpeg", 0.9));
  });
  document.body.append(input); // iPhones only open the picker for an input that's in the page
  input.click();
}

/** Send a picture; the server's answer. */
export async function putPicture(url, blob) {
  const res = await fetch(url, { method: "PUT", body: blob, headers: { "Content-Type": "image/jpeg" } });
  const d = await res.json().catch(() => null);
  if (!res.ok) throw new Error((d && d.detail) || `Upload failed (${res.status})`);
  return d;
}

const choosePhoto = (f) => pickPhoto((blob) => save(() => putPicture(`/api/playlists/${f.yours.id}/cover`, blob), "Cover changed"));

/** One of these songs' covers, each album once: the song picked, or null. */
export async function pickCover(tracks, title, label) {
  const seen = new Map();
  for (const t of tracks) if (t.art && !seen.has(t.art.hash || t.path)) seen.set(t.art.hash || t.path, t);
  let picked = null;
  const grid = h("div", { class: "pl-pick", role: "radiogroup", "aria-label": label });
  setKids(grid, [...seen.values()].slice(0, 60).map((t) => h("button", { class: "pl-pick-one", type: "button", role: "radio", "aria-checked": "false",
    "aria-label": t.tags?.album?.[0] || t.tags?.title?.[0] || t.name, onclick: (e) => {
      picked = t;
      for (const b of grid.children) b.setAttribute("aria-checked", String(b === e.currentTarget));
    } }, h("img", { src: `/api/art?path=${encodeURIComponent(t.path)}${t.art.hash ? `&v=${t.art.hash}` : ""}&size=${TILE}`, alt: "", loading: "lazy", decoding: "async" }))));
  return await ask({ title, details: grid, confirmLabel: "Use this cover" }) ? picked : null;
}

async function chooseSong(f) {
  const t = await pickCover(f.tracks, "Use a song's cover", "Covers in this playlist");
  if (t) await save(() => api("PUT", `/api/playlists/${f.yours.id}/cover?path=${encodeURIComponent(t.path)}`), "Cover changed");
}

/** Its description, under its name here and in music apps. */
export async function describePlaylist(f) {
  const input = h("textarea", { rows: "3", maxlength: "1000", dir: "auto" }, f.yours.comment || "");
  input.value = f.yours.comment || "";
  setTimeout(() => input.focus(), 80);
  if (!await ask({ title: "Playlist description", confirmLabel: "Save",
    details: h("label", { class: "field" }, h("span", { class: "field-label" }, "Description"), input) })) return;
  await save(() => api("PUT", `/api/playlists/${f.yours.id}`, { comment: input.value.trim() }), "Saved");
}
