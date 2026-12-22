// Sharing a playlist with the people on this Codetta, and choosing whether music apps show it: the Sharing
// button on a playlist's page (and a smart playlist's, and a mix's), "Shared with you" on Home, and the
// page of a playlist someone else shares, to play or save a copy of.
// Server: routes/sharing.py, where everything starts private.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { ask, closeDialog, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { TILE, plural, toast } from "./state.js";
import { hashFor, navigate } from "./browse.js";
import { playAll } from "./player.js";
import { t as tr } from "./i18n.js";
import { favouritesChanged, yoursKey } from "./yours.js";
import { lengthOf, updated } from "./playlistpage.js";

export const sharedKey = (x) => yoursKey("shared", `${x.who}:${x.key}`);
export const sharedCoverUrl = (x, size) => `/api/shared/${x.who}/${x.key}/cover?size=${size}&v=${encodeURIComponent(x.cover)}`;

function sharedCover(x, size) {
  return x.cover ? h("img", { src: sharedCoverUrl(x, size), alt: "", loading: "lazy", decoding: "async",
    onerror: (e) => e.currentTarget.replaceWith(icon("note")) }) : icon("note");
}

// ---- One of your own lists -----------------------------------------------------------------------------

function choice(label, options, value, pick) {
  const box = h("div", { class: "segmented set-seg", role: "radiogroup", "aria-label": label });
  const draw = (v) => setKids(box, options.map(([id, text]) => h("button", { type: "button", role: "radio", "aria-checked": String(id === v),
    class: id === v ? "active" : "", onclick: async () => { if (id !== v && await pick(id)) draw(id); } }, text)));
  draw(value);
  return box;
}

/** The Sharing sheet for a list of yours. ``key``: a playlist's number, a smart playlist's ID or a mix's. */
export async function openSharing(key, name, { mix = false } = {}) {
  const at = `/api/lists/${encodeURIComponent(key)}/sharing`;
  let d;
  try { d = await api("GET", at); } catch (err) { toast(err.message, "error"); return; }
  const was = { shared: d.shared, apps: d.apps };
  const save = async (change) => {
    try { d = await api("PUT", at, change); return true; } catch (err) { toast(err.message, "error"); return false; }
  };
  const part = (title, control, hint) => h("div", { class: "share-part" }, h("span", { class: "field-label" }, title), control, h("p", { class: "hint" }, hint));
  const who = !d.others ? part("Who can see it", null, "Only you. Add people in Settings → People, and you can share playlists with them.")
    : d.can_share ? part("Who can see it", choice("Who can see it", [[false, "Only you"], [true, "Everyone here"]], d.shared, (v) => save({ shared: v })),
      "Everyone here can play it and save a copy, in Codetta and in their music apps. Only you can change it.")
    : part("Who can see it", h("button", { class: "btn small", type: "button", onclick: () => shareToday(key) }, icon("plus"), "Share today's songs"),
      "Only you: a mix would show what you've been listening to. This makes a playlist of today's songs that everyone here can see.");
  await ask({ title: mix ? tr(name) : name, cancelLabel: null, confirmLabel: "Done", cls: "share-sheet",
    details: h("div", { class: "share-parts" }, who,
      part("Where it shows", choice("Where it shows", [[true, "Codetta and music apps"], [false, "Only in Codetta"]], d.apps, (v) => save({ apps: v })),
        "Kept only in Codetta, it's left out of Symfonium, Narjo and the others. Nothing is deleted.")) });
  if (d.shared !== was.shared || d.apps !== was.apps) favouritesChanged(null); // the page says whether it's shared
}

async function shareToday(id) {
  try {
    const d = await api("POST", `/api/mixes/${encodeURIComponent(id)}/share`);
    const open = document.querySelector("dialog.share-sheet[open]");
    if (open) closeDialog(open);
    favouritesChanged(null);
    toast("Shared with everyone here", "success");
    navigate(yoursKey("playlist", d.id));
  } catch (err) { toast(err.message, "error"); }
}

export function sharingButton(key, name, { shared = false, mix = false } = {}) {
  return h("button", { class: "btn share-btn", type: "button", onclick: () => openSharing(key, name, { mix }) }, icon(shared ? "people" : "lock"), shared ? "Shared" : mix ? "Sharing" : "Private");
}

// ---- What others share ---------------------------------------------------------------------------------

/** "Shared with you" on Home (nothing at all until someone shares something). */
export function sharedShelf(lists) {
  if (!lists?.length) return null;
  return h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, "Shared with you"), h("span", { class: "yours-sec-count" }, plural(lists.length, "playlist"))),
    h("div", { class: "yours-playlists" }, lists.map((x) => h("a", { class: "folder yours-pl", href: hashFor(sharedKey(x)), "data-path": sharedKey(x) },
      h("span", { class: "folder-cover" }, sharedCover(x, TILE)),
      h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto", translate: "no" }, x.name),
        h("span", { class: "folder-meta" }, tr("By {name}", { name: x.by }), "\u00a0· ", plural(x.tracks, "song")))))));
}

/** The top of a shared playlist's page: as one of your own, with a copy to save instead of tools to change it. */
export function sharedHead(f) {
  const x = f.yours.list, n = f.tracks.length;
  const copy = h("button", { class: "btn", type: "button", onclick: async () => {
    copy.disabled = true;
    try {
      const d = await api("POST", `/api/shared/${x.who}/${x.key}/copy`);
      favouritesChanged(null);
      toast("Saved to your playlists", "success");
      navigate(yoursKey("playlist", d.id));
    } catch (err) { copy.disabled = false; toast(err.message, "error"); }
  } }, icon("plus"), "Save a copy");
  return h("div", { class: "yours-album-head yours-pl-page" },
    h("span", { class: "yours-album-cover" }, sharedCover(x, 1000)),
    h("div", { class: "yours-album-text" },
      h("p", { class: "yours-mix-kind" }, x.smart ? "Shared smart playlist" : "Shared playlist"),
      h("h1", { dir: "auto", translate: "no" }, f.name),
      h("p", { class: "yours-pl-by" }, tr("By {name}", { name: x.by })),
      x.comment ? h("p", { class: "yours-mix-note", dir: "auto", translate: x.smart ? null : "no" }, x.comment) : null,
      h("p", { class: "yours-album-meta" }, n ? [plural(x.total, "song"), lengthOf(f.tracks), x.smart ? "" : updated(x.changed)].filter(Boolean).join("\u00a0· ") : "This playlist is empty."),
      h("div", { class: "yours-album-actions" },
        h("button", { class: "btn primary", type: "button", disabled: !n, onclick: () => playAll(f.tracks) }, icon("play"), "Play"),
        h("button", { class: "btn", type: "button", disabled: n < 2, onclick: () => playAll(f.tracks, true) }, icon("shuffle"), "Shuffle"),
        copy)));
}
