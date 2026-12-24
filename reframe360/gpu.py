"""The graphics card side: lens pictures in, flat view, panorama or seam measurements out."""
from pathlib import Path

import moderngl
import numpy as np

LIB = (Path(__file__).parent / "web" / "sphere.glsl").read_text(encoding="utf-8")
HEAD = "#version 330 core\n"
VERTEX = HEAD + "in vec2 p; out vec2 uv; void main() { uv = p; gl_Position = vec4(p, 0.0, 1.0); }"

VIEW = HEAD + LIB + """
in vec2 uv; out vec4 o;
uniform mat3 turn;                  // world <- view
uniform mat3 turns[16];             // the same at several moments of the exposure, for motion blur
uniform int moments;
uniform bool pano, showCut;
uniform vec4 part;                  // which part of the panorama: centre and half size, -1..1
void main() {
  float off;
  vec3 r = pano ? globe(part.xy + uv * part.zw) : ray(uv), c = vec3(0.0);
  if (moments > 0) {
    for (int i = 0; i < moments; i++) c += pow(max(sphere(turns[i] * r, off), 0.0), vec3(2.2));
    c = pow(c / float(moments), vec3(1.0 / 2.2));
  } else c = sphere(turn * r, off);
  if (showCut) c = mix(c, vec3(1.0, 0.82, 0.1), 1.0 - smoothstep(0.05, 0.16, abs(off)));
  o = vec4(c, 1.0);
}"""

FINISH = HEAD + LIB + """
in vec2 uv; out vec4 o;
uniform sampler2D V;
uniform float sharpen;
uniform bool touched;
vec3 at(ivec2 p) { return texelFetch(V, clamp(p, ivec2(0), textureSize(V, 0) - 1), 0).rgb; }
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy);
  vec3 c = at(p);
  if (sharpen > 0.0) {
    vec3 a = at(p + ivec2(1, 0)), b = at(p - ivec2(1, 0)), d = at(p + ivec2(0, 1)), e = at(p - ivec2(0, 1));
    vec3 least = min(c, min(min(a, b), min(d, e))), most = max(c, max(max(a, b), max(d, e)));
    c = clamp(c + sharpen * (c - 0.25 * (a + b + d + e)), least - 0.02, most + 0.02);
  }
  if (touched) c = grade(c, uv);
  o = vec4(clamp(c, 0.0, 1.0), 1.0);
}"""

PACK = HEAD + """
out float o;                        // NV12 for the encoder, BT.709, video range
uniform sampler2D V;
float noise(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))) - 0.5; }
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy), n = textureSize(V, 0);
  if (p.y < n.y) { o = (16.0 + 219.0 * dot(texelFetch(V, p, 0).rgb, vec3(0.2126, 0.7152, 0.0722)) + noise(gl_FragCoord.xy)) / 255.0; return; }
  ivec2 q = ivec2(p.x / 2, p.y - n.y) * 2;
  vec3 c = 0.25 * (texelFetch(V, q, 0).rgb + texelFetch(V, q + ivec2(1, 0), 0).rgb + texelFetch(V, q + ivec2(0, 1), 0).rgb + texelFetch(V, q + ivec2(1, 1), 0).rgb);
  float y = dot(c, vec3(0.2126, 0.7152, 0.0722));
  o = (128.0 + 224.0 * (p.x % 2 == 0 ? (c.b - y) / 1.8556 : (c.r - y) / 1.5748)) / 255.0;
}"""

LOOK = ("ev", "contrast", "warmth", "tint", "saturation", "vibrance", "lights", "darks", "fade", "vignette")


