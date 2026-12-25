// Swipe a song sideways, as in Apple Music: to the right it plays next, to the left it goes to the end
// of the queue. In Home's song lists (the Library's rows are for tagging, and its menus have no queue
// either); the same two are in the song's menu, for anyone who doesn't swipe.
//
// The row's contents follow the finger, and the space they leave shows what will happen; past ARM px it
// lights up, and letting go there does it. Anything less springs back. The row itself stays put: long
// lists clip each row to itself (content-visibility), so nothing could show beside a row that moved.
// The screen's edges belong to swiping back (the phone's own gesture).
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, onSwipe, reducedMotion } from "./dom.js";
import { els, state } from "./state.js";
import { YOURS } from "./browse.js";
import { yoursTrack } from "./files.js";
import { canPlay, queueDrop, queueToNext, queueTracks } from "./player.js";
import { reordering } from "./yours.js";

const EDGE = 28; // px at each side of the screen left to the system's back gestures
const ARM = 72; // px: let go past this and it's done
const SETTLE_MS = 220;

const cur = { row: null, run: null, panel: null, armed: false };

/** Inside something that scrolls sideways itself (a strip of songs): the swipe is that one's. */
function scrollsSideways(row, host) {
  for (let el = row.parentElement; el && el !== host.parentElement; el = el.parentElement) {
    if (el.scrollWidth > el.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(el).overflowX)) return true;
  }
  return false;
}

function clear(row, panel) {
  panel.remove();
  if (row.querySelector(":scope > .swipe-act")) return; // swiped again while this one was settling
  row.classList.remove("swiping", "swipe-settling");
  row.style.removeProperty("--swipe");
}

function take(s, host) {
  if (s.axis !== "x" || s.x < EDGE || s.x > window.innerWidth - EDGE) return false;
  if (!state.path.startsWith(YOURS) || state.selectMode || state.selected.size || reordering()) return false;
  if (document.querySelector("dialog[open]")) return false;
  const row = s.target.closest?.(".track-row[data-path], .yours-row.yours-song[data-path]");
  const track = row && yoursTrack(row.dataset.path);
  if (!track || track.error || !canPlay(track.format) || scrollsSideways(row, host)) return false;
  return begin(row, ["next", "queue"], (right) => queueTracks([track], right));
}

/** ``row`` follows the finger from here. ``icons``: what a swipe to the right does, then to the left; ``run(right)`` does it. */
function begin(row, icons, run, cls = "") {
  if (document.querySelector(".tools-menu, .drag-active")) return false; // a long press opened the menu first
  row.querySelector(":scope > .swipe-act")?.remove();
  row.classList.remove("swipe-settling");
  const panel = h("span", { class: `swipe-act ${cls}`, "aria-hidden": "true" }, icons.map((i) => icon(i)));
  row.append(panel);
  row.classList.add("swiping");
  Object.assign(cur, { row, run, panel, armed: false });
  return true;
}

function move(s) {
  const { row, panel } = cur;
  const far = Math.abs(s.dx);
  const x = Math.sign(s.dx) * (far <= ARM ? far : ARM + (far - ARM) * 0.4); // heavier once it's armed
  row.style.setProperty("--swipe", `${x}px`);
  panel.classList.toggle("to-queue", s.dx < 0);
  const armed = far >= ARM;
  if (armed && !cur.armed) navigator.vibrate?.(10);
  cur.armed = armed;
  panel.classList.toggle("armed", armed);
}

function end(s, { cancelled }) {
  const { row, run, panel } = cur;
  cur.row = cur.run = cur.panel = null;
  const go = !cancelled && Math.abs(s.dx) >= ARM; // where the finger let go: dragging back changes your mind
  row.classList.add("swipe-settling");
  row.style.setProperty("--swipe", "0px");
  setTimeout(() => clear(row, panel), reducedMotion() ? 0 : SETTLE_MS);
  if (go) run(s.dx > 0);
}

export function setupRowSwipes() {
  for (const host of [els.tracks, els.folders]) onSwipe(host, { take: (s) => take(s, host), move, end });
}

/** Up next: to the right the song plays next, to the left it's out of the queue. */
export function setupQueueSwipes(box) {
  onSwipe(box, { move, end, take: (s) => {
    const row = s.target.closest?.(".ps-item[data-qi]:not(.picking)"), qi = Number(row?.dataset.qi);
    if (s.axis !== "x" || !row || s.x < EDGE || s.x > window.innerWidth - EDGE) return false;
    return begin(row, ["next", "takeout"], (right) => (right ? queueToNext([qi]) : queueDrop([qi])), "in-queue");
  } });
}
