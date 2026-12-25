// A genre's (or a family's) page in Home: its albums as a grid, two rows to start with, its first songs, and
// at the very bottom the family tree (core/genretree.py): Hip-Hop > Trap > Plugg, a sentence about each.
// yours.js draws the head and tools.js the songs' rows.
import { $, ask, h, setKids } from "./dom.js";
import { api } from "./api.js";
import { els, plural, state, toast } from "./state.js";
import { currentLanguage, t as tr } from "./i18n.js";
import { fold, hashFor } from "./browse.js";
import { albumCard, albumRow, artImg, forgetGenre, listSortChip, viewToggle, yoursKey, yoursView } from "./yours.js";
import { renderTracks } from "./tools.js";

const SONGS = 10, MORE_SONGS = 50; // songs to start with, and how many more Show more adds
const isGenre = (f) => f?.yours?.view === "genre" || f?.yours?.view === "family";
const filtering = () => !!state.filter || state.tagFilters.length > 0;

// How much of each page is opened up: kept while the app is open, so going back finds it as it was.
// Each is a list of steps, so Show less goes back the way you came.
const opened = new Map(); // path -> { songs: [10, 60...], rows: [2, 6...] }
const openedOn = (path) => {
  if (!opened.has(path)) opened.set(path, { songs: [SONGS], rows: [2] });
  return opened.get(path);
};

/** "Show less" (once something is opened), "Show more" and "Show all 338" (while there's more), or null.
 *  ``steps`` is the list above, ``next`` what Show more leads to, ``redraw`` draws the part again and ``host``
 *  holds it: the buttons stay where they are on the screen when it gets shorter. */
function moreButtons({ total, left, steps, next, redraw, host, firstNew }) {
  if (!left && steps.length < 2) return null;
  const go = (change, back) => (e) => {
    const top = e.currentTarget.getBoundingClientRect().top;
    change();
    redraw();
    const first = host().querySelector(".genre-more button"); // where Show less was
    if (back && first) {
      // Again for a few frames: rows get their real height only once they're on screen.
      let frames = 8;
      const hold = () => {
        const off = first.isConnected ? first.getBoundingClientRect().top - top : 0;
        if (Math.abs(off) >= 1) els.browser.scrollTop += off;
        if (frames--) requestAnimationFrame(hold);
      };
      hold();
    }
    if (!e.detail) (back ? first : firstNew())?.focus({ preventScroll: true }); // by keyboard: on from here
  };
  const button = (label, run) => h("button", { class: "btn", type: "button", onclick: run }, label);
  return h("div", { class: "genre-more" },
    steps.length > 1 ? button("Show less", go(() => steps.pop(), true)) : null,
    left ? button("Show more", go(() => steps.push(next))) : null,
    left ? button(tr("Show all {n}", { n: total.toLocaleString() }), go(() => steps.push(Infinity))) : null);
}

// ---- Songs: the first few, fading out -----------------------------------------------------------------

/** How many of a page's ``n`` songs to draw. All of them off a genre's page, while filtering, or when it's just a few more. */
export function songsShown(f, n) {
  if (!isGenre(f) || filtering()) return n;
  const cap = openedOn(f.path).songs.at(-1);
  return n <= cap + 5 ? n : cap;
}

/** Under the last song drawn, when there are more or some were opened. */
export function moreSongs(f, n) {
  const shown = songsShown(f, n);
  els.tracks.classList.toggle("fades-out", shown < n);
  if (!isGenre(f) || filtering()) return null;
  return moreButtons({ total: n, left: shown < n, steps: openedOn(f.path).songs, next: shown + MORE_SONGS, redraw: renderTracks, host: () => els.tracks,
    firstNew: () => els.tracks.querySelectorAll(".track-row:not(.head)")[shown]?.querySelector("button, input") });
}

// ---- Albums: two rows of covers, sorted your way ----------------------------------------------------------

let redraw = null; // the grid on screen, drawn again when the window's width changes how many fit in a row
let columns = 0;
addEventListener("resize", () => { if (redraw?.box.isConnected && columnsOf(redraw.box) !== columns) redraw(); });
const columnsOf = (box) => getComputedStyle(box).gridTemplateColumns.split(" ").length || 1;

