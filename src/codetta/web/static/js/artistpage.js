// An artist's page in Home (Apple Music style): their picture big with the name over it, Play (an
// artist mix) and Shuffle, Top songs from your plays, their albums, singles and EPs, the albums they're
// on, then "Not in your library" (missing.js), similar artists you have, a bio, and their folder.
// Server: routes/listening.py ``artist_page``, core/artistpages.py, /api/artists/about.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { t as tr, currentLanguage } from "./i18n.js";
import { els, plural } from "./state.js";
import { hashFor, YOURS } from "./browse.js";
import { heartButton } from "./hearts.js";
import { playAll } from "./player.js";
import { artistAvatar, bioCard } from "./artists.js";
import { albumCard, albumRow, shelfOf, songRow, viewToggle } from "./yours.js";

const about = new Map(); // artist ID + language -> the /api/artists/about answer (or a Promise of it)

function aboutOf(id) {
  const key = `${id}\u001f${currentLanguage()}`;
  if (!about.has(key)) {
    const p = api("GET", `/api/artists/about?id=${encodeURIComponent(id)}&lang=${encodeURIComponent(currentLanguage())}`)
      .then((d) => { about.set(key, d); return d; }).catch(() => { about.delete(key); return null; });
    about.set(key, p);
    if (about.size > 100) about.delete(about.keys().next().value);
  }
  return Promise.resolve(about.get(key));
}

/** The top: their picture, big, with the name over it; plays, albums and a heart; Play and Shuffle. */
export function artistPageHead(f) {
  const a = f.yours.artist;
  const pic = h("div", { class: "artist-hero-pic" });
  const img = h("img", { alt: "", decoding: "async",
    src: `/api/artists/picture?name=${encodeURIComponent(a.name)}${a.folder ? `&folder=${encodeURIComponent(a.folder)}` : ""}` });
  img.addEventListener("error", () => { pic.classList.add("no-pic"); pic.replaceChildren(artistAvatar({ name: a.name }, 240)); });
  pic.append(img);
  const counts = [a.total_plays ? plural(a.total_plays, "play") : null,
    a.albums.length ? plural(a.albums.length, "album") : null,
    !a.albums.length && a.singles.length ? plural(a.singles.length, "single") : null,
    plural(a.songs, "song")].filter(Boolean);
  return h("div", { class: "artist-hero" },
    pic,
    h("div", { class: "artist-hero-text" },
      h("h1", { dir: "auto", translate: "no" }, a.name),
      h("p", { class: "artist-hero-meta" }, h("span", {}, counts.join(" · ")), heartButton("artist", a.name, a.name, { cls: "in-title" })),
      h("div", { class: "yours-album-actions" },
        h("button", { class: "btn primary", type: "button", disabled: !a.mix.length, title: "Their songs, your favourites and most played first",
          onclick: () => playAll(a.mix) }, icon("play"), "Play"),
        h("button", { class: "btn", type: "button", disabled: a.all.length < 2, onclick: () => playAll(a.all, true) }, icon("shuffle"), "Shuffle"))));
}

/** An album on their page: its year, and who it's with when it's a collaboration ("with Metro Boomin"). */
const theirs = (a) => ({ ...a, artist: a.with?.length ? tr("with {names}", { names: a.with.join(", ") }) : "" });

function shelf(key, title, items, card, row, count) {
  return h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, title), count ? h("span", { class: "yours-sec-count" }, count) : null,
      h("span", { class: "spacer" }), viewToggle(key)),
    shelfOf(key, items, card, row, { cls: "yours-genre-albums" }));
}

/** Top songs and the albums, on the page's shelves. */
export function renderYoursArtist(f) {
  const a = f.yours.artist;
  const top = f.yours.top;
  setKids(els.folders,
    top.length ? h("section", { class: "yours-sec artist-top" },
      h("div", { class: "yours-sec-head" }, h("h2", {}, "Top songs"),
        h("span", { class: "yours-sec-count" }, a.total_plays ? "By your plays" : "Your favourites")),
      h("div", { class: "yours-rows artist-top-rows" }, top.map((t) => songRow(t, top)))) : null,
    a.albums.length ? shelf("artistalbums", "Albums", a.albums.map(theirs), albumCard, albumRow, plural(a.albums.length, "album")) : null,
    a.singles.length ? shelf("artistsingles", "Singles & EPs", a.singles.map(theirs), albumCard, albumRow, "") : null,
    a.appears.length ? shelf("artistappears", "Appears on", a.appears, albumCard, albumRow, "") : null);
}

/** Below "Not in your library": similar artists you have, the bio, and the way to their folder. */
export function renderArtistMore(f) {
  const a = f.yours.artist;
  const similar = h("div", { class: "artist-similar-slot" });
  const bio = h("div", { class: "artist-extra" });
  setKids(els.tracks, similar, bio,
    a.folder != null ? h("p", { class: "artist-folder-link" },
      h("a", { class: "btn", href: hashFor(a.folder), title: "Their folder, to edit tags and files" }, icon("folder"), "Show in Library")) : null);
  aboutOf(a.id).then((d) => {
    if (!d || !similar.isConnected) return;
    const mine = (d.similar || []).filter((s) => s.id);
    if (mine.length) {
      setKids(similar, h("section", { class: "yours-sec" },
        h("div", { class: "yours-sec-head" }, h("h2", {}, "Similar artists"), h("span", { class: "yours-sec-count" }, "In your library")),
        h("div", { class: "yours-shelf artist-similar" }, mine.slice(0, 12).map((s) => h("a", {
          class: "folder yours-card yours-artist", href: hashFor(`${YOURS}artist:${s.id}`), title: s.name },
        h("span", { class: "folder-cover yours-artist-pic" }, artistAvatar({ name: s.name, folder: s.folder }, 160)),
        h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto", translate: "no" }, s.name)))))));
    }
    if (d.bio) setKids(bio, bioCard(d.bio, bio));
  });
}
