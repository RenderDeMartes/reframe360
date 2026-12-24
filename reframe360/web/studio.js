// One clip on the table: its edit, everything known about it, and what the keyboard does. The parts of the page around it
// (picture, timeline, settings, side panel) only show this and call its methods.
import { Trouble, api, button, clamp, clock, el, later, latest, lettering, many, menu, numbers, on, say, when, wrap } from "./core.js";
import { Panels, autoDialog, exportDialog, keysDialog } from "./panels.js";
import { Inspector } from "./inspector.js";
import { Timeline } from "./timeline.js";
import { POSE, Viewer } from "./viewer.js";

const SHAPES = [["16:9", 17, 10, "Wide, for YouTube and TV"], ["9:16", 9, 16, "Tall, for Shorts, Reels and TikTok"], ["1:1", 13, 13, "Square"], ["4:5", 12, 15, "Portrait, for Instagram"], ["4:3", 16, 12, "Classic"], ["21:9", 20, 8.5, "Cinema"]];
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const bytes = text => text ? Uint8Array.from(atob(text), c => c.charCodeAt(0)) : null;

export class Studio {
  constructor(app, path) {
    Object.assign(this, { app, path, past: [], future: [], tracks: [], people: null, transcript: null, peaks: null, chat: [], things: null, wanted: new Map(), shown: -1 });
    this.view = new Viewer(this); this.line = new Timeline(this); this.inspector = new Inspector(this); this.panels = new Panels(this);
    this.root = el("main.studio", this.panels.root, this.view.root, this.inspector.root, this.line.root);
    this.solve = latest(plan => this.solving(plan));
    this.store = later(() => this.saving(), 350);
    this.nudge = latest(pose => this.edit("frame", { t: this.t, pose }, "pose " + Object.keys(pose)));
    this.moveKey = latest((...a) => this.movingKey(...a));
    this.refresh = later(() => this.reload(), 120);
    this.report = later(() => this.telling(), 500);
    this.keys = e => this.key(e); addEventListener("keydown", this.keys);
    this.off = [on("clip", e => this.changed(e)), on("job", e => this.job(e.job))];
  }