export function renderYoursGenre(f) {
  const q = fold(state.filter);
  const every = f.yours.albums;
  const albums = q ? every.filter((a) => fold(`${a.name} ${a.artist} ${a.year || ""}`).includes(q)) : every;
  redraw = null;
  if (!albums.length) { setKids(els.folders); return; }
  const list = yoursView("genrealbums") === "list";
  const box = h("div", { class: list ? "yours-rows" : "genre-grid" }), foot = h("div");
  setKids(els.folders, h("section", { class: "yours-sec genre-albums" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, "Albums"), h("span", { class: "yours-sec-count" }, plural(albums.length, "album")),
      h("span", { class: "spacer" }), every.length > 1 ? listSortChip("genrealbums") : null, viewToggle("genrealbums")),
    box, foot));
  const build = list ? albumRow : albumCard;
  const draw = () => {
    const steps = openedOn(f.path).rows, rows = steps.at(-1);
    columns = list ? 5 : columnsOf(box); // a list: ten to start with
    // Whole rows only, three on a phone's narrower ones; nothing is hidden for the sake of one more row.
    const start = list || columns > 3 ? rows : rows + 1;
    const n = q || albums.length <= columns * (start + 1) ? albums.length : columns * start;
    while (box.childElementCount > n) box.lastElementChild.remove(); // the covers already there stay as they are
    box.append(...albums.slice(box.childElementCount, n).map((a) => build(a)));
    setKids(foot, q ? null : moreButtons({ total: albums.length, left: n < albums.length, steps, next: rows + 4, redraw: draw, host: () => foot,
      firstNew: () => box.children[n] }));
  };
  draw();
  if (!list) redraw = Object.assign(draw, { box });
}

// ---- The family tree ----------------------------------------------------------------------------------------

const lines = new Map(); // language + genre -> { text, url, own } or null (nothing about it)
const lineKey = (name) => `${currentLanguage()}\u001f${name}`;
let shownFor = null; // the folder data the tree on screen was drawn from

const walk = (n, out = []) => { out.push(n); n.kids.forEach((k) => walk(k, out)); return out; };

/** Write, change or remove your own sentence about a genre (the same text its page shows). */
async function describe(name) {
  let own = "";
  try { own = (await api("GET", `/api/genres/info?name=${encodeURIComponent(name)}&lang=${encodeURIComponent(currentLanguage())}`)).own || ""; }
  catch (err) { toast(err.message, "error"); return; }
  const box = h("textarea", { class: "genre-own-input", rows: "5", maxlength: "5000", dir: "auto", "aria-label": tr("Your text for {name}", { name }),
    placeholder: "What this genre means to you, its history, artists to start with…" });
  box.value = own;
  setTimeout(() => box.focus(), 80);
  const ok = await ask({ title: tr("Describe {name}", { name }), message: "Everyone who uses your Codetta sees this. It's never sent anywhere.",
    details: box, confirmLabel: "Save" });
  if (!ok || box.value.trim() === own) return;
  try {
    await api("PUT", "/api/genres/info", { name, text: box.value });
    toast(box.value.trim() ? "Saved your text" : "Removed your text", "success");
    forgetGenre(name);
    for (const k of [...lines.keys()]) if (k.endsWith(`\u001f${name}`)) lines.delete(k);
    fillLines($("#genre-tree"), [name]);
  } catch (err) { toast(err.message, "error"); }
}

/** One genre's sentence, or a way to write it. */
function lineOf(name) {
  const d = lines.get(lineKey(name));
  if (d === undefined) return null; // being looked up
  const button = (label, spoken) => h("button", { class: "link-btn gt-write owner-only", type: "button", "aria-label": tr(spoken, { name }),
    onclick: () => describe(name) }, label);
  if (!d) return button("Add a description", "Add a description of {name}");
  const open = opens.has(name);
  return [h("p", { class: `gt-text${open ? " open" : ""}`, dir: "auto", translate: "no" }, d.text),
    h("div", { class: "gt-foot" },
      h("button", { class: "link-btn gt-write gt-more", type: "button", hidden: true, "aria-expanded": String(open), "aria-label": tr(open ? "Less about {name}" : "More about {name}", { name }),
        onclick: () => { opens.has(name) ? opens.delete(name) : opens.add(name); redo([name]); lineFor(name)?.querySelector(".gt-more")?.focus({ preventScroll: true }); } }, open ? "Less" : "More"),
      d.own ? button("Edit", "Edit your description of {name}") : null)];
}

