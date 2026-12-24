// The timeline: time, shots with small pictures, what is said, and where followed subjects can be seen.
import { KEY, VALUES, button, clamp, clock, el, icon, later, style } from "./core.js";

const STEPS = [.1, .2, .5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600], PIC = 63, PAD = 10;
export const MARK = { me: "var(--sky)", world: "var(--orange)", track: "var(--follow)" };

export class Timeline {
  constructor(studio) {
    this.s = studio; this.px = 10; this.near = 0; this.pics = new Map();
    this.time = el("div.time.num");
    this.final = el("span.final.num");
    this.play = button("", () => studio.toggle(), { icon: "play", cls: "play", title: "Play or pause (Space)" });
    this.zoom = el("input.zoom", { type: "range", min: 0, max: 1, step: .001, value: 0, title: "Zoom the timeline (Ctrl + wheel)", oninput: () => this.near = +this.zoom.value });
    this.zoom.addEventListener("input", () => { this.scale(+this.zoom.value); });
    this.skipButton = button("Leave out", () => studio.skip(), { icon: "cut", cls: "quiet", title: "Leave this shot out of the video, or take it back in (X)" });
    this.canvas = el("canvas"); this.shots = el("div.lane.shotlane"); this.words = el("div.lane.wordlane"); this.follow = el("div.lane.tracklane"); this.head = el("div.head-line");
    this.body = el("div.body", this.canvas, this.shots, this.words, this.follow, this.head);
    this.scroll = el("div.scroll", this.body);
    this.root = el("div.tl",
      el("div.bar1", this.play, this.time,
        button("Split", () => studio.split(), { icon: "split", cls: "quiet", title: "Start a new shot here (S)" }),
        this.binButton = button("Remove cut", () => studio.remove(), { icon: "bin", cls: "quiet", title: "Remove this shot, the one before goes on (Delete)" }),
        this.skipButton, el("div.gap"), this.final, this.zoom, button("", () => { this.zoom.value = 0; this.scale(0); }, { icon: "fit", cls: "quiet", title: "See the whole clip" })),
      this.scroll);
    this.scroll.addEventListener("scroll", () => { this.paint(); this.slid ||= requestAnimationFrame(() => { this.slid = 0; this.strip(); }); });
    this.scroll.addEventListener("wheel", e => {
      e.preventDefault();
      if (e.ctrlKey || e.metaKey) { this.zoom.value = clamp(+this.zoom.value - e.deltaY * .0012, 0, 1); this.scale(+this.zoom.value, e.clientX - this.scroll.getBoundingClientRect().left); } else this.scroll.scrollLeft += e.deltaY + e.deltaX;
    }, { passive: false });
    this.scroll.addEventListener("pointerdown", e => this.press(e));
    this.scroll.addEventListener("contextmenu", e => {
      e.preventDefault(); if (!studio.values) return;
      const dot = e.target.closest(".dot"), at = { x: e.clientX, y: e.clientY }, r = studio.view.reel; r.playing && r.pause();
      if (dot) { studio.goMark(+dot.dataset.i, +dot.dataset.k); studio.shotMenu(at, +dot.dataset.k); } else { studio.seek(this.at(e)); studio.shotMenu(at); }
    });
    (this.watch = new ResizeObserver(() => this.scale(+this.zoom.value))).observe(this.scroll);
    this.draw = later(() => this.fetch(), 350);
  }
  close() { this.watch.disconnect(); for (const p of this.pics.values()) p && URL.revokeObjectURL(p.url); }

  // --- size ---
  scale(z, around) {
    const wide = this.scroll.clientWidth, s = this.s.info?.seconds; if (!wide || !s) return;
    around ??= clamp(this.s.t * this.px + PAD - this.scroll.scrollLeft, 0, wide);
    const t = (this.scroll.scrollLeft + around - PAD) / this.px, fit = (wide - 2 * PAD) / s;
    this.px = fit * Math.exp(z * Math.log(Math.max(260 / fit, 1)));
    this.body.style.width = s * this.px + 2 * PAD + "px";
    this.scroll.scrollLeft = t * this.px + PAD - around;
    this.render();
  }
  at(e) { return clamp((e.clientX - this.scroll.getBoundingClientRect().left + this.scroll.scrollLeft - PAD) / this.px, 0, this.s.info.seconds); }

