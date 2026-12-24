// The picture: plays the preview video, draws the sphere, and lets people look around, zoom and point at things in it.
import { button, clamp, el, link, numbers, style, wrap } from "./core.js";
import { Dial } from "./dial.js";
import { Join, Sphere, direction, toPicture, toWorld, yawPitch } from "./sphere.js";

export const POSE = ["yaw", "pitch", "roll", "fov", "distance", "straight"];
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const mixed = (a, b, k) => Object.fromEntries(POSE.map(n => [n, a[n] + (b[n] - a[n]) * k]));

// Plays the preview video, or lets time pass over a photo. `frame` is always the frame whose picture is on the screen.
class Reel {
  constructor(info, picture) { Object.assign(this, { info, picture, frame: 0, want: 0, playing: false, source: null, quiet: false, pace: 1 }); }
  get t() { return this.want ?? this.frame / this.info.fps; }
  async load() {
    const { path, photo, fps, frames } = this.info;
    if (photo) { const im = new Image(); im.src = link("photo", { path }); await im.decode(); this.source = im; this.picture(true); return; }
    const v = this.video = document.body.appendChild(el("video.reel", { "aria-hidden": true }));      // never seen, but only a video in the page is played frame by frame
    v.preload = "auto"; v.src = link("media", { path }); v.volume = this.volume ?? 1;
    await new Promise((ok, no) => { v.onloadeddata = ok; v.onerror = () => no(new Error("The preview of this clip could not be played. Go back and open the clip again.")); });
    if (this.gone) return;
    const tick = (_, m) => {
      if (this.gone) return;
      this.frame = clamp(Math.round(m.mediaTime * fps), 0, frames - 1);
      if (this.playing && !v.seeking) this.want = null;
      this.picture(true); v.requestVideoFrameCallback(tick);
    };
    v.requestVideoFrameCallback(tick);
    v.onseeked = () => { if (this.want !== null && this.want !== this.asked) this.jump(); else if (document.hidden) this.picture(true); };
    v.onended = () => { this.playing = false; this.want = this.info.seconds; this.picture(false); };
    this.source = v; this.picture(true); this.jump();
  }
  jump() { this.asked = this.want; this.video.currentTime = (Math.min(Math.round(this.want * this.info.fps), this.info.frames - 1) + .5) / this.info.fps; }
  seek(t) {
    this.want = Math.min(Math.round(clamp(t, 0, this.info.seconds) * this.info.fps) / this.info.fps, this.info.seconds); this.from = null;
    if (this.info.photo) this.frame = clamp(Math.round(this.want * this.info.fps), 0, this.info.frames - 1);
    else if (this.video && !this.video.seeking) this.jump();
    this.picture(false);
  }
  async play() {
    if (!this.source) return;
    if (this.t > this.info.seconds - 1.5 / this.info.fps) this.seek(0);
    this.playing = true;
    if (this.video) { try { await this.video.play(); } catch { this.playing = false; } } else requestAnimationFrame(n => this.pass(n));
    this.picture(false);
  }
  pass(now) {                                           // time over a photo
    if (!this.playing || this.gone) return;
    this.from ??= { now, t: this.t };
    const t = this.from.t + (now - this.from.now) / 1000 * this.pace;
    this.want = Math.min(t, this.info.seconds); this.frame = clamp(Math.round(t * this.info.fps), 0, this.info.frames - 1);
    if (t >= this.info.seconds) { this.playing = false; this.from = null; } else requestAnimationFrame(n => this.pass(n));
    this.picture(false);
  }
  pause() { this.playing = false; this.from = null; if (this.video) { this.video.pause(); this.want = this.frame / this.info.fps; } this.picture(false); }
  speed(x) {
    if (x !== this.pace) { this.pace = x; this.from = null; if (this.video) this.video.playbackRate = clamp(x, .1, 16); }
    if (this.video) this.video.muted = this.quiet || x > 2.5;
  }
  close() { this.gone = true; this.playing = false; if (this.video) { this.video.pause(); this.video.removeAttribute("src"); this.video.load(); this.video.remove(); } }
}