  // --- opening and closing ---
  async open(t) {
    this.view.message.textContent = "Opening the clip";
    const info = await api("open", { path: this.path }); if (this.gone) return;
    this.path = info.path; this.info = info; this.plan = info.plan; this.saved = JSON.stringify(info.plan); this.take(info);
    this.top();
    await Promise.all([this.view.open(info), this.solve(this.plan), lettering]); if (this.gone) return;
    this.view.message.textContent = info.preview ? "" : "Making a preview of this clip first. This happens once.";
    if (t) this.seek(t);
    this.line.scale(0); this.inspector.render(true); this.panels.render(); this.view.place(); this.view.dirty();
    if (info.preview && !t) this.view.unfold();
    this.busy();
  }
  close() { this.gone = true; if (this.unsaved) this.saving(); removeEventListener("keydown", this.keys); this.off.forEach(f => f()); this.view.close(); this.line.close(); }
  take(info) {
    Object.assign(this, { tracks: info.tracks, people: info.people, transcript: info.transcript, peaks: bytes(info.sound), chat: info.chat, made: info.made });
  }
  async reload() {                                      // something about the clip was measured or changed in the meantime
    const info = await api("open", { path: this.path, prepare: false }); if (this.gone) return;
    const old = this.info; this.info = info; this.take(info);
    if (info.preview && !old.preview) { await this.view.open(info); this.view.message.textContent = ""; } else if (info.joined && !same(info.lens, old.lens) || info.joined !== old.joined) await this.view.rejoin(info.lens);
    if (!info.saved && !this.past.length && !same(info.plan, this.plan)) { this.plan = info.plan; this.saved = JSON.stringify(info.plan); }      // nobody edited yet: start with the better beginning
    await this.solve(this.plan);
    this.panels.render();
    for (const [id, f] of this.wanted) if (f.done) { this.wanted.delete(id); this.arrived(f); }
  }
  async changed({ path, what }) {
    if (path !== this.path || !this.info) return;
    if (what.includes("plan")) {
      const d = await api("plan", { path }), text = JSON.stringify(d.plan);
      if (text !== this.saved) { this.saved = text; this.past.push(this.plan); this.future = []; this.put(d.plan); say(this.whose(d.plan), "", ["Undo", () => this.undo()]); }
    }
    if (what.some(w => w !== "plan")) this.refresh();
  }
  whose(plan) {                                         // who changed the edit just now
    const j = [...this.app.jobs.values()].findLast(j => j.path === this.path && ["auto", "claude"].includes(j.kind) && (!j.ended || Date.now() / 1000 - j.ended < 8));
    return j?.kind === "auto" ? `Auto edit made ${many(plan.shots.length, "shot")}` : j ? "Claude changed the edit" : "The edit was changed";
  }
  job(j) {
    if (j.path !== this.path) return;
    const f = this.wanted.get(j.id);
    if (f && j.state === "done") { f.done = j.result; this.refresh(); }
    if (f && ["failed", "stopped"].includes(j.state)) this.wanted.delete(j.id);
    if (j.state === "failed") say(j.title + " did not work: " + j.error, "bad");
    this.busy(); this.panels.job(j);
  }
  busy() {
    const now = [...this.app.jobs.values()].filter(j => j.path === this.path && ["working", "queued"].includes(j.state) && j.kind !== "export"), box = this.view.doing;
    box.hidden = !now.length;
    box.replaceChildren(...now.slice(0, 3).map(j => el("div", el("div.line", { style: { display: "flex", "align-items": "center", gap: "8px" } }, el("span", { style: { flex: 1 } }, j.state === "queued" ? j.title + ": waiting" : j.note || j.title), j.kind !== "prepare" && button("", () => api("stop", { id: j.id }), { icon: "stop", cls: "quiet", title: "Stop" })), el("div.bar", el("i", { style: { "--p": j.progress * 100 + "%" } })))));
  }
  top() {
    const { info } = this, w = when(info.when, info.name);
    this.shapes = el("div.pick.shapes", { role: "group", "aria-label": "Shape of the picture" }, SHAPES.map(([v, a, b, title]) => button("", () => { this.all("aspect", v); this.view.place(); }, { title: `${v}. ${title}`, data: { v } })));
    [...this.shapes.children].forEach((b, i) => b.append(el("i", { style: { width: SHAPES[i][1] + "px", height: SHAPES[i][2] + "px" } })));
    this.undoButton = button("", () => this.undo(), { icon: "undo", cls: "quiet", title: "Undo (Ctrl + Z)" }); this.redoButton = button("", () => this.redo(), { icon: "redo", cls: "quiet", title: "Redo (Ctrl + Shift + Z)" });
    this.app.top([el("div.title", el("h1", w.both), el("span", `${info.name}${info.flat ? "" : ", " + info.model}`))],
      [this.undoButton, this.redoButton, this.shapes], [button("Auto edit", () => autoDialog([info.path], info), { icon: "wand", title: "Edit this clip automatically" }), this.exportButton = button("Export", () => exportDialog(this), { icon: "export", cls: "go", title: "Make the finished video (E)" })]);
    this.buttons();
  }
  buttons() { if (!this.shapes) return; this.undoButton.disabled = !this.past.length; this.redoButton.disabled = !this.future.length; for (const b of this.shapes.children) b.setAttribute("aria-pressed", b.dataset.v === (this.plan.aspect || "16:9")); }

