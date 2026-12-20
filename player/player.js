"use strict";
// The player for one song. The page address picks the song with ?song=<id>;
// without it, the first song listed in songs/index.json plays.
(async () => {
const params = new URLSearchParams(location.search);
// A single-file build carries its song in window.PIANIST_SONG and lists no others.
const LISTING = window.PIANIST_SONG ? [] : await (await fetch("songs/index.json")).json();
const SONG_ID = params.get("song") || (LISTING[0] && LISTING[0].id);
const song = window.PIANIST_SONG || await (await fetch(`songs/${SONG_ID}/song.json`)).json();
// A song is named as "Artist – Track" everywhere it is shown.
const songName = s => [s.artist, s.title].filter(Boolean).join(" – ");
document.title = `${songName(song)} · Pianist`;
const DATA = song;
const NOTES = DATA.notes.map(([s, e, p, v, h, f]) => ({ s, e, p, v, h, f }));
// Where each hand sits: the keys it covers and the finger on each, per stretch of bars.
const POSITIONS = DATA.positions.map(x => ({ h: x.h, t0: x.t0, t1: x.t1,
  keys: Object.entries(x.keys).map(([p, f]) => [+p, f]).sort((a, b) => a[0] - b[0]) }));
const PPS = 160; // pixels per second of music: an eighth note is about 37 px tall
// One color per finger, the same on both hands, as in Simply Piano.
const FINGER_COLORS = { 1: "#5cb531", 2: "#f0a020", 3: "#9b2ed6", 4: "#1aa7e8", 5: "#e5483d" };
const PEDAL = DATA.pedal;
const DUR = DATA.duration;
const BARS = DATA.bars, BEATS = DATA.beats;
function barBeat(t) {
  let i = BARS.length - 1; while (i > 0 && BARS[i] > t + 1e-3) i--;
  if (t < BARS[0]) return "";
  let beat = 0; for (const b of BEATS) if (b >= BARS[i] - 1e-3 && b <= t + 1e-3) beat++;
  return "Bar " + (i + 1) + " · beat " + Math.max(1, Math.min(4, beat));
}
// Black keys are spelled as flats in a key whose signature has flats.
const NAMES = DATA.flats ? ["C","D♭","D","E♭","E","F","G♭","G","A♭","A","B♭","B"]
                         : ["C","C♯","D","D♯","E","F","F♯","G","G♯","A","A♯","B"];
const isBlack = p => [1,3,6,8,10].includes(p % 12);
// The keyboard spans G2..E6, widened to a white key past the song's lowest and
// highest notes. With chord labels, layout() widens it further down, as far as
// A0, until the keys below the lowest note are as wide as the labels.
const pitches = DATA.notes.map(n => n[2]), LOWEST = Math.min(...pitches);
let LOW = Math.min(43, LOWEST - 1), HIGH = Math.max(88, Math.max(...pitches) + 1);
while (isBlack(LOW)) LOW--;
while (isBlack(HIGH)) HIGH++;
const FIRST_LOW = LOW;
const nameOf = p => NAMES[p % 12] + (Math.floor(p / 12) - 1);

const $ = id => document.getElementById(id);
$("title").textContent = songName(song);
$("subtitle").textContent = [song.key, song.subtitle].filter(Boolean).join(" · ");

// ---------- song picker: the title opens the site's songs; picking one loads its address ----------
if (LISTING.length > 1) {
  const pick = $("songPick"), list = $("songList");
  pick.disabled = false;
  pick.setAttribute("aria-label", `Song: ${songName(song)}`);
  const byName = (a, b) => a.artist.localeCompare(b.artist) || a.title.localeCompare(b.title);
  for (const s of [...LISTING].sort(byName)) {
    const li = document.createElement("li"), title = document.createElement("span"), artist = document.createElement("span");
    li.id = "song-" + s.id; li.dataset.id = s.id;
    li.setAttribute("role", "option"); li.setAttribute("aria-selected", String(s.id === SONG_ID));
    artist.className = "artist"; artist.textContent = s.artist + " – ";
    title.className = "title"; title.textContent = s.title;
    li.append(artist, title); list.append(li);
  }
  const options = [...list.children];
  let active = 0;
  const mark = i => {
    active = (i + options.length) % options.length;
    options.forEach((o, k) => o.classList.toggle("active", k === active));
    list.setAttribute("aria-activedescendant", options[active].id);
    options[active].scrollIntoView({ block: "nearest" });
  };
  const open = () => {
    list.hidden = false; pick.setAttribute("aria-expanded", "true");
    mark(Math.max(0, options.findIndex(o => o.dataset.id === SONG_ID))); list.focus();
  };
  const close = refocus => { list.hidden = true; pick.setAttribute("aria-expanded", "false"); if (refocus) pick.focus(); };
  const choose = id => {
    if (id === SONG_ID) return close(true);
    // closed first, so Back finds the page as it was
    close(false);
    const url = new URL(location.href); url.searchParams.set("song", id); location.assign(url.href);
  };
  pick.addEventListener("click", () => list.hidden ? open() : close(true));
  pick.addEventListener("keydown", e => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); open(); } });
  list.addEventListener("keydown", e => {
    if (e.key === "ArrowDown") { e.preventDefault(); mark(active + 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); mark(active - 1); }
    else if (e.key === "Home") { e.preventDefault(); mark(0); }
    else if (e.key === "End") { e.preventDefault(); mark(options.length - 1); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(options[active].dataset.id); }
    else if (e.key === "Escape") close(true);
    else if (e.key === "Tab") close(false);
  });
  list.addEventListener("click", e => { const o = e.target.closest("li"); if (o) choose(o.dataset.id); });
  list.addEventListener("pointermove", e => { const o = e.target.closest("li"); if (o) mark(options.indexOf(o)); });
  document.addEventListener("pointerdown", e => { if (!list.hidden && !e.target.closest(".song")) close(false); });
}
const canvas = $("roll"), ctx2d = canvas.getContext("2d");

