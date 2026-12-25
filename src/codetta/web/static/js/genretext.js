// A genre's description: links to the genres it names, a little Markdown, and help with writing them.
// The server says what each piece is (core/genretext.py), the same for your own text and Wikipedia's.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { fold, hashFor } from "./browse.js";
import { t as tr } from "./i18n.js";
import { yoursKey } from "./yours.js";

/** The pieces of a description as page elements (``text`` itself if the server sent none). */
export function descriptionParts(parts, text) {
  if (!parts?.length) return [text];
  return parts.map((p) => {
    let el = p.t;
    if (p.genre) el = h("a", { class: "genre-link", href: hashFor(yoursKey(p.family ? "family" : "genre", p.genre)), translate: "no" }, el);
    else if (p.url) el = h("a", { class: "genre-link", href: p.url, target: "_blank", rel: "noopener noreferrer" }, el);
    if (p.i) el = h("em", {}, el);
    if (p.b) el = h("strong", {}, el);
    return el;
  });
}

/** The way down to a genre: Hip-Hop › Trap › Plugg, each a tap away (one you have no songs of is only its name). */
export function genrePath(tree, family) {
  const way = [];
  for (let n = tree; n && !n.here; n = n.kids.length === 1 ? n.kids[0] : null) way.push(n);
  const steps = way.length > 1 ? way : [{ name: family, root: true }];
  const link = (n) => h("a", { href: hashFor(yoursKey(n.root ? "family" : "genre", n.name)), dir: "auto", translate: steps.length > 1 ? "no" : null },
    steps.length > 1 ? n.name : tr("Part of {family}", { family }));
  return h("nav", { class: "genre-part-of", "aria-label": tr("Part of {family}", { family }) }, icon("layers"),
    steps.flatMap((n, i) => [i ? h("span", { class: "genre-path-sep", "aria-hidden": "true" }, "›") : null,
      n.via ? h("span", { translate: "no", dir: "auto" }, n.name) : link(n)]).filter(Boolean));
}

/** Under the box where you write: a button that starts a link, and your genres while you type one ("[[plu"). */
export function linkHelper(box) {
  const list = h("div", { class: "genre-link-picks", role: "group", "aria-label": "Your genres" });
  let names = null, asked = null;
  const load = () => (asked ||= api("GET", "/api/tags/genres").then((d) => { names = d.genres.map((g) => g.name ?? g); }).catch(() => { asked = null; }));
  /** What's typed after an open "[[" just before the cursor, or null. */
  const open = () => box.value.slice(0, box.selectionStart).match(/\[\[([^\[\]|\n]*)$/)?.[1] ?? null;
  const pick = (name) => {
    const at = box.selectionStart, from = at - open().length;
    const after = box.value.slice(at).replace(/^\]\]/, "");
    box.value = `${box.value.slice(0, from)}${name}]]${after}`;
    box.focus();
    box.setSelectionRange(from + name.length + 2, from + name.length + 2);
    box.dispatchEvent(new Event("input"));
  };
  const show = async () => {
    if (open() == null) { setKids(list); return; }
    await load();
    const typed = open();
    if (typed == null || !names) { setKids(list); return; }
    const want = fold(typed);
    const found = names.filter((n) => fold(n).includes(want)).sort((a, b) => fold(b).startsWith(want) - fold(a).startsWith(want)).slice(0, 8);
    setKids(list, ...found.map((n) => h("button", { class: "album-tag", type: "button", translate: "no", dir: "auto", onclick: () => pick(n) }, icon("tag"), n)));
  };
  for (const e of ["input", "click", "keyup"]) box.addEventListener(e, show);
  box.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === "Tab") && !e.isComposing && list.firstChild && open()) { e.preventDefault(); list.firstChild.click(); }
  });
  const start = h("button", { class: "btn", type: "button", onclick: () => {
    const a = box.selectionStart, b = box.selectionEnd, words = box.value.slice(a, b).trim();
    box.setRangeText(words && !/[\[\]|\n]/.test(words) ? `[[${words}]]` : "[[", a, b, "end");
    box.focus();
    box.dispatchEvent(new Event("input"));
  } }, icon("tag"), "Link a genre");
  return h("div", { class: "genre-link-help" }, list, start,
    h("p", { class: "hint" }, "Genres you have are linked by themselves, the first time you name them."),
    h("p", { class: "hint" }, h("span", {}, "For more:"), " ", h("code", { translate: "no" }, "[[Plugg]]"), " ",
      h("code", {}, "**bold**"), " ", h("code", {}, "*italic*"), " ", h("code", { translate: "no" }, "[link](https://…)")));
}
