// Learn more, under the player: who made the song (tap someone for everything they made that you have), how it
// sounds, songs that sound alike, more by the same people, the release, and the artist. Flat rows, like the Inbox.
// From the files' own tags, and your own AudioMuse-AI if you have one; only the artist's bio may come from
// Wikipedia, as on their page. The bio is asked for only once you look.
// Server: routes/listening.py ``song_credits`` and ``song_sounds``, core/songcredits.py.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, ask, closeDialog, h, icon, reducedMotion, setKids } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { THUMB, first, plural } from "./state.js";
import { YOURS, navigate } from "./browse.js";
import { artUrlFor } from "./editor.js";
import { artistAvatar } from "./artists.js";
import { aboutOf } from "./artistpage.js";
import { playHere } from "./player.js";
import { shows } from "./shown.js";

const ROLE = { artist: "Artist", composer: "Composer", writer: "Writer", lyricist: "Lyricist", producer: "Producer", arranger: "Arranger", conductor: "Conductor",
  remixer: "Remixer", mixer: "Mixer", djmixer: "DJ mixer", engineer: "Engineer" };
const DID = { composer: "{name} wrote it", writer: "{name} wrote it", lyricist: "{name} wrote the words", producer: "{name} produced it",
  arranger: "{name} arranged it", conductor: "{name} conducted it", remixer: "{name} remixed it", mixer: "{name} mixed it", djmixer: "{name} mixed it",
  engineer: "{name} engineered it" };
const FEW = 5; // people shown before "Show all"
const ENERGY = { low: "Low", medium: "Medium", high: "High" };
const MOOD = { danceable: "Danceable", aggressive: "Aggressive", happy: "Happy", party: "Party", relaxed: "Relaxed", sad: "Sad" };
const KEEP = 2 * 60 * 1000;

const known = new Map(); // song -> its credits, or a Promise of them
const sounds = new Map(); // song -> how it sounds
const sc = { host: null, body: null, button: null, path: null, later: [], soon: 0 }; // later: what's asked for once you scroll down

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

/** Someone on the song. The people it credits open everything they made; an artist with only their name on it, their page. */
const personRow = (p) => {
  const go = p.credited ? () => openPerson(p.name) : p.page ? () => leave(`${YOURS}artist:${p.page}`) : null;
  return h(go ? "button" : "div", { class: "sc-person", type: go ? "button" : null, onclick: go },
    artistAvatar({ name: p.name }, 42, { picture: !!p.page }), // a picture only for artists of yours: nobody else is looked up
    h("span", { class: "sc-text" }, h("b", { dir: "auto", translate: "no" }, p.name), h("span", { translate: "no" }, roles(p.roles))),
    p.songs > 1 ? h("span", { class: "sc-count" }, plural(p.songs, "song")) : null, go ? icon("chevron") : null);
};

/** The song's artists first, then everyone it credits; one row for someone who's both. */
function everyone(d) {
  const out = new Map((d?.artists || []).map((a) => [a.name.toLowerCase(), { ...a, roles: ["artist"], credited: false }]));
  for (const p of d?.people || []) {
    const was = out.get(p.name.toLowerCase());
    out.set(p.name.toLowerCase(), { ...p, page: p.page || was?.page, songs: Math.max(p.songs, was?.songs || 0), roles: [...(was?.roles || []), ...p.roles], credited: true });
  }
  return [...out.values()];
}

/** A song of yours in a list, with its own Play. */
const songRow = (t, says) => h("div", { class: "sc-person sc-play" }, cover(t, THUMB),
  h("span", { class: "sc-text" }, h("b", { dir: "auto", translate: "no" }, first(t, "title") || t.name), h("span", { dir: "auto", translate: "no" }, says)),
  h("button", { class: "sc-btn", type: "button", "aria-label": tr("Play {name}", { name: first(t, "title") || t.name }), onclick: () => play(t) }, "Play"));

const section = (title, ...what) => h("section", { class: "sc-part" }, h("h3", {}, title), ...what);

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
  const card = section("About the artist",
    h("div", { class: "sc-who" }, artistAvatar({ name: a.name }, 64, { picture: true }), h("b", { dir: "auto", translate: "no" }, a.name),
      h("button", { class: "sc-btn", type: "button", onclick: () => leave(`${YOURS}artist:${a.id}`) }, "Go to artist")), text, from);
  sc.later.push({ run: () => aboutOf(a.id).then((d) => {
    if (!d?.bio || !card.isConnected) return;
    text.textContent = d.bio.text;
    text.lang = d.bio.lang || "";
    from.href = d.bio.url;
    from.hidden = false;
  }) });
  return card;
}

/** "2005-04-04" -> "April 4, 2005" the way your language writes it; a year or a month stays as short as it is. */
function dateText(s) {
  const [, y, m, d] = /^(\d{4})(?:-(\d\d))?(?:-(\d\d))?/.exec(s) || [];
  if (!y || !m || m === "00") return y || s;
  const at = new Date(Date.UTC(+y, m - 1, d > 0 ? +d : 1));
  return Number.isNaN(+at) ? y : at.toLocaleDateString(document.documentElement.lang || undefined, { timeZone: "UTC", year: "numeric", month: "long", ...(d > 0 ? { day: "numeric" } : {}) });
}

