// "Find lyrics": Library health's search on LRCLIB for every song that has none (or only words without times), the
// same for one album or a few songs, and the close matches it leaves for you to check.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, ask, h, setKids } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { fmtDuration, isListener, plural, state, toast } from "./state.js";
import { LYRICS_SAVE, lyricsSave, setLyricsSave } from "./lyrics.js";
import { folderCache } from "./browse.js";
import { refreshActivity } from "./activity.js";

const find = { state: null, timer: 0, told: true };

export const canFindLyrics = () => !!state.status?.lyrics_lookup && !isListener();

async function run(method = "GET", path = "", body = undefined) {
  clearTimeout(find.timer);
  const was = find.state;
  try { find.state = await api(method, `/api/lyrics-fill${path}`, body); } catch (err) {
    if (method !== "GET") toast(err.message, "error");
    return null;
  }
  const slot = $("#lyrics-fill"), now = find.state;
  if (slot) lyricsRow(slot);
  if (was?.running && !now.running) {
    folderCache.clear();
    refreshActivity();
    document.dispatchEvent(new CustomEvent("codetta:lyrics-changed", { detail: {} }));
    if (!find.told) tell(now);
    find.told = true;
  }
  if (now.running && ($("#health-dialog").open || !find.told)) find.timer = setTimeout(run, 1500);
  return now;
}

/** An album's search is done: what came of it. */
function tell(d) {
  const check = d.close ? { label: "Check", run: checkLyrics } : null;
  if (d.error) toast(d.error, "error");
  else if (d.saved) toast(d.close ? tr("Lyrics saved for {songs}. {n} more to check.", { songs: plural(d.saved, "song"), n: d.close }) : tr("Lyrics saved for {songs}. Activity can undo it.", { songs: plural(d.saved, "song") }), "success", check);
  else if (d.close) toast(tr("LRCLIB has lyrics that may fit {songs}.", { songs: plural(d.close, "song") }), "", check);
  else toast(d.total ? "LRCLIB has no lyrics for these songs yet." : "These songs all have lyrics that follow them.");
}

/** One album ({folder}) or some songs ({paths}). */
export async function findLyricsFor(target) {
  find.told = false;
  if (await run("POST", "", { ...target, where: lyricsSave() })) { if (find.state.running) toast("Looking for lyrics…"); else { find.told = true; tell(find.state); } } else find.told = true;
}

/** Go on with the whole library's search (from its notification). */
export const findAllLyrics = () => run("POST", "", { where: lyricsSave() });

// ---- Library health's row --------------------------------------------------------------------------------

export const loadLyricsRow = () => run();

const wherePick = () => {
  const pick = h("select", { "aria-label": "Save lyrics" }, LYRICS_SAVE.map(([id, label]) => h("option", { value: id, selected: id === lyricsSave() }, label)));
  pick.addEventListener("change", () => setLyricsSave(pick.value));
  return h("label", { class: "field lf-where" }, h("span", { class: "field-label" }, "Save lyrics"), pick);
};

async function start() {
  const { none, words } = find.state.left, n = none + words, minutes = Math.max(1, Math.round((n * 1.1) / 60));
  const ok = await ask({ title: tr("Find lyrics for {songs}?", { songs: plural(n, "song") }), confirmLabel: "Find lyrics", details: wherePick(),
    message: tr("This takes about {time}, in the background. Sure matches are saved. Close ones wait for you to check. One Undo takes it all back.",
      { time: minutes < 60 ? plural(minutes, "minute") : plural(Math.round(minutes / 60), "hour") }) });
  if (ok) run("POST", "", { where: lyricsSave() });
}

async function undoRun() {
  const d = await run("POST", "/undo");
  if (!d) return;
  folderCache.clear();
  refreshActivity();
  document.dispatchEvent(new CustomEvent("codetta:lyrics-changed", { detail: {} }));
  toast(d.skipped ? tr("Undone. {songs} changed since, so they were left as they are.", { songs: plural(d.skipped, "song") }) : "Undone. Every song is as it was.", "success");
}