// A long description is cut after a few lines: More opens it, Expand all opens every one of them.
const opens = new Set(); // the genres whose whole description is open
/** One small cover in a spot of its own: a cover that isn't square changes the box around it (fitCover). */
const coverSpot = (c) => h("span", { class: "gt-cover" }, artImg(c.path, c.hash));
const lineFor = (name) => [...$("#genre-tree").querySelectorAll(".gt-line")].find((el) => el.dataset.genre === name);
function redo(names) {
  for (const el of $("#genre-tree").querySelectorAll(".gt-line")) if (names.includes(el.dataset.genre)) setKids(el, lineOf(el.dataset.genre));
  fit();
}

/** More where a text is cut off, and Expand all when there's any. */
function fit() {
  const box = $("#genre-tree"), long = [];
  if (box.hidden) return;
  const cut = [...box.querySelectorAll(".gt-text")].map((p) => [p, p.classList.contains("open") || p.scrollHeight > p.clientHeight + 1]); // measured first, changed after
  for (const [p, on] of cut) {
    p.parentElement.querySelector(".gt-more").hidden = !on;
    if (on) long.push(p.parentElement.dataset.genre);
  }
  const all = box.querySelector(".gt-all");
  if (!all) return; // the tree of every genre opens its branches instead
  all.hidden = long.length < 2;
  const every = long.every((n) => opens.has(n));
  all.textContent = tr(every ? "Collapse all" : "Expand all");
  all.onclick = () => { for (const n of long) every ? opens.delete(n) : opens.add(n); redo(long); };
}
let fitting = 0;
addEventListener("resize", () => { cancelAnimationFrame(fitting); fitting = requestAnimationFrame(() => { if (shownFor) fit(); }); });

/** Fetch the sentences the page doesn't have yet and put them in their places. */
async function fillLines(box, names) {
  const put = (some) => { for (const el of box.querySelectorAll(".gt-line")) if (some.includes(el.dataset.genre)) setKids(el, lineOf(el.dataset.genre)); fit(); };
  const todo = names.filter((n) => !lines.has(lineKey(n)));
  put(names.filter((n) => !todo.includes(n)));
  if (!todo.length) return;
  const keys = new Map(todo.map((n) => [n, lineKey(n)]));
  try {
    for (let i = 0; i < todo.length; i += 400) { // as many as the server takes at a time
      const some = todo.slice(i, i + 400);
      const d = await api("POST", "/api/genres/lines", { names: some, lang: currentLanguage() });
      for (const n of some) lines.set(keys.get(n), d.lines[n] || null);
      put(some);
    }
    credit(box);
  } catch { /* the tree says enough without them; asked again next time */ }
}

const credit = (box) => {
  const el = box.querySelector(".gt-credit");
  if (el) el.hidden = !box.querySelector(".gt-text") || ![...box.querySelectorAll(".gt-line")].some((x) => lines.get(lineKey(x.dataset.genre))?.url);
};

function node(n) {
  const name = h("span", { class: "gt-name", dir: "auto", translate: "no" }, n.name);
  // A genre you have opens its page; the one you're on, and one you have no songs of, don't lead anywhere.
  const title = n.via || n.here ? name : h("a", { class: "gt-link", href: hashFor(yoursKey(n.root ? "family" : "genre", n.name)) }, name);
  const kids = n.kids.length ? h("ul", {}, n.kids.map((k) => node(k))) : null;
  if (n.root) {
    return [h("div", { class: `gt-root${n.here ? " here" : ""}`, "aria-current": n.here ? "true" : null }, title, n.songs ? h("span", { class: "gt-count" }, plural(n.songs, "song")) : null), kids];
  }
  return h("li", {}, h("div", { class: `gt-node${n.via ? " via" : ""}${n.here ? " here" : ""}`, "aria-current": n.here ? "true" : null },
    h("div", { class: "gt-main" }, title, h("div", { class: "gt-line", "data-genre": n.name })),
    n.via ? null : h("span", { class: "gt-covers", "aria-hidden": "true" }, n.covers.map(coverSpot)),
    n.via ? null : h("span", { class: "gt-count" }, plural(n.songs, "song"))),
  kids);
}

// ---- Every genre in one tree, at the bottom of Genres ------------------------------------------------------

const branches = new Set(); // the families that are open, kept while the app is
let firstTree = true; // the biggest family starts open

