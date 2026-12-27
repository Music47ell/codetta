// The listening layout: on a phone, Codetta opened from the Home Screen is a music app first (a
// listening home, and Home / Library / Search along the bottom); in a browser it stays the library
// manager. Settings → General can choose either way for this browser. A listener has nothing to
// manage: for them it's always the music app.

const KEY = "codetta-layout"; // "auto" (follow how it was opened), "app" or "library"
const DESIGN = "codetta-design"; // "classic": the pages from before the redesign
const phone = window.matchMedia("(max-width: 760px)");
const wide = window.matchMedia("(min-width: 1100px)"); // js/desk.js: the sidebar and the player bar
const standalone = window.matchMedia("(display-mode: standalone)");

/** Opened from the Home Screen (or installed), not in a browser tab. */
export const installed = () => standalone.matches || navigator.standalone === true;

export function layoutChoice() {
  try { const v = localStorage.getItem(KEY); return v === "app" || v === "library" ? v : "auto"; } catch { return "auto"; }
}

/** The design of the pages (js/applook.js): the new one, or the one from before it. The iPhone app always has the new one. */
export function newDesign() {
  if (window.codettaNative) return true;
  try { return localStorage.getItem(DESIGN) !== "classic"; } catch { return true; }
}
export function setDesign(choice) {
  try { choice === "classic" ? localStorage.setItem(DESIGN, choice) : localStorage.removeItem(DESIGN); } catch { /* private mode */ }
  applyLayout(true);
}

/** The new design on a computer: the same pages, with the sidebar and the player as floating glass. */
export const deskLook = () => wide.matches && newDesign();

const listener = () => document.documentElement.dataset.role === "listener"; // set as the app starts (account.js)

/** Whether the listening layout is showing: phones only, for a listener, by choice, because Codetta is installed, or with the new design. */
export const appMode = () => phone.matches && (listener() || layoutChoice() === "app" || (layoutChoice() === "auto" && (installed() || newDesign())));

const watchers = [];
/** Put the layout on the page (a class on <html>), and tell whoever draws by it. */
export function applyLayout(redraw = false) {
  const on = appMode();
  const changed = document.documentElement.classList.contains("app-mode") !== on;
  document.documentElement.classList.toggle("app-mode", on);
  if (changed || redraw) for (const fn of watchers) fn(on);
}
export const onLayoutChange = (fn) => { watchers.push(fn); };

export function setLayout(choice) {
  try { localStorage.setItem(KEY, choice); } catch { /* private mode: until the page closes */ }
  applyLayout();
}

wide.addEventListener("change", () => applyLayout(newDesign()));
for (const q of [phone, standalone]) q.addEventListener("change", () => applyLayout());
applyLayout();
