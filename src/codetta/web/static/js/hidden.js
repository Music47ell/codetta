// Hide from listeners: albums and folders only the owner (and library managers) see. The server leaves
// them out of everything a listener gets (core/hidden.py); here are the menu line, the mark on an album's
// page and the list in Settings → People.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { isPerson, plural, state, toast } from "./state.js";
import { renderFolderHead } from "./tools.js";
import { flatRow, rowCovers } from "./flatrow.js";
import { t as tr } from "./i18n.js";

let known = { paths: [], albums: [], items: [], artists: [], by_artist: [], listeners: 0 };

/** What's hidden, for the menus: asked once as the owner's page opens, and answered anew by every change. */
export async function loadHidden() {
  if (isPerson() || !state.auth?.auth_enabled) return;
  try { known = await api("GET", "/api/hidden"); } catch { return; }
  if (known.paths.length) renderFolderHead(); // the page may have been drawn first
}

/** Whether listeners don't see this album (by its ID) or folder. */
const isHidden = ({ album = null, path = null }) => (album ? known.albums.includes(album) : known.paths.some((p) => path === p || path?.startsWith(`${p}/`)));

async function setHidden(what, on, name) {
  try {
    known = await api("POST", "/api/hidden", { ...what.album ? { album: what.album } : { paths: [what.path] }, hidden: on });
    toast(tr(on ? "Listeners don't see {name} any more" : "Listeners can see {name} again", { name }), "success", { label: "Undo", run: () => setHidden(what, !on, name) });
    renderFolderHead();
    for (const fn of watching) fn();
  } catch (err) { toast(err.message, "error"); }
}
const watching = new Set();

/** The line in an album's or a folder's menu; none when there's nobody to hide it from. */
export function hideItem(what, name) {
  if (isPerson() || !(known.listeners || known.paths.length) || !(what.album || what.path)) return null;
  const on = isHidden(what);
  return { icon: on ? "eye" : "eyeoff", label: on ? "Show to listeners" : "Hide from listeners", run: () => setHidden(what, !on, name),
    title: on ? null : "Gone for listeners: Home, folders, search, mixes and music apps. You and library managers still see it" };
}

const eye = (label) => h("span", { class: "flag flag-hidden", role: "img", "aria-label": tr(label), title: tr(label) }, icon("eyeoff"));
/** The eye on an album's page when listeners don't see it: by its details, or by its artist's name
 *  (``byName``) when they see nothing of that artist at all. Only ever one of the two. */
export const hiddenMark = (album, { byName = false } = {}) => (album && !isPerson() && isHidden({ album }) && known.by_artist.includes(album) === byName
  ? eye(byName ? "Listeners don't see this artist" : "Listeners don't see this album") : null);
/** The same by the name on an artist's own page. */
export const artistHiddenMark = (id) => (id && !isPerson() && known.artists.includes(id) ? eye("Listeners don't see this artist") : null);

/** Settings → People: what listeners don't see, each with a way back. */
export function hiddenList() {
  const box = h("div", { class: "people-box", id: "set-hidden", "data-keys": "hide hidden album folder private listeners secret" });
  const draw = () => {
    if (box.isConnected || !box.childNodes.length) setKids(box, h("h3", { class: "set-group" }, "Hidden from listeners"), h("div", { class: "set-card people-list flat-rows" },
      known.items.length ? known.items.map((x) => {
        const folder = /\.[a-z0-9]{2,4}$/i.test(x.path) ? x.path.replace(/\/[^/]*$/, "") : x.path;
        return flatRow({ title: x.name, folder, sub: [x.artist, x.songs ? x.albums > 1 ? `${plural(x.albums, "album")}, ${plural(x.songs, "song")}` : plural(x.songs, "song") : "Not in the library now"],
          main: { label: "Show", title: tr("Let listeners see {name} again", { name: x.name }), run: () => setHidden({ path: x.path }, false, x.name) } });
      }) : h("p", { class: "hint set-pad" }, "Nothing. To hide something, open an album's ⋯ menu and choose Hide from listeners.")));
    rowCovers(box);
  };
  watching.clear(); // one list on screen at a time
  watching.add(draw);
  loadHidden().then(draw);
  draw();
  return box;
}