  // --- hands ---
  press(e) {
    if (e.button || !this.s.info) return;
    const grip = e.target.closest(".grip"), dot = e.target.closest(".dot"), drag = (move, end) => {
      this.scroll.setPointerCapture(e.pointerId);
      const stop = x => { this.scroll.removeEventListener("pointermove", move); this.scroll.removeEventListener("pointerup", stop); this.scroll.removeEventListener("pointercancel", stop); end?.(x); };
      this.scroll.addEventListener("pointermove", move); this.scroll.addEventListener("pointerup", stop); this.scroll.addEventListener("pointercancel", stop);
    };
    if (grip) {
      const i = +grip.dataset.i; grip.classList.add("held"); this.s.seek(this.s.plan.shots[i].start);
      drag(x => { const t = this.stick(this.at(x), i); this.s.move(i, t); this.s.seek(t); });
    } else if (dot) {
      const { i, k } = dot.dataset, from = this.s.plan, first = from.shots[i].keys[k].t, held = this.at(e); this.s.goMark(+i, +k);
      let moved = false;
      drag(x => { const by = this.at(x) - held; if (!moved && Math.abs(by) * this.px < 4) return; moved = true; this.s.moveKey(from, +i, +k, first + by); });
    } else { this.s.seek(this.at(e)); drag(x => this.s.seek(this.at(x))); }
    e.preventDefault();
  }
  stick(t, i) {                                         // cuts like to land on the beginning of a word
    let best = t, near = 6 / this.px;
    for (const s of this.s.transcript || []) for (const [a] of [[s.start], ...(s.words || []).slice(0, 1)]) if (Math.abs(a - t) < near) { near = Math.abs(a - t); best = a; }
    return best;
  }

