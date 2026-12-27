// The welcome for someone the owner added (a listener or a library manager), the first time they sign in:
// their photo and theme, a few artists they like (so Home isn't about someone else's taste), and how to have
// Codetta on their phone. Three short steps, each skippable, once per person (synced, js/prefsync.js).
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { state, toast } from "./state.js";
import { installed } from "./appmode.js";
import { artistAvatar } from "./artists.js";
import { avatarUrl, uploadAvatar } from "./account.js";
import { getTheme, setTheme } from "./theme.js";
import { openSettings } from "./settings.js";
import { changed, yoursSummary } from "./yours.js";
import { t as tr } from "./i18n.js";

const KEY = "codetta-welcomed";
const ENOUGH = 8; // artists in the library, for picking to mean anything
const MOST = 60; // shown at once: the ones with the most music (the search box finds the rest)

const seen = () => { try { return !!localStorage.getItem(KEY); } catch { return true; } };
const done = () => { try { localStorage.setItem(KEY, "1"); } catch { /* private mode */ } };

export async function welcomePerson() {
  if (seen()) return;
  const [summary, found] = await Promise.all([yoursSummary(), api("GET", "/api/yours?view=artists").catch(() => ({ artists: [] }))]);
  const artists = [...found.artists].sort((a, b) => b.songs - a.songs);
  // Someone who has listened here before has shown what they like.
  const pick = artists.length >= ENOUGH && !summary.played && !summary.starred_artists;
  const steps = [hello, pick ? (go) => likes(artists, go) : null, onYourPhone].filter(Boolean);
  let at = 0;
  const show = () => {
    // From the last step on it's done: on an iPhone that step is where they leave for the Home Screen, which starts afresh.
    if (at >= steps.length - 1) done();
    if (at >= steps.length) { close(); return; }
    const form = $("#setup-step");
    form.onsubmit = (e) => e.preventDefault();
    setKids(form, h("p", { class: "setup-count" }, tr("Step {n} of {total}", { n: at + 1, total: steps.length })), steps[at](() => { at += 1; show(); }));
    $("#welcome").scrollTop = 0;
    form.querySelector("h1")?.focus({ preventScroll: true });
  };
  $("#welcome-form").hidden = true;
  $("#setup-step").hidden = false;
  $("#welcome").classList.add("hello-page");
  $("#welcome").hidden = false;
  show();
}

function close() {
  $("#welcome").hidden = true;
  $("#welcome").classList.remove("hello-page");
}

const title = (text) => h("h1", { tabindex: "-1" }, text);
const foot = (label, go, skip = null) => h("div", { class: "hello-foot" },
  h("button", { class: "hello-go", type: "button", onclick: go }, label),
  skip ? h("button", { class: "link-btn setup-skip", type: "button", onclick: skip }, "Skip for now") : null);

function hello(go) {
  const name = state.auth?.username || "";
  const face = h("span", { class: "hello-face", "aria-hidden": "true" });
  const label = h("span", {});
  const draw = () => {
    const url = avatarUrl();
    setKids(face, url ? h("img", { src: url, alt: "" }) : (Array.from(name)[0] || "?").toUpperCase());
    label.textContent = tr(url ? "Change photo" : "Add a photo");
  };
  const file = h("input", { type: "file", accept: "image/*", hidden: true, onchange: async () => {
    if (file.files[0]) await uploadAvatar(file.files[0]);
    file.value = "";
    draw();
  } });
  draw();
  const themes = h("div", { class: "segmented set-seg hello-theme", role: "radiogroup", "aria-label": "Theme" });
  const drawThemes = () => setKids(themes, [["system", "Automatic"], ["light", "Light"], ["dark", "Dark"]].map(([id, text]) => h("button", {
    type: "button", role: "radio", "aria-checked": String(getTheme() === id), class: getTheme() === id ? "active" : "",
    onclick: () => { setTheme(id); drawThemes(); } }, text)));
  drawThemes();
  return h("div", { class: "hello-step" },
    title(tr("Welcome, {name}", { name })),
    h("p", { class: "auth-sub" }, "All the music on this server is yours to play. Your favourites, playlists and history are your own: nobody else sees them."),
    h("button", { class: "hello-photo", type: "button", onclick: () => file.click() }, face, label, icon("chevron")), file,
    h("div", { class: "hello-row" }, h("span", {}, "Theme"), themes),
    foot("Continue", go));
}