// ---------- chords: each a roman numeral and a chord symbol, from its time until the next ----------
const HARMONY = (DATA.chords || []).map(([t, numeral, name, beat]) => ({ t, numeral, name, beat }));
const harmonyAt = t => HARMONY.findLast(h => h.t <= t + 1e-3) || null;
// A chord's label as two columns of text runs: the roman numeral in a serif, as
// analysis prints it, then the chord symbol, as a lead sheet prints it. Each run
// gives its size and its raise as a share of the label's size.
function chordRuns(h) {
  const [, acc, roman, seventh, degree] = h.numeral.match(/^([♭♯]?)([ivIV]+)(7?)(?:\/([♭♯]?[1-7]))?$/);
  const [, root, rootAcc, minor, sym7, bass, bassAcc] = h.name.match(/^([A-G])([♭♯]?)(m?)(7?)(?:\/([A-G])([♭♯]?))?$/);
  const serif = (text, size, raise = 0, muted = false) => ({ text, size, raise, muted, serif: true });
  const sans = (text, size, raise = 0, muted = false) => ({ text, size, raise, muted, serif: false });
  const keep = runs => runs.filter(r => r && r.text);
  return [
    keep([acc && serif(acc, 0.8, 0.35), serif(roman, 1.25), seventh && serif(seventh, 0.7, 0.5),
      degree && serif("/" + degree, 0.85, 0, true)]),
    keep([sans(root, 1), rootAcc && sans(rootAcc, 0.7, 0.35), minor && sans("m", 0.85), sym7 && sans(sym7, 0.6, 0.45),
      bass && sans("/" + bass, 0.75, -0.12, true), bassAcc && sans(bassAcc, 0.55, 0.1, true)]),
  ];
}
// The labels' size: CHORD_SIZE, unless layout() shrinks them to fit below the lowest note; 0 hides them.
const CHORD_SIZE = 24, CHORD_MIN = 10, CHORD_GAP = 8, CHORD_PAD = 5;
let chordSize = CHORD_SIZE;
const runFont = r => `600 ${Math.round(chordSize * r.size)}px ${r.serif ? FONT_SERIF : FONT_BODY}`;
const runsWidth = runs => runs.reduce((w, r) => { ctx2d.font = runFont(r); return w + ctx2d.measureText(r.text).width; }, 0);
// The width of each column: the widest numeral and the widest symbol of the
// song, so every label lines up. Measured again once the fonts have loaded.
let chordColumns = null;
document.fonts.addEventListener("loadingdone", () => { chordColumns = null; layout(); });
function columns() {
  if (!chordColumns) {
    chordColumns = [0, 0];
    for (const h of HARMONY) chordRuns(h).forEach((runs, k) => { chordColumns[k] = Math.max(chordColumns[k], runsWidth(runs)); });
  }
  return chordColumns;
}
// The width the labels take at the left of the roll, over keys the song does not play; 0 without chords.
const chordLane = () => { if (!HARMONY.length) return 0; const [numW, symW] = columns(); return CHORD_PAD * 2 + numW + CHORD_GAP + symW; };
// Draws a chord's label in the lane with its baseline at y: the numeral
// right-aligned against the symbol, so every symbol starts at one x. `now`
// draws it in full color. Its backing reaches down to `bottom`, below the
// baseline when that is lower.
function drawChord(h, y, now, bottom = y + 4) {
  const [numW] = columns(), top = y - chordSize * 1.35, lane = chordLane();
  ctx2d.fillStyle = C.stage; ctx2d.fillRect(0, top - CHORD_PAD / 2, lane, Math.max(y + 4, bottom) - (top - CHORD_PAD / 2));
  ctx2d.textAlign = "left"; ctx2d.textBaseline = "alphabetic";
  const [numeral, symbol] = chordRuns(h);
  let cx = CHORD_PAD + numW - runsWidth(numeral);
  for (const [runs, start] of [[numeral, cx], [symbol, CHORD_PAD + numW + CHORD_GAP]]) {
    cx = start;
    for (const r of runs) {
      ctx2d.font = runFont(r);
      ctx2d.fillStyle = now && !r.muted ? C.fg : C.muted;
      ctx2d.fillText(r.text, cx, y - r.raise * chordSize);
      cx += ctx2d.measureText(r.text).width;
    }
  }
}
const state = { t: 0, playing: false, speed: 1, show: { L: true, R: true }, hear: { L: true, R: true }, color: "finger", loopA: null, loopB: null };

