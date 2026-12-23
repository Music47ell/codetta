// The cards under the player: scroll down for who made the song (tap someone for everything they made that you
// have), more songs by the same people, and the artist. From the files' own tags; only the artist's bio may come
// from Wikipedia, as on their page, and only once you've scrolled.
// Server: routes/listening.py ``song_credits``, core/songcredits.py.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, ask, closeDialog, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { THUMB, TILE, first, plural } from "./state.js";
import { YOURS, navigate } from "./browse.js";
import { artUrlFor } from "./editor.js";
import { artistAvatar } from "./artists.js";
import { aboutOf } from "./artistpage.js";
import { playHere } from "./player.js";

const ROLE = { composer: "Composer", writer: "Writer", lyricist: "Lyricist", producer: "Producer", arranger: "Arranger", conductor: "Conductor",
  remixer: "Remixer", mixer: "Mixer", djmixer: "DJ mixer", engineer: "Engineer" };
const DID = { composer: "{name} wrote it", writer: "{name} wrote it", lyricist: "{name} wrote the words", producer: "{name} produced it",
  arranger: "{name} arranged it", conductor: "{name} conducted it", remixer: "{name} remixed it", mixer: "{name} mixed it", djmixer: "{name} mixed it",
  engineer: "{name} engineered it" };
const FEW = 4; // people shown before "Show all"
const KEEP = 2 * 60 * 1000;

const known = new Map(); // song -> its credits, or a Promise of them
const sc = { host: null, body: null, path: null, about: null }; // about: asks for the artist's bio, once

function creditsOf(path) {
  if (!known.has(path)) {
    const p = api("GET", `/api/yours/credits?path=${encodeURIComponent(path)}`).then((d) => {
      known.set(path, d);
      setTimeout(() => known.delete(path), KEEP); // tags get edited: ask again after a while
      return d;
    })
      .catch(() => { known.delete(path); return null; });
    known.set(path, p);
    if (known.size > 60) known.delete(known.keys().next().value);
  }
  return Promise.resolve(known.get(path));
}

const roles = (list) => list.map((r) => tr(ROLE[r] || r)).join(", ");
const cover = (t, size) => h("span", { class: "sc-art" }, t.art ? h("img", { src: artUrlFor(t, size), alt: "", loading: "lazy", decoding: "async" }) : icon("note"));
const leave = (key) => { closeDialog($("#player-dialog")); navigate(key); };

const personRow = (p) => h("button", { class: "sc-person", type: "button", onclick: () => openPerson(p.name) },
  artistAvatar({ name: p.name }, 42, { picture: !!p.page }), // a picture only for artists of yours: nobody else is looked up
  h("span", { class: "sc-text" }, h("b", { dir: "auto", translate: "no" }, p.name), h("span", { translate: "no" }, roles(p.roles))),
  p.songs > 1 ? h("span", { class: "sc-count" }, plural(p.songs, "song")) : null, icon("chevron"));

/** In a window over the player: everyone on this song. */
function openEveryone(t, people) {
  ask({ title: "Song credits", cls: "sc-dialog", confirmLabel: "Done", cancelLabel: null,
    details: h("div", {}, h("p", { class: "confirm-msg", dir: "auto", translate: "no" }, first(t, "title") || t.name), people.map(personRow)) });
}

