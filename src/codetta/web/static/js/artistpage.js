// An artist's page in Home (Apple Music style): their picture big with the name over it; Play (an artist
// mix), Shuffle and Show in Library, as an album's page has them; their bio and similar artists, as their
// Library folder has them; Top songs (what
// everyone plays most, of those you have, or your own plays); their albums, singles and EPs, and the albums
// they're on; then "Not in your library" (missing.js).
// Server: routes/listening.py ``artist_page``, core/artistpages.py, /api/artists/about.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, lookingFor, setKids } from "./dom.js";
import { artistHiddenMark } from "./hidden.js";
import { api } from "./api.js";
import { t as tr, currentLanguage } from "./i18n.js";
import { els, first, isListener, plural, state, toast } from "./state.js";
import { hashFor } from "./browse.js";
import { heartButton } from "./hearts.js";
import { playAll } from "./player.js";
import { artistAvatar, artistPhoto, fillArtistExtra, picturesChanged } from "./artists.js";
import { pickCover, pickPhoto, putPicture } from "./playlistpage.js";
import { popMenu } from "./tools.js";
import { albumCard, albumRow, shelfOf, songRow, viewToggle } from "./yours.js";

const about = new Map(); // artist ID + language -> the /api/artists/about answer (or a Promise of it)

export function aboutOf(id) {
  const key = `${id}\u001f${currentLanguage()}`;
  if (!about.has(key)) {
    const p = api("GET", `/api/artists/about?id=${encodeURIComponent(id)}&lang=${encodeURIComponent(currentLanguage())}`)
      .then((d) => { about.set(key, d); return d; }).catch(() => { about.delete(key); return null; });
    about.set(key, p);
    if (about.size > 100) about.delete(about.keys().next().value);
  }
  return Promise.resolve(about.get(key));
}

/** Their bio and similar artists, under the buttons: shown at once when known, else once the server answers. */
function aboutSlot(id) {
  const slot = h("div", { class: "artist-extra" });
  const known = about.get(`${id}\u001f${currentLanguage()}`);
  if (known && !(known instanceof Promise)) fillArtistExtra(slot, known, { home: true });
  else {
    setKids(slot, lookingFor("Looking for a bio and similar artists…"));
    aboutOf(id).then((d) => { if (slot.isConnected || !known) fillArtistExtra(slot, d, { home: true }); });
  }
  return slot;
}

/** Their picture big, with the button that changes it (for who may change the library). */
function heroPicture(a) {
  const pic = h("div", { class: "artist-hero-pic" });
  const draw = () => {
    pic.classList.remove("no-pic");
    const img = h("img", { alt: "", decoding: "async", src: artistPhoto(a, 400) });
    img.addEventListener("error", () => { pic.classList.add("no-pic"); pic.replaceChildren(artistAvatar({ name: a.name }, 240, { picture: false })); });
    setKids(pic, img);
  };
  draw();
  if (isListener()) return pic;
  const url = `/api/artists/picture?name=${encodeURIComponent(a.name)}`;
  const save = async (run, said) => {
    try {
      const d = await run();
      a.own_picture = d.own;
      picturesChanged(d.stamp);
      draw();
      toast(said, "success");
    } catch (err) { toast(err.message, "error"); }
  };
  const change = (anchor) => {
    const item = (ico, label, run) => h("button", { class: "tools-item", type: "button", role: "menuitem", onclick: () => { menu.remove(); run(); } }, icon(ico), label);
    const menu = h("div", { class: "tools-menu", role: "menu" }, h("div", { class: "tools-head", role: "presentation" }, "Artist picture"),
      item("upload", "Choose a photo…", () => pickPhoto((blob) => save(() => putPicture(url, blob), "Picture changed"))),
      a.all.some((t) => t.art) ? item("note", "Use an album's cover…", async () => {
        const t = await pickCover(a.all, "Use an album's cover", "Covers of their albums");
        if (t) save(() => api("PUT", `${url}&path=${encodeURIComponent(t.path)}`), "Picture changed");
      }) : null,
      a.own_picture ? item("undo", "Back to the automatic one", () => save(() => api("DELETE", url), "Back to the automatic picture")) : null);
    popMenu(anchor, menu);
  };
  return h("div", { class: "artist-hero-wrap" }, pic,
    h("button", { class: "artist-hero-edit", type: "button", "aria-label": "Change picture", title: "Change picture", onclick: (e) => change(e.currentTarget) }, icon("pencil")));
}

/** The top: their picture, the name, plays, albums and a heart; Play, Shuffle and Show in Library; then
 *  their bio and similar artists. */
export function artistPageHead(f) {
  const a = f.yours.artist;
  const counts = [a.total_plays ? plural(a.total_plays, "play") : null,
    a.albums.length ? plural(a.albums.length, "album") : null,
    !a.albums.length && a.singles.length ? plural(a.singles.length, "single") : null,
    plural(a.songs, "song")].filter(Boolean);
  return h("div", { class: "artist-hero" },
    heroPicture(a),
    h("div", { class: "artist-hero-text" },
      h("h1", { dir: "auto", translate: "no" }, a.name, artistHiddenMark(a.id)),
      h("p", { class: "artist-hero-meta" }, h("span", {}, counts.join(" · ")), heartButton("artist", a.name, a.name, { cls: "in-title" })),
      h("div", { class: "yours-album-actions" },
        h("button", { class: "btn primary", type: "button", disabled: !a.mix.length, title: "Their songs, your favourites and most played first",
          onclick: () => playAll(a.mix) }, icon("play"), "Play"),
        h("button", { class: "btn", type: "button", disabled: a.all.length < 2, onclick: () => playAll(a.all, true) }, icon("shuffle"), "Shuffle"),
        a.folder != null ? h("a", { class: "btn show-in-lib owner-only", href: hashFor(a.folder), title: "Their folder, to edit tags and files" },
          icon("folder"), "Show in Library") : null),
      aboutSlot(a.id)));
}

