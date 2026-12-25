// Your profiles on other music sites (MusicBrainz, ListenBrainz, Rate Your Music, Album of the Year,
// Discogs): small icons under your name in the account panel, filled in under Settings → General.
// Only links: Codetta asks those sites nothing. Kept with your account (js/prefsync.js, core/prefs.py).
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, h, setKids } from "./dom.js";
import { api } from "./api.js";
import { openSettings } from "./settings.js";

const svg = (box, body) => `<svg viewBox="${box}" aria-hidden="true">${body}</svg>`;

/** ``host``: links have to lead there. ``path``: where a profile is, by its name. */
const SITES = [
  { id: "musicbrainz", name: "MusicBrainz", host: "musicbrainz.org", path: "/user/{name}",
    svg: svg("0 0 24 24", '<path d="M11.582 0L1.418 5.832v12.336L11.582 24V10.01L7.1 12.668v3.664c.01.111.01.225 0 .336-.103.435-.54.804-1 1.111-.802.537-1.752.509-2.166-.111-.413-.62-.141-1.631.666-2.168.384-.28.863-.399 1.334-.332V6.619c0-.154.134-.252.226-.308L11.582 3zm.836 0v6.162c.574.03 1.14.16 1.668.387a2.225 2.225 0 0 0 1.656-.717 1.02 1.02 0 1 1 1.832-.803l.004.006a1.022 1.022 0 0 1-1.295 1.197c-.34.403-.792.698-1.297.85.34.263.641.576.891.928a1.04 1.04 0 0 1 .777.125c.768.486.568 1.657-.318 1.857-.886.2-1.574-.77-1.09-1.539.02-.03.042-.06.065-.09a3.598 3.598 0 0 0-1.436-1.166 4.142 4.142 0 0 0-1.457-.369v4.01c.855.06 1.256.493 1.555.834.227.256.356.39.578.402.323.018.568.008.806 0a5.44 5.44 0 0 1 .895.022c.94-.017 1.272-.226 1.605-.446a2.533 2.533 0 0 1 1.131-.463 1.027 1.027 0 0 1 .12-.263 1.04 1.04 0 0 1 .105-.137c.023-.025.047-.044.07-.066a4.775 4.775 0 0 1 0-2.405l-.012-.01a1.02 1.02 0 1 1 .692.272h-.057a4.288 4.288 0 0 0 0 1.877h.063a1.02 1.02 0 1 1-.545 1.883l-.047-.033a1 1 0 0 1-.352-.442 1.885 1.885 0 0 0-.814.354 3.03 3.03 0 0 1-.703.365c.757.555 1.772 1.6 2.199 2.299a1.03 1.03 0 0 1 .256-.033 1.02 1.02 0 1 1-.545 1.88l-.047-.03a1.017 1.017 0 0 1-.27-1.376.72.72 0 0 1 .051-.072c-.445-.775-2.026-2.28-2.46-2.387a4.037 4.037 0 0 0-1.31-.117c-.24.008-.513.018-.866 0-.515-.027-.783-.333-1.043-.629-.26-.296-.51-.56-1.055-.611V18.5a1.877 1.877 0 0 0 .426-.135.333.333 0 0 1 .058-.027c.56-.267 1.421-.91 2.096-2.447a1.02 1.02 0 0 1-.27-1.344 1.02 1.02 0 1 1 .915 1.54 6.273 6.273 0 0 1-1.432 2.136 1.785 1.785 0 0 1 .691.306.667.667 0 0 0 .37.168 3.31 3.31 0 0 0 .888-.222 1.02 1.02 0 0 1 1.787-.79v-.005a1.02 1.02 0 0 1-.773 1.683 1.022 1.022 0 0 1-.719-.287 3.935 3.935 0 0 1-1.168.287h-.05a1.313 1.313 0 0 1-.71-.275c-.262-.177-.51-.345-1.402-.12a2.098 2.098 0 0 1-.707.2V24l10.164-5.832V5.832zm4.154 4.904a.352.352 0 0 0-.197.639l.018.01c.163.1.378.053.484-.108v-.002a.352.352 0 0 0-.303-.539zm-4.99 1.928L7.082 9.5v2l4.5-2.668zm8.385.38a.352.352 0 0 0-.295.165v.002a.35.35 0 0 0 .096.473l.013.01a.357.357 0 0 0 .487-.108.352.352 0 0 0-.301-.541zM16.09 8.647a.352.352 0 0 0-.277.163.355.355 0 0 0 .296.54c.482 0 .463-.73-.02-.703zm3.877 2.477a.352.352 0 0 0-.295.164.35.35 0 0 0 .094.475l.015.01a.357.357 0 0 0 .485-.11.352.352 0 0 0-.3-.539zm-4.375 3.594a.352.352 0 0 0-.291.172.35.35 0 0 0-.04.265.352.352 0 1 0 .33-.437zm4.375.789a.352.352 0 0 0-.295.164v.002a.352.352 0 0 0 .094.473l.015.01a.357.357 0 0 0 .485-.108.352.352 0 0 0-.3-.54zm-2.803 2.488v.002a.347.347 0 0 0-.223.084.352.352 0 0 0 .23.62.347.347 0 0 0 .23-.085.348.348 0 0 0 .12-.24.353.353 0 0 0-.35-.38.347.347 0 0 0-.007 0Z"/>') },
  { id: "listenbrainz", name: "ListenBrainz", host: "listenbrainz.org", path: "/user/{name}/",
    svg: svg("0 0 27 30", '<path d="M13 1 1 8v14l12 7z"/><path opacity=".5" d="m14 1 12 7v14l-12 7z"/>') },
  { id: "rym", name: "Rate Your Music", host: "rateyourmusic.com", path: "/~{name}", wide: true,
    svg: svg("0 0 29 24", '<path class="line" d="M3 17V7h3.3a2.9 2.9 0 0 1 0 5.8H3m3.4 0L9.4 17M11.3 7l3.2 5.3L17.7 7m-3.2 5.3V17M20 17V7l3.1 5.4L26.2 7v10"/>') },
  { id: "aoty", name: "Album of the Year", host: "albumoftheyear.org", path: "/user/{name}/", www: true, wide: true,
    svg: svg("0 0 24 24", '<path class="bold" d="M2.598 7.849a.4.4 0 0 0-.182.188c-.034.074-.593 1.852-1.237 3.96L0 15.827l.142.142c.149.154.576.233.718.142.04-.028.194-.45.342-.929l.262-.877h3.009l.25.855c.143.467.297.888.348.923.245.193.81-.023.81-.308 0-.142-2.086-7.026-2.308-7.63-.057-.142-.143-.256-.234-.302-.17-.08-.575-.074-.74.006m1.009 3.539.61 2.062-1.231.017c-.673.006-1.237.006-1.248-.005-.029-.029 1.196-4.143 1.236-4.143.017 0 .302.929.633 2.069m4.826-3.442c-.7.182-1.19.621-1.447 1.288-.103.262-.109.467-.109 2.792s.006 2.53.109 2.792c.342.9 1.15 1.396 2.273 1.396 1.34 0 2.217-.638 2.433-1.767.074-.393.074-4.45 0-4.843-.216-1.145-1.105-1.772-2.473-1.76-.222 0-.575.045-.786.102m1.584.906c.32.165.57.467.678.82.126.433.126 4.274 0 4.707-.228.77-1.054 1.151-1.926.9-.427-.125-.69-.359-.837-.752-.109-.296-.114-.433-.114-2.501 0-2.052.005-2.211.114-2.496.142-.382.364-.593.752-.735.393-.137 1.003-.114 1.333.057m2.57-.912c-.131.148-.125.536.006.655.09.08.256.097 1.082.097h.98v7.288l.126.086c.216.153.666.096.797-.103.023-.034.046-1.687.046-3.67v-3.6h.991c.963 0 .998-.006 1.083-.126a.6.6 0 0 0 .091-.302.6.6 0 0 0-.091-.302l-.085-.125h-2.468c-2.319 0-2.473.005-2.558.102m5.829-.028a.7.7 0 0 0-.222.216c-.08.143-.04.222 1.15 2.45l1.237 2.302v1.51c0 .832.023 1.539.046 1.573.142.21.627.262.809.08.108-.108.114-.188.114-1.641V12.88l1.225-2.279C23.447 9.348 24 8.288 24 8.248c0-.046-.074-.154-.165-.245-.211-.21-.502-.228-.673-.04-.062.074-.547.974-1.07 2.011-.525 1.032-.975 1.904-.998 1.926-.023.029-.484-.82-1.026-1.88-.54-1.06-1.037-1.983-1.1-2.057-.13-.137-.336-.16-.552-.051"/>') },
  { id: "discogs", name: "Discogs", host: "discogs.com", path: "/user/{name}", www: true,
    svg: svg("0 0 24 24", '<path d="M1.7422 11.982c0-5.6682 4.61-10.2782 10.2758-10.2782 1.8238 0 3.5372.48 5.0251 1.3175l.8135-1.4879C16.1768.588 14.2474.036 12.1908.0024h-.1944C5.4091.0144.072 5.3107 0 11.886v.1152c.0072 3.4389 1.4567 6.5345 3.7748 8.7207l1.1855-1.2814c-1.9798-1.8743-3.218-4.526-3.218-7.4585zM20.362 3.4053l-1.1543 1.2406c1.903 1.867 3.0885 4.4636 3.0885 7.3361 0 5.6658-4.61 10.2758-10.2758 10.2758-1.783 0-3.4605-.456-4.922-1.2575l-.8542 1.5214c1.7086.9384 3.6692 1.4735 5.7546 1.4759C18.6245 23.9976 24 18.6246 24 11.9988c-.0048-3.3717-1.399-6.4146-3.638-8.5935zM1.963 11.982c0 2.8701 1.2119 5.4619 3.146 7.2953l1.1808-1.2767c-1.591-1.5166-2.587-3.6524-2.587-6.0186 0-4.586 3.7293-8.3152 8.3152-8.3152 1.483 0 2.875.3912 4.082 1.0751l.8351-1.5262C15.481 2.395 13.8034 1.927 12.018 1.927 6.4746 1.9246 1.963 6.4362 1.963 11.982zm18.3702 0c0 4.586-3.7293 8.3152-8.3152 8.3152-1.4327 0-2.7837-.3648-3.962-1.0055l-.852 1.5166c1.4303.7823 3.0718 1.2287 4.814 1.2287 5.5434 0 10.055-4.5116 10.055-10.055 0-2.8077-1.1567-5.3467-3.0165-7.1729l-1.183 1.2743c1.519 1.507 2.4597 3.5924 2.4597 5.8986zm-1.9486 0c0 3.5109-2.8558 6.3642-6.3642 6.3642a6.3286 6.3286 0 01-3.0069-.756l-.8471 1.507c1.147.624 2.4597.9768 3.854.9768 4.4636 0 8.0944-3.6308 8.0944-8.0944 0-2.239-.9143-4.2692-2.3902-5.7378l-1.1783 1.267c1.1351 1.152 1.8383 2.731 1.8383 4.4732zm-14.4586 0c0 2.3014.9671 4.382 2.515 5.8578l1.1734-1.2695c-1.207-1.159-1.9606-2.786-1.9606-4.5883 0-3.5108 2.8557-6.3642 6.3642-6.3642 1.1423 0 2.215.3048 3.1437.8352l.8303-1.5167c-1.1759-.6647-2.5317-1.0487-3.974-1.0487-4.4612 0-8.092 3.6308-8.092 8.0944zm12.5292 0c0 2.4502-1.987 4.4372-4.4372 4.4372a4.4192 4.4192 0 01-2.0614-.5088l-.8351 1.4879a6.1135 6.1135 0 002.8965.727c3.3885 0 6.1434-2.7548 6.1434-6.1433 0-1.6774-.6767-3.1989-1.7686-4.3076l-1.1615 1.2503c.7559.7967 1.2239 1.8718 1.2239 3.0573zm-10.5806 0c0 1.7374.7247 3.3069 1.8886 4.4252L8.92 15.1569l.0144.0144c-.8351-.8063-1.3559-1.9366-1.3559-3.1869 0-2.4502 1.9846-4.4372 4.4372-4.4372.8087 0 1.5646.2184 2.2174.5976l.8207-1.4975a6.097 6.097 0 00-3.0381-.8063c-3.3837-.0048-6.141 2.7525-6.141 6.141zm6.681 0c0 .2952-.2424.5351-.5376.5351-.2952 0-.5375-.24-.5375-.5351 0-.2976.24-.5375.5375-.5375.2952 0 .5375.24.5375.5375zm-3.9405 0c0-1.879 1.5239-3.4029 3.4005-3.4029 1.879 0 3.4005 1.5215 3.4005 3.4029 0 1.879-1.5239 3.4005-3.4005 3.4005S8.6151 13.861 8.6151 11.982zm.1488 0c.0048 1.7974 1.4567 3.2493 3.2517 3.2517 1.795 0 3.254-1.4567 3.254-3.2517-.0023-1.7974-1.4566-3.2517-3.254-3.254-1.795 0-3.2517 1.4566-3.2517 3.254Z"/>') },
];
const KEY = (site) => `codetta-link-${site.id}`;
const LONGEST = 300; // core/prefs.py MAX_LINK

function mark(site) {
  const t = document.createElement("template");
  t.innerHTML = site.svg;
  if (site.wide) t.content.firstChild.classList.add("wide");
  return t.content.firstChild;
}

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
  const mine = SITES.map((site) => ({ site, url: saved(site) })).filter((x) => x.url);
  $("#cc-who").classList.toggle("has-links", mine.length > 0);
  $("#cc-links-add").hidden = mine.length > 0;
  $("#cc-links").hidden = !mine.length;
  setKids($("#cc-links"), mine.map(({ site, url }) => h("a", { href: url, target: "_blank", rel: "noopener noreferrer",
    title: site.name, "aria-label": site.name }, mark(site))));
}

/** Settings → General → Your links. */
export function renderProfileLinkSettings() {
  setKids($("#set-links"), SITES.map((site) => {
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
    return h("div", { class: "cc-row link-row", "data-keys": `profile links account ${site.name} ${site.id}` }, h("label", { for: input.id }, mark(site)), input, problem);
  }));
  fillListenBrainz();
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
