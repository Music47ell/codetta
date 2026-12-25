// Your profiles on other music sites (MusicBrainz, ListenBrainz, Rate Your Music, Album of the Year,
// Discogs): small icons under your name in the account panel, filled in under Settings → General.
// Only links: Codetta asks those sites nothing. Kept with your account (js/prefsync.js, core/prefs.py).
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { openSettings, row, toggle } from "./settings.js";

/** ``host``: links have to lead there. ``path``: where a profile is, by its name. */
const SITES = [
  { id: "musicbrainz", name: "MusicBrainz", host: "musicbrainz.org", path: "/user/{name}" },
  { id: "listenbrainz", name: "ListenBrainz", host: "listenbrainz.org", path: "/user/{name}/" },
  { id: "rym", name: "Rate Your Music", host: "rateyourmusic.com", path: "/~{name}" },
  { id: "aoty", name: "Album of the Year", host: "albumoftheyear.org", path: "/user/{name}/", www: true },
  { id: "discogs", name: "Discogs", host: "discogs.com", path: "/user/{name}", www: true },
];
const KEY = (site) => `codetta-link-${site.id}`;
const SHOWN_KEY = "codetta-links"; // "0": no links at all; the ones filled in are kept for later
const linksOn = () => localStorage.getItem(SHOWN_KEY) !== "0";
const LONGEST = 300; // core/prefs.py MAX_LINK

const mark = (site) => icon(`link-${site.id}`); // drawn in dom.js, with the other icons

/** A name or a pasted link, as the address it stands for. "" for nothing, null when it isn't one for this site. */
export function profileLink(site, typed) {
  const text = typed.trim();
  if (!text) return "";
  let url;
  if (/^https?:|\//i.test(text)) {
    let at;
    try { at = new URL(/^https?:/i.test(text) ? text : `https://${text}`); } catch { return null; }
    if (at.username || at.password || at.port) return null;
    if (at.hostname !== site.host && !at.hostname.endsWith(`.${site.host}`)) return null;
    url = `https://${at.hostname}${at.pathname}${at.search}${at.hash}`;
  } else {
    const name = text.replace(/^[@~]/, "");
    if (!name) return null;
    url = `https://${site.www ? "www." : ""}${site.host}${site.path.replace("{name}", () => encodeURIComponent(name))}`;
  }
  return url.length <= LONGEST ? url : null;
}

/** What the field shows for a saved address: the name alone where it's a profile, else the address. */
function shown(site, url) {
  const [before, after] = site.path.split("{name}");
  const at = url.replace(/^https:\/\/(www\.)?/, "").slice(site.host.length);
  if (at.startsWith(before)) {
    const name = at.slice(before.length).replace(after || /$^/, "").replace(/\/$/, "");
    if (name && !/[/?#]/.test(name)) try { return decodeURIComponent(name); } catch { /* the address, then */ }
  }
  return url.replace(/^https:\/\//, "");
}

/** The saved address, checked again before it becomes something to tap. */
function saved(site) {
  let v = null;
  try { v = localStorage.getItem(KEY(site)); } catch { /* private mode */ }
  return v?.startsWith("https://") ? profileLink(site, v) || "" : "";
}

/** The account panel: an icon for each site filled in, or a quiet way to add them. */
export function renderProfileLinks() {
  const on = linksOn();
  const mine = on ? SITES.map((site) => ({ site, url: saved(site) })).filter((x) => x.url) : [];
  $("#cc-who").classList.toggle("has-links", mine.length > 0);
  $("#cc-links-add").hidden = !on || mine.length > 0;
  $("#cc-links").hidden = !mine.length;
  setKids($("#cc-links"), mine.map(({ site, url }) => h("a", { href: url, target: "_blank", rel: "noopener noreferrer",
    title: site.name, "aria-label": site.name }, mark(site))));
}

/** Settings → General → Your links. */
export function renderProfileLinkSettings() {
  const show = row("Show links", "Your profiles on music sites, under your name", toggle(linksOn(), (on) => {
    if (on) localStorage.removeItem(SHOWN_KEY); else localStorage.setItem(SHOWN_KEY, "0");
    renderProfileLinks();
    fields.forEach((f) => { f.hidden = !on; });
    if (on) fillListenBrainz();
  }), { keys: "profile links account hide" });
  const fields = SITES.map((site) => {
    const problem = h("p", { class: "field-error", id: `link-${site.id}-error`, role: "alert", hidden: true });
    const input = h("input", { type: "text", id: `link-${site.id}`, value: saved(site) && shown(site, saved(site)), "aria-label": site.name, title: site.name,
      placeholder: `${site.name} name or link`, autocomplete: "off", autocorrect: "off", autocapitalize: "none", spellcheck: "false", enterkeyhint: "done",
      "aria-describedby": problem.id, dir: "auto",
      onkeydown: (e) => { if (e.key === "Enter") input.blur(); },
      onchange: () => {
        const url = profileLink(site, input.value);
        problem.hidden = url !== null;
        input.toggleAttribute("aria-invalid", url === null);
        if (url === null) { problem.textContent = `That isn't a ${site.name} name or link`; return; }
        localStorage.setItem(KEY(site), url); // empty: taken out, and not filled in again below
        input.value = url && shown(site, url);
        renderProfileLinks();
      } });
    return h("div", { class: "cc-row link-row", hidden: !linksOn(), "data-keys": `profile links account ${site.name} ${site.id}` }, h("label", { for: input.id }, mark(site)), input, problem);
  });
  setKids($("#set-links"), show, fields);
  if (linksOn()) fillListenBrainz();
}

/** Scrobbling already knows your ListenBrainz name: it's there to start with, unless you've had a say. */
async function fillListenBrainz() {
  const site = SITES.find((s) => s.id === "listenbrainz");
  if (localStorage.getItem(KEY(site)) !== null) return;
  let name;
  try { name = (await api("GET", "/api/listenbrainz")).user_name; } catch { return; }
  const input = $("#link-listenbrainz");
  if (!name || !input || input.value || document.activeElement === input || localStorage.getItem(KEY(site)) !== null) return;
  localStorage.setItem(KEY(site), profileLink(site, name));
  input.value = name;
  renderProfileLinks();
}

export function setupProfileLinks() {
  $("#cc-links-add").addEventListener("click", () => openSettings("general", $("#set-links")));
}