/** An album on their page: its year, and who it's with when it's a collaboration ("with Metro Boomin"). */
const theirs = (a) => ({ ...a, artist: a.with?.length ? tr("with {names}", { names: a.with.join(", ") }) : "" });

function shelf(key, title, items, card, row, count) {
  return h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, title), count ? h("span", { class: "yours-sec-count" }, count) : null,
      h("span", { class: "spacer" }), viewToggle(key)),
    shelfOf(key, items, card, row, { cls: "yours-genre-albums" }));
}

// ---- Top songs -----------------------------------------------------------------------------------------
// Two lists of the songs you have: Popular (what everyone plays most, through /api/popular/artist: only
// with the Popular songs connection on) and Your plays. Popular first, unless you last picked the other;
// whichever there is when there's only one, and then with nothing to switch.

const TOP_KEY = "codetta-artist-top"; // "yours", or nothing for Popular
const popular = new Map(); // artist ID -> their popular songs ([] when nobody could say)
let popularOff = 0; // the connection is off: not asked again for a minute (Settings may change it)
const GIVE_UP = 6000; // ms before your plays show instead, if they haven't come

const wantsYours = () => { try { return localStorage.getItem(TOP_KEY) === "yours"; } catch { return false; } };

/** Their popular songs: an array when known, or a Promise of one. */
function popularOf(id) {
  if (popular.has(id)) return popular.get(id);
  if (Date.now() < popularOff) return [];
  const p = api("GET", `/api/popular/artist?id=${encodeURIComponent(id)}`).then((d) => {
    if (!d.on) { popularOff = Date.now() + 60000; popular.delete(id); return []; }
    popular.set(id, d.tracks);
    return d.tracks;
  }).catch(() => { popular.delete(id); return []; });
  popular.set(id, p);
  if (popular.size > 100) popular.delete(popular.keys().next().value);
  return p;
}

function topSongs(f) {
  const a = f.yours.artist, plays = f.yours.plays || {};
  const mine = (f.yours.mine ??= f.yours.top); // kept apart: ``top`` grows to hold both lists
  const box = h("section", { class: "yours-sec artist-top" });
  let all = false; // See all: every one of them in rows, instead of a strip swiped sideways
  const draw = (everyone) => {
    f.yours.top = [...new Map([...mine, ...everyone].map((t) => [t.path, t])).values()]; // so each one's menu finds it
    const both = mine.length > 0 && everyone.length > 0;
    const showMine = mine.length > 0 && (!everyone.length || wantsYours());
    const list = showMine ? mine : everyone;
    box.hidden = !list.length;
    if (!list.length) return;
    const pick = (v) => { try { if (v) localStorage.setItem(TOP_KEY, "yours"); else localStorage.removeItem(TOP_KEY); } catch { /* private mode */ } draw(everyone); };
    // On their own page the artist goes without saying: the album, and (in yours) how often you've played it.
    const rows = list.map((t) => songRow(t, list, [first(t, "album"), showMine && plays[t.path] ? plural(plays[t.path], "play") : ""].filter(Boolean).join("\u00a0· ")));
    setKids(box,
      h("div", { class: "yours-sec-head" }, h("h2", {}, "Top songs"),
        both ? null : h("span", { class: "yours-sec-count" }, !showMine ? "Popular" : a.total_plays ? "By your plays" : "Your favourites"),
        h("span", { class: "spacer" }),
        list.length > 3 ? h("button", { class: "yours-all link-btn", type: "button", "aria-expanded": String(all), onclick: () => { all = !all; draw(everyone); } }, all ? "Show less" : "See all") : null),
      both ? h("div", { class: "order-toggle", role: "group", "aria-label": "Popular songs, or the ones you play most" },
        [[false, "Popular"], [true, a.total_plays ? "Your plays" : "Your favourites"]].map(([v, label]) => h("button", { type: "button", "aria-pressed": String(showMine === v),
          onclick: () => { if (showMine !== v) pick(v); } }, label))) : null,
      h("div", { class: all || list.length <= 3 ? "yours-rows artist-top-rows" : "yours-strip" }, rows));
  };
  const known = popularOf(a.id);
  if (Array.isArray(known)) { draw(known); return box; }
  if (mine.length && wantsYours()) draw([]); // yours was picked: there already, and the switch joins it
  else setKids(box, h("div", { class: "yours-sec-head" }, h("h2", {}, "Top songs")), lookingFor("Looking up their popular songs…"));
  const late = setTimeout(() => { if (box.isConnected) draw([]); }, GIVE_UP);
  known.then((songs) => { clearTimeout(late); draw(songs); });
  return box;
}

/** Top songs and the albums, on the page's shelves. */
export function renderYoursArtist(f) {
  const a = f.yours.artist;
  setKids(els.folders,
    topSongs(f),
    a.albums.length ? shelf("artistalbums", "Albums", a.albums.map(theirs), albumCard, albumRow, plural(a.albums.length, "album")) : null,
    a.singles.length ? shelf("artistsingles", "Singles & EPs", a.singles.map(theirs), albumCard, albumRow, plural(a.singles.length, "release")) : null,
    a.appears.length ? shelf("artistappears", "Appears on", a.appears, albumCard, albumRow, plural(a.appears.length, "album")) : null);
}