// ---------- practice: wait for the player's keys ----------
// practice.hands holds the hands the player plays on the piano. Their notes are
// grouped into chords by onset; playback stops at each chord until every one of
// its keys has been pressed since the previous chord was cleared.
const practice = { hands: "", chords: [], next: 0, pressed: new Set(), held: new Set(), wrong: new Map(), waiting: false };
function buildChords() {
  const byTime = new Map();
  for (const n of NOTES) if (practice.hands.includes(n.h)) {
    const key = Math.round(n.s * 100);
    if (!byTime.has(key)) byTime.set(key, { t: n.s, pitches: new Set() });
    byTime.get(key).pitches.add(n.p);
  }
  practice.chords = [...byTime.values()].sort((a, b) => a.t - b.t);
  resetPractice();
}
function resetPractice() {
  practice.next = practice.chords.findIndex(c => c.t >= state.t - 1e-3);
  if (practice.next < 0) practice.next = practice.chords.length;
  practice.pressed.clear(); practice.waiting = false;
}
function nextChord() { return practice.hands ? practice.chords[practice.next] : null; }
function chordDone(c) { for (const p of c.pitches) if (!practice.pressed.has(p)) return false; return true; }
function handleNoteOn(p) {
  practice.held.add(p);
  const c = nextChord(); if (!c) return;
  if (c.pitches.has(p)) practice.pressed.add(p);
  else practice.wrong.set(p, performance.now());
}
function handleNoteOff(p) { practice.held.delete(p); }
window.handleNoteOn = handleNoteOn; window.handleNoteOff = handleNoteOff;
function clearChord() {
  const c = nextChord();
  practice.next++; practice.pressed.clear();
  if (practice.waiting) {
    practice.waiting = false;
    clock = { t0: c.t, c0: ac.currentTime }; scheduledUntil = c.t;
  }
}
async function connectMidi() {
  const status = $("midiStatus");
  if (!navigator.requestMIDIAccess) { status.textContent = "This browser has no MIDI support. Use Chrome."; return; }
  try {
    const access = await navigator.requestMIDIAccess();
    const listen = () => {
      const names = [];
      for (const input of access.inputs.values()) {
        names.push(input.name);
        input.onmidimessage = e => {
          const [cmd, note, vel] = e.data, kind = cmd & 0xf0;
          if (kind === 0x90 && vel > 0) handleNoteOn(note);
          else if (kind === 0x80 || (kind === 0x90 && vel === 0)) handleNoteOff(note);
        };
      }
      status.textContent = names.length ? "Listening to " + names.join(", ") : "No piano found. Check the USB cable.";
      practice.connected = names.length > 0;
    };
    access.onstatechange = listen; listen();
  } catch (err) {
    status.textContent = "MIDI access was refused: " + err.message;
  }
}

// ---------- keyboard geometry ----------
let W = 0, H = 0, KB = 0, HANDS = 0, keyX = {}, whiteW = 0;
function layout() {
  const r = canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  W = r.width; H = r.height;
  canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
  ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
  const whitesFrom = low => { let n = 0; for (let p = low; p <= HIGH; p++) if (!isBlack(p)) n++; return n; };
  chordSize = CHORD_SIZE; chordColumns = null;
  const lane = chordLane();
  LOW = FIRST_LOW;
  // where the lowest note's key starts: a black key reaches into the white key below it
  const lowestX = low => (whitesFrom(low) - whitesFrom(LOWEST) - (isBlack(LOWEST) ? 0.31 : 0)) * W / whitesFrom(low);
  while (LOW > 21 && lowestX(LOW) < lane) { LOW--; while (isBlack(LOW)) LOW--; }
  // the labels never cover a key the song plays: past A0 they shrink, and below CHORD_MIN they are hidden
  while (HARMONY.length && chordSize && chordLane() > lowestX(LOW)) {
    chordSize = chordSize > CHORD_MIN ? chordSize - 1 : 0; chordColumns = null;
  }
  const whites = []; for (let p = LOW; p <= HIGH; p++) if (!isBlack(p)) whites.push(p);
  whiteW = W / whites.length;
  KB = Math.min(150, Math.max(90, whiteW * 5.2));
  HANDS = 0;
  keyX = {};
  whites.forEach((p, i) => keyX[p] = { x: i * whiteW, w: whiteW, black: false });
  for (let p = LOW; p <= HIGH; p++) if (isBlack(p)) {
    const left = keyX[p - 1]; const bw = whiteW * 0.62;
    keyX[p] = { x: left.x + whiteW - bw / 2, w: bw, black: true };
  }
}
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
let C = {};
const FONT_SERIF = css("--font-serif"), FONT_BODY = css("--font-body");
function readColors() { setTimeout(drawHandIcon);  for (const k of ["stage","panel","grid","left","right","left-soft","right-soft","key-white","key-black","key-edge","hit","muted","fg","loop","pedal"]) C[k] = css("--" + k); }

