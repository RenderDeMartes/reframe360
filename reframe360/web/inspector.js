// The right side: everything about the shot under the playhead, and the colours of the whole video.
import { api, base, button, clamp, el, icon, menu, say } from "./core.js";
import { MARK } from "./timeline.js";

// A slider with its number. value(): what it shows; input(x): it was moved.
export function slider(label, { min, max, step = 1, from = min, digits = 0, unit = "", value, input, mark, title, reset }) {
  const range = el("input", { type: "range", min, max, step, title: title || null, "aria-label": label }), box = el("input.num", { type: "text", inputMode: "decimal", "aria-label": label });
  const at = x => (x - min) / (max - min) * 100 + "%";
  const root = el("label.slide", { style: mark ? { "--mark": mark } : null }, el("span", { title: title || null }, label), box, range);
  range.style.setProperty("--from", at(from));
  root.update = () => { const x = value(); if (document.activeElement !== box) box.value = x.toFixed(digits) + unit; if (!root.held) { range.value = x; range.style.setProperty("--at", at(clamp(x, min, max))); } };
  range.addEventListener("input", () => { root.held = true; range.style.setProperty("--at", at(+range.value)); box.value = (+range.value).toFixed(digits) + unit; input(+range.value); });
  range.addEventListener("change", () => { root.held = false; root.update(); });
  range.addEventListener("dblclick", () => { if (reset !== undefined) { input(reset); setTimeout(root.update, 60); } });
  box.addEventListener("change", () => { const x = parseFloat(box.value.replace(",", ".")); if (Number.isFinite(x)) input(clamp(x, min, max)); box.blur(); setTimeout(root.update, 60); });
  box.addEventListener("focus", () => box.select());
  box.addEventListener("keydown", e => { if (e.key === "Enter") box.blur(); });
  root.update();
  return root;
}
export function choice(options, value, picked, label) {    // options: [value, text, title]
  const root = el("div.pick", { role: "group", "aria-label": label }, options.map(([v, text, title]) => button(text, () => { picked(v); root.update(); }, { title, data: { v: String(v) } })));
  root.update = () => { for (const b of root.children) b.setAttribute("aria-pressed", b.dataset.v === String(value())); };
  root.update();
  return root;
}
export function toggle(label, value, changed, hint) {
  const box = el("input", { type: "checkbox", onchange: () => changed(box.checked) }), root = el("label.switch", el("span", label, hint && el("small", hint)), box);
  root.update = () => { box.checked = value(); }; root.update();
  return root;
}

const LENSES = [
  ["Natural", { fov: 85, distance: .8, straight: .5 }, '<path d="M4 4h22v12H4z"/><path d="M4 11c7-1.500 15-1.500 22 0"/>', "Straight enough for faces and rooms, wide enough for places"],
  ["Wide", { fov: 112, distance: .85, straight: .3 }, '<path d="M2 3h26v14H2z"/><path d="M2 12c8-4 18-4 26 0"/>', "A lot of the scene, with a gentle curve"],
  ["Tight", { fov: 58, distance: .6, straight: .6 }, '<path d="M8 5h14v10H8z"/><circle cx="15" cy="10" r="2.500"/>', "Close to faces and details"],
  ["Planet", { fov: 145, distance: 1, straight: 0, pitch: -90, roll: 0 }, '<circle cx="15" cy="10" r="6"/><path d="M15 4V1.500M21 10h2.500M15 16v2.500M9 10H6.500"/>', "The whole world as a tiny planet"],
  ["Tunnel", { fov: 145, distance: 1, straight: 0, pitch: 90, roll: 0 }, '<path d="M2 2h26v16H2z"/><circle cx="15" cy="10" r="4.500"/><path d="M2 2l9.500 5M28 2l-9.500 5M2 18l9.500-5M28 18l-9.500-5"/>', "The sky as a hole in the middle"]];
const AIMS = [["me", "camera", "Camera", "Turns with the camera, like a normal lens on the stick"], ["world", "pin", "Place", "Stays on one spot, however the camera turns"], ["track", "target", "Subject", "Keeps a person or thing in the picture"]];
const SPEEDS = [.25, .5, 1, 2, 4, 8];

