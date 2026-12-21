// What the CD ripper's log says about an album (core/riplog.py): a chip beside the genre, and its story
// when tapped. "Verified rip" only when every track matches other people's copies (AccurateRip).

import { ask, h, icon } from "./dom.js";
import { t as tr } from "./i18n.js";
import { plural } from "./state.js";

const ORDER = ["errors", "unknown", "unverified", "accurate"]; // the worst one speaks for the album

function worst(logs) {
  return logs.map((l) => l.verdict).sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b))[0];
}

const LABEL = { accurate: "Verified rip", unverified: "Clean rip", errors: "Rip errors", unknown: "Rip log" };
const TIP = {
  accurate: "Every track matches other people's copies of this CD (AccurateRip)",
  unverified: "Read without errors; not every track could be checked against AccurateRip",
  errors: "The ripper reported problems with some tracks",
  unknown: "A rip log Codetta couldn't fully read",
};

function story(lg) {
  const n = lg.tracks;
  const what = {
    accurate: lg.confidence
      ? tr("All {n} tracks match other people's copies of this CD in AccurateRip (confidence {c} or more).", { n, c: lg.confidence })
      : tr("All {n} tracks match other people's copies of this CD in AccurateRip.", { n }),
    unverified: lg.accurate
      ? tr("Read without errors. {good} of {n} tracks are in AccurateRip and match; the rest aren't in its database, so they can't be checked.", { good: lg.accurate, n })
      : "Read without errors. None of the tracks are in AccurateRip's database, so they can't be checked against other people's copies.",
    errors: lg.bad_tracks.length ? tr("The ripper reported problems with {tracks}:", { tracks: plural(lg.bad_tracks.length, "track") }) : "The ripper reported errors.",
    unknown: "Codetta couldn't read the results (the log may be in another language).",
  }[lg.verdict];
  const problems = Object.entries(lg.problems || {});
  const mismatched = lg.bad_tracks.filter((n2) => !(String(n2) in (lg.problems || {})));
  return h("div", { class: "rip-log" },
    h("p", { class: "rip-log-head" }, h("b", { translate: "no" }, lg.ripper), h("span", { class: "rip-log-file", translate: "no" }, lg.log)),
    h("p", {}, what),
    problems.length || mismatched.length ? h("ul", { class: "rip-log-problems" },
      problems.map(([n2, list]) => h("li", {}, h("b", {}, tr("Track {n}", { n: n2 })), " ", list.join("; "))),
      mismatched.map((n2) => h("li", {}, h("b", {}, tr("Track {n}", { n: n2 })), " ", "doesn't match AccurateRip"))) : null,
    lg.disc_id ? h("p", { class: "rip-log-disc" }, "Disc ID ", h("code", { translate: "no" }, lg.disc_id), " · ",
      h("a", { href: `https://musicbrainz.org/cdtoc/${encodeURIComponent(lg.disc_id)}`, target: "_blank", rel: "noopener" }, "This CD on MusicBrainz")) : null);
}

/** The chip for an album folder with rip logs, or null. */
export function ripChip(logs) {
  if (!logs?.length) return null;
  const v = worst(logs);
  return h("button", { class: `spot-chip rip-chip rip-${v}`, type: "button", title: TIP[v],
    onclick: () => ask({ title: LABEL[v], details: h("div", { class: "rip-logs" }, logs.map(story)), confirmLabel: "Done", cancelLabel: null }) },
  icon(v === "accurate" ? "check" : v === "errors" ? "alert" : "disc"), LABEL[v]);
}