function likes(artists, go) {
  const chosen = new Map();
  const grid = h("div", { class: "hello-artists", role: "group", "aria-label": "Artists" });
  const next = foot("Continue", save, go);
  const button = next.querySelector(".hello-go");
  const count = () => { button.disabled = !chosen.size; button.textContent = chosen.size ? tr("Continue with {n}", { n: chosen.size }) : tr("Pick one or more"); };
  const tile = (a) => {
    const b = h("button", { class: "hello-artist", type: "button", "aria-pressed": String(chosen.has(a.id)), onclick: () => {
      if (chosen.has(a.id)) chosen.delete(a.id); else chosen.set(a.id, a);
      b.setAttribute("aria-pressed", String(chosen.has(a.id)));
      count();
    } }, h("span", { class: "hello-pic" }, artistAvatar({ name: a.name, folder: a.folder }, 160), h("span", { class: "hello-tick" }, icon("check"))),
    h("span", { class: "hello-name", dir: "auto", translate: "no" }, a.name));
    return b;
  };
  const plain = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const draw = (q = "") => {
    const hits = (q ? artists.filter((a) => plain(a.name).includes(q)) : artists).slice(0, MOST);
    setKids(grid, hits.length ? hits.map(tile) : h("p", { class: "hint" }, "No artist by that name here."));
  };
  async function save() {
    button.disabled = true;
    try {
      for (const a of chosen.values()) await api("POST", "/api/yours/favourite", { kind: "artist", name: a.name, on: true });
      changed(null); // Home behind this: its mixes now start from them
      go();
    } catch (err) { toast(err.message, "error"); count(); }
  }
  draw();
  count();
  return h("div", { class: "hello-step" },
    title("Who do you like?"),
    h("p", { class: "auth-sub" }, "Your mixes start from these, then learn from what you play."),
    artists.length > 24 ? h("input", { class: "hello-find", type: "search", placeholder: "Find an artist", "aria-label": "Find an artist", autocomplete: "off", spellcheck: "false",
      oninput: (e) => draw(plain(e.target.value.trim())) }) : null,
    grid, next);
}

const IPHONE = /iPhone|iPad|iPod/.test(navigator.userAgent);
const ANDROID = /Android/.test(navigator.userAgent);

function onYourPhone(go) {
  const phone = IPHONE || ANDROID;
  const steps = IPHONE ? ["In Safari, tap the Share button (it may be under ⋯).", "Choose Add to Home Screen, then Add.", "Open Codetta from there and sign in once more."]
    : ["In your browser's menu ⋮, choose Install app or Add to Home screen.", "Open Codetta from there."];
  const apps = () => { close(); openSettings("apps"); };
  return h("div", { class: "hello-step" },
    title(phone && !installed() ? "Make it an app" : "You're all set"),
    phone && !installed() ? [h("p", { class: "auth-sub" }, "Codetta works like any music app from your Home Screen, full screen and with its own icon."),
      h("ol", { class: "hello-steps" }, steps.map((s) => h("li", {}, s)))]
      : h("p", { class: "auth-sub" }, phone ? "Tap the heart on anything you like: it's how Codetta gets to know you."
        : "Open this same address on your phone too, and add it to your Home Screen. It works like any music app there."),
    h("button", { class: "hello-photo", type: "button", onclick: apps }, h("span", { class: "hello-face" }, icon("note")),
      h("span", { class: "hello-two" }, h("span", {}, "Rather use a music app?"), h("small", {}, "Arpeggi, Symfonium and others work too")), icon("chevron")),
    foot("Start listening", go));
}
