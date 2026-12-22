// Your own ratings: one to five stars on an album's page in Home, and in a song's menu. Tap a star to
// rate, or the same one again to take it away. The same ratings your music apps show, and smart
// playlists use; mixes lean towards four and five stars and leave one-star songs out. Only you see them.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { plural, state, toast } from "./state.js";
import { YOURS, folderCache } from "./browse.js";

const songs = new Map(); // path -> rating, as far as the page knows

/** Five stars showing ``value`` (0: none). ``save(n)`` keeps it; if that fails they go back. */
function stars(value, save) {
  let now = value, busy = false;
  const btns = [1, 2, 3, 4, 5].map((n) => h("button", { class: "rate-star", type: "button", onclick: async (e) => {
    e.preventDefault(); e.stopPropagation();
    if (busy) return;
    const was = now;
    busy = true;
    show(n === now ? 0 : n);
    navigator.vibrate?.(10);
    try { await save(now); } catch (err) { show(was); toast(err.message, "error"); } finally { busy = false; }
  } }, icon("star")));
  const box = h("div", { class: "rate", role: "group", "aria-label": "Your rating" }, btns);
  function show(v) {
    now = v;
    btns.forEach((b, i) => {
      b.classList.toggle("on", i < v);
      b.setAttribute("aria-pressed", String(i + 1 === v));
      const label = i + 1 === v ? "Take your rating away" : plural(i + 1, "star");
      b.setAttribute("aria-label", label);
      b.title = label;
    });
  }
  show(value);
  return Object.assign(box, { show });
}

/** What the people here who share theirs give it, on average (never whose is whose: the server only
 *  answers once there are enough of them). */
function householdLine(line, d) {
  line.hidden = !d;
  if (d) setKids(line, h("span", { "aria-hidden": "true" }, "★ "), d.average.toLocaleString(undefined, { minimumFractionDigits: 1 }), "\u00a0· ", h("span", {}, `${d.people} people here`));
}

/** An album's stars, on its page in Home, with the household's average under them. */
export function albumStars(album, rating, household) {
  const line = h("p", { class: "rate-here" });
  householdLine(line, household);
  return h("div", { class: "rate-album" }, stars(rating || 0, async (n) => {
    const d = await api("PUT", "/api/yours/rating", { album: album.id, rating: n });
    householdLine(line, d.household);
    if (state.folder?.yours?.album?.id === album.id) Object.assign(state.folder.yours, { rating: n, household: d.household });
    for (const key of [...folderCache.keys()]) if (key.startsWith(YOURS) && key !== state.path) folderCache.delete(key); // Albums, sorted by rating
  }), line);
}

/** A song's stars, for the top of its menu: asked for as the menu opens. */
export function songStars(path) {
  let touched = false;
  const row = stars(songs.get(path) || 0, async (n) => {
    touched = true;
    await api("PUT", "/api/yours/rating", { path, rating: n });
    songs.set(path, n);
  });
  api("GET", `/api/yours/rating?path=${encodeURIComponent(path)}`)
    .then((d) => { songs.set(path, d.rating); if (!touched) row.show(d.rating); }).catch(() => { /* empty stars: a tap still rates */ });
  return row;
}
