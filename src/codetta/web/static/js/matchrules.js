// Rules after every match (Settings → Library): "albumartistsort = $swapprefix({albumartist})".
// Fill a tag's patterns (filltag.js), saved and run on every match in the same write and undo
// (core/matchrules.py). Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { toast } from "./state.js";
import { fieldLabel } from "./editor.js";
import { functionList } from "./library.js";
import { IDEAS, TAGS } from "./filltag.js";

const mr = { rules: [], max: 20, functions: [], box: null, last: null };

export async function matchRulesSettings() {
  try {
    const [d, s] = await Promise.all([api("GET", "/api/match-rules"), api("GET", "/api/organize/settings")]);
    mr.rules = d.rules.map((r) => ({ ...r }));
    mr.max = d.max;
    mr.functions = s.functions || [];
  } catch (err) { return h("p", { class: "error-box" }, err.message); }
  mr.box = h("div", { class: "set-pad" });
  draw();
  return mr.box;
}

function draw() {
  const list = h("ol", { class: "mr-list" }, mr.rules.map((r, i) => row(r, i)));
  const add = h("button", { class: "btn", type: "button", disabled: mr.rules.length >= mr.max,
    onclick: () => { mr.rules.push({ tag: "", pattern: "", on: true }); draw(); mr.box.querySelector(".mr-row:last-child .mr-tag")?.focus(); } },
  icon("plus"), "Add a rule");
  const ideas = h("select", { "aria-label": "Ideas" },
    h("option", { value: "" }, "Ideas…"), IDEAS.map(([what], i) => h("option", { value: String(i) }, what)));
  ideas.addEventListener("change", () => {
    const idea = IDEAS[Number(ideas.value)];
    ideas.value = "";
    if (!idea || mr.rules.length >= mr.max) return;
    mr.rules.push({ tag: idea[1], pattern: idea[2], on: true });
    draw();
  });
  const save = h("button", { class: "btn primary", type: "button", onclick: () => saveRules(save) }, "Save");
  setKids(mr.box,
    h("p", { class: "hint set-lead" }, "Fill tags your way every time an album is matched: on Match on MusicBrainz, in the Inbox and by Auto-match. Each rule fills one tag from the others, in order, with the same tags and functions as Organize. You see what they change before anything is written, and one Undo takes back the match and the rules together."),
    h("datalist", { id: "mr-tags" }, TAGS.map((t) => h("option", { value: t }, fieldLabel(t)))),
    mr.rules.length ? list : h("p", { class: "hint" }, "No rules yet. Try one from Ideas…, like sort names that put “The” at the end."),
    h("div", { class: "mr-tools" }, add, ideas),
    functionList(mr.functions, insert),
    h("div", { class: "set-actions" }, save));
}

function row(r, i) {
  const on = h("input", { type: "checkbox", role: "switch", checked: r.on, "aria-label": `Rule ${i + 1} on` });
  on.addEventListener("change", () => { r.on = on.checked; li.classList.toggle("off", !r.on); });
  const tag = h("input", { type: "text", class: "mr-tag", value: r.tag, maxlength: "64", list: "mr-tags", spellcheck: "false",
    autocomplete: "off", autocapitalize: "off", placeholder: "albumartistsort", "aria-label": `Rule ${i + 1}: tag to fill`, translate: "no" });
  tag.addEventListener("input", () => { r.tag = tag.value; });
  const pattern = h("input", { type: "text", class: "mr-pattern org-pattern", value: r.pattern, maxlength: "300", spellcheck: "false",
    autocomplete: "off", autocapitalize: "off", placeholder: "$swapprefix({albumartist})", "aria-label": `Rule ${i + 1}: pattern` });
  pattern.addEventListener("input", () => { r.pattern = pattern.value; });
  pattern.addEventListener("focus", () => { mr.last = pattern; });
  const remove = h("button", { class: "icon-btn mr-remove", type: "button", "aria-label": `Remove rule ${i + 1}`, title: "Remove",
    onclick: () => { mr.rules.splice(i, 1); draw(); } }, icon("close"));
  const li = h("li", { class: `mr-row${r.on ? "" : " off"}` }, on, tag, h("span", { class: "mr-eq", "aria-hidden": "true" }, "="), pattern, remove);
  return li;
}

// A function from the list goes into the pattern last typed in (or the last rule's).
function insert(text) {
  const box = mr.last && mr.last.isConnected ? mr.last : [...mr.box.querySelectorAll(".mr-pattern")].pop();
  if (!box) return;
  const [a, b] = [box.selectionStart ?? box.value.length, box.selectionEnd ?? box.value.length];
  box.setRangeText(text, a, b, "end");
  box.dispatchEvent(new Event("input"));
  box.focus();
}

async function saveRules(btn) {
  const rules = mr.rules.filter((r) => r.tag.trim() || r.pattern.trim());
  btn.disabled = true;
  try {
    const d = await api("PUT", "/api/match-rules", { rules });
    mr.rules = d.rules.map((r) => ({ ...r }));
    draw();
    toast("Saved", "success");
  } catch (err) { toast(err.message, "error"); btn.disabled = false; }
}