export class Viewer {
  constructor(studio) {
    this.s = studio; this.free = null; this.map = false; this.picking = false; this.thirds = false; this.plain = false; this.boxes = new Map();
    this.canvas = el("canvas.view", { tabIndex: 0, "aria-label": "The picture. Drag to look around, use the wheel to zoom, right-click for keyframes." });
    this.dial = new Dial(pose => this.look(pose), () => this.ahead());
    this.lines = el("canvas.maplines"); this.grid = el("div.thirds", { hidden: true });
    this.message = el("div.message"); this.doing = el("div.doing", { hidden: true });
    this.bar = el("div.free", { hidden: true });
    this.tools = el("div.tools",
      this.pickButton = button("Follow", () => this.pick(!this.picking), { icon: "target", cls: "quiet", title: "Click on somebody or something to follow it (F)" }),
      this.mapButton = button("", () => this.flat(!this.map), { icon: "map", cls: "quiet", title: "See everything around the camera (M)" }),
      this.gridButton = button("", () => { this.thirds = !this.thirds; this.dirty(); }, { icon: "fit", cls: "quiet", title: "Lines for composing (G)" }),
      this.soundButton = button("", () => { this.reel.quiet = !this.reel.quiet; this.reel.speed(this.reel.pace); this.soundButton.replaceChildren(...button("", null, { icon: this.reel.quiet ? "mute" : "sound" }).children); }, { icon: "sound", cls: "quiet", title: "Sound on or off" }));
    this.over = el("div.over", this.lines, this.grid, this.message, this.doing, this.bar, this.tools, this.dial.root);
    this.root = el("div.room", this.canvas, this.over);
    this.hands();
    (this.watch = new ResizeObserver(() => { this.place(); this.dirty(); })).observe(this.root);
    this.reel = new Reel({ seconds: 0, fps: 30, frames: 1 }, () => {});
  }

  // --- a clip ---
  async open(info) {
    this.info = info; this.pickButton.hidden = info.photo;
    this.sphere ||= await Sphere.make(this.canvas);
    this.sphere.ready = false;
    const [cams, join] = await Promise.all([numbers("cams", { path: info.path }), numbers("join", { path: info.path }, Int16Array)]);
    this.sphere.clip({ lens: info.lens, cams, join: new Join(join) });
    this.reel.close();
    this.reel = new Reel(info, fresh => this.moved(fresh));
    if (info.preview) await this.reel.load();
  }
  async rejoin(lens) {                                  // the measured join arrived
    const join = await numbers("join", { path: this.info.path }, Int16Array);
    this.sphere.clip({ lens, join: new Join(join) }); this.dirty();
  }
  close() { this.reel.close(); this.watch.disconnect(); this.gone = true; this.sphere?.gl.getExtension("WEBGL_lose_context")?.loseContext(); }
  moved(fresh) { if (fresh && this.reel.source) this.sphere.picture(this.reel.source); this.s.moved(); this.dirty(); }

