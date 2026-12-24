// The dial: where the picture looks. Outside, a compass that turns with the view: what is at the top is straight ahead.
// Inside, the horizon of an aircraft: sky, ground, and the frame of the picture against them.
import { VALUES, clamp, el, style, wrap } from "./core.js";

const SIZE = 144, RIM = 70, DISC = 47, MID = (RIM + DISC) / 2, RAD = Math.PI / 180, SCALE = DISC / 62;     // SCALE: pixels per degree inside

export class Dial {
  // turned(pose): the person moved the dial. reset(): they double-clicked it.
  constructor(turned, reset) {
    this.canvas = el("canvas", { width: SIZE * 2, height: SIZE * 2, title: "Where the picture looks. Drag the ring to turn, the middle to tilt and bank. Double-click to look ahead again." });
    this.words = el("div.num");
    this.root = el("div.dial", this.canvas, this.words);
    const at = e => { const r = this.canvas.getBoundingClientRect(); return [e.clientX - r.left - SIZE / 2, e.clientY - r.top - SIZE / 2]; };
    let from = null;
    this.canvas.addEventListener("pointermove", e => {
      const [x, y] = at(e);
      if (!from) { this.canvas.style.cursor = Math.hypot(x, y) > DISC ? "grab" : "move"; return; }
      const pose = { ...from.pose };
      if (from.ring) {
        from.turned += wrap(Math.atan2(y, x) / RAD - from.angle); from.angle = Math.atan2(y, x) / RAD;
        pose.yaw -= from.turned;
      } else {
        pose.pitch = clamp(pose.pitch + (y - from.y) / SCALE * .6, -90, 90);
        if (Math.abs(x - from.x) > 10 || from.banked) { from.banked = true; pose.roll = clamp(pose.roll + (x - from.x) * .5, -180, 180); if (Math.abs(pose.roll) < 2.5) pose.roll = 0; }
      }
      turned(pose);
    });
    this.canvas.addEventListener("pointerdown", e => {
      if (e.button || !this.last) return;
      const [x, y] = at(e);
      from = { x, y, ring: Math.hypot(x, y) > DISC, angle: Math.atan2(y, x) / RAD, turned: 0, pose: { ...this.last.pose } };
      this.canvas.setPointerCapture(e.pointerId);
    });
    for (const k of ["pointerup", "pointercancel"]) this.canvas.addEventListener(k, () => { from = null; });
    this.canvas.addEventListener("dblclick", reset);
  }

  // marks: [{yaw, colour, lens}] things to find on the ring
  draw(pose, shape, marks) {
    this.last = { pose };
    const c = this.canvas.getContext("2d"), at = a => [Math.sin(a * RAD), -Math.cos(a * RAD)];
    c.setTransform(2, 0, 0, 2, SIZE, SIZE); c.clearRect(-SIZE, -SIZE, 2 * SIZE, 2 * SIZE);
    c.fillStyle = style("sheet"); c.beginPath(); c.arc(0, 0, RIM, 0, 7); c.fill();
    // how much of the world the picture shows
    const half = clamp(Math.atan(Math.tan(Math.min(pose.fov, 178) * RAD / 2) * shape) / RAD * (1 + pose.distance * .55), 4, 180);
    c.fillStyle = style("orange") + "52"; c.beginPath(); c.arc(0, 0, RIM, (-90 - half) * RAD, (-90 + half) * RAD); c.arc(0, 0, DISC, (-90 + half) * RAD, (-90 - half) * RAD, true); c.fill();
    c.strokeStyle = style("dim"); c.lineWidth = 1;
    for (let a = 0; a < 360; a += 15) {
      const [x, y] = at(a - pose.yaw);
      const long = a % 45 === 0 ? 7 : 4; if (a % 90 === 0) continue;      // a number stands there
      c.beginPath(); c.moveTo(x * (RIM - 2), y * (RIM - 2)); c.lineTo(x * (RIM - 2 - long), y * (RIM - 2 - long)); c.stroke();
    }
    // sky and ground
    c.save(); c.beginPath(); c.arc(0, 0, DISC, 0, 7); c.clip(); c.rotate(pose.roll * RAD);
    const level = pose.pitch * SCALE;
    c.fillStyle = "#4aa3e0"; c.fillRect(-90, -200, 180, 200 + level); c.fillStyle = "#a9692a"; c.fillRect(-90, level, 180, 300);
    c.fillStyle = "#fff"; c.fillRect(-90, level - .75, 180, 1.5);
    c.globalAlpha = .55; for (let p = -75; p <= 75; p += 15) if (p) c.fillRect(p % 30 ? -5 : -10, level - p * SCALE - .5, p % 30 ? 10 : 20, 1);
    c.globalAlpha = 1; c.restore();
    // the frame of the picture
    const h = clamp(pose.fov * SCALE, 12, 74), w = Math.min(h * shape, 86), k = Math.min(w, h) * .28;
    c.strokeStyle = style("black"); c.lineWidth = 2.5; c.lineJoin = "miter"; c.beginPath();
    for (const [x, y] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) { c.moveTo(x * w / 2, y * (h / 2 - k)); c.lineTo(x * w / 2, y * h / 2); c.lineTo(x * (w / 2 - k), y * h / 2); }
    c.stroke();
    c.fillStyle = style("ink"); c.font = VALUES(); c.letterSpacing = "-.5px"; c.textAlign = "center"; c.textBaseline = "middle";
    for (const a of [0, 90, 180, -90]) { const [x, y] = at(a - pose.yaw); c.fillText(a, x * MID, y * MID + .5); }
    for (const m of marks) {
      const [x, y] = at(m.yaw - pose.yaw);
      c.fillStyle = m.colour; c.strokeStyle = style("panel"); c.lineWidth = 1.5; c.beginPath();
      if (m.lens) { c.save(); c.translate(x * MID, y * MID); c.rotate((m.yaw - pose.yaw) * RAD); c.moveTo(0, -5.5); c.lineTo(5, 4); c.lineTo(-5, 4); c.closePath(); c.restore(); } else c.arc(x * MID, y * MID, 4, 0, 7);
      c.fill(); c.stroke();
    }
    const text = [`${Math.round(wrap(pose.yaw))}°`, `${pose.pitch > .5 ? "+" : ""}${Math.round(pose.pitch)}°`, `${Math.round(pose.fov)}° wide`];
    if (this.was !== text.join()) { this.was = text.join(); this.words.replaceChildren(...text.map((x, i) => el("span", { title: ["Direction", "Up or down", "Field of view"][i] }, x))); }
  }
}
