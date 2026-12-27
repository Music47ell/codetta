// In the iPhone app, songs play through the phone's own player: no gap between songs, and it plays on with
// the screen locked. The app gives the page ``window.codettaNative`` (in a browser there's none, and nothing
// here is used). NativeAudio looks like an <audio> to player.js, so the rest of the player doesn't know.
// Part of Codetta's page; app.js is the entry point (see the note at its top).
//
// What's different from an <audio>: the phone has to know the next songs before this one ends. It's sent
// the songs around the one playing (hooks.around), moves through them by itself, and says when it has;
// the page follows (hooks.moved). A locked phone may put the page to sleep: it catches up when it wakes.
//
// Version 1 of the app can only be given a whole new queue, which would interrupt the song. There, a change
// to Up next is put right as the next song starts. Version 2 takes the next songs by themselves (setNext).

const bridge = window.codettaNative || null;
export const inIphoneApp = !!bridge;

/** Files the phone's own player reads. The others (Ogg, Opus…) play in an ordinary <audio> here too. */
const FORMATS = /\.(flac|mp3|m4a|m4b|aac|alac|wav|aif|aiff|aifc|caf)$/i;
export const phonePlays = (path) => FORMATS.test(path || "");

const EVENTS = ["play", "pause", "ended", "emptied", "timeupdate", "seeked", "loadedmetadata", "playing", "error", "progress"];
const now = () => performance.now();
const pathOf = (src) => new URL(src, location.href).searchParams.get("path") || "";

/** What the app is playing now, or null (nothing, an app too old to say, or no answer). */
export function phoneStatus() {
  if (!bridge?.status) return Promise.resolve(null);
  return new Promise((done) => {
    const off = bridge.on("status", (s) => { off(); done(s?.path ? s : null); });
    setTimeout(() => { off(); done(null); }, 1500);
    bridge.status();
  });
}

export class NativeAudio extends EventTarget {
  /** ``hooks``: around() -> {list: [{qi, path}], at}, describe(qi) -> what the lock screen shows,
   *  duration(path), moved(qi, {natural}), heard(paths). */
  constructor(hooks) {
    super();
    this.hooks = hooks;
    this.dataset = {};
    this.preload = "none";
    this.playbackRate = 1;
    this.volume = 1; // the phone's own buttons set the volume, as in a browser on an iPhone
    this.web = new Audio(); // for the files the phone's player can't read
    this.native = true; // which of the two has the song
    this.address = "";
    this.sent = []; this.cur = -1; // the songs the phone has, and which one it's on
    this.loaded = false; // the phone has the song in ``address``
    this.live = false; // what the phone has is what we sent, and it's moving through it
    this.stopped = true; this.over = false; this.waiting = false; this.sounding = false; this.fault = null;
    this.pos = 0; this.at = now(); this.length = 0; // where the song was when the phone last said, and when that was
    this.starting = this.stopping = this.sought = -Infinity; // when each was last asked for
    this.strikes = 0; this.pausing = 0;
    for (const ev of EVENTS) this.web.addEventListener(ev, () => { if (!this.native) this.say(ev); });
    bridge.on("track", (d) => this.onTrack(d));
    bridge.on("state", (d) => this.onState(d));
    bridge.on("position", (d) => this.onPosition(d));
    bridge.on("ended", (d) => this.onEnded(d));
    bridge.on("error", (d) => this.onError(d));
    // The phone says where it is once a second: in between, the time line and the lyrics keep moving.
    setInterval(() => { if (this.native && this.loaded && this.sounding && !this.stopped && !document.hidden) this.say("timeupdate"); }, 250);
  }

  say(type) { this.dispatchEvent(new Event(type)); }

  // ---- The parts of an <audio> that player.js uses

  get src() { return this.address; }
  set src(v) {
    const [url, place] = String(v).split("#t=");
    this.address = v;
    this.native = phonePlays(pathOf(url));
    this.fault = null; this.over = false; this.stopped = true; this.sounding = false; this.loaded = false;
    clearTimeout(this.pausing);
    if (!this.native) {
      this.live = false;
      bridge.pause();
      this.web.preload = this.preload;
      this.web.src = v;
      return;
    }
    this.quietWeb();
    this.pos = Number(place) || 0; this.at = now(); this.length = 0;
    queueMicrotask(() => { if (this.native && this.address === v) this.say("loadedmetadata"); });
  }

