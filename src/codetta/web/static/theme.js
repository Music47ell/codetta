// Runs before first paint (loaded in <head>), so the saved theme never flashes.
// Apply the saved theme before first paint, so there's no flash.
try {
  // Carry over settings saved under Codetta's old name ("coda-…").
  for (const k of ["theme", "clipboard", "activity-open"]) {
    const old = localStorage.getItem("coda-" + k);
    if (old !== null && localStorage.getItem("codetta-" + k) === null) localStorage.setItem("codetta-" + k, old);
    localStorage.removeItem("coda-" + k);
  }
  const t = localStorage.getItem("codetta-theme");
  if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  if (localStorage.getItem("codetta-black") === "1") document.documentElement.dataset.black = ""; // pure black, whenever it's dark
  if (localStorage.getItem("codetta-festive") === "1") document.documentElement.dataset.festive = ""; // Settings → Holidays
} catch {}

// One of the page's scripts or styles got lost on the way (a phone changing networks, the server restarting): open
// the page again, a few times, rather than stay blank. It's here because this file is the first to load and needs
// none of the others. js/account.js clears the count once the page is up.
addEventListener("error", (e) => {
  const el = e.target;
  if (!(el instanceof HTMLScriptElement) && !(el instanceof HTMLLinkElement && el.rel === "stylesheet")) return;
  let tries = 3;
  try { tries = Number(sessionStorage.getItem("codetta-reopened") || 0); } catch { /* private window: say so straight away */ }
  if (tries < 3) {
    if (window.codettaReopening) return; // several went at once: once is enough
    window.codettaReopening = true;
    sessionStorage.setItem("codetta-reopened", String(tries + 1));
    setTimeout(() => location.reload(), [400, 1200, 3000][tries]);
    return;
  }
  if (document.querySelector(".quit-note")) return;
  const say = (tag, text) => { const x = document.createElement(tag); x.textContent = text; return x; };
  const note = say("div", ""), again = say("button", "Try again");
  note.className = "quit-note";
  note.setAttribute("role", "alert");
  again.className = "btn primary";
  again.addEventListener("click", () => { try { sessionStorage.removeItem("codetta-reopened"); } catch { /* fine */ } location.reload(); });
  note.append(say("h1", "Codetta isn't answering"), say("p", "Can't reach the Codetta server. Check your connection and try again."), again);
  document.body.append(note);
}, true);