  // --- time ---
  get t() { return this.view.reel.t; }
  get shot() { return this.at(this.t); }
  at(t) { const s = this.plan.shots; let i = s.length - 1; while (i > 0 && s[i].start > t + .008) i--; return i; }
  end(i) { return this.plan.shots[i + 1]?.start ?? this.info.seconds; }
  when(t) { return clock(t, 1); }
  swing(i) {                                            // the camera swings into shot i, or still into the one it was cut from (as plan.swing in Python). -> [when it began, how long it takes]
    const s = this.plan.shots, long = n => s[n].transition ?? 1.2, on = n => s[n]?.goes_on && !long(n); let a = i, b = i; while (a && on(a)) a--; while (on(b + 1)) b++;
    return [s[a].start, !a ? 0 : s[b + 1]?.goes_on === undefined ? Math.min(long(a), this.end(b) - s[a].start) : long(a)];
  }
  swingIn(i) { const s = this.plan.shots[i], [from, long] = this.swing(i); return s.goes_on && !s.transition ? Math.max(from + long - s.start, 0) : s.transition ?? 1.2; }
  seek(t) { this.view.steady = false; if (this.view.free && this.at(t) !== this.shot) this.view.leave(); this.view.reel.seek(t); }
  toggle() { const r = this.view.reel; if (!this.info?.preview) return; if (r.playing) r.pause(); else { this.view.steady = false; if (this.view.free && !this.view.map) this.view.leave(); this.view.intro = null; r.speed(this.plan.shots[this.shot].speed ?? 1); r.play(); } }
  step(frames) { this.view.reel.playing && this.view.reel.pause(); this.seek((Math.round(this.t * this.info.fps) + frames) / this.info.fps); }
  cut(way) { const cuts = [...this.plan.shots.map(s => s.start), this.info.seconds], t = this.t; const to = way > 0 ? cuts.find(c => c > t + .02) : cuts.findLast(c => c < t - .02); if (to !== undefined) this.seek(to); }
  moved() {                                             // another moment is on the screen
    if (!this.plan) return;
    const r = this.view.reel, i = this.shot;
    if (r.playing) this.flow(i);
    this.line.place(); this.panels.moved(this.t); this.view.free && this.offer();
    if (i !== this.shown) { this.shown = i; this.line.now(); this.inspector.render(); } else if (!r.playing) this.inspector.render();
    this.report();
  }
  flow(i) {                                             // parts that are left out, and the speed of each shot
    const r = this.view.reel, shots = this.plan.shots;
    if (shots[i].skip) { let k = i; while (shots[k]?.skip) k++; if (k >= shots.length) { r.pause(); return; } r.seek(shots[k].start); i = k; }
    r.speed(shots[i].speed ?? 1);
  }

