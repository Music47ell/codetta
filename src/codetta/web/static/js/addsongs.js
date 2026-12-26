// "Add songs" on a playlist's page: search your library, or take from songs that go well with what's in it, and tap
// to add. It stays open for the next one; tapping again takes the song back out.
// Also what "Add to…" does with a playlist: songs that are already in it aren't added twice unless you say so.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { ask, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { THUMB, first, plural, toast } from "./state.js";
import { artUrlFor } from "./editor.js";
import { changed } from "./yours.js";

const change = (id, body) => api("PUT", `/api/playlists/${id}`, body);

/** Add ``paths`` to playlist ``p`` ({id, name}), with a way back. ``again``: also the ones already in it. */
export async function addToPlaylist(p, paths, again = false) {
  try {
    const d = await change(p.id, { add: paths, new_only: !again });
    const n = d.added.length, undo = async () => { try { changed(await change(p.id, { take: d.added })); } catch (err) { toast(err.message, "error"); } };
    changed(d);
    if (!n) { toast(tr(d.already === 1 ? "It's already in “{name}”" : "They're all in “{name}” already", { name: p.name }), "", { label: "Add anyway", run: () => addToPlaylist(p, paths, true) }); return; }
    toast(d.already ? tr("Added {n} to “{name}”. {m} already there.", { n, name: p.name, m: d.already }) : `Added ${plural(n, "song")} to “${p.name}”`, "success", { label: "Undo", run: undo });
  } catch (err) { toast(err.message, "error"); }
}

/** What to offer before anything is typed: songs like the ones in it, or what you play most when it's empty. */
async function ideas(tracks) {
  if (tracks.length) {
    const some = [...tracks].sort(() => Math.random() - 0.5).slice(0, 5).map((t) => t.path);
    const d = await api("POST", "/api/autoplay/next", { seeds: some, avoid: tracks.slice(0, 2000).map((t) => t.path), n: 20 }).catch(() => null);
    if (d?.tracks.length) return ["Goes well with it", d.tracks];
  }
  const most = await api("GET", "/api/yours?view=most").catch(() => null);
  return ["Your most played", (most?.tracks || []).slice(0, 30)];
}

/** The window. ``f``: the playlist's page. */
export async function openAddSongs(f) {
  const { id } = f.yours, before = new Set(f.tracks.map((t) => t.path)), inIt = new Set(before);
  let last = null, touched = false, asked = 0, timer = 0, queue = Promise.resolve(), offered = null;
  const list = h("div", { class: "add-list" }), box = h("input", { type: "search", placeholder: "Search your songs", "aria-label": "Search your songs", autocomplete: "off", enterkeyhint: "search" });

  const row = (t) => {
    const name = first(t, "title") || t.name;
    const tick = h("span", { class: "add-tick", "aria-hidden": "true" });
    const show = () => {
      b.setAttribute("aria-pressed", String(inIt.has(t.path)));
      setKids(tick, icon(inIt.has(t.path) ? "check" : "plus"));
    };
    const b = h("button", { class: "add-row", type: "button", "data-path": t.path, disabled: before.has(t.path), title: before.has(t.path) ? "Already in this playlist" : null, onclick: () => {
      const on = !inIt.has(t.path);
      if (on) inIt.add(t.path); else inIt.delete(t.path);
      show();
      touched = true;
      queue = queue.then(async () => { // one at a time, so they land in the order you tapped them
        try { last = await change(id, on ? { add: [t.path], new_only: true } : { remove: [t.path] }); } catch (err) {
          if (on) inIt.delete(t.path); else inIt.add(t.path);
          show();
          toast(err.message, "error");
        }
      });
    } },
    h("span", { class: "add-art" }, t.art ? h("img", { src: artUrlFor(t, THUMB), alt: "", loading: "lazy", decoding: "async" }) : icon("note")),
    h("span", { class: "add-text", translate: "no" }, h("span", { class: "add-name", dir: "auto" }, name),
      h("span", { class: "add-sub", dir: "auto" }, [(t.tags.artist || []).join(", "), first(t, "album")].filter(Boolean).join(" · "))), tick);
    show();
    return b;
  };
  const draw = (title, tracks, none) => {
    const shown = tracks.filter((t) => !t.error);
    setKids(list, title && shown.length ? h("p", { class: "add-head" }, title) : null, shown.length ? shown.map(row) : h("p", { class: "hint add-none" }, none));
    list.scrollTop = 0;
  };
  const look = async () => {
    const mine = ++asked, q = box.value.trim();
    try {
      if (!q) {
        if (!offered) { setKids(list, h("p", { class: "loading" }, "Loading…")); offered = ideas(f.tracks); }
        const [title, tracks] = await offered;
        if (mine === asked) draw(title, tracks, "Search for a song, an artist or an album.");
        return;
      }
      const d = await api("GET", `/api/search?limit=60&q=${encodeURIComponent(q)}`);
      if (mine === asked) draw("", d.tracks, "Nothing in your library matches.");
    } catch (err) { if (mine === asked) setKids(list, h("p", { class: "hint add-none" }, err.message)); }
  };
  box.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(look, 180); });
  box.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(timer); look(); } });
  look();
  if (!matchMedia("(pointer: coarse)").matches) setTimeout(() => box.focus(), 90); // on a phone the keyboard would hide the ideas
  await ask({ title: "Add songs", cancelLabel: null, confirmLabel: "Done", cls: "add-sheet", details: h("div", { class: "add-songs" }, box, list) });
  clearTimeout(timer);
  asked += 1;
  await queue;
  if (!touched) return;
  changed(last);
  const n = [...inIt].filter((p) => !before.has(p)).length;
  if (n) toast(`Added ${plural(n, "song")} to “${f.name}”`, "success");
}