class Stage:
    """One OpenGL context with the pictures of both lenses loaded. Use it from the thread that made it.

    kind: 'nv12' or 'rgb' for two lens pictures, 'pair' for both lenses in one nv12 picture,
    'pano' (nv12) or 'panorgb' for one ready-made 2:1 picture; those need `size`, (width, height).
    limited: the luma runs from 16 to 235, as in most ordinary videos.
    """

    def __init__(self, lens, kind="pair", size=None, fine=False, limited=False):
        self.ctx = moderngl.create_standalone_context()
        self.lens, self.kind, self.fine, self.limited = lens, kind, fine, limited
        self.size, self.flat = size or lens.size, kind.startswith("pano")
        self.quad = self.ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], "f4").tobytes())
        self.programs, self.targets, self.lut = {}, {}, None
        yuv = kind in ("nv12", "pair", "pano")
        w, h = self.size if self.flat else (self.size, self.size)
        if kind == "pair":
            w *= 2
        self.planes = []
        for _ in range(1 if kind == "pair" or self.flat else 2):
            y = self._texture((w, h), 1 if yuv else 3)
            self.planes.append((y, self._texture((w // 2, h // 2), 2) if yuv else None))
        self.blank = self.ctx.texture((1, 1), 4, b"\0" * 16, dtype="f4")
        self.join_maps = None
        self.set_join(None)

    def _texture(self, size, parts):
        t = self.ctx.texture(size, parts, alignment=1)
        t.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        t.anisotropy = 8.0
        t.repeat_x, t.repeat_y = self.flat, False
        return t

    def close(self):
        self.ctx.release()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # --- pictures ---
    def load(self, *pictures):
        """rgb arrays or (luma, chroma) pairs: one per lens, or one for both."""
        for (y, c), data in zip(self.planes, pictures):
            if c is None:
                y.write(np.ascontiguousarray(data))
            else:
                y.write(data[0])
                c.write(data[1])
                c.build_mipmaps()
            y.build_mipmaps()

    def set_join(self, join):
        """join: what stitch.Join.at() returns, or None for a plain narrow join at infinity."""
        if join is None:
            join = dict(cut=np.zeros(4), soft=np.full(4, 0.6), move=np.zeros((2, 4)), hue=np.zeros((4, 3)), haze=np.zeros((4, 3)), tone=np.zeros(3), reach=11.0)
        maps = [np.stack([join["cut"], join["soft"]], -1)[None], np.asarray(join["move"])[..., None], np.stack([join["hue"], join["haze"]])]
        if self.join_maps is None or any(t.size != (m.shape[1], m.shape[0]) for t, m in zip(self.join_maps, maps)):
            for t in self.join_maps or ():
                t.release()
            self.join_maps = [self.ctx.texture((m.shape[1], m.shape[0]), m.shape[2], dtype="f4") for m in maps]
            for t in self.join_maps:
                t.filter, t.repeat_x, t.repeat_y = (moderngl.LINEAR, moderngl.LINEAR), True, False
        for t, m in zip(self.join_maps, maps):
            t.write(np.ascontiguousarray(m, "f4"))
        self.tone, self.reach = tuple(float(x) for x in join["tone"]), float(join["reach"])

    def set_lut(self, cube):
        """cube: (n, n, n, 3) floats indexed blue, green, red; None removes it."""
        if self.lut:
            self.lut.release()
        self.lut = None
        if cube is not None:
            n = len(cube)
            sheet = np.asarray(cube, "f4").transpose(1, 0, 2, 3).reshape(n, n * n, 3)
            self.lut = self.ctx.texture((n * n, n), 3, sheet.tobytes(), dtype="f4")
            self.lut.filter, self.lut.repeat_x, self.lut.repeat_y = (moderngl.LINEAR, moderngl.LINEAR), False, False

    # --- drawing ---
    def program(self, source):
        if source not in self.programs:
            p = self.ctx.program(vertex_shader=VERTEX, fragment_shader=source)
            self.programs[source] = p, self.ctx.vertex_array(p, [(self.quad, "2f", "p")])
            if "M0" in p:
                for i in (0, 1):
                    if self.lens:
                        p[f"L{i}"].value = self.lens.numbers(i)
                        self.put(p, f"M{i}", self.lens.l[i]["M"])
                self.put(p, "px", self.lens.px if self.lens else 1.0)
        return self.programs[source]

    @staticmethod
    def put(p, name, value):
        if name not in p:
            return
        value = np.asarray(value)
        if value.ndim >= 2:
            p[name].write(np.swapaxes(value, -1, -2).astype("f4").tobytes())
        else:
            p[name].value = value.tolist() if value.ndim == 0 else tuple(value.tolist())

    def _sheet(self, name, size, parts, dtype):
        t = self.ctx.texture(size, parts, dtype=dtype, alignment=1)
        t.filter = moderngl.NEAREST, moderngl.NEAREST
        t.repeat_x = t.repeat_y = False
        return t

    def _kept(self, key, make):
        """One thing per name, made again when its size or type changes."""
        if key not in self.targets:
            for k in [k for k in self.targets if k[0] == key[0]]:
                for x in self.targets.pop(k):
                    x.release()
            self.targets[key] = make()
        return self.targets[key]

    def target(self, name, size, parts=4, dtype="f2", second=None):
        """A picture to draw into, kept for next time. second: type of another picture drawn at the same time.
        -> framebuffer, picture (, second picture)"""
        def make():
            sheets = [self._sheet(name, size, parts, d) for d in (dtype, second) if d]
            return self.ctx.framebuffer(sheets), *sheets
        return self._kept((name, size, parts, dtype, second), make)

    def keep(self, name, size, parts, dtype):
        """A picture to fill from the processor."""
        return self._kept((name, size, parts, dtype), lambda: (self._sheet(name, size, parts, dtype),))[0]

    def run(self, source, into, textures=(), area=None, **values):
        """Draws the whole of `into`, or only `area` (x, y, width, height) of it."""
        p, quad = self.program(source)
        for k, v in values.items():
            self.put(p, k, v)
        for unit, (name, t) in enumerate(textures):
            if name in p:
                t.use(unit)
                p[name].value = unit
        into.viewport = area or (0, 0, *into.size)
        into.use()
        quad.render(moderngl.TRIANGLE_STRIP)

    def bind(self, source, textures, **values):
        """The same as `run` for thousands of small steps: everything is set once, each call changes only what it names."""
        p, quad = self.program(source)
        for k, v in values.items():
            self.put(p, k, v)
        units, fixed = {}, []
        for unit, (name, t) in enumerate(textures):
            if name in p:
                p[name].value = unit
                units[name] = unit
                if t is not None:
                    fixed.append((unit, t))

        def step(into, area=None, **changes):
            for unit, t in fixed:
                t.use(unit)
            for k, v in changes.items():
                if k in units:
                    v.use(units[k])
                elif k in p:
                    p[k].value = v
            into.viewport = area or (0, 0, *into.size)
            into.use()
            quad.render(moderngl.TRIANGLE_STRIP)
        return step

    def sources(self):
        """Everything the shared shader needs to look into the sphere."""
        y0, c0 = self.planes[0]
        y1, c1 = self.planes[-1]
        maps = [("A0", y0), ("C0", c0 or self.blank), ("A1", y1), ("C1", c1 or self.blank), *zip(("J0", "J1", "J2"), self.join_maps)]
        return maps, dict(yuv=c0 is not None, pair=self.kind == "pair", flat360=self.flat, fine=self.fine, limited=self.limited, tone=self.tone, reach=self.reach)

    def draw(self, cam, turn=np.eye(3), size=(1280, 720), fov=80.0, distance=0.8, straight=0.0, pano=False, show_cut=False, look=None, pack=False, blur=None, part=(0, 0, 1, 1)):
        """One finished picture. cam: Clip.cams(frame). turn: world <- view. fov: degrees from top to bottom,
        as in Insta360 Studio. blur: up to 16 turns during the exposure. part: centre and
        half size of the piece of the panorama to draw, where the whole is -1..1 both ways. Returns rgb bytes (top row first), or nv12 for
        the encoder when `pack`."""
        w, h = size
        look = look or {}
        half = np.tan(np.radians(fov) / 2)
        into, seen = self.target("view", size)
        maps, values = self.sources()
        self.run(VIEW, into, maps, cam=cam, turn=turn, scale=(half * w / h, half), dist=distance, straight=straight, pano=pano, part=part, showCut=show_cut, moments=len(blur or ()), **values,
                 **({"turns": np.concatenate([blur, np.zeros((16 - len(blur), 3, 3))])} if blur else {}))
        done, tex = self.target("done", size, 4, "f2") if pack else self.target("done8", size, 4, "f1")
        amount = {k: float(look.get(k, 0.0)) for k in LOOK}
        lut = self.lut is not None and look.get("lutMix", 1.0) > 0
        self.run(FINISH, done, [("V", seen), ("LUT", self.lut or self.blank)], sharpen=float(look.get("sharpen", 0.0)),
                 touched=lut or any(amount.values()), lutMix=float(look.get("lutMix", 1.0)) if lut else 0.0,
                 lutN=float(self.lut.height if self.lut else 2), **amount)
        if not pack:
            return done.read(components=3, alignment=1)
        packed, _ = self.target("pack", (w, h * 3 // 2), 1, "f1")
        self.run(PACK, packed, [("V", tex)])
        return packed.read(components=1, alignment=1)