export class Inspector {
  constructor(studio) {
    this.s = studio; this.tab = "shot";
    this.tabs = choice([["shot", "Shot"], ["look", "Colour"]], () => this.tab, v => { this.tab = v; this.render(true); this.in.scrollTop = 0; }, "What to change");
    this.in = el("div.in"); this.root = el("aside.side.right", { "aria-label": "Settings" }, this.tabs, this.in);
  }
  // What the panel is made of. As long as this stays the same, only the values are refreshed: a slider in use is never replaced.
  form() { const s = this.s.plan.shots[this.s.shot]; return JSON.stringify([this.tab, this.s.shot, s.aim, s.track, !!s.to, !!s.keys, this.s.marks(), !!s.fill, !!s.skip, s.why, this.s.tracks.map(t => t.id + t.name), this.s.plan.shots.length, this.s.plan.look?.lut]); }
  render(all) {
    if (!this.s.plan || !this.s.values) return;
    const form = this.form();
    if (all || form !== this.was) { this.was = form; this.live = []; this.in.replaceChildren(...(this.tab === "shot" ? this.shot() : this.look()).filter(Boolean)); }
    for (const x of this.live) x.update();
  }
  add(x) { this.live.push(x); return x; }

  shot() {
    const S = this.s, i = S.shot, s = S.plan.shots[i], aim = s.aim || "me", pose = () => S.view.free || S.view.solved(true), set = (k, v) => S.adjust({ [k]: v }), own = (k, d) => () => S.plan.shots[S.shot]?.[k] ?? d;
    const mark = MARK[aim], track = S.tracks.find(t => t.id === s.track), kind = s.keys ? "keys" : s.to ? "move" : "still";
    const pick = (label, k, o) => this.add(slider(label, { ...o, value: () => pose()[k], input: v => set(k, v) }));
    const field = (label, k, d, o) => this.add(slider(label, { value: own(k, d), input: v => S.set(k, v), reset: d, ...o }));
    return [
      el("div.shot-head", el("h2", "Shot " + (i + 1), el("small", kind === "still" ? "" : kind === "move" ? "moving slowly" : "with keyframes")), button("", e => S.shotMenu(e.currentTarget), { icon: "more", cls: "quiet", title: "More" })),
      !S.info.photo && el("div.sec", el("h3", "The view follows"),
        el("div.pick.aims", AIMS.filter(([v]) => v !== "me" || !S.info.flat || aim === "me").map(([v, i2, text, title]) => { const b = button(text, e => S.aim(v, e.currentTarget), { icon: i2, title }); b.setAttribute("aria-pressed", aim === v); b.style.setProperty("--mark", MARK[v]); return b; })),
        aim === "track" && button(track ? track.name : "Lost: choose again", e => S.chooseTrack(e.currentTarget), { icon: "person", title: "Follow somebody else" })),
      el("div.sec", el("h3", "Lens"),
        el("div.lenses", LENSES.map(([name, p, art, title]) => { const v = el("svg:svg.i", { viewBox: "0 0 30 20" }); v.innerHTML = art; return this.add(Object.assign(el("button", { type: "button", title, onclick: () => S.lens(p) }, v, name), { update() { const q = pose(); this.setAttribute("aria-pressed", ["fov", "distance", "straight"].every(k => Math.abs(q[k] - p[k]) < (k === "fov" ? .6 : .02)) && (p.pitch === undefined ? Math.abs(q.pitch) < 80 : Math.abs(q.pitch - p.pitch) < 5)); } })); })),
        pick("Field of view", "fov", { min: 20, max: 160, unit: "°", mark, title: "How much the picture shows. The mouse wheel over the picture does the same." }),
        pick("Curve", "distance", { min: 0, max: 1, step: .01, digits: 2, title: "0 is a plain lens, 1 the round 360 look" }),
        pick("Straight lines", "straight", { min: 0, max: 1, step: .01, digits: 2, title: "Keeps buildings and door frames upright" }),
        pick("Tilt", "roll", { min: -45, max: 45, from: 0, step: .5, digits: 1, unit: "°", title: "Turns the picture" })),
      el("div.sec", el("h3", "Movement"),
        choice([["still", "Still", "The camera stays put"], ["move", "Slow move", "Glides from one view to another over the whole shot"], ["keys", "Keyframes", "The camera goes from one view to the next, as many as you like"]], () => kind, v => S.moveKind(v), "Movement"),
        kind === "move" && el("div.ends", button("Start view", () => S.goEnd(0), { title: "Go to the start of the shot and change it there", "aria-pressed": S.nearStart }), button("End view", () => S.goEnd(1), { title: "Go to the end of the shot and change it there", "aria-pressed": !S.nearStart })),
        kind === "move" && el("p.note", "Go to one end, look where you want, then press Enter."),
        kind === "keys" && el("div.keys", S.marks(i).map(({ n, t }) => this.add(Object.assign(button(S.when(t), () => S.goMark(i, n), { icon: "key", cls: "quiet num", title: "Go to this keyframe. Right-click to remove it.", oncontextmenu: e => { e.preventDefault(); menu({ x: e.clientX, y: e.clientY }, [["Remove this keyframe", () => S.dropKey(n), "bin"]]); } }), { update() { this.setAttribute("aria-pressed", S.mark?.n === n); } }))), button("Add here", () => S.addKey(), { icon: "plus", title: "A keyframe at the playhead (K)" })),
        kind === "keys" && el("p.note", "Go to a moment, turn the picture, then right-click it and add a keyframe."),
        aim !== "world" && field("Smooth", "smooth", .5, { min: 0, max: 3, step: .05, digits: 2, unit: " s", title: "How lazily the view follows. More is calmer." }),
        aim === "track" && this.add(toggle("Zoom by itself", () => !!S.plan.shots[S.shot]?.fill, on => S.set("fill", on ? .5 : undefined), "Keeps the subject the same size")),
        s.fill && field("Size in the picture", "fill", .5, { min: .05, max: .95, step: .01, digits: 2, mark }),
        !S.info.photo && !S.info.flat && field("Bank with the camera", "lean", 0, { min: 0, max: 1, step: .01, digits: 2, title: "0 keeps the horizon level, 1 leans with the camera, for action" })),
      el("div.sec", el("h3", "Time"),
        i > 0 && field("Swing in", "transition", 1.2, { value: () => S.swingIn(S.shot), min: 0, max: 5, step: .1, digits: 1, unit: " s", title: "How long the camera takes to swing over from the shot before. 0 is a hard cut." }),
        this.add(choice([...new Set([...SPEEDS, s.speed ?? 1])].sort((a, b) => a - b).map(x => [x, x + "×"]), own("speed", 1), v => S.set("speed", v), "Speed")),
        this.add(toggle("Leave out of the video", () => !!S.plan.shots[S.shot]?.skip, () => S.skip()))),
      s.why && el("p.note", s.why)];
  }

