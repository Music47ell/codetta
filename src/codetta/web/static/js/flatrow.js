// The Inbox's flat row, for any list in a window: a cover, a name, the one thing to know, one button.
// Everything else is behind ⋯, or in the details a tap on the row opens. (Its styles: .ibx in app.css, inside .flat-rows.)
import { h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { folderCovers, openToolsMenu } from "./tools.js";
import { t as tr } from "./i18n.js";

let ids = 0;

/** A line in a row's details: "Folder   Artist/Album". */
export const fact = (label, ...what) => h("div", { class: "ibx-fact" }, h("dt", {}, label), h("dd", {}, ...what));

/** ``main``: { label, title, run }; ``more``: the menu's entries; ``inside``: () => [facts, anything else], drawn
 *  when opened; ``opened``: a Set that remembers which rows (by ``key``) are open; ``folder``: whose cover to show. */
export function flatRow({ key = "", folder = "", ico = "note", title, sub = [], says = "", tone = "", main = null, more = [], inside = null, opened = null }) {
  const id = `flat-${++ids}`;
  const box = inside ? h("div", { class: "ibx-more", id, hidden: true }) : null;
  const words = [h("span", { class: "inbox-title", dir: "auto", translate: "no" }, title),
    sub.some(Boolean) ? h("span", { class: "ibx-sub" }, sub[0] ? h("span", { dir: "auto", translate: "no" }, sub[0]) : null,
      sub[1] ? h("span", { class: "ibx-n" }, sub[0] ? "·\u00a0" : null, sub[1]) : null) : null,
    says ? h("span", { class: `ibx-says ${tone}` }, h("span", {}, says), box ? icon("chevron") : null) : null];
  const show = (on = box.hidden) => {
    opened?.[on ? "add" : "delete"](key);
    setKids(box, on ? inside() : null);
    box.hidden = !on;
    head.setAttribute("aria-expanded", String(on));
  };
  const head = box ? h("button", { class: "ibx-open inbox-toggle", type: "button", "aria-expanded": "false", "aria-controls": id, onclick: () => show() }, words)
    : h("div", { class: "ibx-open" }, words);
  const el = h("div", { class: "inbox-item ibx" },
    h("div", { class: "ibx-cover", "data-folder": folder || null, onclick: box ? () => show() : null },
      h("span", { class: "mb-thumb mb-noart health-thumb", "aria-hidden": "true" }, icon(ico))),
    h("div", { class: "inbox-main" }, head),
    h("div", { class: "inbox-actions" },
      main ? h("button", { class: "btn small", type: "button", title: main.title || null, onclick: main.run }, main.label) : null,
      more.length ? h("button", { class: "icon-btn inbox-more", type: "button", "aria-label": tr("More for {name}", { name: title }),
        onclick: (e) => openToolsMenu(e.currentTarget, more) }, icon("more")) : null),
    box);
  if (box && opened?.has(key)) show(true);
  return el;
}

/** Put the albums' covers in: found from their folders, 200 at a time. A folder without one keeps its icon. */
export async function rowCovers(list) {
  const slots = [...list.querySelectorAll(".ibx-cover[data-folder]")];
  const put = () => {
    for (const slot of slots) {
      const c = folderCovers.get(slot.dataset.folder);
      if (!c || slot.querySelector("img")) continue;
      const blank = slot.firstChild;
      slot.replaceChildren(h("img", { class: "mb-thumb", src: `/api/art?path=${encodeURIComponent(c.path)}&v=${c.hash}&size=250`, alt: "", loading: "lazy",
        decoding: "async", width: "56", height: "56", onerror: (e) => e.currentTarget.replaceWith(blank) }));
    }
  };
  put();
  const todo = [...new Set(slots.map((s) => s.dataset.folder))].filter((f) => !folderCovers.has(f));
  for (let i = 0; i < todo.length; i += 200) {
    const some = todo.slice(i, i + 200);
    let found;
    try { found = (await api("POST", "/api/folder-covers", { paths: some })).covers; } catch { return; } // the icons say enough
    for (const f of some) folderCovers.set(f, found[f] || null);
    put();
  }
}
