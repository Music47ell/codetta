// Test audio: play songs through ffmpeg now (a song, an album or a selection), or test the whole
// library again in the background. Part of Codetta's page; app.js is the entry point (see its note).

import { api } from "./api.js";
import { t as tr } from "./i18n.js";
import { plural, toast } from "./state.js";

/** A plain sentence for one damaged result, as the server sends it. */
export function damageWords(item) {
  const problem = item.problem || item.kind;
  const detail = item.detail || "";
  if (problem === "ends") return tr("ends early, at {at}", { at: detail });
  if (problem === "checksum") return tr("the sound doesn't match the file's checksum");
  return detail ? tr("a damaged spot ({detail})", { detail }) : tr("a damaged spot");
}

/** ``target``: {paths} or {folder, recursive} or {all: true}. */
export async function testAudio(target) {
  try {
    const res = await api("POST", "/api/damage/test", target);
    if (res.background) {
      toast(tr("Testing {songs} in the background. Library health will list anything it finds.", { songs: plural(res.total, "song") }));
      return res;
    }
    if (!res.damaged?.length) {
      toast(res.tested === 1 ? tr("That song sounds whole.") : tr("All {songs} sound whole.", { songs: plural(res.tested, "song") }), "success");
      return res;
    }
    const first = res.damaged[0];
    const name = first.path.split("/").pop();
    if (res.damaged.length === 1) {
      toast(tr("“{name}”: {what}.", { name, what: damageWords(first) }), "error");
    } else {
      toast(tr("{songs} have damaged audio. Library health lists them.", { songs: plural(res.damaged.length, "song") }), "error");
    }
    window.dispatchEvent(new Event("codetta-health-changed"));
    return res;
  } catch (err) {
    toast(err.message, "error");
    return null;
  }
}