  look() {
    const S = this.s, L = S.plan.look || {}, field = (label, k, min = -1, o = {}) => this.add(slider(label, { min, max: 1, step: .01, digits: 2, from: 0, reset: 0, ...o, value: () => S.plan.look?.[k] ?? 0, input: v => S.colour({ [k]: v }) }));
    const see = button("Hold to compare", null, { icon: "eye", title: "Shows the video without these colours while you hold it" });
    see.onclick = null; for (const [k, on] of [["pointerdown", true], ["pointerup", false], ["pointerleave", false]]) see.addEventListener(k, () => { S.view.plain = on; S.view.dirty(); });
    return [
      el("div.sec", el("div.ends", button("Balance", async () => { const d = await api("colour", { path: S.info.path }); S.colour({ ...d.look }); say("Brightness and colours balanced"); }, { icon: "wand", title: "Sets light and white balance from the clip itself" }), button("Reset", () => S.colour(null), { icon: "undo", title: "Back to the colours of the camera" })), see),
      el("div.sec", el("h3", "Light"), field("Exposure", "ev", -2, { max: 2 }), field("Contrast", "contrast"), field("Lights", "lights"), field("Darks", "darks")),
      el("div.sec", el("h3", "Colour"), field("Warmth", "warmth", -1, { title: "Blue to the left, orange to the right" }), field("Tint", "tint", -1, { title: "Green to the left, magenta to the right" }), field("Vibrance", "vibrance", -1, { title: "Lifts the pale colours first and is gentle with skin" }), field("Saturation", "saturation")),
      el("div.sec", el("h3", "Film"),
        button(L.lut ? base(L.lut) : "Load a .cube look", async e => { const got = await api("pick", { what: "cube" }); if (got.path) await S.lut(got.path); }, { icon: "folder", title: "A colour table (LUT) from any grading program" }),
        L.lut && this.add(slider("Strength", { min: 0, max: 1, step: .01, digits: 2, value: () => S.plan.look?.lutMix ?? 1, input: v => S.colour({ lutMix: v }), reset: 1 })), L.lut && button("Remove it", () => S.colour({ lut: undefined, lutMix: undefined }), { icon: "close", cls: "quiet" }),
        field("Fade", "fade", 0), field("Vignette", "vignette", 0), field("Sharpen", "sharpen", 0, { title: "Only visible in the finished video" }),
        this.add(slider("Motion blur", { min: 0, max: 1, step: .01, digits: 2, title: "Natural blur when the camera swings fast. Only visible in the finished video.", value: () => S.plan.blur ?? .5, input: v => S.all("blur", v), reset: .5 })))];
  }
}
