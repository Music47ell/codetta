// Song recognition (beta): a song you heard, recognised by your phone, comes to Codetta (routes/heard.py).
// A card under Mixes & playlists (the desktop sidebar; Home on a phone) says how to set it up: on an
// iPhone, a Shortcut with iOS's own Recognize Music action; on Android, Share → Codetta from the Shazam
// app (the installed app is a share target: manifest.webmanifest). A song shared in lands here as
// "/?share-text=…", and the page passes it on.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { ask, h, icon } from "./dom.js";
import { api } from "./api.js";
import { toast } from "./state.js";
import { playNow } from "./player.js";
import { copyText } from "./account.js";

const HIDE_KEY = "codetta-heard-card"; // "hidden": the card was dismissed on this device
// The shared Shortcut, once there's one (an iCloud link: Shortcuts can only be shared that way). Until
// then, the iPhone button shows how to build it.
const SHORTCUT_URL = "";

const hidden = () => { try { return localStorage.getItem(HIDE_KEY) === "hidden"; } catch { return false; } };

function copyRow(label, value) {
  return h("div", { class: "heard-copy" }, h("span", { class: "field-label" }, label),
    h("code", { translate: "no" }, value),
    h("button", { class: "btn small", type: "button", onclick: async () => { await copyText(value); toast("Copied", "success"); } }, icon("copy"), "Copy"));
}

function iphoneSteps() {
  const hook = `${location.origin}/hooks/heard`;
  return ask({ title: "Song recognition on an iPhone", cancelLabel: null, confirmLabel: "Done", cls: "heard-steps",
    message: "A Shortcut uses your iPhone's own Recognize Music (Shazam, built into iOS) and sends the song to Codetta. Make it once:",
    details: h("div", {},
      h("ol", { class: "heard-ol" },
        h("li", {}, "In the Shortcuts app, tap +, and add Recognize Music."),
        h("li", {}, "Add Get Contents of URL, with this address, the method POST, and a Request Body of JSON with two text fields: title (the recognised song's Title) and artist (its Artist)."),
        h("li", {}, "Under Headers, add Authorization, with the word Bearer, a space, and your app password (Settings → Music apps; music app access must be on)."),
        h("li", {}, "Add Get Dictionary Value for the key message, then Show Notification with it: Codetta tells you what it did."),
        h("li", {}, "Put it on your Action button, in Control Center, or ask Siri.")),
      copyRow("Address", hook),
      h("p", { class: "hint" }, "To send songs you Shazamed before: turn on Show in Share Sheet, and use the Shortcut's input as text instead of Recognize Music.")) });
}

function androidSteps() {
  return ask({ title: "Song recognition on Android", cancelLabel: null, confirmLabel: "Done", cls: "heard-steps",
    message: "Codetta takes songs straight from the Shazam app:",
    details: h("ol", { class: "heard-ol" },
      h("li", {}, "Install Codetta on your phone: in Chrome, ⋮ → Install app (or Add to Home screen)."),
      h("li", {}, "In Shazam, open a song you found, tap Share, and pick Codetta."),
      h("li", {}, "Codetta opens and says what it did: played if you have it, else the album it's from (fetched, with Soulseek on)."))});
}

/** The card. ``place``: "side" (the desktop sidebar) or "home" (Home on a phone). null once dismissed. */
export function heardCard(place = "home") {
  if (hidden()) return null;
  const card = h("section", { class: `heard-card heard-${place}`, "aria-label": "Song recognition (beta)" },
    h("button", { class: "heard-close", type: "button", "aria-label": "Hide this", title: "Hide this",
      onclick: () => { try { localStorage.setItem(HIDE_KEY, "hidden"); } catch { /* private mode */ } card.remove(); } }, icon("close")),
    h("div", { class: "heard-top" }, h("span", { class: "heard-beta" }, "Beta"), h("span", { class: "heard-icon" }, icon("listen"))),
    h("h3", {}, "Try song recognition"),
    h("p", {}, place === "side" ? "Hear a song you like? Shazam it on your phone, and it comes here."
      : "Hear a song you like? Your phone's Shazam sends it to Codetta: it's in your Shazamed playlist if you have it, or Codetta finds the album (and fetches it, with Soulseek on)."),
    h("div", { class: "heard-buttons" },
      SHORTCUT_URL
        ? h("a", { class: "btn small", href: SHORTCUT_URL, target: "_blank", rel: "noopener" }, place === "side" ? "iPhone" : "iPhone Shortcut", h("span", { "aria-hidden": "true" }, " ↗"))
        : h("button", { class: "btn small", type: "button", onclick: iphoneSteps }, place === "side" ? "iPhone" : "iPhone Shortcut"),
      h("button", { class: "btn small", type: "button", onclick: androidSteps }, "Android")));
  return card;
}

/** Is a song being shared in (the page opened by Android's Share → Codetta)? */
export const sharing = () => ["share-title", "share-text", "share-url"].some((k) => new URLSearchParams(location.search).get(k));

/** A song shared to the installed app ("/?share-text=…", Android's Share → Codetta): pass it on, and say what happened. */
export async function takeShare() {
  const q = new URLSearchParams(location.search);
  const parts = ["share-title", "share-text", "share-url"].map((k) => q.get(k) || "").filter(Boolean);
  if (!parts.length) return;
  history.replaceState(history.state, "", location.pathname + location.hash); // once only, not again on reload
  let r;
  try { r = await api("POST", "/api/heard", { text: parts.join(" ").slice(0, 2000) }); } catch (err) { toast(err.message, "error"); return; }
  if (r.track) {
    if (await ask({ title: r.title || "Heard", message: r.message, confirmLabel: "Play", cancelLabel: "Not now" })) playNow(r.track);
    return;
  }
  await ask({ title: r.title || "Heard", message: r.message, cancelLabel: null, confirmLabel: "Done",
    details: r.album?.url ? h("p", {}, h("a", { href: r.album.url, target: "_blank", rel: "noopener" }, "The album on MusicBrainz", h("span", { "aria-hidden": "true" }, " ↗"))) : null });
}