// ---------- drawing ----------
function draw() {
  const t = state.t, rollH = H - KB - HANDS, window_ = Math.max(1.5, rollH / PPS), pps = rollH / window_;
  ctx2d.fillStyle = C.stage; ctx2d.fillRect(0, 0, W, H);
  // octave guides at every C and F
  ctx2d.fillStyle = C.grid;
  for (let p = LOW; p <= HIGH; p++) if (p % 12 === 0 || p % 12 === 5) ctx2d.fillRect(keyX[p].x, 0, 1, rollH);
  // With a loop set, the roll shows what will actually play: past the loop end
  // it continues with the loop start, repeated as often as the view needs.
  const loopOn = state.loopA != null && state.loopB != null && state.t < state.loopB;
  const segs = [{ lo: -Infinity, hi: loopOn ? state.loopB : Infinity, shift: 0 }];
  if (loopOn) {
    const len = state.loopB - state.loopA;
    for (let k = 1; state.loopB + (k - 1) * len < t + window_; k++) segs.push({ lo: state.loopA, hi: state.loopB, shift: k * len });
  }
  const inView = d => d >= t - 0.01 && d <= t + window_;
  // beat lines, with a stronger line and number at each bar
  ctx2d.font = "11px " + css("--font-mono"); ctx2d.textBaseline = "bottom";
  for (const g of segs) {
    for (const b of BEATS) {
      if (b < g.lo || b >= g.hi || !inView(b + g.shift)) continue;
      ctx2d.fillStyle = C.grid; ctx2d.fillRect(0, rollH - (b + g.shift - t) * pps, W, 1);
    }
    BARS.forEach((b, i) => {
      if (b < g.lo || b >= g.hi || !inView(b + g.shift)) return;
      const y = rollH - (b + g.shift - t) * pps;
      ctx2d.fillStyle = C.muted; ctx2d.fillRect(0, y, W, 1);
      if (HARMONY.length) { ctx2d.textAlign = "right"; ctx2d.fillText("Bar " + (i + 1), W - 4, y - 2); ctx2d.textAlign = "left"; }
      else ctx2d.fillText("Bar " + (i + 1), 4, y - 2);
    });
  }
  // notes, black keys drawn last so they sit on top; each cut off at its loop end
  for (const pass of [false, true]) for (const g of segs) for (const n of NOTES) {
    if (!state.show[n.h] || n.s < g.lo || n.s >= g.hi) continue;
    const s0 = n.s + g.shift, e0 = Math.min(n.e, g.hi) + g.shift;
    if (e0 < t - 0.05 || s0 > t + window_) continue;
    const k = keyX[n.p]; if (!k || k.black !== pass) continue;
    const y0 = rollH - (s0 - t) * pps, y1 = rollH - (e0 - t) * pps;
    const top = Math.max(y1, -2), bot = Math.min(y0, rollH);
    if (bot <= top) continue;
    const pad = k.black ? 1 : 2, x = k.x + pad, w = k.w - pad * 2;
    const byFinger = state.color === "finger" && n.f;
    ctx2d.fillStyle = byFinger ? FINGER_COLORS[n.f] : (n.h === "L" ? C.left : C.right);
    roundRect(x, top, w, bot - top, Math.min(5, w / 3)); ctx2d.fill();
    // the left hand's notes carry a dark outline so the hands stay apart
    if (byFinger && n.h === "L") { ctx2d.strokeStyle = C.fg; ctx2d.lineWidth = 2.5; ctx2d.stroke(); }
    else { ctx2d.strokeStyle = C.stage; ctx2d.lineWidth = 1; ctx2d.stroke(); }
  }
  ctx2d.textAlign = "left";
  // chords: each coming chord sits on its change line and falls with it; the
  // chord sounding now is pinned to the bottom of the roll until the next one,
  // reaching it, pushes it down under the keyboard
  if (HARMONY.length && chordSize) {
    const lineY = d => rollH - (d - t) * pps, lift = chordSize * 1.35 + CHORD_PAD + 4;
    const coming = [];
    for (const g of segs) {
      const shown = HARMONY.filter(h => h.t >= g.lo && h.t < g.hi);
      const first = g.shift ? harmonyAt(g.lo) : null;
      if (first && first.t < g.lo) shown.unshift({ ...first, t: g.lo });
      // a loop's repeat shows its first chord only if the harmony changes at the wrap
      const before = g.shift ? harmonyAt(state.loopB - 0.01) : null;
      if (before && shown.length && shown[0].t <= g.lo + 1e-3 && shown[0].name === before.name) shown.shift();
      for (const h of shown) {
        const d = h.t + g.shift;
        if (d > t + 1e-3 && inView(d)) coming.push({ h, line: lineY(d), y: lineY(d) - 5 });
      }
    }
    ctx2d.save(); ctx2d.beginPath(); ctx2d.rect(0, 0, W, rollH); ctx2d.clip();
    for (const c of coming) {
      // a change within a bar has no bar line, so it gets a line under its label
      if (c.h.beat > 1) { ctx2d.fillStyle = C.muted; ctx2d.fillRect(0, c.line, chordLane(), 1); }
      drawChord(c.h, c.y, false);
    }
    const now = harmonyAt(t);
    // the backing of the chord sounding now reaches the hit line, so no line shows under it
    if (now) drawChord(now, Math.max(rollH - 14, Math.max(-Infinity, ...coming.map(c => c.y)) + lift), true, rollH - 2);
    ctx2d.restore();
  }
  // hit line
  ctx2d.fillStyle = C.hit; ctx2d.fillRect(0, rollH - 2, W, 2);
  // keyboard
  const active = {};
  for (const n of NOTES) if (state.show[n.h] && n.s <= t && n.e > t) active[n.p] = n;
  const posKeys = positionKeys(t);
  const litColor = n => state.color === "finger" && n.f ? FINGER_COLORS[n.f] : (n.h === "L" ? C.left : C.right);
  for (let p = LOW; p <= HIGH; p++) {
    const k = keyX[p]; if (k.black) continue;
    ctx2d.fillStyle = posKeys.has(p) ? FINGER_COLORS[posKeys.get(p)] : C["key-white"];
    ctx2d.fillRect(k.x, rollH, k.w, KB);
    ctx2d.fillStyle = C["key-edge"]; ctx2d.fillRect(k.x + k.w - 1, rollH, 1, KB);
    if (p % 12 === 0 || active[p]) {
      ctx2d.fillStyle = active[p] || posKeys.has(p) ? "#fff" : C.muted;
      ctx2d.font = `${p % 12 === 0 ? 600 : 500} ${Math.max(8, Math.min(11, k.w * 0.4))}px ${css("--font-body")}`;
      ctx2d.textAlign = "center"; ctx2d.textBaseline = "bottom";
      ctx2d.fillText(p % 12 === 0 ? nameOf(p) : NAMES[p % 12], k.x + k.w / 2, rollH + KB - 6);
    }
  }
  // The key sounding now is drawn pressed in: shaded from the back, with a shadow
  // along the inside of its outline. A white key's outline is notched where the
  // black keys beside it sit. Only keys of the current position are lit, so a
  // note still ringing from the previous position does not light its key.
  const keyOutline = p => {
    const k = keyX[p], top = rollH, front = rollH + (k.black ? KB * 0.62 : KB), back = rollH + KB * 0.62;
    ctx2d.beginPath();
    if (k.black) { ctx2d.rect(k.x, top, k.w, front - top); return; }
    const left = keyX[p - 1]?.black ? keyX[p - 1].x + keyX[p - 1].w : k.x;
    const right = keyX[p + 1]?.black ? keyX[p + 1].x : k.x + k.w;
    ctx2d.moveTo(left, top); ctx2d.lineTo(right, top); ctx2d.lineTo(right, back); ctx2d.lineTo(k.x + k.w, back);
    ctx2d.lineTo(k.x + k.w, front); ctx2d.lineTo(k.x, front); ctx2d.lineTo(k.x, back); ctx2d.lineTo(left, back);
    ctx2d.closePath();
  };
  const drawPressed = black => {
    for (let p = LOW; p <= HIGH; p++) if (active[p] && posKeys.has(p) && keyX[p].black === black) {
      const front = rollH + (black ? KB * 0.62 : KB);
      ctx2d.save();
      keyOutline(p); ctx2d.clip();
      const g = ctx2d.createLinearGradient(0, rollH, 0, front);
      g.addColorStop(0, "rgba(0,0,0,0.45)"); g.addColorStop(0.35, "rgba(0,0,0,0.12)"); g.addColorStop(1, "rgba(0,0,0,0.05)");
      ctx2d.fillStyle = g; ctx2d.fill();
      ctx2d.strokeStyle = "rgba(0,0,0,0.35)"; ctx2d.lineWidth = 6; ctx2d.stroke();
      ctx2d.restore();
    }
  };
  drawPressed(false);
  for (let p = LOW; p <= HIGH; p++) {
    const k = keyX[p]; if (!k.black) continue;
    ctx2d.fillStyle = posKeys.has(p) ? FINGER_COLORS[posKeys.get(p)] : C["key-black"];
    ctx2d.fillRect(k.x, rollH, k.w, KB * 0.62);
  }
  drawPressed(true);
  ctx2d.textAlign = "left";
  // practice: ring the keys to press, fill the ones the player holds, flash wrong keys
  const c = nextChord(), nowMs = performance.now();
  for (let p = LOW; p <= HIGH; p++) {
    const k = keyX[p], h = k.black ? KB * 0.62 : KB;
    const wrongAt = practice.wrong.get(p);
    if (wrongAt && nowMs - wrongAt < 400) {
      ctx2d.fillStyle = "rgba(200, 40, 40, 0.55)"; ctx2d.fillRect(k.x + 1, rollH, k.w - 2, h);
    } else if (practice.held.has(p)) {
      ctx2d.fillStyle = "rgba(120, 120, 120, 0.45)"; ctx2d.fillRect(k.x + 1, rollH, k.w - 2, h);
    }
    if (practice.waiting && c && c.pitches.has(p)) {
      const hand = NOTES.find(n => n.p === p && Math.abs(n.s - c.t) < 0.01 && practice.hands.includes(n.h)).h;
      ctx2d.strokeStyle = hand === "L" ? C.left : C.right; ctx2d.lineWidth = 4;
      ctx2d.strokeRect(k.x + 2, rollH + 2, k.w - 4, h - 4);
      if (practice.pressed.has(p)) { ctx2d.fillStyle = C.pedal; ctx2d.fillRect(k.x + 3, rollH + h - 10, k.w - 6, 6); }
    }
  }
  // pedal lamp
  const down = PEDAL.some(([a, b]) => a <= t && t < b);
  if (down) { ctx2d.fillStyle = C.pedal; ctx2d.fillRect(0, rollH - 6, W, 4); }
}
// Hand positions on the keyboard, the way Simply Piano shows them: every key a
// hand covers in its current position is colored with the finger that plays it,
// the whole time, so the keyboard shows where each hand sits. The key sounding
// is drawn pressed in. A small hand icon to the
// left of the keyboard is the legend.
function positionAt(h, t) {
  return POSITIONS.find(p => p.h === h && p.t0 <= t + 1e-3 && t < p.t1);
}
function positionKeys(t) {
  const keys = new Map();
  for (const h of ["L", "R"]) {
    if (!state.show[h]) continue;
    const pos = positionAt(h, t);
    if (pos) for (const [p, f] of pos.keys) keys.set(p, f);
  }
  return keys;
}
function drawHandIcon() {
  const cv = $("handIcon"), dpr = window.devicePixelRatio || 1, size = 22, y = 0;
  cv.width = Math.round(size * 2.3 * dpr); cv.height = Math.round(size * 1.25 * dpr);
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, size * 2.3, size * 1.25);
  const rr = (x, y, w, h, r) => { g.beginPath(); g.roundRect(x, y, w, h, r); };
  // two small hands, fingertips in their finger colors, mirrored: left hand then right
  const x0 = 0;
  for (const [i, h] of [[0, "L"], [1, "R"]]) {
    const cx = x0 + size * (0.6 + i * 1.1), base = y + size * 1.15, sp = size * 0.17, side = h === "R" ? 1 : -1;
    g.fillStyle = C.fg; rr(cx - sp * 2, base - size * 0.45, sp * 4, size * 0.45, sp);  g.fill();
    g.lineCap = "round";
    const fingers = { 2: [-1.5, 0.42], 3: [-0.5, 0.5], 4: [0.5, 0.44], 5: [1.5, 0.34] };
    for (const f of [2, 3, 4, 5]) {
      const [o, l] = fingers[f], x = cx + side * o * sp, top = base - size * 0.45 - size * l;
      g.strokeStyle = C.fg; g.lineWidth = sp * 0.85;
      g.beginPath(); g.moveTo(x, base - size * 0.4); g.lineTo(x, top); g.stroke();
      g.strokeStyle = FINGER_COLORS[f];
      g.beginPath(); g.moveTo(x, top + sp * 0.9); g.lineTo(x, top); g.stroke();
    }
    const tx0 = cx + side * -1.7 * sp, ty0 = base - size * 0.2, tx1 = cx + side * -2.9 * sp, ty1 = base - size * 0.55;
    g.strokeStyle = C.fg; g.lineWidth = sp * 0.95;
    g.beginPath(); g.moveTo(tx0, ty0); g.lineTo(tx1, ty1); g.stroke();
    g.strokeStyle = FINGER_COLORS[1];
    g.beginPath(); g.moveTo(tx1 + (tx0 - tx1) * 0.3, ty1 + (ty0 - ty1) * 0.3); g.lineTo(tx1, ty1); g.stroke();
  }
}
function roundRect(x, y, w, h, r) {
  ctx2d.beginPath(); ctx2d.moveTo(x + r, y); ctx2d.lineTo(x + w - r, y); ctx2d.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx2d.lineTo(x + w, y + h - r); ctx2d.quadraticCurveTo(x + w, y + h, x + w - r, y + h); ctx2d.lineTo(x + r, y + h);
  ctx2d.quadraticCurveTo(x, y + h, x, y + h - r); ctx2d.lineTo(x, y + r); ctx2d.quadraticCurveTo(x, y, x + r, y); ctx2d.closePath();
}
function fmt(s, tenths = true) {
  const m = Math.floor(s / 60), r = s - m * 60;
  return m + ":" + (tenths ? r.toFixed(1).padStart(4, "0") : String(Math.floor(r)).padStart(2, "0"));
}