export function lyricsRow(slot) {
  const d = find.state;
  const button = (label, fn) => h("button", { class: "btn small", type: "button", onclick: (e) => { const b = e.currentTarget; b.disabled = true; Promise.resolve(fn()).finally(() => { b.disabled = false; }); } }, label);
  const row = (title, text, buttons, extra) => setKids(slot, h("div", { class: "credits-fill" }, h("div", { role: "status" }, h("b", {}, title), h("span", {}, text), extra),
    h("div", { class: "lf-acts" }, buttons)));
  if (!d) { setKids(slot, null); return; }
  const left = d.left.none + d.left.words, check = d.waiting ? button(tr("Check {n}", { n: d.waiting }), checkLyrics) : null;
  if (d.running) {
    row("Looking for lyrics", tr("Song {n} of {all}. Found for {songs} so far.", { n: Math.min(d.done + 1, d.total), all: d.total, songs: plural(d.found, "song") }),
      button("Stop", () => run("DELETE")), h("progress", { max: d.total || 1, value: d.done, "aria-label": "Looking for lyrics" }));
  } else if (d.finished && !d.folder) {
    row(tr("Lyrics found for {songs}", { songs: plural(d.saved, "song") }),
      d.error || (d.failed ? tr("{songs} couldn't be changed.", { songs: plural(d.failed, "song") }) : d.waiting ? "Some matches are close but not certain. Check those yourself." : "The rest have none on LRCLIB yet."),
      [check, left && d.available ? button("Carry on", () => run("POST", "", { where: lyricsSave() })) : null, d.can_undo ? button("Undo", undoRun) : null]);
  } else if ((d.available && left) || d.waiting) {
    row(d.left.none ? tr("{songs} without lyrics", { songs: plural(d.left.none, "song") }) : d.left.words ? tr("{songs} with lyrics that don't follow the song", { songs: plural(d.left.words, "song") })
      : tr("Lyrics to check for {songs}", { songs: plural(d.waiting, "song") }),
    d.left.none && d.left.words ? tr("And {songs} with words but no times. LRCLIB may have them.", { songs: plural(d.left.words, "song") })
      : left ? "Look them up on LRCLIB, in time with the music when it can be." : "These matches are close but not certain.",
    [check, d.available && left ? button("Find lyrics", start) : null]);
  } else setKids(slot, null);
}

// ---- The close matches -----------------------------------------------------------------------------------------

/** What makes it only a close match, in a few words. */
function why(i) {
  const f = i.found, off = Math.abs((f.duration || 0) - (i.duration || 0));
  if (i.words) return "Not the same words as the ones it has";
  if (f.duration && i.duration && off >= 2) return tr("{n} seconds longer or shorter", { n: Math.round(off) });
  return "A slightly different name";
}

export async function checkLyrics() {
  const list = h("div", { class: "lf-list" }), head = h("div", { class: "lf-head" });
  let items = [], total = 0, saved = 0;
  const decide = async (ids, keep) => {
    try { const d = await api("POST", "/api/lyrics-fill/waiting", { ids, keep, where: lyricsSave() }); saved += d.saved; total = d.waiting; } catch (err) { toast(err.message, "error"); return false; }
    items = items.filter((i) => !ids.includes(i.id));
    if (!items.length && total) await load(); else draw();
    return true;
  };
  const card = (i) => {
    const words = h("pre", { class: "lyrics-preview lf-words", dir: "auto", translate: "no" }, i.text.replace(/\[\d[^\]]*\]\s?/g, "").replace(/<\d[^>]*>/g, "").trim());
    const busy = (keep) => async (e) => { for (const b of e.currentTarget.parentElement.children) b.disabled = true; if (!await decide([i.id], keep)) for (const b of box.querySelectorAll("button")) b.disabled = false; };
    const box = h("div", { class: "lf-item" },
      h("b", { dir: "auto", translate: "no" }, i.title), h("span", { class: "lf-sub", dir: "auto", translate: "no" }, [i.artist, i.album, i.duration ? fmtDuration(i.duration) : ""].filter(Boolean).join(" · ")),
      h("span", { class: "lf-why" }, why(i), " · ", i.synced ? "Follows the song" : "Words only"),
      h("span", { class: "lf-sub" }, "LRCLIB: ", h("span", { dir: "auto", translate: "no" }, [i.found.title, i.found.artist, i.found.duration ? fmtDuration(i.found.duration) : ""].filter(Boolean).join(" · "))),
      words, h("div", { class: "lf-acts" }, h("button", { class: "btn small primary", type: "button", onclick: busy(true) }, "Use these"), h("button", { class: "btn small", type: "button", onclick: busy(false) }, "Not this one")));
    return box;
  };
  const draw = () => {
    setKids(head, total ? h("span", { class: "hint" }, tr("{songs} to check", { songs: plural(total, "song") })) : null,
      items.length > 1 ? h("button", { class: "link-btn", type: "button", onclick: (e) => {
        const b = e.currentTarget;
        if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = tr("Use all {n}? Tap again", { n: items.length }); return; }
        b.disabled = true;
        decide(items.map((i) => i.id), true);
      } }, "Use all of these") : null);
    setKids(list, items.length ? items.map(card) : h("p", { class: "hint" }, "Nothing left to check."));
  };
  const load = async () => { try { const d = await api("GET", "/api/lyrics-fill/waiting"); ({ items, total } = d); draw(); } catch (err) { setKids(list, h("p", { class: "hint" }, err.message)); } };
  await load();
  await ask({ title: "Check these lyrics", cancelLabel: null, confirmLabel: "Done", cls: "add-sheet", details: h("div", { class: "lf-check" }, head, list) });
  if (saved) {
    toast(tr("Lyrics saved for {songs}. Activity can undo it.", { songs: plural(saved, "song") }), "success");
    refreshActivity();
    document.dispatchEvent(new CustomEvent("codetta:lyrics-changed", { detail: {} }));
  }
  if ($("#lyrics-fill")) run();
}
