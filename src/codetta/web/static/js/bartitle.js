// Large titles that shrink into the bar, the way iPhone apps do it: on a phone, once a page's big title
// has scrolled away under the top bar, its name fades in small beside the mark, so you always know where
// you are in a long list. A tap on it goes back to the top.
//
// It sits in space the bar's first row already has, so the bar never changes height and the page never
// jumps while you scroll. Watched with an IntersectionObserver: nothing runs on each scroll event.
// Wider screens hide it (app.css): they show the whole trail.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, reducedMotion } from "./dom.js";
import { els } from "./state.js";

let title = null; // the page's big title being watched

/** The title's words, without what sits inside it (a heart button). The greeting on Home is just "Home". */
function nameOf(h1) {
  if (h1.closest(".yours-hello, .look-hero")) return { text: "Home", dir: null, translate: null };
  const copy = h1.cloneNode(true);
  for (const extra of copy.querySelectorAll("button, svg, .visually-hidden")) extra.remove();
  return { text: copy.textContent.trim(), dir: h1.getAttribute("dir"), translate: h1.getAttribute("translate") };
}

function put(btn, attr, value) {
  if (value === null) btn.removeAttribute(attr);
  else btn.setAttribute(attr, value);
}

export function setupBarTitle() {
  const btn = $("#bar-title");
  if (!btn || !("IntersectionObserver" in window)) return;
  const show = (on) => btn.classList.toggle("shown", on);

  const answer = (entries) => {
    const e = entries.at(-1);
    if (e.target !== title) return;
    const gone = !e.isIntersecting && e.boundingClientRect.height > 0 && e.boundingClientRect.bottom <= (e.rootBounds?.top ?? 0) + 1;
    if (gone) {
      const { text, dir, translate } = nameOf(title);
      if (btn.textContent !== text) btn.textContent = text;
      put(btn, "dir", dir);
      put(btn, "translate", translate);
      show(!!text);
    } else show(false);
  };
  // In the iPhone app the bar floats over the picture: the title has gone once it's behind the bar.
  let seen = null;
  const under = () => (document.documentElement.matches(".look-home, .look-album") ? Math.round(document.querySelector(".topbar").offsetHeight) : 0);

  const watch = () => {
    const now = els.folderHead.querySelector("h1");
    if (now === title) return;
    seen?.disconnect();
    title = now;
    if (title) { seen = new IntersectionObserver(answer, { root: els.browser, rootMargin: `-${under()}px 0px 0px 0px` }); seen.observe(title); } // answers at once, so a page drawn again further down keeps its title
    else show(false);
  };
  new MutationObserver(watch).observe(els.folderHead, { childList: true, subtree: true });
  watch();

  btn.addEventListener("click", () => els.browser.scrollTo({ top: 0, behavior: reducedMotion() ? "auto" : "smooth" }));
}