// ---------- sound ----------
let ac = null, master = null, clock = null, scheduledUntil = 0, voices = [], gains = [], wrap = null;
let recording = null;
function ensureAudio() {
  if (ac) return;
  ac = new (window.AudioContext || window.webkitAudioContext)();
  const comp = ac.createDynamicsCompressor(); comp.threshold.value = -18; comp.ratio.value = 4;
  master = ac.createGain(); master.gain.value = 0.5; master.connect(comp); comp.connect(ac.destination);
}
function voice(n, when, len) {
  const f = 440 * Math.pow(2, (n.p - 69) / 12), peak = 0.06 + 0.22 * (n.v / 127);
  const g = ac.createGain(); g.connect(master);
  // A struck string keeps fading while it rings: a fast drop after the hammer,
  // then a slow decay toward silence. Treble strings fade faster than bass.
  const slow = Math.max(0.6, 2.4 - (n.p - 43) * 0.04);
  g.gain.setValueAtTime(0, when);
  g.gain.linearRampToValueAtTime(peak, when + 0.006);
  g.gain.setTargetAtTime(peak * 0.45, when + 0.006, 0.08);
  g.gain.setTargetAtTime(0, when + 0.25, slow);
  const off = when + Math.max(0.12, len);
  g.gain.setTargetAtTime(0, off, 0.09);
  const parts = [[1, "triangle", 1], [2, "sine", 0.35], [3, "sine", 0.12]];
  for (const [mul, type, amp] of parts) {
    const o = ac.createOscillator(), og = ac.createGain();
    o.type = type; o.frequency.value = f * mul; og.gain.value = amp;
    o.connect(og); og.connect(g); o.start(when); o.stop(off + 0.6);
    voices.push(o);
  }
  gains.push(g);
}
function pedalEnd(s, e) {
  for (const [a, b] of PEDAL) if (a <= e && e < b) return Math.max(e, b);
  return e;
}
function schedule() {
  if (!state.playing || recording) return;
  // In practice the page never plays past the chord it is waiting for, and
  // never plays the hands the player plays on the piano.
  const c = nextChord();
  const ahead = Math.min(state.t + 0.25 * state.speed, c ? c.t : Infinity);
  for (const n of NOTES) {
    if (n.s >= scheduledUntil && n.s < ahead && state.hear[n.h] && !practice.hands.includes(n.h)) {
      if (state.loopB != null && n.s >= state.loopB) continue;
      const when = clock.c0 + (n.s - clock.t0) / state.speed;
      const len = (pedalEnd(n.s, n.e) - n.s) / state.speed;
      voice(n, Math.max(when, ac.currentTime), len);
    }
  }
  scheduledUntil = Math.max(scheduledUntil, ahead);
  // A loop wraps in audio time: when the look-ahead reaches the loop end, the
  // loop start is queued to begin exactly there, and the notes still ringing
  // are damped at that moment, as if the pedal came up.
  if (state.loopA != null && state.loopB != null && !wrap && !c && state.t + 0.25 * state.speed >= state.loopB) {
    wrap = { t0: state.loopA, c0: clock.c0 + (state.loopB - clock.t0) / state.speed };
    for (const g of gains) { g.gain.cancelScheduledValues(wrap.c0); g.gain.setTargetAtTime(0, wrap.c0, 0.05); }
    gains = [];
    const until = state.loopA + 0.25 * state.speed;
    for (const n of NOTES) if (n.s >= state.loopA && n.s < until && n.s < state.loopB && state.hear[n.h] && !practice.hands.includes(n.h)) {
      voice(n, wrap.c0 + (n.s - wrap.t0) / state.speed, (pedalEnd(n.s, n.e) - n.s) / state.speed);
    }
    wrap.scheduledUntil = until;
  }
}
function silence() { for (const o of voices) { try { o.stop(); } catch (e) {} } voices = []; gains = []; wrap = null; }