  // --- changing the edit ---
  // group: changes of the same group shortly after each other are one step for undo
  change(plan, group) {
    if (same(plan, this.plan)) return;
    const now = performance.now();
    if (!group || group !== this.group || now - this.grouped > 1500) { this.past.push(this.plan); if (this.past.length > 300) this.past.shift(); this.future = []; }
    this.group = group; this.grouped = now;
    this.put(plan); this.unsaved = true; this.store();
  }
  put(plan) { this.plan = plan; this.colours(); this.line.render(); this.buttons(); this.view.place(); this.panels.moved(this.t); return this.solve(plan); }
  undo() { if (!this.past.length) return; this.future.push(this.plan); this.group = null; this.put(this.past.pop()); this.unsaved = true; this.store(); }
  redo() { if (!this.future.length) return; this.past.push(this.plan); this.group = null; this.put(this.future.pop()); this.unsaved = true; this.store(); }
  async solving(plan) {
    let d; try { d = new Float32Array(await (await api("solve", { path: this.path, plan }, true)).arrayBuffer()); } catch (e) { say(e.message, "bad"); return; }
    if (this.gone) return;
    this.values = d.subarray(0, d.length / 2); this.own = d.subarray(d.length / 2);
    this.view.dirty(); this.line.render(); this.inspector.render();
  }
  async saving() {
    this.unsaved = false;
    try { const text = JSON.stringify((await api("save", { path: this.path, plan: this.plan, mend: true })).plan); this.saved = text; if (!this.gone) this.info.saved = true; } catch (e) { say("The edit could not be saved: " + e.message, "bad"); }
  }
  async edit(name, args, group) { const { plan } = await api(name, { path: this.path, plan: this.plan, ...args }); if (!this.gone) this.change(plan, group); return plan; }
  local(i, change, group) { const shots = this.plan.shots.map((s, k) => { if (k !== i) return s; const n = { ...s, ...change }; for (const x in n) if (n[x] === undefined) delete n[x]; return n; }); this.change({ ...this.plan, shots }, group); }
  set(k, v) { this.view.steady = k !== "transition"; this.local(this.shot, { [k]: v, ...(k === "transition" && this.plan.shots[this.shot].goes_on && { goes_on: false }) }, `${this.shot} ${k}`); }
  all(k, v) { this.change({ ...this.plan, [k]: v }, k); }
  colour(change) { const look = { ...(change && this.plan.look), ...change }; for (const k in look) if (look[k] === undefined || (look[k] === 0 && k !== "lutMix")) delete look[k]; const plan = { ...this.plan, look }; if (!Object.keys(look).length) delete plan.look; this.change(plan, change && "look " + Object.keys(change)); }
  async lut(path) { await numbers("lut", { path }); this.colour({ lut: path, lutMix: 1 }); }
  async colours() {                                     // the colour table of the edit, for the picture
    const path = this.plan.look?.lut || null; if (path === this.lutted) return;
    this.lutted = path;
    try { const d = path && await numbers("lut", { path }); this.view.sphere?.table(d); } catch (e) { say(e.message, "bad"); this.view.sphere?.table(null); }
    this.view.dirty();
  }

