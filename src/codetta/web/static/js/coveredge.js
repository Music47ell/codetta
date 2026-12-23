// A thin line around the covers you couldn't tell from the page: black ones on a dark page, white ones on a
// light one. Every other cover stays clean. The cover says which it is (data-edge), the stylesheet decides
// by theme, so switching between light and dark needs nothing here.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

const SIZE = 24; // the cover shrunk to this, and only its outermost ring looked at
const known = new Map(); // address -> "dark", "light" or ""
const waiting = new Set();
let canvas = null;

/** Whether nearly all of a cover's edge is as good as black, or as good as white. */
function edgeOf(img) {
  canvas ??= Object.assign(document.createElement("canvas"), { width: SIZE, height: SIZE }).getContext("2d", { willReadFrequently: true });
  canvas.clearRect(0, 0, SIZE, SIZE);
  canvas.drawImage(img, 0, 0, SIZE, SIZE);
  const px = canvas.getImageData(0, 0, SIZE, SIZE).data;
  let ring = 0, dark = 0, light = 0;
  for (let y = 0; y < SIZE; y++) {
    for (let x = 0; x < SIZE; x++) {
      if (x && y && x < SIZE - 1 && y < SIZE - 1) continue;
      const i = (y * SIZE + x) * 4, [r, g, b, a] = [px[i], px[i + 1], px[i + 2], px[i + 3]];
      ring += 1;
      if (a > 200 && Math.max(r, g, b) <= 24) dark += 1;
      if (a > 200 && Math.min(r, g, b) >= 238) light += 1;
    }
  }
  return dark >= ring * 0.8 ? "dark" : light >= ring * 0.8 ? "light" : "";
}

function look() {
  const until = performance.now() + 6; // a long page's covers a few at a time, never in the way of scrolling
  for (const img of waiting) {
    waiting.delete(img);
    if (!img.isConnected || !img.naturalWidth) continue;
    let edge = known.get(img.src);
    if (edge === undefined) {
      try { edge = edgeOf(img); } catch { edge = ""; }
      if (known.size > 4000) known.clear();
      known.set(img.src, edge);
    }
    if (edge) img.dataset.edge = edge; else delete img.dataset.edge;
    if (performance.now() > until) break;
  }
  if (waiting.size) setTimeout(look, 16);
}

export function setupCoverEdges() {
  document.addEventListener("load", (e) => { // an image's load doesn't bubble, but it can be caught on the way down
    const img = e.target;
    if (!(img instanceof HTMLImageElement) || !/^\/api\/(art|musicbrainz\/cover|playlists\/\d+\/cover)\b/.test(new URL(img.src, location.href).pathname)) return;
    if (!waiting.size) setTimeout(look, 0);
    waiting.add(img);
  }, true);
}
