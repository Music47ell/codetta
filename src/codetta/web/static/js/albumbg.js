// Album colours: Home's album page takes its background from the cover. Off by default (Codetta's
// own white or black); Settings → General offers Solid, Gradient (the cover's colours, still) and
// Fluid (the same, drifting slowly). Text and buttons switch to dark or light by whichever reads
// better on the cover's colours: while a page is shown, the page borrows that theme, so every
// colour in it follows, and your own theme comes back when you leave.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { reducedMotion } from "./dom.js";
import { appLook } from "./applook.js";
import { applyTheme, contrast, getTheme, refitSpot } from "./theme.js";

const KEY = "codetta-album-bg";
export const ALBUM_BG = [["off", "Off"], ["solid", "Solid"], ["gradient", "Gradient"], ["fluid", "Fluid"]];
const cache = new Map(); // cover address -> its colours, or null (unreadable)
let shown = null; // the cover the active backdrop is drawn for
let here = null; // the cover of the page on screen, even while Album colours is Off
let gen = 0; // a newer draw or clear wins over a palette still being read
let layer = null;

export function albumBgChoice() {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "off" || v === "solid" || v === "gradient" || v === "fluid") return v;
  } catch { /* private mode */ }
  // New design keeps its album pages in their cover's colour unless Off is chosen.
  return appLook() ? "solid" : "off";
}

// The full player has the same four choices, its own: Solid (the cover's colour, darkened) is how it
// has always looked; Off is a plain dark grey; Gradient and Fluid blend the cover's colours.
const PLAYER_KEY = "codetta-player-bg";
export const PLAYER_BG = ALBUM_BG;

export function playerBgChoice() {
  try { return localStorage.getItem(PLAYER_KEY) || "solid"; } catch { return "solid"; }
}

const playerWatchers = [];
export const onPlayerBgChange = (fn) => playerWatchers.push(fn);

export function setPlayerBg(choice) {
  try { choice === "solid" ? localStorage.removeItem(PLAYER_KEY) : localStorage.setItem(PLAYER_KEY, choice); } catch { /* private mode */ }
  for (const fn of playerWatchers) fn(choice);
}

/** A cover's colours (up to four) and whether white text reads on them; null when it can't be read. */
export async function coverPalette(address) {
  if (!cache.has(address)) {
    const p = await palette(address);
    if (cache.size > 200) cache.delete(cache.keys().next().value);
    cache.set(address, p);
  }
  return cache.get(address);
}

export function setAlbumBg(choice) {
  try { localStorage.setItem(KEY, choice); } catch { /* private mode */ }
  shown = null;
  albumBackdrop(here); // redraw the open album (or take it away) at once
}

const sat = ([r, g, b]) => { const mx = Math.max(r, g, b), mn = Math.min(r, g, b); return mx ? (mx - mn) / mx : 0; };
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
const mix = (a, b, t) => a.map((v, k) => v * (1 - t) + b[k] * t);
const css = (c) => `rgb(${c.map(Math.round).join(" ")})`;

/** Up to four colours of a cover (a 32×32 look), and whether text on them reads better dark or light.
 *  Shades of one colour count together (a photo's orange is many slightly different pixels, its
 *  shadows one black), black or white leads only when the cover really is mostly that, and a grey
 *  cover (black and white, a cream sleeve) is tinted with its one strong colour when it has one. */