  quietWeb() {
    if (!this.web.getAttribute("src")) return;
    this.web.pause(); this.web.removeAttribute("src"); this.web.load();
  }

  getAttribute(name) { return name === "src" ? this.address || null : null; }
  removeAttribute(name) {
    if (name !== "src") return;
    this.address = "";
    this.quietWeb();
    if (this.live) (bridge.stop || bridge.pause)();
    this.loaded = this.live = false; this.stopped = true; this.sounding = false; this.sent = []; this.cur = -1; this.pos = 0;
    clearTimeout(this.pausing);
  }
  load() { if (!this.native) this.web.load(); }

  get paused() { return this.native ? this.stopped : this.web.paused; }
  get ended() { return this.native ? this.over : this.web.ended; }
  get error() { return this.native ? this.fault : this.web.error; }
  get readyState() { return this.native ? 4 : this.web.readyState; }
  get duration() { return this.native ? this.length || this.hooks.duration(pathOf(this.address.split("#")[0])) || NaN : this.web.duration; }
  get currentTime() {
    if (!this.native) return this.web.currentTime;
    if (this.stopped || !this.sounding) return this.pos;
    // Never far ahead of what the phone said: a song that has stalled must look like it.
    const t = this.pos + Math.min(1.5, (now() - this.at) / 1000);
    return this.duration ? Math.min(t, this.duration) : t;
  }
  set currentTime(v) {
    if (!this.native) { this.web.currentTime = v; return; }
    this.pos = Math.max(0, v); this.at = now(); this.over = false;
    if (this.loaded) { this.sought = now(); bridge.seek(this.pos); }
    queueMicrotask(() => { this.say("seeked"); this.say("timeupdate"); });
  }

  play() {
    if (!this.native) return this.web.play();
    if (!this.address) return Promise.reject(new DOMException("Nothing to play", "NotSupportedError"));
    this.fault = null; this.over = false;
    clearTimeout(this.pausing);
    this.starting = now(); this.stopping = -Infinity;
    if (this.loaded) bridge.play(); else this.send();
    if (this.stopped) { this.stopped = false; this.at = now(); queueMicrotask(() => this.say("play")); }
    return Promise.resolve();
  }

  pause() {
    if (!this.native) { this.web.pause(); return; }
    clearTimeout(this.pausing);
    if (this.stopped) return;
    this.pos = this.currentTime;
    this.stopped = true; this.sounding = false; this.stopping = now();
    if (this.loaded) bridge.pause();
    queueMicrotask(() => this.say("pause"));
  }

  /** The sleep timer's fade (an app too old for it just stops at the end). */
  fade(k) { if (this.native) bridge.setVolume?.(k); }

  // ---- Giving the phone its songs

  send() {
    const { list, at } = this.hooks.around();
    const next = this.sent[this.cur + 1];
    this.loaded = true; this.strikes = 0;
    if (this.live && next && this.pos < 1 && next.path === list[at].path) { // it's loaded and waiting: no wait at all
      this.cur += 1;
      next.qi = list[at].qi;
      bridge.next();
      bridge.play();
      this.sync();
      return;
    }
    this.sent = list; this.cur = at; this.live = true;
    bridge.setQueue(list.map((x) => this.hooks.describe(x.qi)), at, this.pos, true);
  }

  /** What comes next has changed (or there's more of it): tell the phone, without touching the song playing. */
  sync() {
    if (!this.native || !this.loaded || !this.live) return;
    const { list, at } = this.hooks.around();
    const after = list.slice(at + 1), have = this.sent.slice(this.cur + 1);
    const same = have.every((x, k) => x.path === after[k]?.path);
    if (same && (have.length === after.length || have.length >= 50)) { have.forEach((x, k) => { x.qi = after[k].qi; }); return; }
    if (!bridge.setNext) return; // put right when the next song starts (hooks.moved)
    this.sent = [...this.sent.slice(0, this.cur + 1), ...after];
    bridge.setNext(after.map((x) => this.hooks.describe(x.qi)), this.cur);
  }