// ---------- transport ----------
function now() {
  if (!state.playing) return state.t;
  if (practice.waiting) return nextChord().t;
  if (recording) return recording.currentTime;
  return clock.t0 + (ac.currentTime - clock.c0) * state.speed;
}
function start() {
  ensureAudio(); ac.resume();
  if (state.loopA != null && state.loopB != null && (state.t < state.loopA || state.t >= state.loopB)) state.t = state.loopA;
  if (state.t >= DUR) state.t = 0;
  resetPractice();
  state.playing = true; $("play").textContent = "Pause";
  if (recording) { recording.currentTime = state.t; recording.playbackRate = state.speed; recording.preservesPitch = true; recording.play(); }
  else { clock = { t0: state.t, c0: ac.currentTime + 0.05 }; scheduledUntil = state.t; }
}
function stop() {
  state.t = now(); state.playing = false; practice.waiting = false; $("play").textContent = "Play";
  silence(); if (recording) recording.pause();
}
function seek(t) {
  const was = state.playing; if (was) stop();
  state.t = Math.min(Math.max(0, t), DUR);
  resetPractice();
  if (was) start();
}
function tick() {
  if (state.playing) {
    const c = nextChord();
    if (c && !practice.waiting && chordDone(c) && now() >= c.t - 0.3 * state.speed) {
      practice.next++; practice.pressed.clear();
    } else if (c && !practice.waiting && now() >= c.t) {
      practice.waiting = true; if (recording) recording.pause();
    } else if (c && practice.waiting && chordDone(c)) {
      clearChord(); if (recording) { recording.currentTime = c.t; recording.play(); }
    }
    state.t = now();
    if (wrap && ac.currentTime >= wrap.c0) {
      clock = { t0: wrap.t0, c0: wrap.c0 }; scheduledUntil = wrap.scheduledUntil; wrap = null;
      state.t = now(); resetPractice();
    } else if (state.loopA != null && state.loopB != null && state.t >= state.loopB && (recording || practice.hands)) { seek(state.loopA); }
    else if (state.t >= DUR) { stop(); state.t = DUR; }
    schedule();
  }
  const st = $("midiStatus"), c = nextChord();
  if (practice.waiting && c) {
    st.textContent = "Play: " + [...c.pitches].sort((a, b) => a - b).map(nameOf).join(" + ");
    st.classList.add("waiting");
  } else if (st.classList.contains("waiting")) {
    st.classList.remove("waiting"); st.textContent = practice.connected ? "Playing" : st.textContent;
  }
  $("pos").value = state.t;
  const bb = barBeat(state.t);
  $("time").textContent = (bb ? bb + " · " : "") + fmt(state.t) + " / " + fmt(DUR, false);
  draw();
  requestAnimationFrame(tick);
}

