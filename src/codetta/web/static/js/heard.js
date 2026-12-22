// Song recognition (beta): a song you heard, recognised by your phone, comes to Codetta (routes/heard.py).
// A card under Mixes & playlists (the desktop sidebar; Home on a phone) says how to set it up: on an
// iPhone, a shared Shortcut with iOS's own Recognize Music action; on Android, Share → Codetta from the Shazam
// app (the installed app is a share target: manifest.webmanifest). A song shared in lands here as
// "/?share-text=…", and the page passes it on.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { ask, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { isPerson, toast } from "./state.js";
import { playNow } from "./player.js";
import { copyText } from "./account.js";

const HIDE_KEY = "codetta-heard-card"; // "hidden": the card was closed, for good, on every device (prefsync.js)
// The shared Shortcut (an iCloud link: Shortcuts can only be shared that way). It holds nobody's details:
// it asks for this Codetta's address and an app password as it's added. A link is a snapshot, so a
// changed Shortcut needs a new one here.
const SHORTCUT_URL = "https://www.icloud.com/shortcuts/3a26e2a80699449fa4cce9fd343248d4";

const hidden = () => { try { return localStorage.getItem(HIDE_KEY) === "hidden"; } catch { return false; } };

function copyRow(label, value, { secret = false } = {}) {
  return h("div", { class: "heard-copy" }, h("span", { class: "field-label" }, label),
    h("code", { translate: "no" }, secret ? "••••••••••••" : value),
    h("button", { class: "btn small", type: "button", "aria-label": `Copy: ${label}`, onclick: async () => { await copyText(value); toast("Copied", "success"); } }, icon("copy"), "Copy"));
}

/** The app password to paste into the Shortcut: there to copy, or how to get one. */
async function passwordStep(box) {
  const own = !isPerson(); // the owner's is in the server's settings; everyone else has theirs
  const show = (d) => setKids(box, d.enabled && d.password ? copyRow("Your app password", d.password, { secret: true })
    : own ? h("div", { class: "heard-on" }, h("p", { class: "hint" }, "The Shortcut signs in the way music apps do, so that has to be on."),
      h("button", { class: "btn small", type: "button", onclick: async (e) => {
        e.currentTarget.disabled = true;
        try { show(await api("PUT", "/api/subsonic", { enabled: true })); } catch (err) { toast(err.message, "error"); show(d); }
      } }, "Turn on music app access"))
    : h("p", { class: "hint" }, "Ask whoever runs this Codetta to turn on music app access: you'll have an app password here then."));
  try { show(await api("GET", own ? "/api/subsonic" : "/api/me/music-apps")); }
  catch (err) { setKids(box, h("p", { class: "hint" }, err.message)); }
}

function iphoneSteps() {
  const password = h("div", {}, h("p", { class: "hint" }, "Loading…"));
  passwordStep(password);
  const byHand = h("details", { class: "heard-byhand" }, h("summary", {}, h("span", {}, "Or build it yourself"), icon("chevron")),
    h("ol", { class: "heard-ol" },
      h("li", {}, "In the Shortcuts app, tap +, and add Recognize Music."),
      h("li", {}, "Under it, add Get Contents of URL, with your address and /hooks/heard after it, and the method POST."),
      h("li", {}, "Under Headers, add Authorization, with the word Bearer, a space, and your app password."),
      h("li", {}, "Set Request Body to JSON and add two text fields, title and artist. Tap Text beside each, pick the Recognize Music result above the keyboard, then tap it again to choose its Title or its Artist."),
      h("li", {}, "Add Get Dictionary Value for the key message, then Show Notification with it: Codetta tells you what it did.")),
    h("img", { class: "heard-shot", src: new URL("../img/shortcut.webp", import.meta.url).href, width: 640, height: 897, loading: "lazy", decoding: "async",
      alt: "The finished steps in Shortcuts: Get contents of your Codetta's address, method POST, an Authorization header, a JSON body with title and artist, then Get Value for message" }),
    h("p", { class: "hint" }, "To send songs you Shazamed before: turn on Show in Share Sheet, and use the Shortcut's input as text instead of Recognize Music."));
  return ask({ title: "Song recognition on an iPhone", cancelLabel: null, confirmLabel: "Done", cls: "heard-steps",
    message: "A Shortcut uses your iPhone's own Recognize Music (Shazam, built into iOS) and sends the song to Codetta. It asks for two things as you add it:",
    details: h("div", {},
      copyRow("Your Codetta address", location.origin),
      password,
      h("a", { class: "btn primary heard-get", href: SHORTCUT_URL, target: "_blank", rel: "noopener" }, "Get the Shortcut", h("span", { "aria-hidden": "true" }, " ↗")),
      h("p", { class: "hint" }, "Then put it on your Action button, in Control Center, or ask Siri to “Send to Codetta”."),
      byHand) });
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
  const close = () => {
    try { localStorage.setItem(HIDE_KEY, "hidden"); } catch { /* private mode */ }
    card.remove();
    toast("It's in Settings → Music apps whenever you want it");
  };
  const card = h("section", { class: `heard-card heard-${place}`, "aria-label": "Song recognition (beta)" },
    h("button", { class: "heard-close", type: "button", "aria-label": "Hide this", title: "Hide this",
      onclick: close }, icon("close")),
    h("div", { class: "heard-top" }, h("span", { class: "heard-beta" }, "Beta"), h("span", { class: "heard-icon" }, icon("listen"))),
    h("h3", {}, "Try song recognition"),
    h("p", {}, "Hear a song you like? Shazam it on your phone, and it comes here."),
    buttons(place === "side" ? "iPhone" : "iPhone Shortcut"));
  return card;
}

const buttons = (iphone) => h("div", { class: "heard-buttons" },
  h("button", { class: "btn small", type: "button", onclick: iphoneSteps }, iphone),
  h("button", { class: "btn small", type: "button", onclick: androidSteps }, "Android"));

/** Settings → Music apps → Song recognition: always there, whether or not the card was closed. */
export function renderHeardSettings() {
  const box = document.getElementById("set-heard");
  if (box) setKids(box, h("p", { class: "hint" }, "Hear a song you like? Your phone's Shazam sends it to Codetta: it's in your Shazamed playlist if you have it, or Codetta finds the album (and fetches it, with Soulseek on)."),
    buttons("iPhone Shortcut"));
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