/** BPM and key as the file has them; energy and mood as AudioMuse-AI heard them. Nothing known: not there at all. */
function soundPart(facts) {
  const tile = (big, small) => h("div", { class: "sc-tile" }, h("b", {}, big), h("span", {}, small));
  const tiles = h("div", { class: "sc-tiles" }, facts.bpm ? tile(String(facts.bpm), "BPM") : null, facts.key ? tile(facts.key, "Key") : null);
  const mood = h("p", { class: "sc-mood", hidden: true });
  const part = section("How it sounds", tiles, mood);
  part.hidden = !tiles.children.length;
  const alike = section("Sounds like this");
  alike.hidden = true;
  const path = sc.path;
  // Fetched a moment after the song shows, so it's in place before you scroll and nothing shifts under your finger.
  sc.later.push({ soon: true, run: async () => {
    if (!sounds.has(path)) {
      sounds.set(path, api("GET", `/api/yours/sounds?path=${encodeURIComponent(path)}`).catch(() => { sounds.delete(path); return {}; }));
      if (sounds.size > 60) sounds.delete(sounds.keys().next().value);
    }
    const d = await sounds.get(path);
    if (!part.isConnected) return;
    if (d.energy) tiles.append(tile(tr(ENERGY[d.energy]), "Energy"));
    if (d.moods?.length) { mood.textContent = d.moods.map((m) => tr(MOOD[m])).join(" \u00b7 "); mood.hidden = false; }
    part.hidden = !tiles.children.length && mood.hidden;
    if (d.similar?.length) { alike.append(...d.similar.map((t) => songRow(t, first(t, "artist")))); alike.hidden = false; }
  } });
  return [part, alike];
}

function draw(t, d) {
  sc.later = [];
  const people = everyone(d), more = d?.more || [], facts = d?.facts || {};
  const line = (label, text) => (text ? h("div", {}, h("dt", {}, label), h("dd", { dir: "auto", translate: "no" }, text)) : null);
  const release = [line("Album", facts.album), line("Released", facts.released && dateText(facts.released)), line("Label", facts.label), line("Genre", facts.genres?.join(", "))].filter(Boolean);
  setKids(sc.host, d ? [
    people.length ? section("Who made it", people.slice(0, FEW).map(personRow),
      people.length > FEW ? h("button", { class: "sc-more", type: "button", onclick: () => openEveryone(t, people) }, `Show all ${people.length}`) : null) : null,
    ...soundPart(facts),
    more.length ? section("More from these people", more.slice(0, FEW).map((m) => songRow(m.track,
      [tr(DID[m.role] || "{name}", { name: m.name }), first(m.track, "artist")].filter(Boolean).join(" \u00b7 ")))) : null,
    release.length ? section("The release", h("dl", { class: "sc-facts" }, release)) : null,
    d.artist ? artistCard(d.artist) : null] : null);
  $("#player-dialog").classList.toggle("has-cards", !!(people.length || release.length));
  clearTimeout(sc.soon);
  sc.soon = setTimeout(() => { if ($("#player-dialog").open) look(false); }, 700);
  scrolled();
}

/** Glide to Learn more, or back up to the player. */
export const glide = (down) => sc.body.scrollTo({ top: down ? sc.host.offsetTop - sc.body.offsetTop : 0, behavior: reducedMotion() ? "auto" : "smooth" });

/** Past the cover, the song's name and Play stay on top; the arrow fades once you're on your way. */
function scrolled() {
  const top = sc.body.scrollTop, cl = $("#player-dialog").classList, on = cl.contains("now-mode");
  cl.toggle("ps-scrolled", on && top > sc.body.clientHeight * 0.5);
  cl.toggle("ps-moved", on && top > 24);
  if (top > 8) look();
}

/** Ask for what waits until you look, each once. ``all`` false: only what your own server answers. */
function look(all = true) {
  clearTimeout(sc.soon);
  for (const job of sc.later.splice(0)) if (all || job.soon) job.run(); else sc.later.push(job);
}

/** Set up once, with the player: ``host`` holds the page, ``body`` scrolls. Returns the arrow that leads there. */
export function setupSongCards(host, body) {
  sc.host = host; sc.body = body;
  body.addEventListener("scroll", scrolled, { passive: true });
  return h("button", { class: "ps-learn", type: "button",
    onclick: () => glide(true) }, h("span", {}, "Learn more"), icon("chevron"));
}

/** Learn more for the song that's playing. The last song's stay until this one's are here, so nothing jumps. */
export async function showSongCards(t) {
  scrolled();
  if (!shows("player:learn")) { // switched off (Settings → What you see): nothing asked for either
    if (sc.path) { sc.path = null; sc.later = []; setKids(sc.host, null); }
    $("#player-dialog").classList.remove("has-cards");
    return;
  }
  if (sc.path === t.path) return;
  sc.path = t.path;
  const d = await creditsOf(t.path);
  if (sc.path === t.path) draw(t, d);
}
