// The line being sung, on a strip of glass that rises out of the small player's top edge (new design, phones).
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon, reducedMotion } from "./dom.js";

const RISE = "cubic-bezier(0.22, 1, 0.36, 1)";

/** ``{el, show}``. ``show({key, text, secs, elapsed})`` puts a line up (``secs``: how long it's sung,
 *  ``elapsed``: how far into it the song already is, so a reopened strip picks up its glide in time),
 *  ``show(null)`` lets the strip sink back behind the player. The same ``key`` again changes nothing. */
export function pillLyric(onOpen) {
  const box = h("span", { class: "np-sing-box" });
  const el = h("button", { class: "np-sing", type: "button", "aria-label": "Open the lyrics", inert: true, onclick: onOpen },
    h("span", { class: "np-sing-note", "aria-hidden": "true" }, icon("note")), box);
  let shown = null;

  function show(line) {
    if ((line?.key ?? null) === shown) return;
    const first = shown === null;
    shown = line?.key ?? null;
    el.inert = !line;
    el.closest(".now-playing")?.classList.toggle("np-sings", !!line);
    document.documentElement.classList.toggle("st-lyric", !!line);
    if (!line) return; // the words stay on it while it sinks
    const old = [...box.children], next = h("span", { class: "np-sing-line", dir: "auto", translate: "no" }, line.text || "• • •");
    next.classList.toggle("np-sing-rest", !line.text);
    box.append(next);
    const still = reducedMotion();
    for (const was of old) {
      if (still || first) { was.remove(); continue; }
      was.animate([{ opacity: 1, translate: "0 0" }, { opacity: 0, translate: "0 -70%" }], { duration: 220, easing: "ease-in", fill: "forwards" });
      setTimeout(() => was.remove(), 220);
    }
    if (still) return;
    if (!first) next.animate([{ opacity: 0, translate: "0 80%" }, { opacity: 1, translate: "0 0" }], { duration: 420, easing: RISE });
    // Longer than the strip: it glides to its end while it's sung, so you can read all of it.
    const over = next.scrollWidth - box.clientWidth;
    if (over > 2) {
      next.classList.add("np-sing-long");
      const time = Math.max(1.2, Math.min(line.secs || 4, 12) - 0.6) * 1000, way = getComputedStyle(next).direction === "rtl" ? 1 : -1;
      const anim = next.animate([{ transform: "none" }, { transform: "none", offset: 0.18 }, { transform: `translateX(${way * over}px)`, offset: 0.88 }, { transform: `translateX(${way * over}px)` }],
        { duration: time, fill: "forwards" });
      if (line.elapsed > 0) anim.currentTime = Math.min(time, line.elapsed * 1000);
    }
  }
  return { el, show };
}
