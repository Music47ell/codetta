// Rows and cards that give a little under your finger, as a phone's own do. Touch only: a mouse has hover.
//
// The effect waits a moment, so a finger that lands to scroll never makes the rows it passes flicker, and
// goes the instant the finger moves away. A tap quicker than that still shows, briefly. Pressing a control
// inside a row (its heart, play or ⋯) is that control's press, not the row's. One class on one element at
// a time (app.css, .pressed), so a list of thousands costs nothing.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

const GIVES = ".track-row:not(.head), .yours-row, .folder, .yours-tile, .yours-quick-btn, .tools-item, .act-item, .artist-item, .tabbar button";
const INNER = "button, a, input, select, textarea, label";
const WAIT = 70; // ms before it shows: long enough to tell a press from the start of a scroll
const SLOP = 10; // px a finger may wander and still be pressing
const BLINK = 110; // ms a quick tap shows for

const now = { el: null, timer: 0, x: 0, y: 0, id: -1 };

function release() {
  clearTimeout(now.timer);
  now.el?.classList.remove("pressed");
  now.el = null;
}

function pressable(target) {
  const el = target.closest?.(GIVES);
  if (!el) return null;
  const control = target.closest(INNER);
  return control && control !== el && el.contains(control) ? null : el;
}

export function setupPress() {
  document.addEventListener("pointerdown", (e) => {
    release();
    if (e.pointerType !== "touch" || !e.isPrimary) return;
    const el = pressable(e.target);
    if (!el || el.disabled) return;
    Object.assign(now, { el, x: e.clientX, y: e.clientY, id: e.pointerId });
    now.timer = setTimeout(() => el.classList.add("pressed"), WAIT);
  }, { passive: true });
  document.addEventListener("pointermove", (e) => {
    if (now.el && e.pointerId === now.id && Math.hypot(e.clientX - now.x, e.clientY - now.y) > SLOP) release();
  }, { passive: true });
  document.addEventListener("pointerup", (e) => {
    const el = now.el;
    if (!el || e.pointerId !== now.id) return;
    if (el.classList.contains("pressed")) { release(); return; }
    clearTimeout(now.timer);
    el.classList.add("pressed");
    now.timer = setTimeout(release, BLINK);
  }, { passive: true });
  document.addEventListener("pointercancel", (e) => { if (e.pointerId === now.id) release(); }, { passive: true }); // it became a scroll, or the system's swipe
}