  // --- the pose on the screen ---
  solved(own, frame = this.reel.frame) {
    const v = own ? this.s.own : this.s.values, f = clamp(frame, 0, v.length / 6 - 1) * 6;
    return Object.fromEntries(POSE.map((n, i) => [n, v[f + i]]));
  }
  // steady: while a shot is being changed at its beginning, it is shown as it is, without the swing from the shot before
  get pose() { return this.free || this.intro || this.solved(this.steady); }
  get shape() { if (!this.s.plan) return 16 / 9; const [a, b] = this.s.plan.aspect ? this.s.plan.aspect.split(":").map(Number) : [16, 9]; return this.s.plan.aspect === "21:9" ? 64 / 27 : a / b; }
  look(pose) { this.intro = null; this.free = { ...this.pose, ...pose }; this.dirty(); this.s.looked(); }
  leave() { if (!this.free) return; this.free = null; this.dirty(); this.s.looked(); }
  ahead() { const [yaw] = yawPitch(this.sphere.front()), p = this.pose; this.look({ yaw: p.yaw + wrap(yaw - p.yaw), pitch: 0, roll: 0 }); }
  unfold() {                                            // a clip opens as a tiny planet and unrolls into its first picture
    if (calm.matches || !this.s.values) return;
    const start = performance.now(), step = now => {
      const k = clamp((now - start) / 1500, 0, 1), e = k < .5 ? 4 * k ** 3 : 1 - (2 - 2 * k) ** 3 / 2, to = this.solved();
      if (this.gone || (k > .1 && !this.intro)) return;
      this.intro = k < 1 ? mixed({ yaw: to.yaw - 150, pitch: -90, roll: 0, fov: 146, distance: 1, straight: 0 }, to, e) : null;
      this.dirty(); if (k < 1) requestAnimationFrame(step);
    };
    this.intro = { yaw: 0, pitch: -90, roll: 0, fov: 146, distance: 1, straight: 0 }; requestAnimationFrame(step);
  }
  flat(on) { this.map = on; this.intro = null; this.place(); this.dirty(); }
  pick(on) { this.picking = on; if (on) { this.reel.playing && this.reel.pause(); this.s.needThings(); } this.dirty(); this.s.looked(); }