  // --- drawing ---
  render() {
    const { info, plan, tracks, transcript } = this.s; if (!info || !plan) return;
    const x = t => t * this.px + PAD + "px", now = this.s.shot, marks = plan.shots.map((_, i) => this.s.marks(i));
    const two = plan.shots.map((s, i) => i > 0 && marks[i][0]?.t < s.start + .008 && marks[i - 1].at(-1)?.t > s.start - 1.6 / info.fps);      // a keyframe on either side of this cut: next to each other
    this.shots.replaceChildren(...plan.shots.flatMap((s, i) => {
      const end = this.s.end(i), w = (end - s.start) * this.px - 2, [from, long] = this.s.swing(i);
      const b = el("button.sh" + (s.skip ? ".gone" : ""), { type: "button", tabIndex: -1, data: { i }, "aria-current": i === now, title: s.why || "", style: { left: x(s.start), width: Math.max(w, 3) + "px", "--mark": MARK[s.aim || "me"] } },
        el("i.strip"),
        from + long > s.start && el("i.in-swing", { style: { left: (from - s.start) * this.px + "px", width: (from + long > end ? long * this.px : Math.min(long * this.px, w + (s.start - from) * this.px)) + "px" } }),      // it goes on across a cut
        w > 22 && el("span.txt", el("b", i + 1), w > 60 && el("span", this.s.aimName(s)), w > 230 && s.why && el("span.dim", s.why)),
        (s.speed ?? 1) !== 1 && !s.skip && w > 30 && el("span.badge", s.speed + "×"), s.skip && w > 60 && el("span.badge", "left out"));
      return [b, i > 0 && el("i.grip", { data: { i }, title: "Drag to move the cut", style: { left: x(s.start) } }), ...marks[i].map(({ n, t }, k, all) => el("button.dot" + (!k && two[i] ? ".right" : k === all.length - 1 && two[i + 1] ? ".left" : ""), { type: "button", tabIndex: -1, data: { i, k: n }, title: "Keyframe. Drag it in time, right-click to remove it.", style: { left: x(t) } }))].filter(Boolean);
    }));
    this.words.replaceChildren(...(transcript || []).map((s, i) => el("span", { title: s.text, style: { left: x(s.start), "max-width": ((transcript[i + 1]?.start ?? info.seconds) - s.start) * this.px + "px" } }, s.text)));
    this.follow.replaceChildren(...tracks.slice(0, 4).flatMap((t, row) => runs(t.points).map(([a, b]) => el("i", { title: t.name, style: { left: x(a), width: Math.max((b - a) * this.px, 2) + "px", top: row * 6 + "px" } }))));
    this.binButton.disabled = plan.shots.length < 2;
    this.skipButton.lastChild.textContent = plan.shots[now]?.skip ? "Take back in" : "Leave out";
    this.length(); this.paint(); this.place(); this.strip();
  }
  length() {
    const out = this.s.plan.shots.reduce((sum, s, i) => sum + (s.skip ? 0 : (this.s.end(i) - s.start) / (s.speed ?? 1)), 0);
    this.final.textContent = Math.abs(out - this.s.info.seconds) > .1 ? `Video: ${clock(out)}` : "";
  }
  paint() {                                             // ruler and loudness, only what is in sight
    const w = this.scroll.clientWidth, h = this.scroll.clientHeight, k = devicePixelRatio || 1, c = this.canvas, g = c.getContext("2d"), left = this.scroll.scrollLeft; if (!w || !this.s.info) return;
    if (c.width !== Math.round(w * k) || c.height !== Math.round(h * k)) { c.width = Math.round(w * k); c.height = Math.round(h * k); c.style.width = w + "px"; c.style.height = h + "px"; }
    g.setTransform(k, 0, 0, k, 0, 0); g.clearRect(0, 0, w, h);
    const step = STEPS.find(s => s * this.px >= 64) || 1200;
    g.fillStyle = style("faint"); g.font = VALUES(); g.letterSpacing = "-.4px"; g.textBaseline = "middle";
    for (let n = Math.max(0, Math.floor((left - PAD) / this.px / step)); n * step * this.px < left + w && n * step <= this.s.info.seconds; n++) {
      const x = n * step * this.px + PAD - left; g.fillRect(x, 15, 1, 6); g.fillText(clock(n * step, step < 1), x + 4, 11);
      for (let q = 1; q < 5; q++) g.fillRect(x + q * step * this.px / 5, 18, 1, 3);
    }
    const p = this.s.peaks; if (!p?.length) return;
    g.fillStyle = style("edge"); const rate = this.s.info.sound_rate, each = Math.max(rate / this.px * 3, .001);
    for (let x = -(left % 3); x < w; x += 3) { const a = Math.floor((x + left - PAD) / this.px * rate), b = Math.max(a + 1, Math.floor(a + each)); let m = 0; for (let i = Math.max(a, 0); i < b && i < p.length; i++) if (p[i] > m) m = p[i]; const y = m / 255 * 40; g.fillRect(x, 139 - y, 2, Math.max(y, 1)); }
  }
  place() {
    const t = this.s.t, x = t * this.px + PAD, r = this.s.view.reel;
    this.head.style.transform = `translateX(${x}px)`;
    const text = clock(t, 2), [a, b] = [text, " / " + clock(this.s.info.seconds)];
    if (this.time.firstChild?.data !== a) this.time.replaceChildren(a, el("span", b));
    const on = this.s.mark, dot = on ? this.shots.querySelector(`.dot[data-i="${this.s.shot}"][data-k="${on.n}"]`) : null;
    if (dot !== this.lit) { this.lit?.removeAttribute("aria-current"); dot?.setAttribute("aria-current", "true"); this.lit = dot; }
    if (this.playing !== r.playing) { this.playing = r.playing; this.play.replaceChildren(icon(r.playing ? "pause" : "play")); }
    const from = this.scroll.scrollLeft, wide = this.scroll.clientWidth;
    if (r.playing && (x < from || x > from + wide - 40)) this.scroll.scrollLeft = x - wide * .12;
  }
  now() { [...this.shots.querySelectorAll(".sh")].forEach((b, i) => b.setAttribute("aria-current", i === this.s.shot)); const s = this.s.plan.shots[this.s.shot]; this.skipButton.lastChild.textContent = s?.skip ? "Take back in" : "Leave out"; }