async function palette(url) {
  const img = new Image();
  img.src = url;
  try { await img.decode(); } catch { return null; } // drawn before it's decoded, an iPhone reads empty (black) pixels
  try {
    const n = 32, c = document.createElement("canvas");
    c.width = c.height = n;
    const ctx = c.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(img, 0, 0, n, n);
    const px = ctx.getImageData(0, 0, n, n).data;
    const buckets = new Map();
    let seen = 0;
    for (let i = 0; i < px.length; i += 4) {
      if (px[i + 3] < 250) continue; // see-through: not the cover's colour
      seen++;
      const k = (px[i] >> 4) * 256 + (px[i + 1] >> 4) * 16 + (px[i + 2] >> 4);
      const b = buckets.get(k) || { n: 0, r: 0, g: 0, b: 0 };
      b.n++; b.r += px[i]; b.g += px[i + 1]; b.b += px[i + 2];
      buckets.set(k, b);
    }
    if (seen < (n * n) / 4) return null; // mostly nothing read: no colours rather than wrong ones
    // Gather shades into colours: biggest first, each pixel group joins the first colour close enough.
    const groups = [];
    for (const b of [...buckets.values()].sort((x, y) => y.n - x.n)) {
      const rgb = [b.r / b.n, b.g / b.n, b.b / b.n];
      const g = groups.find((x) => dist(x.rgb, rgb) < 60);
      if (g) { const w = g.w + b.n; g.rgb = g.rgb.map((v, k) => (v * g.w + rgb[k] * b.n) / w); g.w = w; }
      else groups.push({ w: b.n, rgb });
    }
    const flat = (rgb) => { const L = luminanceOf(rgb); return (L < 0.012 || L > 0.85) && sat(rgb) < 0.25; };
    // Black or white leads only when it covers most of the cover; otherwise the colour does.
    const score = (g) => g.w * (flat(g.rgb) ? (g.w / seen > 0.55 ? 1 : 0.3) : 1);
    let pal = [];
    for (const g of [...groups].sort((a, b) => score(b) - score(a))) if (pal.length < 4 && pal.every((p) => dist(p.rgb, g.rgb) > 70)) pal.push(g);
    const accent = groups.filter((x) => sat(x.rgb) > 0.35 && x.w / seen > 0.02).sort((a, b) => sat(b.rgb) * b.w - sat(a.rgb) * a.w)[0];
    if (sat(pal[0].rgb) < 0.12 || flat(pal[0].rgb)) { // grey or nearly black/white: tint with the strong colour, and leave the greys out of the shapes
      const pale = luminanceOf(pal[0].rgb) > 0.3;
      if (accent) {
        const base = pale ? mix(accent.rgb, [255, 255, 255], 0.82) : mix(accent.rgb, [0, 0, 0], 0.7);
        const second = pale ? mix(accent.rgb, [255, 255, 255], 0.55) : accent.rgb;
        pal = [{ w: pal[0].w, rgb: base }, { w: pal[0].w / 3, rgb: second }, ...pal.filter((p) => sat(p.rgb) > 0.2)].slice(0, 4);
      } else {
        pal = pal.filter((p, i) => i === 0 || sat(p.rgb) > 0.2);
      }
    }
    // A very dark colour (a brown that's nearly black) is lifted just enough to read as that colour.
    const [r0, g0, b0] = pal[0].rgb, mx = Math.max(r0, g0, b0);
    if (sat(pal[0].rgb) > 0.2 && mx < 60) pal[0] = { ...pal[0], rgb: pal[0].rgb.map((v) => v * (60 / Math.max(mx, 1))) };
    const W = pal.reduce((s, p) => s + p.w, 0);
    const avg = [0, 1, 2].map((k) => pal.reduce((s, p) => s + p.rgb[k] * p.w, 0) / W);
    const dark = contrast(avg, [255, 255, 255]) >= contrast(avg, [18, 18, 18]); // white text reads better
    // Accents: small but strong colours (blue denim, a green jacket, pink lettering) that the main colours
    // leave out. Strong pixels are sorted by hue (twelve bands), so a colour's many shades count together.
    const bands = new Map();
    for (let i = 0; i < px.length; i += 4) {
      const rgb = [px[i], px[i + 1], px[i + 2]];
      if (px[i + 3] < 250 || sat(rgb) < 0.35 || luminanceOf(rgb) < 0.02) continue;
      const band = Math.floor(hueOf(rgb) * 12) % 12;
      const b = bands.get(band) || { n: 0, r: 0, g: 0, b: 0 };
      b.n++; b.r += rgb[0]; b.g += rgb[1]; b.b += rgb[2];
      bands.set(band, b);
    }
    const lead = hueOf(pal.find((p) => sat(p.rgb) > 0.18)?.rgb || [0, 0, 0]);
    const accents = [...bands.entries()]
      .filter(([band, b]) => b.n / seen >= 0.008 && Math.min(Math.abs(band / 12 - lead), 1 - Math.abs(band / 12 - lead)) > 1 / 12)
      .sort((a, b) => b[1].n - a[1].n).slice(0, 2)
      .map(([, b]) => [b.r / b.n, b.g / b.n, b.b / b.n]);
    return { colours: pal.map((p) => p.rgb), dark, accents };
  } catch { return null; }
}

const hueOf = ([r, g, b]) => { // 0–1 around the colour wheel
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  if (!d) return 0;
  const h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return ((h / 6) + 1) % 1;
};

