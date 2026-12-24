// Draws the sphere with the same shader as the export: any view, the whole panorama, or a planet, live from the preview video.
const LOOKS = ["ev", "contrast", "warmth", "tint", "saturation", "vibrance", "lights", "darks", "fade", "vignette"];
const VERTEX = `#version 300 es
in vec2 p; out vec2 uv; void main() { uv = p; gl_Position = vec4(p.x, -p.y, 0.0, 1.0); }`;
const HEAD = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
`;
const VIEW = `
in vec2 uv; out vec4 o;
uniform mat3 turn; uniform bool pano, showCut, touched; uniform vec4 part; uniform float shade;
void main() {
  float off;
  vec3 r = pano ? globe(part.xy + uv * part.zw) : ray(uv), c = sphere(pano ? r : turn * r, off);
  if (touched) c = grade(c, uv);
  if (showCut) c = mix(c, vec3(1.0, 0.36, 0.8), 1.0 - smoothstep(0.05, 0.3, abs(off)));
  o = vec4(clamp(c, 0.0, 1.0) * shade, 1.0);
}`;
const FLOAT = 5126, RAD = Math.PI / 180;

// --- the join between the lenses: how the move at the cut melts away (the same mathematics as stitch.melt) ---
const N = 512, ROWS = 24, HALF = N / 2;
const cosT = new Float64Array(HALF), sinT = new Float64Array(HALF), flip = new Uint16Array(N);
for (let i = 0; i < HALF; i++) { cosT[i] = Math.cos(2 * Math.PI * i / N); sinT[i] = Math.sin(2 * Math.PI * i / N); }
for (let i = 0; i < N; i++) { let r = 0; for (let b = 0; b < 9; b++) if (i & (1 << b)) r |= 1 << (8 - b); flip[i] = r; }
function fft(re, im, back) {
  for (let i = 0; i < N; i++) { const j = flip[i]; if (j > i) { let t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; } }
  for (let len = 2; len <= N; len <<= 1) {
    const h = len >> 1, step = N / len;
    for (let i = 0; i < N; i += len) for (let j = 0, k = 0; j < h; j++, k += step) {
      const c = cosT[k], s = back ? sinT[k] : -sinT[k], a = i + j, b = a + h, x = re[b] * c - im[b] * s, y = re[b] * s + im[b] * c;
      re[b] = re[a] - x; im[b] = im[a] - y; re[a] += x; im[a] += y;
    }
  }
}
let MELT = null, meltReach = 0;
function meltTable(reach) {
  if (MELT && meltReach === reach) return MELT;
  MELT = new Float64Array(ROWS * (HALF + 1)); meltReach = reach;
  for (let r = 0; r < ROWS; r++) { const y = reach * r / (ROWS - 1);
    for (let k = 0; k <= HALF; k++) { const f = k * RAD; MELT[r * (HALF + 1) + k] = k === 0 ? 1 - y / reach : f * reach < 30 ? Math.sinh(f * (reach - y)) / Math.sinh(f * reach) : Math.exp(-f * y); } }
  return MELT;
}
const re0 = new Float64Array(N), im0 = new Float64Array(N), re1 = new Float64Array(N), im1 = new Float64Array(N), melted = new Float32Array(N * ROWS);
function melt(move, reach) {
  const table = meltTable(reach), w = HALF + 1;
  for (let i = 0; i < N; i++) { re0[i] = move[i] / 2; im0[i] = 0; }
  fft(re0, im0, false);
  for (let r = 0; r < ROWS; r += 2) {                  // two rows at a time: one as the real, one as the imaginary part
    for (let k = 0; k < N; k++) { const q = k <= HALF ? k : N - k, a = table[r * w + q], b = table[(r + 1) * w + q]; re1[k] = re0[k] * a - im0[k] * b; im1[k] = im0[k] * a + re0[k] * b; }
    fft(re1, im1, true);
    for (let i = 0; i < N; i++) { melted[r * N + i] = re1[i] / N; melted[(r + 1) * N + i] = im1[i] / N; }
  }
  return melted;
}

export class Join {
  constructor(d) {                                      // Int16Array from GET /join
    const [n, every, np, hues, reach, known] = d; let at = 6;
    const take = (size, k) => ({ data: d.subarray(at, at += n * size), size, k });
    Object.assign(this, { n, every, hues, reach: reach / 100, known: !!known, cut: take(np, .01), move: take(np, .01), soft: take(np, .01), tone: take(3, 1 / 2000), hue: take(hues * 3, 1 / 2000), haze: take(hues * 3, 1 / 20000) });
    this.out = { cut: new Float32Array(np * 2), move: new Float32Array(np), hue: new Float32Array(hues * 6), tone: new Float32Array(3) };
  }
  at(frame) {
    const k = Math.min(Math.max(frame / this.every, 0), this.n - 1), i = Math.floor(k), j = Math.min(i + 1, this.n - 1), w = k - i, o = this.out;
    const mix = (s, to, step = 1, first = 0) => { const a = i * s.size, b = j * s.size; for (let x = 0; x < s.size; x++) to[first + x * step] = (s.data[a + x] * (1 - w) + s.data[b + x] * w) * s.k; };
    mix(this.cut, o.cut, 2); mix(this.soft, o.cut, 2, 1); mix(this.move, o.move); mix(this.hue, o.hue); mix(this.haze, o.hue, 1, this.hues * 3); mix(this.tone, o.tone);
    return { ...o, melted: melt(o.move, this.reach) };
  }
}

// --- directions: x right, y down, z forward, as everywhere in the app ---
export function turnMatrix(yaw, pitch, roll = 0) {      // world <- view, row by row
  const a = yaw * RAD, b = pitch * RAD, c = -roll * RAD, ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b), cc = Math.cos(c), sc = Math.sin(c);
  return [ca * cc + sa * sb * sc, -ca * sc + sa * sb * cc, sa * cb, cb * sc, cb * cc, -sb, -sa * cc + ca * sb * sc, sa * sc + ca * sb * cc, ca * cb];
}
export const direction = (yaw, pitch) => { const y = yaw * RAD, p = pitch * RAD; return [Math.sin(y) * Math.cos(p), -Math.sin(p), Math.cos(y) * Math.cos(p)]; };
export const yawPitch = d => [Math.atan2(d[0], d[2]) / RAD, Math.asin(Math.min(1, Math.max(-1, -d[1]))) / RAD];
const apply = (m, v) => [m[0] * v[0] + m[1] * v[1] + m[2] * v[2], m[3] * v[0] + m[4] * v[1] + m[5] * v[2], m[6] * v[0] + m[7] * v[1] + m[8] * v[2]];
const back = (m, v) => [m[0] * v[0] + m[3] * v[1] + m[6] * v[2], m[1] * v[0] + m[4] * v[1] + m[7] * v[2], m[2] * v[0] + m[5] * v[1] + m[8] * v[2]];
const unit = v => { const n = Math.hypot(...v) || 1; return v.map(x => x / n); };
const halfOf = (pose, shape) => { const h = Math.tan(pose.fov * RAD / 2); return [h * shape, h]; };

export function rayOf(u, v, pose, shape) {              // picture -1..1 -> direction in the view (as `ray` in the shader)
  const [sx, sy] = halfOf(pose, shape), d = pose.distance, x = u * sx, y = v * sy;
  const q = unit([x, y, 1]), b = d * q[2], h = Math.max(b * b - d * d + 1, 0), k = b + Math.sqrt(h), fish = [q[0] * k, q[1] * k, q[2] * k - d];
  if (pose.straight <= 0) return fish;
  const rn = Math.hypot(x, 1), rx = x / rn, rz = 1 / rn, bb = d * rz, kk = bb + Math.sqrt(bb * bb - d * d + 1), nx = rx * kk, nz = rz * kk - d, nat = unit([nx, y * (nz + d), nz]);
  return unit(fish.map((f, i) => f + (nat[i] - f) * pose.straight));
}
export const toWorld = (u, v, pose, shape) => apply(turnMatrix(pose.yaw, pose.pitch, pose.roll), rayOf(u, v, pose, shape));
export function toPicture(d, pose, shape) {             // world direction -> picture -1..1, or null when it is behind
  const v = back(turnMatrix(pose.yaw, pose.pitch, pose.roll), d), [sx, sy] = halfOf(pose, shape), z = v[2] + pose.distance;
  if (z < 0.08) return null;
  let x = v[0] / z, y = v[1] / z;
  if (pose.straight > 0) {
    const l = Math.hypot(v[0], v[2]) || 1e-9, c = v[2] / l + pose.distance;
    if (c < 0.08) return null;
    x += (v[0] / l / c - x) * pose.straight; y += (v[1] / l / c - y) * pose.straight;
  }
  return [x / sx, y / sy];
}

export class Sphere {
  constructor(canvas) {
    this.canvas = canvas;
    this.gl = canvas.getContext("webgl2", { antialias: false, alpha: false, desynchronized: false, powerPreference: "high-performance" });
    if (!this.gl) throw new Error("The live view needs WebGL 2. Update the driver of your graphics card, then start the app again.");
    this.cams = null; this.join = null; this.lens = null; this.ready = false; this.lut = null; this.shown = {};
  }
  static async make(canvas) {
    const s = new Sphere(canvas), r = await fetch("/web/sphere.glsl");
    s.build(HEAD + await r.text() + VIEW);
    return s;
  }
  build(source) {
    const gl = this.gl, p = gl.createProgram();
    for (const [kind, text] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, source]]) {
      const s = gl.createShader(kind); gl.shaderSource(s, text); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error("The live view could not start: " + gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    }
    gl.bindAttribLocation(p, 0, "p"); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error("The live view could not start: " + gl.getProgramInfoLog(p));
    gl.useProgram(p); this.at = {};
    for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) { const n = gl.getActiveUniform(p, i).name.replace("[0]", ""); this.at[n] = gl.getUniformLocation(p, n); }
    const quad = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, quad); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, FLOAT, false, 0, 0);
    this.tex = {};
    for (const [unit, name] of ["A0", "J0", "J1", "J2", "LUT", "blank"].entries()) {
      const t = this.tex[name] = gl.createTexture(); gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t); t.unit = unit;
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
      const wrapX = name[0] === "J" ? gl.REPEAT : gl.CLAMP_TO_EDGE;
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrapX); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, name === "A0" ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
      if (this.at[name]) gl.uniform1i(this.at[name], unit);
    }
    const sharp = gl.getExtension("EXT_texture_filter_anisotropic");
    if (sharp) { gl.activeTexture(gl.TEXTURE0); gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8); }
    for (const n of ["C0", "A1", "C1"]) if (this.at[n]) gl.uniform1i(this.at[n], this.tex.blank.unit);
    gl.uniform1i(this.at.yuv, 0); gl.uniform1i(this.at.limited, 0); gl.uniform1i(this.at.fine, 0); gl.uniform1i(this.at.pair, 1);
    gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  }
  bind(name) { this.gl.activeTexture(this.gl.TEXTURE0 + this.tex[name].unit); }
  clip({ lens, cams, join }) {                          // what does not change from frame to frame
    const gl = this.gl;
    if (lens) {
      this.lens = lens; gl.uniform1i(this.at.flat360, lens.flat);
      this.bind("A0"); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, lens.flat ? gl.REPEAT : gl.CLAMP_TO_EDGE);
      if (!lens.flat) { gl.uniform1fv(this.at.L0, lens.L0); gl.uniform1fv(this.at.L1, lens.L1); gl.uniformMatrix3fv(this.at.M0, true, lens.M0.flat()); gl.uniformMatrix3fv(this.at.M1, true, lens.M1.flat()); gl.uniform1f(this.at.px, lens.px); }
    }
    if (cams) this.cams = cams;
    if (join) this.join = join;
    this.shown = {};
  }
  picture(source) {                                     // a video or image element: the pictures of this moment
    const gl = this.gl; this.bind("A0");
    try { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source); } catch { return false; }
    gl.generateMipmap(gl.TEXTURE_2D); this.ready = true; return true;
  }
  table(d) {                                            // Float32Array from GET /lut, or null
    const gl = this.gl; this.lut = d ? d[0] : null; if (!d) return;
    const n = d[0]; this.bind("LUT"); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB16F, n * n, n, 0, gl.RGB, gl.FLOAT, d.subarray(1));
  }
  moment(frame) {                                       // the camera's attitude and the join at one frame
    if (this.shown.frame === frame) return;
    const gl = this.gl, m = new Float32Array(81), q = this.cams, last = q.length / 36 - 1, at = Math.min(Math.max(Math.round(frame), 0), last) * 36;
    for (let i = 0; i < 9; i++) { const x = q[at + i * 4], y = q[at + i * 4 + 1], z = q[at + i * 4 + 2], w = q[at + i * 4 + 3];     // columns
      m.set([1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)], i * 9); }
    gl.uniformMatrix3fv(this.at.cam, false, m); this.cam = m.subarray(36, 45);
    if (this.join && !this.lens.flat) {
      const j = this.join.at(frame);
      this.bind("J0"); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RG16F, N, 1, 0, gl.RG, gl.FLOAT, j.cut);
      this.bind("J1"); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R16F, N, ROWS, 0, gl.RED, gl.FLOAT, j.melted);
      this.bind("J2"); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB16F, this.join.hues, 2, 0, gl.RGB, gl.FLOAT, j.hue);
      gl.uniform3fv(this.at.tone, j.tone); gl.uniform1f(this.at.reach, this.join.reach);
    }
    this.shown.frame = frame;
  }
  front() { const c = this.cam; return c ? [c[2], c[5], c[8]] : [0, 0, 1]; }      // where the front lens points, in the world
  // area: [x, y, w, h] in canvas pixels from the top left. pose: yaw, pitch, roll, fov, distance, straight; or part for the panorama
  draw(frame, area, { pose, part, look, cut = false, shade = 1 }) {
    if (!this.ready || !this.cams) return;
    const gl = this.gl, [x, y, w, h] = area.map(Math.round); if (w < 2 || h < 2) return;
    this.moment(frame);
    gl.viewport(x, this.canvas.height - y - h, w, h);
    gl.uniform1i(this.at.pano, !!part); gl.uniform1i(this.at.showCut, cut); gl.uniform1f(this.at.shade, shade);
    if (part) gl.uniform4fv(this.at.part, part);
    else {
      const [sx, sy] = halfOf(pose, w / h);
      gl.uniformMatrix3fv(this.at.turn, true, turnMatrix(pose.yaw, pose.pitch, pose.roll)); gl.uniform2f(this.at.scale, sx, sy); gl.uniform1f(this.at.dist, pose.distance); gl.uniform1f(this.at.straight, pose.straight);
    }
    const lut = this.lut && look?.lut && (look.lutMix ?? 1) > 0; let touched = !!lut;
    for (const k of LOOKS) { const v = look?.[k] || 0; if (v) touched = true; gl.uniform1f(this.at[k], v); }
    gl.uniform1i(this.at.touched, touched); gl.uniform1f(this.at.lutMix, lut ? look.lutMix ?? 1 : 0); gl.uniform1f(this.at.lutN, this.lut || 2);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  clear(r = 0.043, g = 0.047, b = 0.055) { const gl = this.gl; gl.viewport(0, 0, this.canvas.width, this.canvas.height); gl.clearColor(r, g, b, 1); gl.clear(gl.COLOR_BUFFER_BIT); }
}
