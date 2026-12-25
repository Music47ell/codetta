// Hold a row and move it, like an app on a phone's Home Screen; with a mouse, just drag it. For lists whose rows
// have a menu on a long press (files.js): the menu opens, and makes way once the finger moves.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { closeContextMenu } from "./files.js";

/** Rows of ``host`` that match ``rows`` can be dragged. ``can()``: right now? ``skip``/``skipMouse``: what in a row
 *  keeps its own press. ``begin(start, row, over)`` runs the drag from the press ``start`` and calls ``over`` at its end. */
export function setupHoldDrag(host, { rows, can, begin, skip = "", skipMouse = "" }) {
  let armed = null, moving = false, dropped = 0;
  const off = () => {
    armed = null;
    document.removeEventListener("pointermove", move);
    document.removeEventListener("pointerup", off);
    document.removeEventListener("pointercancel", off);
  };
  const move = (e) => {
    if (!armed || e.pointerId !== armed.e.pointerId) return;
    const { row, touch } = armed, start = armed.e;
    if (Math.hypot(e.clientX - start.clientX, e.clientY - start.clientY) < (touch ? 10 : 6)) return;
    off();
    if (touch && !document.querySelector(".ctx-menu")) return; // not held: the finger is scrolling, or swiping
    if (!row.isConnected || !can()) return;
    closeContextMenu();
    getSelection()?.removeAllRanges();
    moving = true;
    begin(start, row, () => { moving = false; dropped = Date.now(); });
  };
  host.addEventListener("pointerdown", (e) => {
    const row = e.target.closest(rows), touch = e.pointerType !== "mouse";
    if (armed) off();
    if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || !row || !can()) return;
    if ((skip && e.target.closest(skip)) || (!touch && skipMouse && e.target.closest(skipMouse))) return;
    armed = { e, row, touch };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", off);
    document.addEventListener("pointercancel", off);
  });
  // Once a row is held, the finger moves it instead of the page.
  host.addEventListener("touchmove", (e) => {
    if (e.cancelable && (moving || (armed && document.querySelector(".ctx-menu")))) e.preventDefault();
  }, { passive: false });
  host.addEventListener("dragstart", (e) => { if (armed || moving) e.preventDefault(); }); // the row moves, not a copy of its cover
  host.addEventListener("click", (e) => { if (Date.now() - dropped < 300) { e.preventDefault(); e.stopPropagation(); } }, true); // the end of a drag isn't a click
}