  // --- small pictures ---
  strip() {                                             // what the video shows, all along the shots that are in sight
    const { info, plan, values } = this.s; if (!info?.preview || !plan || !values) return;
    const wide = Math.round(PIC * this.s.view.shape), from = this.scroll.scrollLeft - wide * 2, to = from + this.scroll.clientWidth + wide * 4, last = info.frames - 1; this.need = new Map();
    for (const b of this.shots.querySelectorAll(".sh")) {
      const i = +b.dataset.i, s = plan.shots[i]; if (!s) return;
      const left = s.start * this.px + PAD, w = (this.s.end(i) - s.start) * this.px - 2, cells = [], first = Math.ceil(s.start * info.fps), stop = Math.max(first, Math.min(Math.ceil(this.s.end(i) * info.fps) - 1, last));
      for (let k = Math.max(0, Math.floor((from - left) / wide)); k * wide < w && left + k * wide < to; k++) {
        const f = clamp(Math.round((s.start + (k + .5) * wide / this.px) * info.fps), first, stop), key = this.key(f), known = this.pics.get(key), pic = known || this.like(f);
        if (!this.pics.has(key)) this.need.set(key, f);
        cells.push(el("i", { style: { left: k * wide + "px", width: wide + "px", ...(pic ? { "background-image": `url(${pic.url})`, "background-size": `${pic.n * wide}px 100%`, "background-position": `-${pic.i * wide}px 0` } : {}) } }));
      }
      b.firstChild.replaceChildren(...cells);
    }
    if (this.need.size) this.draw();
  }
  key(f) { const v = this.s.values.subarray(f * 6, f * 6 + 6); return f + "|" + [...v].map(x => x.toFixed(1)).join() + JSON.stringify(this.s.plan.look || 0) + (this.s.plan.aspect || ""); }
  like(f) {                                             // the closest picture there is, until the right one arrives
    let best = null, near = this.s.info.fps * 6;
    for (const p of this.pics.values()) if (p && p.shape === this.s.view.shape && Math.abs(p.f - f) < near) { near = Math.abs(p.f - f); best = p; }
    return best;
  }
  async fetch() {
    if (this.busy || !this.need?.size) return;
    this.busy = true;
    const need = [...this.need].slice(0, 40).sort((a, b) => a[1] - b[1]), shape = this.s.view.shape;
    try {
      const r = await fetch("/api/sheet", { method: "POST", headers: { "X-Token": KEY }, body: JSON.stringify({ path: this.s.info.path, plan: this.s.plan, times: need.map(([, f]) => f / this.s.info.fps), height: Math.min(2, Math.ceil(devicePixelRatio || 1)) * PIC }) });
      if (r.ok) { const url = URL.createObjectURL(await r.blob()); need.forEach(([k, f], i) => this.pics.set(k, { url, i, f, shape, n: need.length })); }
      else need.forEach(([k]) => this.pics.set(k, null));
      if (this.pics.size > 700) { const old = this.pics.values().next().value?.url; for (const [k, p] of this.pics) if (!p || p.url === old) this.pics.delete(k); URL.revokeObjectURL(old); }
    } catch { /* the next change tries again */ } finally { this.busy = false; }
    this.strip();
  }
}

function runs(points) {                                 // stretches where a subject can be seen
  const out = []; let from = null, last = null;
  for (const [t, yaw] of points || []) { if (yaw !== null) { from ??= t; last = t; } else if (from !== null) { out.push([from, last]); from = null; } }
  if (from !== null) out.push([from, last]);
  return out;
}