/** All genres > Hip-Hop > Trap > Plugg: each family a branch that opens and closes, the genres in none of them last. */
function wholeTree(box, y) {
  const rest = y.genres.filter((g) => !g.family).sort((a, b) => b.songs - a.songs);
  const list = y.families.map((f) => ({ id: f.name, family: true, name: f.name, songs: f.songs, covers: f.covers, kids: y.trees[f.name] || [] }));
  if (rest.length) {
    list.push({ id: "", name: tr("Other genres"), songs: 0, covers: [], kids: rest.map((g) => ({ name: g.name, songs: g.songs, covers: g.covers.slice(0, 3), kids: [] })) });
  }
  if (firstTree && list[0]?.kids.length) branches.add(list[0].id);
  firstTree = false;
  const all = h("button", { class: "link-btn gt-branches", type: "button" });
  const foldable = [];
  const label = () => { all.textContent = tr(foldable.every((b) => branches.has(b.id)) ? "Close all" : "Open all"); };
  const branch = (b) => {
    const inside = walk(b).slice(1), n = plural(inside.filter((k) => !k.via).length, "genre");
    const ul = h("ul", { hidden: true });
    const btn = !b.kids.length ? null : h("button", { class: "link-btn gt-write gt-fold", type: "button", "aria-label": `${b.name}: ${n}`,
      onclick: () => { branches.has(b.id) ? branches.delete(b.id) : branches.add(b.id); show(); label(); } }, n);
    const show = () => {
      const open = branches.has(b.id);
      btn.setAttribute("aria-expanded", String(open));
      ul.hidden = !open;
      if (!open) return;
      if (!ul.firstChild) ul.append(...b.kids.map((k) => node(k))); // drawn, and its sentences asked for, once it's opened
      fillLines(box, inside.map((k) => k.name));
    };
    if (btn) foldable.push({ id: b.id, show });
    const name = h("span", { class: "gt-name", dir: "auto", translate: "no" }, b.name);
    return h("li", {}, h("div", { class: "gt-node gt-family" },
      h("div", { class: "gt-main" }, b.family ? h("a", { class: "gt-link", href: hashFor(yoursKey("family", b.name)) }, name) : name, btn),
      h("span", { class: "gt-covers", "aria-hidden": "true" }, b.covers.slice(0, 3).map(coverSpot)),
      b.songs ? h("span", { class: "gt-count" }, plural(b.songs, "song")) : null), btn ? ul : null);
  };
  const rows = list.map(branch);
  all.addEventListener("click", () => {
    const close = foldable.every((b) => branches.has(b.id));
    for (const b of foldable) { close ? branches.delete(b.id) : branches.add(b.id); b.show(); }
    label();
  });
  all.hidden = foldable.length < 2;
  setKids(box, h("div", { class: "yours-sec-head" }, h("h2", {}, "Family tree"), h("span", { class: "spacer" }), all),
    h("div", { class: "gt gt-whole" }, h("div", { class: "gt-root here" }, h("span", { class: "gt-name" }, "All genres"),
      h("span", { class: "gt-count" }, plural(y.genres.length, "genre"))), h("ul", {}, rows)),
    h("p", { class: "hint gt-credit", hidden: true }, "Descriptions from Wikipedia"));
  for (const b of foldable) b.show();
  label();
}

/** Fill (or clear) the space at the bottom of a genre's page, and of Genres itself. */
export function renderGenreTree() {
  const box = $("#genre-tree"), f = state.folder;
  if (f?.yours?.view === "genres" && f.yours.families.length) {
    box.hidden = filtering();
    if (!box.hidden && shownFor !== f) { shownFor = f; wholeTree(box, f.yours); }
    return;
  }
  const tree = isGenre(f) ? f.yours.tree : null;
  if (!tree || filtering()) { box.hidden = true; if (!tree) { setKids(box); shownFor = null; } return; }
  box.hidden = false;
  if (shownFor === f) return;
  shownFor = f;
  const root = { ...tree, songs: f.yours.view === "family" ? f.yours.total : 0 };
  setKids(box, h("div", { class: "yours-sec-head" }, h("h2", {}, "Family tree"),
    h("span", { class: "spacer" }), h("button", { class: "link-btn gt-all", type: "button", hidden: true }, "Expand all")),
    h("div", { class: "gt" }, node(root)),
    tree.rest.length ? h("details", { class: "gt-rest" },
      h("summary", {}, tr("{n} that aren't in your library", { n: plural(tree.rest.length, "genre") })),
      h("p", { dir: "auto", translate: "no" }, tree.rest.join(", "))) : null,
    h("p", { class: "hint gt-credit", hidden: true }, "Descriptions from Wikipedia"));
  fillLines(box, walk(tree).filter((n) => !n.root).map((n) => n.name));
  credit(box);
}