// ---------- controls ----------
$("pos").max = DUR;
$("play").onclick = () => state.playing ? stop() : start();
$("restart").onclick = () => seek(state.loopA ?? 0);
$("pos").oninput = e => seek(parseFloat(e.target.value));
$("speed").onchange = e => {
  const was = state.playing; if (was) stop();
  state.speed = parseFloat(e.target.value);
  if (was) start();
};
function bindToggle(id, fn) {
  const b = $(id);
  b.onclick = () => { const on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", on); fn(on); };
}
// Hands: both play by default. Clicking a hand solos it; clicking the soloed
// hand again brings both back. A hand that is off is neither drawn nor played.
function setHands(hands) {
  for (const h of ["L", "R"]) {
    state.show[h] = state.hear[h] = hands.includes(h);
    $("show" + h).setAttribute("aria-pressed", hands.includes(h));
  }
  if (state.playing) { stop(); start(); }
}
for (const h of ["L", "R"]) $("show" + h).onclick = () => setHands(state.show[h] && !state.show[h === "L" ? "R" : "L"] ? "LR" : h);
// The loop works in whole bars: A is the start of the bar playing now, B the end of it.
const barEnds = BARS.slice(1).concat([DUR]);
const barAt = t => { let i = 0; while (i + 1 < BARS.length && BARS[i + 1] <= t + 1e-3) i++; return i; };
$("setA").onclick = () => { state.loopA = BARS[barAt(now())]; if (state.loopB != null && state.loopB <= state.loopA) state.loopB = null; loopLabel(); };
$("setB").onclick = () => { const end = barEnds[barAt(now())]; if (state.loopA != null && end > state.loopA) { state.loopB = end; seek(state.loopA); } loopLabel(); };
$("clearLoop").onclick = () => { state.loopA = state.loopB = null; loopLabel(); };
$("practice").onchange = e => {
  const was = state.playing; if (was) stop();
  practice.hands = e.target.value; buildChords();
  if (was) start();
};
$("connect").onclick = connectMidi;
// The piano connects through Web MIDI, which a page embedded in another site cannot use.
if (!navigator.requestMIDIAccess || window.top !== window) document.querySelector(".practice").hidden = true;
function loopLabel() {
  $("setA").textContent = state.loopA != null ? "From bar " + (barAt(state.loopA) + 1) : "Set A";
  $("setB").textContent = state.loopB != null ? "to bar " + (barAt(state.loopB - 0.01) + 1) : "Set B";
}
$("file").onchange = e => {
  const f = e.target.files[0]; if (!f) return;
  if (state.playing) stop();
  if (recording) URL.revokeObjectURL(recording.src);
  recording = new Audio(URL.createObjectURL(f));
  $("source").textContent = "your recording (" + f.name + ")";
};
window.addEventListener("keydown", e => {
  // the song picker takes its own keys
  if (e.target.tagName === "SELECT" || e.target.tagName === "INPUT" || e.target.closest(".song")) return;
  if (e.code === "Space") { e.preventDefault(); $("play").click(); }
  if (e.code === "ArrowLeft") seek(now() - 2);
  if (e.code === "ArrowRight") seek(now() + 2);
});
// The key under a point on the keyboard, or null. A black key covers the white keys beside it.
function keyAt(x, y) {
  const top = H - KB - HANDS;
  if (y < top || y > top + KB) return null;
  let white = null;
  for (let p = LOW; p <= HIGH; p++) {
    const k = keyX[p];
    if (x < k.x || x >= k.x + k.w) continue;
    if (k.black && y < top + KB * 0.62) return p;
    if (!k.black) white = p;
  }
  return white;
}
const rollPps = () => (H - KB - HANDS) / Math.max(1.5, (H - KB - HANDS) / PPS);
// Click a key to hear it. Drag on the roll to scrub: dragging down moves forward, like the notes falling.
let drag = null;
canvas.addEventListener("pointerdown", e => {
  const r = canvas.getBoundingClientRect(), key = keyAt(e.clientX - r.left, e.clientY - r.top);
  if (key != null) {
    ensureAudio(); ac.resume();
    voice({ p: key, v: 90 }, ac.currentTime + 0.01, 0.6);
    return;
  }
  drag = { y: e.clientY, t: now() }; canvas.setPointerCapture(e.pointerId);
});
canvas.addEventListener("pointermove", e => {
  if (!drag) return;
  seek(drag.t + (e.clientY - drag.y) / rollPps());
});
// Scroll on the roll to move through the song, in the same direction as dragging.
canvas.addEventListener("wheel", e => {
  e.preventDefault();
  const px = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * H : e.deltaY;
  seek(now() - px / rollPps());
}, { passive: false });
canvas.addEventListener("pointerup", () => drag = null);

const ro = new ResizeObserver(() => layout()); ro.observe(canvas);
const mq = window.matchMedia("(prefers-color-scheme: dark)");
mq.addEventListener("change", readColors);
new MutationObserver(readColors).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
document.fonts && document.fonts.ready.then(readColors);
readColors(); layout(); tick();
})();