  // --- framing ---
  adjust(pose) { if (this.view.free) this.view.look(pose); else { this.view.steady = true; this.nudge(pose); } }
  get pose() { return this.view.free || this.view.solved(true, Math.round(this.t * this.info.fps)); }      // the view that was turned by hand, or else what the shot shows at the playhead
  marks(i = this.shot) { const s = this.plan.shots[i], end = this.end(i); return (s.keys || []).map((k, n) => ({ n, t: k.t })).filter(k => k.t > s.start - .008 && k.t < end + .008).map(({ n, t }) => ({ n, t: Math.min(t, end - 1 / this.info.fps) })); }      // keyframes in this shot; those on the other side of a cut are not shown, one at the very end is on the last picture
  get mark() { return this.marks().find(k => Math.abs(k.t - this.t) <= .6 / this.info.fps); }      // the keyframe under the playhead
  goMark(i, n) { this.seek(Math.min(this.plan.shots[i].keys[n].t, this.end(i) - 1.01 / this.info.fps)); }
  get nearStart() { const s = this.plan.shots[this.shot]; return this.t - s.start <= (this.end(this.shot) - s.start) / 2; }
  looked() { this.offer(); this.inspector.render(); this.report(); }      // the picture was turned by hand, or let go
  offer() {                                             // what can be done with this view
    const v = this.view, s = this.plan.shots[this.shot], here = s.keys ? (this.mark ? "Change this keyframe" : "Add keyframe") : s.to ? (this.nearStart ? "Use as start view" : "Use as end view") : "Use for this shot", key = (v.free ? here : "") + v.picking;
    if (key !== this.barred) {
      this.barred = key; v.bar.hidden = !v.free && !v.picking; v.bar.classList.toggle("follow", v.picking); this.exportButton?.classList.toggle("go", !v.free || v.picking);      // one orange button at a time: the next thing to do
      v.bar.replaceChildren(...(v.picking ? [el("span", "Click on who or what to follow"), button("", () => v.pick(false), { icon: "close", cls: "quiet", title: "Stop choosing (Esc)" })]
        : v.free ? [button(here, () => this.use(), { cls: "go", title: "The shot shows what you are looking at now (Enter)" }), button("New shot here", () => this.fresh(), { title: "A cut here, and a new shot with this view (N)" }), !s.keys && button("Add keyframe", () => this.addKey(), { title: "The camera moves to this view (K)" }), button("", () => v.leave(), { icon: "close", cls: "quiet", title: "Go back to the edit (Esc)" })].filter(Boolean) : []));
    }
  }
  async use() {
    const v = this.view; if (!v.free) return;
    const s = this.plan.shots[this.shot], i = this.shot, at = s.to && !s.keys ? (this.nearStart ? s.start : this.end(i) - 1.01 / this.info.fps) : this.t;
    await this.edit("frame", { t: at, pose: v.free }); await this.solve(this.plan);
    if (at !== this.t) this.seek(at);
    v.steady = true; v.leave();
  }
  async fresh() {
    const v = this.view; if (!v.free) return this.split();
    if (this.t - this.plan.shots[this.shot].start < 2.5 / this.info.fps) return this.use();      // there is a cut here already
    await this.edit("split", { t: this.t, pose: v.free }); await this.solve(this.plan); v.steady = true; v.leave();
  }
  async split() { await this.edit("split", { t: this.t }); }
  async remove() { if (this.plan.shots.length > 1) await this.edit("remove", { shot: this.shot }); }
  move(i, t) { const gap = 4 / this.info.fps; this.local(i, { start: +clamp(t, this.plan.shots[i - 1].start + gap, this.end(i) - gap).toFixed(3) }, "move " + i); }
  skip() {
    const s = this.plan.shots[this.shot];
    if (!s.skip && this.plan.shots.filter(x => !x.skip).length < 2) return say("At least one shot has to stay in the video.");
    this.local(this.shot, { skip: s.skip ? undefined : true });
  }
  async lens(p) {                                       // one of the ready-made lenses
    if (this.view.free) return this.view.look(p);
    const round = p.pitch !== undefined, was = Math.abs(this.view.solved(true).pitch) > 75, pose = { ...p, ...(!round && was ? { pitch: 0, roll: 0 } : {}) }; let plan = this.plan;
    if (round && (plan.shots[this.shot].aim || "me") !== "world") ({ plan } = await api("aim", { path: this.path, plan, shot: this.shot, t: this.t, to: "world" }));
    this.view.steady = true; this.change((await api("frame", { path: this.path, plan, t: this.t, pose })).plan);
  }
  async moveKind(kind) {
    const i = this.shot, now = this.pose; this.view.steady = true;
    if (kind === "keys") return this.addKey();
    const { plan } = await api("frame", { path: this.path, plan: this.plan, t: this.t, pose: now, where: "all" });
    if (kind === "move") plan.shots[i].to = { fov: Math.max(20, Math.round((plan.shots[i].fov ?? 80) * .82)) };
    this.change(plan); if (kind === "move") say("The view now closes in slowly. Go to the end view to change where it ends.");
  }
  goEnd(k) { const i = this.shot, s = this.plan.shots[i]; this.view.leave(); this.view.reel.playing && this.view.reel.pause(); this.seek(k ? this.end(i) - 1.01 / this.info.fps : s.start); this.view.steady = true; this.view.dirty(); this.inspector.render(true); }
  async addKey() {
    const v = this.view, first = !this.plan.shots[this.shot].keys; v.steady = true;
    await this.edit("frame", { t: this.t, pose: this.pose, where: "key" }); await this.solve(this.plan); v.leave();
    if (first) say(this.marks().length > 1 ? "The camera now moves to this view. Drag the diamonds in the timeline to change when." : "Keyframe added. Go to another moment, turn the picture, and add the next one.");
  }
  async dropKey(n) { this.view.steady = true; await this.edit("drop_key", { shot: this.shot, key: n }); }
  async movingKey(from, i, n, t) {                      // from: the edit as it was when the keyframe was picked up
    const { plan, t: to } = await api("move_key", { path: this.path, plan: from, shot: i, key: n, t }); if (this.gone) return;
    this.change(plan, `key ${i} ${n}`); this.seek(to);
  }
  // n: the keyframe it is about, if any
  shotMenu(at, n = this.mark?.n) {
    const i = this.shot, s = this.plan.shots[i], none = n === undefined, pose = Object.fromEntries(["fov", "distance", "straight", "roll", "smooth", "lean", "fill"].filter(k => s[k] !== undefined).map(k => [k, s[k]]));
    menu(at, [(none || !!this.view.free) && [none ? "Add keyframe here" : "Change this keyframe", () => this.addKey(), "key", "K"], !none && ["Remove this keyframe", () => this.dropKey(n), "bin"], null,
      ["Split here", () => this.split(), "split", "S"], ["Remove this shot", this.plan.shots.length > 1 && (() => this.remove()), "bin", "Del"], [s.skip ? "Take back into the video" : "Leave out of the video", () => this.skip(), "cut", "X"], null,
      ["Use this lens for every shot", this.plan.shots.length > 1 && (() => this.change({ ...this.plan, shots: this.plan.shots.map(x => Math.abs(x.pitch ?? 0) > 75 ? x : { ...x, ...pose }) })), "copy"], ["Earlier edits", () => this.earlier(at), "undo"], ["Start over with one shot", () => this.change({ ...this.plan, shots: [{ ...s, start: 0, skip: undefined }].map(({ skip, transition, goes_on, ...x }) => x) }), "undo"], null, ["Keyboard", () => keysDialog(), "keyboard", "?"]]);
  }

