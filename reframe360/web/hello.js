// The first start: a drawn world that rolls up into a tiny planet and out again, and one question: where are your clips?
import { api, button, el } from "./core.js";

const VERTEX = `#version 300 es
in vec2 p; out vec2 uv; void main() { uv = p; gl_Position = vec4(p, 0.0, 1.0); }`;
const WORLD = `#version 300 es
precision highp float; in vec2 uv; out vec4 o; uniform float shape, k, yaw; const float PI = 3.14159265;
float hash(float n) { return fract(sin(n * 127.1) * 43758.5453); }
float wave(float a, float n, float s) { float x = a / (2.0 * PI) * n, i = floor(x), f = x - i; f = f * f * (3.0 - 2.0 * f); return mix(hash(mod(i, n) + s), hash(mod(i + 1.0, n) + s), f); }
float ridge(float a, float s) { return wave(a, 9.0, s) * 0.55 + wave(a, 23.0, s + 7.0) * 0.28 + wave(a, 61.0, s + 3.0) * 0.12 + wave(a, 170.0, s) * 0.05; }
vec3 world(vec3 d) {
  float a = atan(d.x, d.z), up = asin(clamp(d.y, -1.0, 1.0)), aa = max(fwidth(up), 0.0008);
  vec3 c = mix(vec3(0.62, 0.83, 0.96), vec3(0.13, 0.42, 0.72), smoothstep(0.0, 0.75, up)); c = mix(c, vec3(0.03, 0.10, 0.22), smoothstep(0.6, 1.5, up));
  float far = 0.05 + 0.13 * ridge(a, 2.0), near = 0.01 + 0.085 * ridge(a + 1.3, 11.0);
  c = mix(c, vec3(0.42, 0.58, 0.70), smoothstep(far + aa, far - aa, up)); c = mix(c, vec3(0.49, 0.42, 0.36), smoothstep(near + aa, near - aa, up));
  if (up < 0.0) {
    vec2 g = d.xz / max(-d.y, 0.0005) * 1.1; float dist = length(g);
    vec2 w = fwidth(g), l = abs(fract(g - 0.5) - 0.5) / max(w, 1e-5); float line = (1.0 - min(min(l.x, l.y), 1.0)) * exp(-dist * 0.055);
    float field = hash(floor(g.x) * 3.0 + floor(g.y) * 57.0); vec3 soil = mix(vec3(0.60, 0.36, 0.14), vec3(0.76, 0.49, 0.21), field * exp(-dist * 0.05) * 0.7 + 0.25);
    c = mix(mix(soil, vec3(1.0, 0.86, 0.66), line * 0.75), vec3(0.49, 0.42, 0.36), smoothstep(8.0, 60.0, dist));
  }
  return mix(c, vec3(1.0), smoothstep(aa * 2.2, aa * 1.2, abs(up)) * 0.9);
}
void main() {
  float e = k * k * (3.0 - 2.0 * k), fov = mix(2.62, 1.45, e), dist = mix(1.0, 0.55, e), pitch = mix(-PI / 2.0, 0.10, e);
  vec2 s = uv * vec2(shape, 1.0) * tan(fov / 2.0) * mix(1.1, 1.0, e); s.x -= mix(0.62, 0.0, e) * shape * tan(fov / 2.0) * step(1.2, shape);
  vec3 q = normalize(vec3(s, 1.0)); float b = dist * q.z, t = b + sqrt(max(b * b - dist * dist + 1.0, 0.0)); vec3 r = vec3(q.xy * t, q.z * t - dist);
  float cp = cos(pitch), sp = sin(pitch); r = vec3(r.x, r.y * cp + r.z * sp, r.z * cp - r.y * sp); float cy = cos(yaw), sy = sin(yaw); r = vec3(r.x * cy + r.z * sy, r.y, r.z * cy - r.x * sy);
  vec3 c = world(normalize(r)); o = vec4(c * mix(0.62, 1.0, smoothstep(-1.2, 0.4, uv.x)) * (1.0 - 0.45 * smoothstep(0.2, -1.0, uv.y)), 1.0);
}`;

function planet(canvas) {
  const gl = canvas.getContext("webgl2", { antialias: false }); if (!gl) return () => {};
  const p = gl.createProgram();
  for (const [kind, text] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, WORLD]]) { const s = gl.createShader(kind); gl.shaderSource(s, text); gl.compileShader(s); gl.attachShader(p, s); }
  gl.bindAttribLocation(p, 0, "p"); gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS)) return () => {};
  gl.useProgram(p); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  const at = n => gl.getUniformLocation(p, n), still = matchMedia("(prefers-reduced-motion: reduce)").matches, start = performance.now(); let on = true, lean = 0, want = 0;
  const move = e => { want = (e.clientX / innerWidth - .5) * .9; }; addEventListener("pointermove", move);
  const draw = now => {
    if (!on) return;
    const w = canvas.clientWidth, h = canvas.clientHeight, d = Math.min(devicePixelRatio || 1, 1.5), s = (now - start) / 1000; if (canvas.width !== Math.round(w * d) || canvas.height !== Math.round(h * d)) { canvas.width = Math.round(w * d); canvas.height = Math.round(h * d); }
    lean += (want - lean) * .05; gl.viewport(0, 0, canvas.width, canvas.height); gl.uniform1f(at("shape"), w / h);
    gl.uniform1f(at("k"), still ? 0 : .5 - .5 * Math.cos(Math.max(0, s - 2.5) * .24)); gl.uniform1f(at("yaw"), s * .05 + lean); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    if (!still) requestAnimationFrame(draw);
  };
  requestAnimationFrame(draw);
  return () => { on = false; removeEventListener("pointermove", move); gl.getExtension("WEBGL_lose_context")?.loseContext(); };
}

export class Hello {
  constructor(app) {
    const canvas = el("canvas", { "aria-hidden": "true" }), box = el("input", { type: "text", placeholder: "or paste the path of a folder", "aria-label": "Path of a folder" });
    this.root = el("main.hello", canvas, el("div.in", el("h1", "Film everything. Point the camera later."), el("p", "Open a folder with 360 clips from your Insta360, or 360 videos and photos from any other camera."),
      el("form", { onsubmit: async e => { e.preventDefault(); if (box.value.trim()) await app.folder(box.value).catch(x => app.trouble(x)); } }, button("Open folder", async () => { const d = await api("pick"); if (d.folder) await app.folder(d.folder); }, { cls: "go big", icon: "folder", type: "button" }), box),
      el("small", "Your original files are never changed.")));
    requestAnimationFrame(() => { this.stop = planet(canvas); });
  }
  close() { this.stop?.(); }
}