  // --- drawing ---
  dirty() { if (!this.waiting && !this.gone) { this.waiting = true; requestAnimationFrame(() => { this.waiting = false; this.draw(); }); } }
  place() {
    const r = this.root.getBoundingClientRect(), k = Math.min(devicePixelRatio || 1, 2);
    const w = Math.round(r.width * k), h = Math.round(r.height * k);
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
    const shape = this.map ? 2 : this.shape, pw = Math.max(2, Math.min(r.width - 16, (r.height - 16) * shape));
    this.area = { x: (r.width - pw) / 2, y: (r.height - pw / shape) / 2, w: pw, h: pw / shape, k };
    const iw = Math.min(r.width * .3, 340, (r.height * .42) * this.shape);
    this.inset = { x: r.width - iw - 14, y: 14, w: iw, h: iw / this.shape, k };
  }
  draw() {
    if (this.gone || !this.sphere || !this.s.values) return;
    this.area || this.place();
    const s = this.sphere, a = this.area, px = b => [b.x * b.k, b.y * b.k, b.w * b.k, b.h * b.k], f = this.reel.frame, look = this.plain ? null : this.s.plan.look, pose = this.pose;
    s.clear();
    if (this.map) { s.draw(f, px(a), { part: [0, 0, 1, 1], look }); s.draw(f, px(this.inset), { pose, look }); } else s.draw(f, px(a), { pose, look });
    const css = (e, b) => { for (const [k, v] of [["left", b.x], ["top", b.y], ["width", b.w], ["height", b.h]]) e.style[k] = v + "px"; };
    this.grid.hidden = !this.thirds; if (this.thirds) css(this.grid, this.map ? this.inset : a);
    this.lines.hidden = !this.map; if (this.map) { css(this.lines, a); this.outline(pose); }
    this.mark(pose);
    if (s.cam) {
      const here = this.s.tracks.map(t => [t, this.s.spot(t, this.reel.t)]).filter(x => x[1]);
      this.dial.draw(pose, this.shape, [...(this.info.flat ? [] : [{ yaw: yawPitch(s.front())[0], colour: style("sky"), lens: true }]), ...here.map(([, p]) => ({ yaw: p[0], colour: style("follow") }))]);
    }
    this.pickButton.setAttribute("aria-pressed", this.picking); this.mapButton.setAttribute("aria-pressed", this.map); this.gridButton.setAttribute("aria-pressed", this.thirds);
    this.canvas.style.cursor = this.picking ? "crosshair" : "";
  }
  outline(pose) {                                       // the edge of the picture, drawn on the map
    const c = this.lines, a = this.area; c.width = a.w * a.k; c.height = a.h * a.k;
    const g = c.getContext("2d"), n = 40, points = [], spot = d => { const [y, p] = yawPitch(d); return [(y + 180) / 360 * c.width, (90 - p) / 180 * c.height]; };
    for (let e = 0; e < 4; e++) for (let i = 0; i < n; i++) { const q = i / n * 2 - 1, [u, v] = [[q, -1], [1, q], [-q, 1], [-1, -q]][e]; points.push(spot(toWorld(u, v, pose, this.shape))); }
    g.beginPath(); points.forEach((p, i) => { const o = points[(i || points.length) - 1]; i && Math.abs(p[0] - o[0]) < c.width / 2 ? g.lineTo(...p) : g.moveTo(...p); });
    if (Math.abs(points[0][0] - points.at(-1)[0]) < c.width / 2) g.lineTo(...points[0]);
    g.lineJoin = "round"; g.strokeStyle = style("veil"); g.lineWidth = 5 * a.k; g.stroke(); g.strokeStyle = style("orange"); g.lineWidth = 2 * a.k; g.stroke();
  }
  project(yaw, pitch, pose) {                           // a direction -> where it is on the page, or null
    const a = this.area;
    if (this.map) return [a.x + ((wrap(yaw) + 180) / 360) * a.w, a.y + (90 - pitch) / 180 * a.h, a.h / 180];
    const p = toPicture(direction(yaw, pitch), pose, this.shape);
    if (!p || Math.abs(p[0]) > 1.05 || Math.abs(p[1]) > 1.05) return null;
    const q = toPicture(direction(yaw, clamp(pitch + (pitch > 80 ? -4 : 4), -90, 90)), pose, this.shape);
    return [a.x + (p[0] + 1) / 2 * a.w, a.y + (p[1] + 1) / 2 * a.h, q ? Math.hypot((q[0] - p[0]) * a.w, (q[1] - p[1]) * a.h) / 8 : 4];      // and pixels per degree
  }
  mark(pose) {                                          // names on followed subjects, and what can be followed
    const show = [], t = this.reel.t;
    for (const k of this.s.tracks) { const p = this.s.spot(k, t); if (p) show.push({ id: k.id, name: k.name, yaw: p[0], pitch: p[1], w: p[2] * .5, h: p[2] * .62, mine: true }); }
    if (this.picking) for (const o of this.s.thingsAt(t)) if (!show.some(x => x.mine && Math.abs(wrap(x.yaw - o.yaw)) < o.w * .4 + 3 && Math.abs(x.pitch - o.pitch) < o.h * .5)) show.push(o);
    const seen = new Set();
    if (this.picking || this.map || this.showNames) for (const o of show) {
      const p = this.project(o.yaw, o.pitch, pose); if (!p) continue;
      seen.add(o.id);
      let b = this.boxes.get(o.id);
      if (!b) { b = el("div.box" + (o.mine ? ".mine" : "")); b.name = el("button", { type: "button" }); b.append(b.name); this.over.insertBefore(b, this.bar); this.boxes.set(o.id, b); }
      b.name.textContent = o.name; b.name.title = o.mine ? `Follow ${o.name} in this shot` : `Follow this ${o.name.toLowerCase()}`; b.name.onclick = () => this.s.follow(o);
      const w = Math.max(o.w * p[2], 14), h = Math.max(o.h * p[2], 14);
      Object.assign(b.style, { left: p[0] - w / 2 + "px", top: p[1] - h / 2 + "px", width: w + "px", height: h + "px" });
      b.classList.toggle("end", p[0] - w / 2 > this.area.x + this.area.w - 90);
    }
    for (const [id, b] of this.boxes) if (!seen.has(id)) { b.remove(); this.boxes.delete(id); }
  }

