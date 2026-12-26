// Timed lyrics: reading LRC (with word timings when it has them) and working out which word is being sung.

const STAMP = /\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]/g;
const WORD_STAMP = /<(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?>/g;
const seconds = (m) => Number(m[1]) * 60 + Number(m[2]) + (m[3] ? Number(`0.${m[3]}`) : 0);
// Scripts written without spaces: each character is sung by itself.
const NO_SPACES = /[぀-ヿ㐀-鿿가-힯฀-๿]/;

/** The words of a line that times each one: "<00:12.00>Hel<00:12.40>lo <00:13.00>" -> [{t, text}] and when the line ends. */
function timedWords(body, lineStart, offset) {
  const words = [];
  let last = 0, at = lineStart, end = null;
  const push = (text, t) => { if (text) words.push({ t, text }); };
  for (const m of body.matchAll(WORD_STAMP)) {
    push(body.slice(last, m.index), at);
    at = Math.max(0, seconds(m) - offset);
    last = m.index + m[0].length;
  }
  const rest = body.slice(last);
  if (rest.trim()) push(rest, at); else end = at; // a stamp after the last word says when the line ends
  // Spaces belong to the word before them, so a word never starts with one.
  const out = [];
  for (const w of words) {
    if (!w.text.trim() && out.length) out[out.length - 1].text += w.text;
    else if (w.text.trim()) out.push({ t: w.t, text: w.text.replace(/^\s+/, "") });
  }
  return { words: out, end };
}

/** A line with no word timings, cut into the pieces a singer would sing one after another. */
function pieces(text) {
  if (NO_SPACES.test(text)) return [...text].reduce((out, ch) => {
    if (/\s/.test(ch) && out.length) out[out.length - 1] += ch; else out.push(ch);
    return out;
  }, []);
  return text.match(/\S+\s*/g) || [];
}

/** How long a piece takes to sing, roughly: longer words take longer. */
const weight = (piece) => 0.22 + 0.06 * Math.min(12, piece.trim().length);

/** "[01:23.45] line" (several stamps per line allowed; [offset:+250] honoured) -> sorted
 *  [{t, end, text, words: [{t, end, text}], exact}]. ``exact``: the lyrics time each word themselves
 *  (enhanced LRC); otherwise the words are spread over the line, which is close but not exact. */
export function parseLrc(text) {
  let offset = 0;
  const lines = [];
  for (const raw of text.split(/\r?\n/)) {
    const off = /^\[offset:\s*([+-]?\d+)\]/i.exec(raw);
    if (off) { offset = Number(off[1]) / 1000; continue; }
    const stamps = [...raw.matchAll(STAMP)];
    if (!stamps.length) continue;
    const body = raw.replace(/\[[^\]]*\]/g, "").trim();
    const exact = stamps.length === 1 && WORD_STAMP.test(body);
    WORD_STAMP.lastIndex = 0;
    const plain = body.replace(WORD_STAMP, "").replace(/\s+/g, " ").trim();
    for (const m of stamps) {
      const t = Math.max(0, seconds(m) - offset);
      const timed = exact ? timedWords(body, t, offset) : null;
      lines.push({ t, text: plain, exact: !!timed?.words.length, words: timed?.words || [], end: timed?.end ?? null });
    }
  }
  lines.sort((a, b) => a.t - b.t);
  lines.forEach((line, i) => {
    const next = lines[i + 1]?.t ?? Infinity;
    if (line.exact) {
      const last = line.words[line.words.length - 1];
      const end = line.end != null && line.end > last.t ? line.end : Math.min(next, last.t + weight(last.text) * 2);
      line.words.forEach((w, k) => { w.end = line.words[k + 1]?.t ?? end; });
      line.end = end;
      return;
    }
    // No word timings: spread the words over the line. A long gap before the next line is the
    // band playing, not the singer holding the last word, so the line is given a natural length.
    const parts = pieces(line.text);
    const natural = parts.reduce((sum, p) => sum + weight(p), 0);
    const length = Math.min(Math.max(0.2, next - line.t - 0.05), natural * 1.4);
    let at = line.t;
    line.words = parts.map((p) => {
      const w = { t: at, text: p };
      at += length * (weight(p) / (natural || 1));
      w.end = at;
      return w;
    });
    line.end = line.t + length;
  });
  return lines;
}

/** The line being sung at ``t`` (-1 before the first). */
export function lineAt(lines, t) {
  let lo = 0, hi = lines.length - 1, idx = -1;
  while (lo <= hi) { const mid = (lo + hi) >> 1; if (lines[mid].t <= t) { idx = mid; lo = mid + 1; } else hi = mid - 1; }
  return idx;
}

