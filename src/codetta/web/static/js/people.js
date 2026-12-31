// People: listeners the owner adds (Settings → People), what to send them, and a listener's own music-app
// sign-in (Settings → Music apps, when a listener is signed in).
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, ask, h, setKids } from "./dom.js";
import { api } from "./api.js";
import { toast } from "./state.js";
import { APPS, copyField } from "./subsonic.js";
import { copyText } from "./account.js";
import { flatRow } from "./flatrow.js";
import { hiddenList } from "./hidden.js";
import { t as tr } from "./i18n.js";

const when = (t) => {
  if (!t) return "Hasn't signed in yet";
  const s = Math.max(0, Date.now() / 1000 - t);
  return s < 3600 ? "Active in the last hour" : s < 86400 ? `Active ${Math.round(s / 3600)} h ago`
    : `Active ${Math.round(s / 86400)} d ago`;
};

function passwordInput(label, autocomplete = "new-password") {
  return h("input", { type: "password", minlength: "8", maxlength: "1024", required: true, autocomplete, "aria-label": label });
}

// ---- What to send someone you've added ------------------------------------------------------------------

/** Their invite, as a message to send: how to get in with a browser, with a music app, or both. */
function inviteText(d, how, password) {
  const page = d.page || location.origin, apps = d.apps || location.origin;
  const lines = [tr("You can listen to my music library now, {name}.", { name: d.username })];
  if (how !== "app") {
    lines.push("", tr("In your browser: {address}", { address: page }), tr("Name: {name}", { name: d.username }),
      password ? tr("Password: {password} (you can change it in Settings)", { password }) : tr("Password: the one I gave you"),
      tr("Add it to your Home Screen from the Share menu, and it works like an app."));
  }
  if (how !== "page" && d.enabled) {
    lines.push("", tr("In a music app (Arpeggi on an iPhone, Symfonium on Android), add a Navidrome or Subsonic server:"),
      tr("Address: {address}", { address: apps }), tr("Name: {name}", { name: d.username }), tr("Password: {password}", { password: d.app_password }));
  }
  return lines.join("\n");
}

async function invite(p, password = "") {
  let d;
  try { d = await api("POST", `/api/people/${p.id}/invite`); } catch (err) { toast(err.message, "error"); return; }
  let how = "both";
  const box = h("pre", { class: "invite-text", translate: "no", dir: "auto", tabindex: "0", "aria-label": "The message" });
  const seg = h("div", { class: "segmented set-seg invite-how", role: "radiogroup", "aria-label": "What to send" });
  const draw = () => {
    box.textContent = inviteText(d, how, password);
    setKids(seg, [["both", "Both"], ["page", "Codetta"], ["app", "Music app"]].map(([id, label]) => h("button", { type: "button", role: "radio",
      "aria-checked": String(how === id), class: how === id ? "active" : "", onclick: () => { how = id; draw(); } }, label)));
  };
  draw();
  const share = typeof navigator.share === "function";
  if (!await ask({ title: tr("Invite {name}", { name: p.username }), cls: "invite", confirmLabel: share ? "Send…" : "Copy", cancelLabel: "Not now",
    details: h("div", { class: "invite-body" }, d.enabled ? seg : null, box,
      h("p", { class: "hint" }, d.enabled ? "It holds their passwords, so send it only to them." : "Music apps are off. Turn them on in Settings → Music apps & server to invite people to those too.")) })) return;
  const text = box.textContent;
  if (!share) { copyText(text); return; }
  try { await navigator.share({ text }); } catch (err) { if (err.name !== "AbortError") copyText(text); }
}

function personRow(p, redraw) {
  const reset = async () => {
    const input = passwordInput(`New password for ${p.username}`);
    if (!await ask({ title: `New password for ${p.username}`, message: "They're signed out everywhere and sign in again with this one. Their favourites and playlists stay.",
      details: h("label", { class: "field" }, h("span", { class: "field-label" }, "New password"), input), confirmLabel: "Set password" })) return;
    try {
      await api("POST", `/api/people/${p.id}/password`, { password: input.value });
      toast(`New password set for ${p.username}`, "success", { label: "Invite", run: () => invite(p, input.value) });
    } catch (err) { toast(err.message, "error"); }
  };
  const remove = async () => {
    if (!await ask({ title: `Remove ${p.username}?`, danger: true, confirmLabel: "Remove",
      message: `${p.username} is signed out everywhere, and their favourites, playlists, play history, music-app password and ListenBrainz token are deleted. This can't be undone.` })) return;
    try {
      await api("DELETE", `/api/people/${p.id}`);
      toast(`${p.username} was removed`, "success");
      redraw();
    } catch (err) { toast(err.message, "error"); }
  };
  // A library manager keeps their own account and listening, and may also change the music.
  const setManager = async (on) => {
    try {
      const d = await api("PUT", `/api/people/${p.id}`, { manager: on });
      toast(d.manager ? `${p.username} can manage the library now` : `${p.username} can listen, not change the library`, "success", { label: "Undo", run: () => setManager(!on) });
      redraw();
    } catch (err) { toast(err.message, "error"); }
  };
  const row = flatRow({ title: p.username, sub: ["", p.manager ? "Library manager" : "Listener"], says: when(p.last_seen),
    main: { label: "Invite", title: tr("What to send {name}", { name: p.username }), run: () => invite(p) },
    more: [p.manager ? { icon: "note", label: "Only let them listen", run: () => setManager(false) }
      : { icon: "folder", label: "Let them manage the library", title: "They can edit, move and delete music too", run: () => setManager(true) },
    { icon: "lock", label: "New password…", run: reset }, "-", { icon: "trash", label: "Remove…", danger: true, run: remove }] });
  setKids(row.querySelector(".ibx-cover"), h("span", { class: "people-avatar", "aria-hidden": "true" }, (Array.from(p.username)[0] || "?").toUpperCase()));
  return row;
}