  // --- hands ---
  under(e) {                                            // the page position of an event -> direction in the world, or null outside the picture
    const r = this.root.getBoundingClientRect(), a = this.area, x = (e.clientX - r.left - a.x) / a.w, y = (e.clientY - r.top - a.y) / a.h;
    if (x < 0 || y < 0 || x > 1 || y > 1) return null;
    return this.map ? direction(x * 360 - 180, 90 - y * 180) : toWorld(x * 2 - 1, y * 2 - 1, this.pose, this.shape);
  }
  hands() {
    const c = this.canvas; let hold = null;
    c.addEventListener("pointerdown", e => {
      if (e.button) return;
      c.focus({ preventScroll: true });
      hold = { x: e.clientX, y: e.clientY, spot: this.under(e), pose: { ...this.pose }, moved: false };
      c.setPointerCapture(e.pointerId);
    });
    c.addEventListener("pointermove", e => {
      if (!hold) return;
      const dx = e.clientX - hold.x, dy = e.clientY - hold.y;
      if (!hold.moved && Math.hypot(dx, dy) < 4) return;
      if (!hold.moved) { hold.moved = true; c.classList.add("held"); this.reel.playing && this.reel.pause(); hold.pose = { ...this.pose }; }
      const p = { ...hold.pose }, a = this.area;
      if (this.map) { p.yaw += dx / a.w * 360; p.pitch = clamp(p.pitch - dy / a.h * 180, -90, 90); this.look(p); return; }
      if (Math.abs(p.pitch) > 66 || !hold.spot) {       // looking straight up or down: turn and tilt
        const k = p.fov / a.h * 1.1; p.yaw -= dx * k; p.pitch = clamp(p.pitch + dy * k, -90, 90); this.look(p); return;
      }
      const r = this.root.getBoundingClientRect(), u = (e.clientX - r.left - a.x) / a.w * 2 - 1, v = (e.clientY - r.top - a.y) / a.h * 2 - 1, [y0, p0] = yawPitch(hold.spot);
      Object.assign(p, { yaw: this.pose.yaw, pitch: this.pose.pitch });
      for (let i = 0; i < 4; i++) { const [y1, p1] = yawPitch(toWorld(u, v, p, this.shape)); p.yaw += wrap(y0 - y1); p.pitch = clamp(p.pitch + p0 - p1, -89, 89); }      // the spot stays under the hand
      this.look(p);
    });
    const up = e => {
      const h = hold; hold = null; c.classList.remove("held");
      if (!h || h.moved || e.type === "pointercancel") return;
      const d = this.under(e); if (!d) return;
      const [yaw, pitch] = yawPitch(d);
      if (this.picking) { const near = this.s.thingsAt(this.reel.t).filter(o => Math.abs(wrap(o.yaw - yaw)) < o.w * .55 && Math.abs(o.pitch - pitch) < o.h * .55).sort((a, b) => a.h - b.h)[0]; this.s.follow(near || { yaw, pitch, t: this.reel.t }); }
      else if (this.map) this.look({ yaw: this.pose.yaw + wrap(yaw - this.pose.yaw), pitch: clamp(pitch, -90, 90) });
      else this.s.toggle();
    };
    c.addEventListener("pointerup", up); c.addEventListener("pointercancel", up);
    this.root.addEventListener("contextmenu", e => { e.preventDefault(); if (!this.s.values) return; this.reel.playing && this.reel.pause(); this.s.shotMenu({ x: e.clientX, y: e.clientY }); });
    c.addEventListener("wheel", e => { e.preventDefault(); const p = this.pose; this.look({ fov: clamp(p.fov * Math.exp(clamp(e.deltaY, -120, 120) * .0011), 20, 160) }); }, { passive: false });
  }
}