/** Where the singing is within a line: {word: index of the word being sung (words.length once
 *  they're all sung), part: how much of that word, 0 to 1}. */
export function wordAt(line, t) {
  const ws = line.words;
  for (let i = 0; i < ws.length; i++) {
    if (t < ws[i].t) return { word: i, part: 0 };
    if (t < ws[i].end) return { word: i, part: (t - ws[i].t) / Math.max(0.05, ws[i].end - ws[i].t) };
  }
  return { word: ws.length, part: 0 };
}

// ---- What happens to lyrics found online (Settings → Listening → Lyrics) -----------------------------

/** When the player finds lyrics on LRCLIB for a song without its own: ask (a note over the lyrics),
 *  save them (only when it's surely this recording; anything less certain still asks), or just show them. */
export const LYRICS_FOUND = [["ask", "Ask"], ["auto", "Save them"], ["show", "Just show them"]];
/** Where saved lyrics go: inside the song, a file beside it (.lrc, which Navidrome and most players
 *  read, or .txt), or the song and a .lrc. */
export const LYRICS_SAVE = [["tag", "In the song"], ["lrc", ".lrc file"], ["txt", ".txt file"], ["both", "Song + .lrc"]];
const FOUND_KEY = "codetta-lyrics-found", SAVE_KEY = "codetta-lyrics-save";
const pref = (key, options, fallback) => {
  try { const v = localStorage.getItem(key); return options.some(([id]) => id === v) ? v : fallback; } catch { return fallback; }
};
const setPref = (key, value, fallback) => {
  try { value === fallback ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* private mode */ }
};
export const lyricsFound = () => pref(FOUND_KEY, LYRICS_FOUND, "ask");
export const setLyricsFound = (v) => setPref(FOUND_KEY, v, "ask");
export const lyricsSave = () => pref(SAVE_KEY, LYRICS_SAVE, "tag");
export const setLyricsSave = (v) => setPref(SAVE_KEY, v, "tag");

// ---- Words from elsewhere, and timing them by hand (taptime.js) ---------------------------------------

/** Where to find a song's words on Genius: a search there, opened by you. Nothing is fetched from it. */
export const geniusUrl = (artist, title) =>
  `https://genius.com/search?q=${encodeURIComponent([artist, (title || "").replace(/\s*[([](?:feat|ft|with)\b[^)\]]*[)\]]/gi, "")].filter(Boolean).join(" "))}`;

const PASTED = [/^\d+\s+contributors?\b.*$/i, /^you might also like$/i, /^see .+ live$/i, /^get tickets as low as\b.*$/i, /^\[[^\]\d][^\]]*\]$/];

/** Pasted lyrics as the lines that are sung: no "[Chorus]" labels, nothing the website added, no empty lines. */
export const sungLines = (text) => text.split(/\r?\n/).map((l) => l.replace(/\u200b/g, "").trim().replace(/(?<=\S)\d*Embed$/, "").trim())
  .filter((l) => l && !PASTED.some((p) => p.test(l)));

/** Timed lyrics, as rows to change: {head: ["[ar:…]"], rows: [{t, was, text, raw}]}. ``raw`` keeps the times of each word. */
export function readTimed(text) {
  let offset = 0;
  const head = [], rows = [];
  for (const line of text.split(/\r?\n/)) {
    const off = /^\[offset:\s*([+-]?\d+)\]/i.exec(line);
    if (off) { offset = Number(off[1]) / 1000; continue; }
    const stamps = [...line.matchAll(STAMP)];
    if (!stamps.length) { if (/^\[[a-z#]+:.*\]\s*$/i.test(line)) head.push(line.trim()); continue; }
    const raw = line.replace(/\[[^\]]*\]/g, "").trim(), plain = raw.replace(WORD_STAMP, "").replace(/\s+/g, " ").trim();
    for (const m of stamps) { const t = seconds(m); rows.push({ t: Math.max(0, t - offset), was: t, text: plain, raw: stamps.length === 1 && raw !== plain ? raw : "" }); }
  }
  return { head, rows: rows.sort((a, b) => a.t - b.t) };
}

const stamp = (t) => { const c = Math.max(0, Math.round(t * 100)); return `${String(Math.floor(c / 6000)).padStart(2, "0")}:${String(Math.floor(c / 100) % 60).padStart(2, "0")}.${String(c % 100).padStart(2, "0")}`; };

/** The rows as LRC. A line that was moved takes the times of its words along. */
export const writeTimed = ({ head = [], rows }) => [...head, ...rows.map((r) => `[${stamp(r.t)}]${r.raw
  ? r.raw.replace(WORD_STAMP, (m) => `<${stamp(seconds([...m.matchAll(/(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?/g)][0]) + r.t - r.was)}>`) : r.text}`)].join("\n");
