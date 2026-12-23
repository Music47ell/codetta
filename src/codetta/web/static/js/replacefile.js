// Replace file…: a better copy of a song takes its place (routes/replace.py). Pick a file, see the two side
// by side, then swap. Tags, cover, plays, hearts, ratings and playlists stay with the song.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { ask, h, icon } from "./dom.js";
import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { first, fmtBytes, fmtDuration, state, toast } from "./state.js";
import { folderCache, loadFolder } from "./browse.js";
import { folderCovers } from "./tools.js";
import { refreshActivity } from "./activity.js";
import { showAuth } from "./account.js";

const ACCEPT = ".flac,.mp3,.m4a,.m4b,.mp4,.aac,.ogg,.oga,.opus,.wav,.aif,.aiff,.wv,.ape,.wma,.dsf,.dff,.mpc,.tta,audio/*";

const WARNINGS = {
  same: "It's the very same sound as the file you have.",
  length: "The lengths differ, so it may be another version, or another song.",
  title: "Its own title is different. Is it the right song?",
  lossy: "It looks made from an MP3 or an AAC, so it may not be really lossless.",
  lower: "It's lower quality than the file you have.",
};

function pick() {
  return new Promise((resolve) => {
    const input = h("input", { type: "file", accept: ACCEPT, hidden: true, "aria-label": "Choose the new file" });
    input.addEventListener("change", () => { resolve(input.files[0] || null); input.remove(); });
    input.addEventListener("cancel", () => { resolve(null); input.remove(); });
    document.body.append(input); // iOS only opens a picker for an input that's on the page
    input.click();
  });
}

/** Send the file, with a bar that says how far it is (fetch() can't say). */
function send(file, path) {
  const fill = h("span", {}), label = h("span", {}, "Uploading…");
  const bar = h("div", { class: "import-progress", role: "status" }, label, h("span", { class: "import-bar" }, fill));
  document.body.append(bar);
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("PUT", `/api/files/replacement?path=${encodeURIComponent(path)}&name=${encodeURIComponent(file.name)}`);
    x.upload.onprogress = (e) => { if (e.lengthComputable) fill.style.width = `${Math.round((e.loaded / e.total) * 100)}%`; };
    x.upload.onload = () => { label.textContent = "Comparing…"; };
    x.onerror = () => reject(new Error("The connection to Codetta dropped. Nothing was changed."));
    x.onload = () => {
      let d = {};
      try { d = JSON.parse(x.responseText); } catch { /* an error page from a proxy */ }
      if (x.status === 401) { showAuth("login", "Your session ended. Sign in again, then choose the file again."); resolve(null); return; }
      if (x.status >= 200 && x.status < 300) resolve(d);
      else reject(new Error(typeof d.detail === "string" ? d.detail : "Couldn't upload that file. Nothing was changed."));
    };
    x.send(file);
  }).finally(() => bar.remove());
}

const side = (title, f) => h("div", { class: "swap-side" }, h("span", { class: "field-label" }, title),
  h("strong", { translate: "no" }, f.quality || "?"),
  h("span", { class: "hint", translate: "no" }, f.detail),
  h("span", { class: "hint", translate: "no" }, [f.duration ? fmtDuration(f.duration) : "", fmtBytes(f.size)].filter(Boolean).join(" · ")));

export async function replaceFile(t) {
  const file = await pick();
  if (!file) return;
  let d;
  try { d = await send(file, t.path); } catch (err) { toast(err.message, "error"); return; }
  if (!d) return;
  const own = h("input", { type: "checkbox", name: "swap-own" });
  const ok = await ask({ title: tr("Replace the file of “{x}”?", { x: first(t, "title") || t.name }), confirmLabel: "Replace", cls: "swap-dialog",
    details: h("div", {},
      h("div", { class: "swap-sides" }, side("The file you have", d.was), h("span", { class: "swap-arrow", "aria-hidden": "true" }, icon("chevron")), side("The new file", d.now)),
      ...d.warnings.map((w) => h("p", { class: "swap-warning", role: "note" }, WARNINGS[w])),
      h("p", { class: "hint" }, "Your tags and cover go onto the new file, and its plays, hearts, rating and playlists stay. The old file waits in Recently deleted for 30 days, and Undo brings it back."),
      h("label", { class: "check swap-own" }, own, h("span", {}, "Use the new file's own tags and cover instead"))) });
  if (!ok) { api("DELETE", `/api/files/replacement/${d.token}`).catch(() => {}); return; }
  try {
    const r = await api("POST", "/api/files/replace", { path: t.path, token: d.token, tags: own.checked ? "file" : "yours" });
    toast(r.left.length ? tr("File replaced. This format can't hold: {tags}", { tags: r.left.join(", ") }) : "File replaced", "success");
    folderCache.clear();
    folderCovers.clear();
    refreshActivity();
    loadFolder(state.path, { keepScroll: true });
  } catch (err) { toast(err.message, "error"); }
}