  async earlier(at) {                                   // edits that an auto edit or Claude replaced
    const { plans } = await api("earlier", { path: this.path });
    if (!plans.length) return say("There are none yet. An edit is kept here when Auto edit or Claude replaces it.");
    menu(at, plans.slice(0, 12).map(p => [`Before ${p.before}, ${new Date(p.at * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}`, () => { this.change(p.plan); say("The earlier edit is back", "", ["Undo", () => this.undo()]); }, "undo", many(p.shots, "shot")]));
  }

  // --- what a shot follows ---
  aimName(s) { if (Math.abs(s.pitch ?? 0) > 80 && (s.aim || "me") === "world") return s.pitch < 0 ? "Planet" : "Tunnel"; return s.aim === "world" ? "Place" : s.aim === "track" ? this.tracks.find(t => t.id === s.track)?.name || "Subject" : "Camera"; }
  async aim(to, from) { if (to === "track") return this.tracks.length === 1 && this.plan.shots[this.shot].aim !== "track" ? this.aimAt(this.tracks[0].id) : this.chooseTrack(from); this.view.steady = true; await this.edit("aim", { shot: this.shot, t: this.t, to }); }
  async aimAt(id, t = this.t) { this.view.steady = true; this.view.leave(); await this.edit("aim", { shot: this.at(t), t, to: "track", track: id }); }
  chooseTrack(from) {
    const rest = (this.people || []).filter(p => !this.tracks.some(t => t.id === p.id));
    menu(from, [...this.tracks.map(t => [t.name, () => this.aimAt(t.id), "target"]), ...(this.tracks.length && rest.length ? [null] : []), ...rest.map(p => [p.name, () => this.follow({ person: p.id, name: p.name }), "person", "follow"]), ...(this.tracks.length + rest.length ? [null] : []), ["Click on it in the picture", () => this.view.pick(true), "plus"]]);
  }
  async follow(o) {                                     // a person, a recognised thing, or just a spot
    this.view.pick(false);
    if (o.mine) return this.aimAt(o.id);
    const t = this.t, args = o.person ? { person: o.person } : { t: o.t, yaw: o.yaw, pitch: o.pitch, size: o.size, name: o.name && this.free_name(o.name) };
    const { job } = await api("follow_subject", { path: this.path, ...args });
    this.wanted.set(job, { t, name: o.name });
    say(`Following ${o.name ? o.name : "it"} through the clip. The shot looks there as soon as that is done.`);
  }
  free_name(name) { let n = name, k = 2; while (this.tracks.some(t => t.name === n)) n = `${name} ${k++}`; return n; }
  async arrived({ done, t }) { await this.aimAt(done, t); say(`Shot ${this.at(t) + 1} now follows ${this.tracks.find(x => x.id === done)?.name || "it"}`, "", ["Undo", () => this.undo()]); }
  spot(track, t) {                                      // where a followed subject is: [yaw, pitch, height] or null
    const p = track.points; if (!p?.length || t < p[0][0] - .05 || t > p.at(-1)[0] + .05) return null;
    let a = 0, b = p.length - 1; while (b - a > 1) { const m = (a + b) >> 1; p[m][0] <= t ? a = m : b = m; }
    const x = p[a], y = p[b]; if (x[1] === null || y[1] === null) return null;
    const k = clamp((t - x[0]) / (y[0] - x[0] || 1), 0, 1); return [x[1] + wrap(y[1] - x[1]) * k, x[2] + (y[2] - x[2]) * k, x[3] + (y[3] - x[3]) * k];
  }
  async needThings() { if (this.things?.moments.length) return; this.things = await api("things", { path: this.path }); if (!this.things.moments.length) say("People and things are not recognised yet, but you can click anywhere."); this.view.dirty(); }
  thingsAt(t) {
    const m = this.things?.moments; if (!m?.length) return [];
    const [s, found] = m.reduce((a, b) => Math.abs(b[0] - t) < Math.abs(a[0] - t) ? b : a); if (Math.abs(s - t) > this.things.every) return [];
    return found.map(([name, , yaw, pitch, w, h], i) => ({ id: `${name} ${i}`, name: name[0].toUpperCase() + name.slice(1), yaw, pitch, w, h, t: s, size: Math.max(w, h) }));
  }