export const luminanceOf = ([r, g, b]) => {
  const c = [r, g, b].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};

/** The same colours as one plain background, for the page to carry while it slides (app.css, .vt-nav): the
 *  layer itself stays behind, and through a see-through page the other one would show. */
function slideColours(choice, dark, { base, deep, c1, c2, c3 }) {
  const veil = `rgb(${dark ? "0 0 0" : "255 255 255"} / 0.15)`;
  const flat = `linear-gradient(${veil}, ${veil})`;
  if (choice === "solid") return `${flat}, linear-gradient(180deg, ${css(base)}, ${css(deep)})`;
  const pool = (c, x, y) => { const at = c.map(Math.round).join(" "); return `radial-gradient(circle 45vmax at ${x} ${y}, rgb(${at} / 0.85), rgb(${at} / 0))`; };
  return `${flat}, ${pool(c3, "20vmax", "calc(100% + 5vmax)")}, ${pool(c2, "calc(100% - 5vmax)", "40vmax")}, ${pool(c1, "10vmax", "5vmax")}, linear-gradient(${css(base)}, ${css(base)})`;
}

function ensureLayer() {
  if (layer?.isConnected) return layer;
  layer = document.createElement("div");
  layer.id = "album-bg";
  layer.setAttribute("aria-hidden", "true");
  for (let i = 1; i <= 3; i++) layer.append(Object.assign(document.createElement("i"), { className: `abg-blob abg-blob-${i}` }));
  document.body.prepend(layer);
  return layer;
}

/** Colour the page for this album's cover (an /api/art address), or take the colour away (null). */
export async function albumBackdrop(cover) {
  here = cover;
  const choice = albumBgChoice(), deepened = appLook(); // the new design keeps its pages dark enough for white text
  if (!cover || choice === "off") { gen++; clear(); return; }
  if (cover === shown) return;
  shown = cover;
  const token = ++gen;
  let p = await coverPalette(cover);
  if (p && deepened) p = { ...p, dark: true };
  if (token !== gen || shown !== cover) return; // moved on or changed while the cover was read
  if (!p) { clear(); return; }
  const root = document.documentElement;
  const [main, c1 = main, c2 = c1, c3 = c2] = p.colours;
  // A middling colour (a grey-brown from a black and white cover) reads badly with dark and light
  // text alike: the title still shows, but the grey of the smaller text and the accent colour fade
  // into it. Such a colour is taken lighter (dark text) or deeper (light text) until both read.
  const muted = p.dark ? [164, 169, 180] : [89, 96, 109]; // the themes' --muted: the faintest text that must still read
  let base = main;
  for (let i = 0; i < 24 && contrast(base, muted) < 4.5; i++) base = mix(base, p.dark ? [0, 0, 0] : [255, 255, 255], 0.12);
  const deep = p.dark ? mix(base, [0, 0, 0], 0.3) : mix(base, [0, 0, 0], 0.08);
  const box = ensureLayer();
  for (const [k, v] of [["--abg-base", base], ["--abg-deep", deep], ["--abg-1", c1], ["--abg-2", c2], ["--abg-3", c3]]) box.style.setProperty(k, css(v));
  root.style.setProperty("--abg-page", css(base));
  root.style.setProperty("--abg-slide", slideColours(choice, p.dark, { base, deep, c1, c2, c3 }));
  root.dataset.theme = p.dark ? "dark" : "light"; // borrowed while the page shows: text, buttons, chips follow
  root.classList.remove("abg-solid", "abg-gradient", "abg-fluid");
  root.classList.add("album-bg", `abg-${choice}`);
  root.classList.toggle("abg-moving", choice === "fluid" && !reducedMotion());
  for (const meta of document.querySelectorAll('meta[name="theme-color"]')) meta.content = css(base); // the status bar
  requestAnimationFrame(refitSpot);
}

function clear() {
  const root = document.documentElement;
  if (!root.classList.contains("album-bg") && shown === null) return;
  shown = null;
  root.classList.remove("album-bg", "abg-solid", "abg-gradient", "abg-fluid", "abg-moving");
  root.style.removeProperty("--abg-page");
  applyTheme(getTheme()); // your own theme (and status bar) again
}

// Nothing moves while the tab is hidden: the drifting is paused, not left running in the background.
document.addEventListener("visibilitychange", () => document.documentElement.classList.toggle("abg-paused", document.hidden));