/** Everything someone made that's in your library, by album. A tap plays it, and your queue goes on after. */
async function openPerson(name) {
  const d = await api("GET", `/api/yours/credits/person?name=${encodeURIComponent(name)}`).catch(() => null);
  if (!d || !$("#player-dialog").open) return;
  const albums = new Map();
  for (const s of d.songs) {
    const key = `${first(s.track, "album")}\u001f${first(s.track, "albumartist")}`;
    if (!albums.has(key)) albums.set(key, []);
    albums.get(key).push(s);
  }
  const answer = await ask({ title: d.name, cls: "sc-dialog", confirmLabel: "Done", cancelLabel: d.page ? "Go to artist" : null,
    details: h("div", {}, h("p", { class: "confirm-msg" }, `${plural(d.total, "song")} in your library`),
      [...albums.values()].map((list) => [
        h("h3", { class: "sc-album", dir: "auto", translate: "no" }, [first(list[0].track, "album"), first(list[0].track, "albumartist")].filter(Boolean).join(" \u00b7 ")),
        list.map(({ track, roles: did }) => h("button", { class: "sc-person sc-song", type: "button", onclick: () => { closeDialog($("#confirm-dialog")); play(track); } },
          cover(track, THUMB), h("span", { class: "sc-text" }, h("b", { dir: "auto", translate: "no" }, first(track, "title") || track.name), h("span", { translate: "no" }, roles(did)))))])) });
  if (answer === false && d.page) leave(`${YOURS}artist:${d.page}`);
}

function play(t) {
  sc.body.scrollTo({ top: 0 });
  playHere(t);
}

/** The artist: their picture, name, and a few lines of their bio once it's here. */
function artistCard(a) {
  const text = h("p", { class: "sc-bio", dir: "auto" });
  const from = h("a", { class: "sc-from", target: "_blank", rel: "noopener noreferrer", hidden: true }, "From Wikipedia");
  const card = h("section", { class: "sc-card sc-artist" },
    h("img", { class: "sc-pic", alt: "", loading: "lazy", decoding: "async", src: `/api/artists/picture?name=${encodeURIComponent(a.name)}`,
      onerror: (e) => { e.currentTarget.remove(); card.classList.add("no-pic"); } }),
    h("h3", { dir: "auto", translate: "no" }, a.name), text,
    h("div", { class: "sc-foot" }, h("button", { class: "sc-more", type: "button", onclick: () => leave(`${YOURS}artist:${a.id}`) }, "Go to artist"), from));
  sc.about = () => {
    sc.about = null;
    aboutOf(a.id).then((d) => {
      if (!d?.bio || !card.isConnected) return;
      text.textContent = d.bio.text;
      text.lang = d.bio.lang || "";
      from.href = d.bio.url;
      from.hidden = false;
    });
  };
  return card;
}

function draw(t, d) {
  sc.about = null;
  const people = d?.people || [], more = d?.more || [];
  setKids(sc.host,
    people.length ? h("section", { class: "sc-card" }, h("h3", {}, "Credits"), people.slice(0, FEW).map(personRow),
      people.length > FEW ? h("button", { class: "sc-more", type: "button", onclick: () => openEveryone(t, people) }, `Show all ${people.length}`) : null) : null,
    more.length ? h("section", { class: "sc-card" }, h("h3", {}, "More from these people"),
      h("div", { class: "sc-shelf" }, more.map((m) => h("button", { class: "sc-tile", type: "button", onclick: () => play(m.track) },
        cover(m.track, TILE), h("b", { dir: "auto", translate: "no" }, first(m.track, "title") || m.track.name),
        h("span", { dir: "auto", translate: "no" }, tr(DID[m.role] || "{name}", { name: m.name })))))) : null,
    d?.artist ? artistCard(d.artist) : null);
  $("#player-dialog").classList.toggle("has-cards", !!sc.host.children.length);
  scrolled();
}

/** Past the cover, the song's name and Play stay on top. */
function scrolled() {
  const top = sc.body.scrollTop;
  $("#player-dialog").classList.toggle("ps-scrolled", $("#player-dialog").classList.contains("now-mode") && top > sc.body.clientHeight * 0.5);
  if (top > 8) sc.about?.();
}

/** Set up once, with the player: ``host`` holds the cards, ``body`` scrolls. */
export function setupSongCards(host, body) {
  sc.host = host; sc.body = body;
  body.addEventListener("scroll", scrolled, { passive: true });
}

/** The cards for the song that's playing. The last song's stay until this one's are here, so nothing jumps. */
export async function showSongCards(t) {
  scrolled();
  if (sc.path === t.path) return;
  sc.path = t.path;
  const d = await creditsOf(t.path);
  if (sc.path === t.path) draw(t, d);
}