  // --- keyboard ---
  key(e) {
    if (e.target.matches("input:not([type=range],[type=checkbox]), textarea, select") || document.querySelector("dialog, .menu") || !this.info || !this.values) return;
    const ctrl = e.ctrlKey || e.metaKey, k = e.key.length === 1 ? e.key.toLowerCase() : e.key, v = this.view, s = e.shiftKey, map = ctrl ? { z: () => s ? this.redo() : this.undo(), y: () => this.redo() } : {
      " ": () => this.toggle(), ArrowLeft: () => this.step(s ? -this.info.fps : -1), ArrowRight: () => this.step(s ? this.info.fps : 1), ArrowUp: () => this.cut(-1), ArrowDown: () => this.cut(1), Home: () => this.seek(0), End: () => this.seek(this.info.seconds), j: () => this.seek(this.t - 5), l: () => this.seek(this.t + 5),
      s: () => this.split(), Delete: () => this.remove(), Backspace: () => this.remove(), x: () => this.skip(), Enter: () => this.use(), n: () => this.fresh(), k: () => this.addKey(), Escape: () => v.picking ? v.pick(false) : v.free ? v.leave() : v.map && v.flat(false), f: () => this.info.photo || v.pick(!v.picking), m: () => v.flat(!v.map), g: () => { v.thirds = !v.thirds; v.dirty(); }, e: () => exportDialog(this), "?": () => keysDialog() };
    if (e.target.matches("button, input") && [" ", "Enter"].includes(k)) return;
    if (e.target.matches("input[type=range]") && k.startsWith("Arrow")) return;
    const go = map[k]; if (!go) return;
    e.preventDefault(); Promise.resolve(go()).catch(x => say(x.message, "bad"));
  }

  telling() { if (this.gone || !this.values) return; const v = this.view, pose = v.free || v.solved(v.steady); api("here", { path: this.path, t: +this.t.toFixed(3), shot: this.shot, view: Object.fromEntries(POSE.map(k => [k, +pose[k].toFixed(2)])), looking_around: !!v.free, playing: v.reel.playing }).catch(x => { if (!(x instanceof Trouble)) throw x; }); }
}