  /** The page was loaded again while the phone kept playing: carry on from there. ``qiOf``: a song's place in the queue. */
  adopt(status, qiOf) {
    this.sent = status.paths.map((path) => ({ path, qi: qiOf(path) }));
    this.cur = status.index; this.loaded = this.live = true;
    this.pos = status.position; this.at = now(); this.length = status.duration || 0;
    this.stopped = !status.playing; this.sounding = status.playing;
    bridge.adopted?.(); // its plays are the page's to count now
    if (status.playing) this.say("play");
    this.sync();
  }

  // ---- What the phone says

  mine() { return this.native && this.loaded && this.live; }

  onTrack({ index, path }) {
    if (!this.native || !this.loaded) return;
    if (this.sent[index]?.path !== path) return; // about a queue it no longer has
    this.strikes = 0;
    if (index !== this.cur) this.advance(index);
  }

  /** The phone is on another song: by itself, or from the lock screen's buttons. */
  advance(i) {
    const from = this.cur, spot = this.currentTime;
    let away = (now() - this.at) / 1000; // since it last said anything: long, if the page was asleep
    const natural = i > from && (spot + away >= (this.duration || Infinity) - 4);
    const heard = [];
    for (let k = from; k < i; k++) { // which songs went by meanwhile, played and not skipped
      const long = (k === from && this.length) || this.hooks.duration(this.sent[k].path) || Infinity;
      const left = Math.max(0, long - (k === from ? this.pos : 0));
      if (away < Math.max(left - 4, left / 2)) break;
      heard.push(this.sent[k].path);
      away -= left;
    }
    if (heard.length) this.hooks.heard(heard);
    const song = this.sent[i];
    this.cur = i;
    this.pos = 0; this.at = now(); this.length = 0; this.over = false; this.strikes = 0;
    this.dataset.path = song.path;
    this.address = `/api/stream?path=${encodeURIComponent(song.path)}`;
    this.hooks.moved(song.qi, { natural, step: i - from });
    this.sync();
  }

  onState({ playing, waiting }) {
    if (!this.mine() || this.over) return;
    clearTimeout(this.pausing);
    if (playing) {
      if (this.stopped) {
        if (now() - this.stopping < 800) return; // said before our pause reached it
        this.stopped = false; this.at = now();
        this.say("play");
      }
      if (waiting) { if (this.sounding) { this.pos = this.currentTime; this.sounding = false; } } else this.sounds();
      return;
    }
    if (this.stopped) return;
    // Paused on the lock screen, or by a call. (Changing songs also looks like a pause for a moment.)
    this.pausing = setTimeout(() => {
      if (this.stopped || !this.mine()) return;
      this.pos = this.currentTime;
      this.stopped = true; this.sounding = false;
      this.say("pause");
    }, now() - this.starting < 1500 ? 1500 : 250);
  }

  sounds() {
    if (this.sounding) return;
    this.sounding = true; this.at = now();
    this.say("playing");
  }

  onPosition({ index, position, duration }) {
    if (!this.mine()) return;
    if (index !== this.cur) { // it moved on and we missed it (or this is late: once doesn't count)
      this.strikes += 1;
      if (this.strikes < 3 || !this.sent[index]) return;
      this.advance(index);
      if (!this.mine() || index !== this.cur) return;
    }
    this.strikes = 0;
    if (now() - this.sought < 1500 && Math.abs(position - this.pos) > 3) return; // from before the seek
    if (this.stopped) {
      if (now() - this.stopping < 1500) return;
      this.stopped = false;
      this.say("play");
    }
    this.pos = position; this.at = now();
    if (duration > 0) this.length = duration;
    this.sounds();
    this.say("timeupdate");
  }

  onEnded({ index }) {
    if (!this.mine() || !this.sent[index]) return;
    if (index !== this.cur) { this.advance(index); if (!this.mine() || index !== this.cur) return; }
    clearTimeout(this.pausing);
    this.pos = this.duration || this.pos;
    this.over = this.stopped = true; this.sounding = this.loaded = this.live = false;
    this.say("ended");
  }

  onError({ index, message }) {
    if (!this.mine() || index !== this.cur) return; // a song further on: it gets its turn
    this.pos = this.currentTime;
    this.sounding = this.loaded = this.live = false; // it skips ahead by itself: player.js decides that here
    bridge.pause();
    this.fault = { code: 2, message };
    this.say("error");
  }
}