function addForm(redraw) {
  const name = h("input", { type: "text", maxlength: "64", required: true, dir: "auto", autocomplete: "off", autocapitalize: "off", spellcheck: "false", "aria-label": "Name" });
  const pass = passwordInput("First password");
  const err = h("div", { class: "error-box", role: "alert", hidden: true });
  const form = h("form", { class: "set-card people-add" },
    h("div", { class: "people-add-row" },
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Name (they sign in with it)"), name),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "First password"), pass)),
    err,
    h("div", { class: "people-add-foot" },
      h("p", { class: "hint" }, "Next you get a message to send them, with everything they need."),
      h("button", { class: "btn people-go", type: "submit" }, "Add")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    try {
      const p = await api("POST", "/api/people", { username: name.value, password: pass.value });
      const first = pass.value;
      await redraw();
      invite(p, first);
    } catch (error) { err.textContent = error.message; err.hidden = false; }
  });
  return form;
}

/** Where others reach this Codetta, when that's another address than the owner's (a public one, say). */
function addressCard(d) {
  const field = (key, label, hint) => {
    const input = h("input", { type: "url", value: d[key], placeholder: location.origin, maxlength: "300", autocomplete: "off", autocapitalize: "none", spellcheck: "false" });
    input.addEventListener("change", async () => {
      try { d = await api("PUT", "/api/addresses", { [key]: input.value }); input.value = d[key]; toast("Saved", "success"); }
      catch (err) { toast(err.message, "error"); }
    });
    return h("label", { class: "field" }, h("span", { class: "field-label" }, label), input, h("span", { class: "hint" }, hint));
  };
  return h("div", { class: "set-card set-pad people-addresses", id: "set-addresses", "data-keys": "address url public server domain tailscale funnel reverse proxy invite away from home" },
    field("page", "Codetta", "What they open in a browser."),
    field("apps", "Music apps", "The server address for apps like Arpeggi and Symfonium."),
    h("p", { class: "hint" }, "Leave these empty if everyone uses the same address as you."));
}

/** Settings → People (the owner's). */
export async function peopleSettings() {
  const box = h("div", { class: "people-box" });
  const redraw = async () => {
    let d, at;
    try { [d, at] = await Promise.all([api("GET", "/api/people"), api("GET", "/api/addresses")]); }
    catch (err) { setKids(box, h("p", { class: "set-card hint set-pad" }, err.message)); return; }
    if (!d.available) {
      setKids(box, h("p", { class: "set-card hint set-pad" }, "Adding people needs sign-in, which is off on this Codetta (or this is the desktop app)."));
      return;
    }
    setKids(box,
      d.damaged ? h("div", { class: "error-box set-pad" }, d.damaged) : null,
      h("div", { class: "set-card people-list flat-rows" },
        d.people.length ? d.people.map((p) => personRow(p, redraw)) : h("p", { class: "hint set-pad" }, "Nobody else yet.")),
      d.damaged ? null : [h("h3", { class: "set-group" }, "Add someone"), addForm(redraw)],
      hiddenList(),
      h("h3", { class: "set-group" }, "Addresses for others"), addressCard(at));
  };
  await redraw();
  return box;
}

/** Settings → Music apps, for a listener: their own sign-in for music apps. */
export async function myMusicApps() {
  const box = $("#set-my-apps");
  if (!box) return;
  let d;
  try { d = await api("GET", "/api/me/music-apps"); } catch (err) { setKids(box, h("p", { class: "hint set-lead" }, err.message)); return; }
  const remake = async () => {
    try { await api("POST", "/api/me/music-apps/password"); toast("New app password: sign in again in your apps", "success"); myMusicApps(); }
    catch (err) { toast(err.message, "error"); }
  };
  setKids(box,
    h("p", { class: "hint set-lead" }, d.enabled ? "In your app, add a Subsonic (or Navidrome) server with these details:"
      : "Music apps are switched off on this Codetta. Ask whoever runs it to turn them on."),
    d.enabled ? h("div", { class: "set-card my-apps" },
      copyField("Server address", d.address || location.origin),
      copyField("Username", d.username),
      copyField("App password", d.password, true),
      h("p", { class: "hint" }, "This password only works in music apps, never for signing in here."),
      h("button", { class: "link-btn", type: "button", onclick: remake }, "Make a new password (signs your apps out)")) : null,
    d.enabled ? h("p", { class: "hint set-lead" }, `Play the library in ${APPS}. Your favourites, playlists and plays there are your own.`) : null);
}
