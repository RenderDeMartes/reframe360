"""Joining the two lenses without double pictures.

The lenses sit 3 cm apart, so close things land in different places in each. A wide cross-fade shows both at once:
that is the "bleeding". Instead, for every moment this finds the best cut line round the ring where the lenses meet,
together with how far each lens has to move there so that both show the same thing. The move is exact at the cut and
melts away over a few degrees. The blend across the cut is hair-thin wherever the lenses disagree.

Angles are degrees. "phi" runs round the ring (0 = right of the camera, 90 = down along the stick), "e" is the height
above the plane between the lenses, positive towards the front lens.

The search is dynamic programming round the ring, for 64 moments at a time, entirely on the graphics card.
"""
import os
import threading

import numpy as np
from scipy.ndimage import gaussian_filter1d

from . import calibrate
from .gpu import HEAD, LIB

VERSION = 9
NP = 512                                     # angles round the ring
ROW = 0.125                                  # degrees per band row
ROWS = 217                                   # band rows, e = -13.5 .. 13.5
CUTS = np.arange(-24, 25) * 3 * ROW          # where the cut may run
MOVES = np.arange(-3, 37) * 2 * ROW          # parallax between the lenses, positive = near
NE, ND = len(CUTS), len(MOVES)
STATES = NE * ND
MID = ROWS // 2
REACH = 11.0
PER_SECOND = 15                              # measurements per second of footage
HUES, PLACES = 64, 128                       # angles at which the colours of the lenses are matched, and measured
SKY = 64, 18                                 # what one lens sees, in pieces of 5.6 degrees: round the ring, and from beyond it to the middle
TILES = 8                                    # pictures of many moments are kept as 8 x 8 tiles on one sheet
BATCH, EDGE = TILES * TILES, 4               # batches overlap, so that nothing jumps where they meet
WRAP = 48                                    # the ring is closed by running on past its end
STEP_CUT, STEP_MOVE, JUMP = 0.10, 0.05, 0.55 # price of drifting per angle; parallax may also jump, at an outline
PHI = (np.arange(NP) + 0.5) * 360 / NP

# The camera's own body hides part of the ring near the stick. Measured on an X4: angle, and the last usable e.
FRONT_LIMIT = np.array([(0, -11.5), (45, -11.3), (60, -7.4), (70, -4.8), (78, -2.5), (84, -1.85), (90, -1.75), (96, -1.85), (102, -2.5), (112, -5.3), (125, -8.8), (137, -11.3), (360, -11.5)])
BACK_LIMIT = np.array([(0, 11.5), (22, 11.3), (30, 9.4), (45, 6.4), (60, 4.2), (75, 2.1), (84, 1.0), (95, 0.9), (105, 1.6), (115, 3.0), (128, 4.8), (140, 7.8), (152, 11.3), (360, 11.5)])


def limits(phi=PHI):
    """(lowest e the front lens may be used at, highest e the back lens may be used at)."""
    phi = np.asarray(phi) % 360
    return np.interp(phi, *FRONT_LIMIT.T), np.interp(phi, *BACK_LIMIT.T)


CONST = f"""
const int NP = {NP}, NE = {NE}, ND = {ND}, STATES = {STATES}, ROWS = {ROWS}, MID = {MID}, TILES = {TILES}, ACROSS = 8;
const float ROW = {ROW}, STEP_CUT = {STEP_CUT}, STEP_MOVE = {STEP_MOVE}, JUMP = {JUMP};
float cutAt(int i) {{ return float(i - {NE // 2}) * {3 * ROW}; }}
float moveAt(int i) {{ return float(i - 3) * {2 * ROW}; }}
"""

BAND = HEAD + LIB + """
in vec2 uv; out vec4 o;             // one lens, unrolled round the ring: phi across, e up
uniform int side; uniform float rowStep, middle, wide; uniform vec2 corner; uniform sampler2D LIMIT;
void main() {
  vec2 p = gl_FragCoord.xy - corner;
  float a = 2.0 * PI * p.x / wide, e = (p.y - 0.5 - middle) * rowStep * RAD;
  vec3 v = vec3(cos(e) * cos(a), cos(e) * sin(a), sin(e)) * cam[4];
  vec2 t = side == 0 ? seen(v, M0, L0) : seen(v, M1, L1);
  vec2 q = abs(t - 0.5), l = textureLod(LIMIT, vec2(p.x / wide, 0.5), 0.0).rg;
  bool good = max(q.x, q.y) < 0.496 && (side == 0 ? e / RAD >= l.x : e / RAD <= l.y);
  o = vec4(lens(side, t, dFdx(t), dFdy(t)), good ? 1.0 : 0.0);
}"""

FLATTEN = HEAD + CONST + """
out vec4 o;                         // brightness minus its surroundings, surroundings, usable
uniform sampler2D B; uniform ivec2 corner;
const vec3 LUM = vec3(0.299, 0.587, 0.114);
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy);
  vec4 c = texelFetch(B, corner + p, 0);
  float s = 0.0, w = 0.0;
  for (int i = -2; i <= 2; i++) for (int j = -4; j <= 4; j++) {
    int y = p.y + j * 4;
    if (y < 0 || y >= ROWS) continue;
    vec4 q = texelFetch(B, corner + ivec2((p.x + i * 2 + NP) % NP, y), 0);
    s += q.a * dot(q.rgb, LUM); w += q.a;
  }
  s = w > 0.0 ? s / w : 0.0;
  o = vec4(c.a * (dot(c.rgb, LUM) - s), s, c.a, 1.0);
}"""

COST = HEAD + CONST + """
out float o;                        // how badly both lenses disagree, for every angle, cut and parallax
uniform sampler2D A, B; uniform ivec2 corner;
bool diff(int x, int ra, int rb, out float d) {
  if (ra < 0 || rb < 0 || ra >= ROWS || rb >= ROWS) return false;
  vec3 a = texelFetch(A, ivec2((x + NP) % NP, ra), 0).rgb, b = texelFetch(B, ivec2((x + NP) % NP, rb), 0).rgb;
  d = min(abs(a.r - b.r) + 0.15 * abs(a.g - b.g), 0.157);
  return a.b * b.b > 0.5;
}
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy) - corner;
  int x = p.x, s = p.y, cut = MID + (s / ND - NE / 2) * 3, k = s % ND - 3;
  float d, near = 0.0, far = 0.0, n = 0.0;
  for (int i = -1; i <= 1; i++) for (int j = -2; j <= 2; j++) {
    if (!diff(x + i, cut + j * 2 - k, cut + j * 2 + k, d)) { o = 1.0; return; }
    near += d;
  }
  for (int i = -2; i <= 2; i++) for (int j = -3; j <= 3; j++)
    if (diff(x + i * 2, cut + j * 4 - k, cut + j * 4 + k, d)) { far += d; n += 1.0; }
  o = min((0.6 * near / 15.0 + 0.4 * far / max(n, 1.0)) * 255.0 / 11.0 / 2.0, 0.996);
}"""

PRICE = CONST + """
uniform sampler2D COSTS; uniform int count;
float one(int t, int x, int s) { return texelFetch(COSTS, ivec2(t % TILES, t / TILES) * ivec2(NP, STATES) + ivec2(x, s), 0).r; }
float price(int t, int x, int s) {  // looks a little ahead and back in time: less flicker
  return one(t, x, s) + 0.5 * (one(max(t - 1, 0), x, s) + one(min(t + 1, count - 1), x, s));
}
ivec2 sheet(int i) { return ivec2(i % ACROSS * (STATES + NE), i / ACROSS * (TILES * TILES)); }
int number(float x) { return int(x * 255.0 + 0.5); }
"""

LEAST = HEAD + CONST + """
out vec2 o;                         // the cheapest parallax for every cut
uniform sampler2D S;
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy);
  o = vec2(1e9, 0.0);
  for (int m = 0; m < ND; m++) {
    float v = texelFetch(S, ivec2(p.x * ND + m, p.y), 0).r;
    if (v < o.x) o = vec2(v, float(m));
  }
}"""

WALK = HEAD + PRICE + """
layout(location = 0) out float total; layout(location = 1) out float pick;
uniform sampler2D S, R, PRIOR; uniform int x; uniform bool first, guided;
void main() {
  int s = int(gl_FragCoord.x), t = int(gl_FragCoord.y), cut = s / ND, move = s % ND;
  float e = cutAt(cut), m = moveAt(move), best = 1e9, v;
  total = price(t, x, s) + 0.012 * e * e / 9.0 + 0.010 * abs(m - 0.4);
  if (guided) {
    vec3 p = texelFetch(PRIOR, ivec2(x, t), 0).rgb;
    total += 0.10 * min(abs(e - p.r), 3.0) + p.b * min(abs(m - p.g), 1.0);
  }
  pick = 0.0;
  if (first) return;
  int k = 0;
  for (int a = -2; a <= 2; a++) {
    int c = cut + a;
    if (c < 0 || c >= NE) continue;
    float toll = float(abs(a)) * STEP_CUT;
    for (int b = -2; b <= 2; b++) {
      if (move + b < 0 || move + b >= ND) continue;
      v = texelFetch(S, ivec2(c * ND + move + b, t), 0).r + toll + float(abs(b)) * STEP_MOVE;
      if (v < best) { best = v; k = (a + 2) * 6 + b + 2; }
    }
    v = texelFetch(R, ivec2(c, t), 0).r + toll + JUMP;
    if (v < best) { best = v; k = (a + 2) * 6 + 5; }
  }
  total += best;
  pick = float(k) / 255.0;
}"""

FILE = HEAD + CONST + """
out float o;                        // puts the choices of one step on the big sheet
uniform sampler2D P, R; uniform ivec2 corner;
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy) - corner;
  o = p.x < STATES ? texelFetch(P, p, 0).r : texelFetch(R, ivec2(p.x - STATES, p.y), 0).g / 255.0;
}"""

BACK = HEAD + PRICE + """
out vec2 o;                         // one step back along the best way
uniform sampler2D PICKS, FROM; uniform int i;
void main() {
  int t = int(gl_FragCoord.x);
  vec2 s = texelFetch(FROM, ivec2(t, i / 2), 0).rg;
  int cut = number(s.r), move = number(s.g), k = number(texelFetch(PICKS, sheet(i) + ivec2(cut * ND + move, t), 0).r), b = k % 6;
  cut += k / 6 - 2;
  move = b < 5 ? move + b - 2 : number(texelFetch(PICKS, sheet(i) + ivec2(STATES + cut, t), 0).r);
  o = vec2(cut, move) / 255.0;
}"""

REFINE = HEAD + PRICE + """
out vec4 o;                         // parallax in degrees, finer than the search steps, and how sure it is
uniform sampler2D WAY;
void main() {
  int x = int(gl_FragCoord.x), t = int(gl_FragCoord.y);
  vec2 w = texelFetch(WAY, ivec2(x, t), 0).rg;
  int c = int(w.r) * ND, d = int(w.g);
  #define AT(k) price(t, x, c + clamp(d + k, 0, ND - 1))
  float l = AT(-1), m = AT(0), r = AT(1), bend = l + r - 2.0 * m;
  float off = bend > 0.02 ? clamp(0.5 * (l - r) / bend, -0.5, 0.5) : 0.0;
  float sure = clamp((min(AT(-3), AT(3)) - m) / 0.35, 0.0, 1.0) * clamp(1.4 - m, 0.0, 1.0);
  o = vec4(moveAt(d) + off * (moveAt(1) - moveAt(0)), sure, m, 1.0);
}"""

COLOURS = HEAD + CONST + """
layout(location = 0) out vec4 o;    // the front lens just at the cut, burnt-out places left out, and how much of it is usable
layout(location = 1) out vec4 q;    // the back lens, and how much the lenses disagree apart from their brightness
uniform sampler2D A, B, WAY;
void main() {
  int x = int(gl_FragCoord.x), t = int(gl_FragCoord.y);
  vec2 w = texelFetch(WAY, ivec2(x, t), 0).rg;
  int ra = int(round((w.r - w.g / 2.0) / ROW)) + MID, rb = int(round((w.r + w.g / 2.0) / ROW)) + MID;
  ivec2 c = ivec2(t % TILES, t / TILES) * ivec2(NP, ROWS);
  vec3 ma = vec3(0.0), mb = ma;
  float n = 0.0, apart = 0.0;
  for (int pass = 0; pass < 2; pass++) {
    if (pass == 1) { ma /= max(n, 1.0); mb /= max(n, 1.0); }
    for (int k = -12; k <= 12; k += 2) {
      vec4 a = texelFetch(A, c + ivec2(x, clamp(ra + k, 0, ROWS - 1)), 0), b = texelFetch(B, c + ivec2(x, clamp(rb + k, 0, ROWS - 1)), 0);
      if (a.a * b.a < 0.6 || max(a.r, max(a.g, a.b)) > 0.98 || max(b.r, max(b.g, b.b)) > 0.98) continue;
      if (pass == 0) { ma += a.rgb; mb += b.rgb; n += 1.0; }
      else apart += dot(abs(a.rgb - ma - b.rgb + mb), vec3(255.0 / 3.0));
    }
  }
  o = vec4(ma, n / 13.0);
  q = vec4(mb, apart / max(n, 1.0));
}"""

LIGHT = HEAD + CONST + f"""
const int WIDE = {NP // PLACES}, PLACES = {PLACES};
""" + """
layout(location = 0) out vec4 o;    // linear light in the front lens, and how much of it is usable: at the cut, then 2 to 5.5 degrees
layout(location = 1) out vec4 q;    // to one side of it and to the other. Here the back lens, and how much this tells about stray light
uniform sampler2D A, B, WAY;
void main() {
  int t = int(gl_FragCoord.y), place = int(gl_FragCoord.x) % PLACES, zone = int(gl_FragCoord.x) / PLACES;
  int first = zone == 0 ? -12 : zone == 1 ? -44 : 16, last = zone == 0 ? 12 : zone == 1 ? -16 : 44;
  ivec2 c = ivec2(t % TILES, t / TILES) * ivec2(NP, ROWS);
  vec4 a = vec4(0.0), b = a;
  float n = 0.0;
  for (int i = 0; i < WIDE; i++) {
    int x = place * WIDE + i;
    vec2 w = texelFetch(WAY, ivec2(x, t), 0).rg;
    int ra = int(round((w.r - w.g / 2.0) / ROW)) + MID, rb = int(round((w.r + w.g / 2.0) / ROW)) + MID;
    for (int k = first; k <= last; k += 2) {
      if (abs(ra + k - MID) > MID || abs(rb + k - MID) > MID) continue;
      vec4 u = texelFetch(A, c + ivec2(x, ra + k), 0), v = texelFetch(B, c + ivec2(x, rb + k), 0);
      if (u.a * v.a < 0.6) continue;
      n += 1.0;
      if (min(max(u.r, max(u.g, u.b)), max(v.r, max(v.g, v.b))) > 0.98) continue;       // burnt out in both: could be anything
      if (max(min(u.r, min(u.g, u.b)), min(v.r, min(v.g, v.b))) > 0.98) continue;       // white in one: a window that only this lens sees
      u *= u; v *= v;
      float m = 0.1 / (0.03 + dot(u.rgb + v.rgb, vec3(1.0 / 6.0)));                     // the darker, the better it shows
      a += vec4(u.rgb, 1.0) * m * m; b += vec4(v.rgb, 1.0) * m * m;
    }
  }
  o = vec4(a.rgb / max(a.a, 1e-6), n / float(((last - first) / 2 + 1) * WIDE));
  q = vec4(b.rgb / max(b.a, 1e-6), min(b.a / max(n, 1.0), 1.0));
}"""

BURNT = HEAD + LIB + f"""
const vec2 SKY = vec2({SKY[0]}.0, {SKY[1]}.0);
""" + """
out vec4 o;                         // how much of this piece of what one lens sees is burnt out, in red, green and blue
uniform int side; uniform vec2 corner;
void main() {
  vec3 n = vec3(0.0);
  for (int i = 0; i < 100; i++) {
    vec2 p = gl_FragCoord.xy - corner - 0.5 + (vec2(i % 10, i / 10) + 0.5) / 10.0;
    float a = 2.0 * PI * p.x / SKY.x, e = (p.y / SKY.y * 101.25 - 11.25) * RAD;
    vec3 v = vec3(cos(e) * cos(a), cos(e) * sin(a), side == 0 ? sin(e) : -sin(e)) * cam[4];
    n += step(0.975, lens(side, side == 0 ? seen(v, M0, L0) : seen(v, M1, L1), vec2(0.0), vec2(0.0)));
  }
  o = vec4(n / 100.0, 1.0);
}"""


def _spill():
    """How much light a burnt out piece of the view can spill on each place of the ring: a lot next to it, little far away. (pieces, PLACES)"""
    a = np.radians((np.arange(SKY[0] * 4) + 0.5) * 90 / SKY[0])
    e = np.radians((np.arange(SKY[1] * 4) + 0.5) * 101.25 / 4 / SKY[1] - 11.25)[:, None]
    phi = np.radians((np.arange(PLACES) + 0.5) * 360 / PLACES)
    away = np.degrees(np.arccos(np.clip(np.cos(e)[..., None] * np.cos(a[:, None] - phi), -1, 1)))
    size = np.cos(e) * 360 / len(a) * 101.25 / len(e)                  # square degrees
    return (size[..., None] / (away ** 2 + 25)).reshape(SKY[1], 4, SKY[0], 4, PLACES).sum((1, 3)).reshape(-1, PLACES).astype(np.float32)


_SPILL = _spill()


class Matcher:
    """Measures the ring on the graphics card, up to 64 moments at a time."""

    def __init__(self, stage):
        self.stage, ctx = stage, stage.ctx
        self.limit = ctx.texture((NP, 1), 2, np.stack(limits(), -1).astype("f4").tobytes(), dtype="f4")
        self.limit.repeat_x = True

    def bands(self, cam, wide=NP, rows=ROWS, step=ROW, tile=None):
        """Both lenses unrolled round the ring, as pictures on the graphics card."""
        out, (maps, values) = [], self.stage.sources()
        for side in (0, 1):
            size = (wide, rows) if tile is None else (wide * TILES, rows * TILES)
            into, tex = self.stage.target(f"band{side}", size, 4, "f2" if tile is None else "f1")
            corner = (0, 0) if tile is None else (tile % TILES * wide, tile // TILES * rows)
            self.stage.run(BAND, into, [*maps, ("LIMIT", self.limit)], (*corner, wide, rows), corner=corner, cam=cam, side=side, rowStep=step, middle=float(rows // 2), wide=float(wide), **values)
            out.append((into, tex))
        return out

    def add(self, tile, cam):
        """Compares both lenses at one moment (the pictures now loaded) and keeps the result as number `tile`."""
        flat, (maps, values) = [], self.stage.sources()
        for side, (_, tex) in enumerate(self.bands(cam, tile=tile)):
            corner = (tile % TILES * SKY[0], (tile // TILES * 2 + side) * SKY[1])
            self.stage.run(BURNT, self._burnt(), maps, (*corner, *SKY), corner=corner, cam=cam, side=side, **values)
            into, t = self.stage.target(f"flat{side}", (NP, ROWS), 4, "f2")
            self.stage.run(FLATTEN, into, [("B", tex)], corner=(tile % TILES * NP, tile // TILES * ROWS))
            flat.append(t)
        into, _ = self.stage.target("costs", (NP * TILES, STATES * TILES), 1, "f1")
        corner = (tile % TILES * NP, tile // TILES * STATES)
        self.stage.run(COST, into, [("A", flat[0]), ("B", flat[1])], (*corner, NP, STATES), corner=corner)

    def _burnt(self):
        return self.stage.target("burnt", (SKY[0] * TILES, SKY[1] * TILES * 2), 4, "f1")[0]

    def lamps(self, count):
        """How much stray light the burnt out things that each lens sees could cause, by place of the ring: (count, front and back, PLACES, rgb)"""
        seen = np.frombuffer(self._burnt().read(components=3, alignment=1), np.uint8).reshape(TILES, 2, SKY[1], TILES, SKY[0], 3)
        seen = seen.transpose(0, 3, 1, 5, 2, 4).reshape(BATCH, 2, 3, -1)[:count] / np.float32(255)
        return (seen @ _SPILL).transpose(0, 1, 3, 2).astype(np.float16)

    def _sheet(self, name, data):
        """(moments, angles, values) numbers -> a picture on the card."""
        data = np.asarray(data, "f4")
        t = self.stage.keep(name, (data.shape[1], data.shape[0]), data.shape[2], "f4")
        t.write(np.ascontiguousarray(data))
        return t

    def solve(self, count, prior=None):
        """The cheapest way round the ring for the first `count` moments. -> index of the cut and of the parallax, (count, NP)"""
        st = self.stage
        costs = st.target("costs", (NP * TILES, STATES * TILES), 1, "f1")[1]
        guide = self._sheet("prior", np.stack(prior, -1)) if prior is not None else st.blank
        order = np.r_[NP - WRAP:NP, 0:NP, 0:WRAP]
        steps = len(order)
        walk = [st.target(f"walk{i}", (STATES, count), 1, "f4", second="f1") for i in (0, 1)]
        least, least_t = st.target("least", (NE, count), 2, "f4")
        picks, picks_t = st.target("picks", ((STATES + NE) * 8, BATCH * -(-steps // 8)), 1, "f1")
        step = st.bind(WALK, [("COSTS", costs), ("S", None), ("R", least_t), ("PRIOR", guide)], count=count, guided=prior is not None)
        low = st.bind(LEAST, [("S", None)])
        file = st.bind(FILE, [("P", None), ("R", least_t)])
        for i, x in enumerate(order.tolist()):
            now, before = walk[i % 2], walk[1 - i % 2]
            if i:
                low(least, S=before[1])
            step(now[0], S=before[1], x=x, first=i == 0)
            corner = i % 8 * (STATES + NE), i // 8 * BATCH
            file(picks, (*corner, STATES + NE, count), P=now[2], corner=corner)
        last = np.frombuffer(walk[(steps - 1) % 2][0].read(components=1, dtype="f4"), "f4").reshape(count, STATES).argmin(1)
        way = [st.target(f"way{i}", (count, (steps + 1) // 2), 2, "f1") for i in (0, 1)]
        way[(steps - 1) % 2][1].write(np.stack([last // ND, last % ND], -1).astype(np.uint8).tobytes(), viewport=(0, (steps - 1) // 2, count, 1))
        back = st.bind(BACK, [("PICKS", picks_t), ("FROM", None)])
        for i in range(steps - 1, WRAP, -1):
            back(way[(i - 1) % 2][0], (0, (i - 1) // 2, count, 1), FROM=way[i % 2][1], i=i)
        a, b = (np.frombuffer(w[0].read(components=2, alignment=1), np.uint8).reshape(-1, count, 2) for w in way)
        path = np.empty((steps + 1, count, 2), np.uint8)
        path[0::2][:len(a)], path[1::2][:len(b)] = a[:len(path[0::2])], b[:len(path[1::2])]
        path = path[WRAP:WRAP + NP].transpose(1, 0, 2).astype(int)
        return path[..., 0], path[..., 1]

    def refine(self, cuts, moves):
        """-> parallax in degrees, finer than the search steps, and how sure it is (0..1)."""
        st, n = self.stage, len(cuts)
        into, _ = st.target("fine", (NP, n), 4, "f4")
        st.run(REFINE, into, [("COSTS", st.target("costs", (NP * TILES, STATES * TILES), 1, "f1")[1]), ("WAY", self._sheet("way", np.stack([cuts, moves], -1)))], count=n)
        r = np.frombuffer(into.read(components=4, dtype="f4"), "f4").reshape(n, NP, 4)
        return r[..., 0].copy(), r[..., 1].copy()

    def colours(self, cut, move):
        """What both lenses see just at the cut. -> how much they disagree (n, NP); front, back, usable share (n, PLACES, 7);
        and in linear light, also a little to both sides of the cut: front, back, usable share, evidence (n, 3, PLACES, 8)"""
        st, n = self.stage, len(cut)
        bands = [st.target(f"band{i}", (NP * TILES, ROWS * TILES), 4, "f1")[1] for i in (0, 1)]
        maps, out = [("A", bands[0]), ("B", bands[1]), ("WAY", self._sheet("at", np.stack([cut, move], -1)))], []
        for name, source, wide in (("tint", COLOURS, NP), ("light", LIGHT, 3 * PLACES)):
            into, _, _ = st.target(name, (wide, n), 4, "f4", second="f4")
            st.run(source, into, maps)
            out.append([np.frombuffer(into.read(components=4, attachment=i, dtype="f4"), "f4").reshape(n, wide, 4) for i in (0, 1)])
        (a, b), (front, back) = out
        share = a[..., 3:].reshape(n, PLACES, -1, 1)
        mean = lambda x: (x[..., :3].reshape(n, PLACES, -1, 3) * share).sum(2) / np.maximum(share.sum(2), 1e-6)
        return (b[..., 3].copy(), np.concatenate([mean(a), mean(b), share.mean(2)], -1).astype(np.float16),
                np.concatenate([front[..., :3], back[..., :3], front[..., 3:], back[..., 3:]], -1).reshape(n, 3, PLACES, 8).astype(np.float16))

    def moments(self, count):
        """Everything about the first `count` moments: cut, parallax, sureness, disagreement, colours, light, lamps."""
        cuts, moves = self.solve(count)
        fine, sure = self.refine(cuts, moves)
        # again, now knowing what the moments before and after say
        want_cut = gaussian_filter1d(_median(CUTS[cuts], 5), 1.5, axis=0, mode="nearest")
        want_move = steady(_median(fine, 5), sure)
        cuts, moves = self.solve(count, (want_cut, want_move, np.full_like(want_move, 0.14)))
        fine, sure = self.refine(cuts, moves)
        return CUTS[cuts], fine, sure, *self.colours(CUTS[cuts], fine), self.lamps(count)


def steady(value, sure, dt=2, dx=3, st=1.2, sx=1.5, same=0.6):
    """Smooths (T, NP) over time and angle without mixing near and far things."""
    value, sure = value.astype(np.float32), sure.astype(np.float32)
    num, den = np.zeros_like(value), np.full_like(value, 1e-6)
    T = len(value)
    for a in range(-dt, dt + 1):
        s = np.clip(np.arange(T) + a, 0, T - 1)
        for b in range(-dx, dx + 1):
            v, w = np.roll(value[s], b, 1), np.roll(sure[s], b, 1)
            w = (0.03 + w) * np.exp(-0.5 * ((a / st) ** 2 + (b / sx) ** 2 + ((v - value) / same) ** 2))
            num += v * w
            den += w
    return num / den


def _median(x, n):
    """Median over n moments."""
    T, h = len(x), n // 2
    return np.median(np.stack([x[np.clip(np.arange(T) + k, 0, T - 1)] for k in range(-h, h + 1)]), 0)


class Join:
    """Where to cut and how to line the lenses up, for a whole clip."""

    def __init__(self, every, cut, move, soft, tone, hue, haze, fix=None):
        self.every, self.cut, self.move, self.soft, self.tone, self.hue, self.haze, self.fix = every, cut, move, soft, tone, hue, haze, fix

    def __len__(self):
        return len(self.cut)

    def at(self, frame):
        k = min(max(frame / self.every, 0), len(self.cut) - 1)
        i = int(k)
        j, w = min(i + 1, len(self.cut) - 1), k - i
        mix = lambda x: x[i].astype(np.float32) * (1 - w) + x[j].astype(np.float32) * w
        return dict(cut=mix(self.cut), soft=mix(self.soft), move=melt(mix(self.move)), tone=mix(self.tone), hue=mix(self.hue), haze=mix(self.haze), reach=REACH)

    def save(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp.npz")
        np.savez_compressed(tmp, version=VERSION, every=self.every, cut=np.round(self.cut * 100).astype(np.int16), move=np.round(self.move * 100).astype(np.int16),
                            soft=np.round(self.soft * 50).astype(np.uint8), tone=self.tone.astype(np.float32), hue=self.hue.astype(np.float16), haze=self.haze.astype(np.float16),
                            fix=np.zeros(6) if self.fix is None else self.fix)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path):
        with np.load(path) as z:
            if int(z["version"]) != VERSION:
                raise ValueError("old join file")
            return cls(int(z["every"]), z["cut"] / 100, z["move"] / 100, z["soft"] / 50, z["tone"], z["hue"].astype(np.float32), z["haze"].astype(np.float32), z["fix"])


_y = np.linspace(0, REACH, 24)
_f = np.radians(np.arange(NP // 2 + 1))[:, None]
with np.errstate(over="ignore"):
    _MELT = np.where(_f * REACH < 30, np.sinh(np.minimum(_f * (REACH - _y), 50)) / np.maximum(np.sinh(np.minimum(_f * REACH, 50)), 1e-12), np.exp(-_f * _y))
_MELT[0] = 1 - _y / REACH


def melt(move):
    """How far each lens moves, by distance from the cut: half the parallax at the cut, then as smooth as a stretched
    rubber sheet (harmonic), nothing at REACH. -> (24, NP)"""
    return np.fft.irfft(np.fft.rfft(move / 2)[:, None] * _MELT, NP, axis=0).T


def default_join(fix=None):
    """A reasonable join before anything is measured: things about 4 m away, clear of the camera's body."""
    low, high = limits()
    move = np.full(NP, 0.45)
    cut = gaussian_filter1d(np.clip(0, low + 0.5, np.maximum(high - 0.5, low + 0.5)), 3, mode="wrap")
    return Join(1, cut[None], move[None], np.full((1, NP), 0.5), np.zeros((1, 3)), np.zeros((1, HUES, 3)), np.zeros((1, HUES, 3)), fix)


def _even(c, g):
    """The same as `even` in the shader, without the stray light."""
    k = np.exp(g)
    s = np.clip((c.max(-1, keepdims=True) - 0.7) / 0.3, 0, 1)
    return np.clip(c * (k + (np.maximum(k, 1) - k) * s * s * (3 - 2 * s)), 0, 1)


def _middle(x, w, axis):
    """Median with weights."""
    order = np.argsort(x, axis)
    w = np.take_along_axis(w, order, axis).cumsum(axis)
    at = (w < 0.5 * w.take([-1], axis)).sum(axis, keepdims=True)
    return np.take_along_axis(np.take_along_axis(x, order, axis), np.minimum(at, x.shape[axis] - 1), axis)


def _roomy():
    """0 at the stick, where the camera's body leaves hardly any overlap and mostly a hand to see, 1 where there is plenty. (PLACES)"""
    low, high = limits()
    return np.clip(((high - low).reshape(PLACES, -1).mean(1) - 12) / 3, 0, 1)


def _glass(colour, apart, per_second):
    """How much brighter (log) the front lens shows things than the back lens: as a whole by moment (n, 3), and by angle (HUES, 3).

    Both lenses are exposed alike, unless the camera was told otherwise, and their glass differs by a few percent that never change.
    That shows only where both see the same thing and it is neither dark nor burnt out: all the rest of the difference is stray light."""
    a, b = colour[..., :3].astype(np.float32), colour[..., 3:6].astype(np.float32)
    w = colour[..., 6:] * np.clip((np.minimum(a, b) - 0.15) / 0.1, 0, 1) * np.clip(1.5 - apart.reshape(len(apart), PLACES, -1).mean(2) / 8, 0, 1)[..., None]
    ratio = np.log((a + 0.01) / (b + 0.01))
    tone = _middle(ratio, w, 1)
    alike = (w * (np.abs(ratio - tone) < 0.06)).sum(1) / np.maximum(w.sum(1), 1e-6)
    trust = np.clip((alike - 0.4) / 0.3, 0, 1) * np.clip(w.mean(1) / 0.05, 0, 1)
    smooth = lambda x: gaussian_filter1d(x, per_second, axis=0, mode="nearest")
    tone = smooth(tone[:, 0] * trust) / np.maximum(smooth(trust), 1e-3) * np.clip(smooth(trust) / 0.3, 0, 1)
    some = np.linspace(0, len(a) - 1, min(len(a), 1200)).astype(int)
    rest, w = (ratio[some] - tone[some, None]).transpose(1, 0, 2), (w * trust[:, None])[some].transpose(1, 0, 2)
    know = np.minimum(w.sum(1), 10) * _roomy()[:, None]
    broad = lambda x: gaussian_filter1d(x, 3, axis=0, mode="wrap")
    hue = broad(np.clip(_middle(rest, w, 1)[:, 0], -0.08, 0.08) * know) / (broad(know) + 1)
    return np.clip(tone, -0.8, 0.8), hue.reshape(HUES, -1, 3).mean(1)


def _stray(light, lamps, apart, g):
    """Light that only one lens catches: from a lamp just outside its view, or from the sun on the glass.
    -> how much more of it the front lens has, in linear light (n, PLACES, 3), and how sure that is (n, PLACES, 1), moment by moment

    It is broad: it must be there on both sides of the cut and at the angles next to it too. The outline of something near is not:
    there the lenses really see different things. The same goes for the hand on the stick, where the camera's body leaves little room.
    And it must come from somewhere: that lens sees something burnt out, big or close enough to flood it.
    Places where that does not fit, and those that are burnt out, take what their neighbours say."""
    light = light.astype(np.float32)
    a, b = _even(np.sqrt(light[..., :3]), -g) ** 2, _even(np.sqrt(light[..., 3:6]), g) ** 2
    more, use, tells = a - b, light[..., 6], light[..., 7]
    here = more[:, 0]
    strong = np.abs(here).argmax(-1)[..., None]
    most, could = (np.take_along_axis(x, strong, -1)[..., 0] for x in (here, np.where(here > 0, lamps[:, 0], lamps[:, 1])))
    could = 0.01 + 3 * could.astype(np.float32)           # about twice the worst lamp in many hours of footage
    evidence = use * tells * (np.clip(2 - np.abs(most) / could, 0, 1) * _roomy())[:, None]   # and an arm at the stick must not vouch for itself
    noise = ((0.006 * (np.sqrt(a[:, 0]) + np.sqrt(b[:, 0]) + 0.05)) ** 2).sum(-1)[:, None]
    power = (here ** 2).sum(-1)[:, None] + noise

    def like(k):                                          # is the same light there, in the three strips k places further round?
        return np.clip((((np.roll(more, -k, 2) * here[:, None]).sum(-1) + noise) / power - 0.25) / 0.35, 0, 1)
    known = (use[:, 1:] > 0.4) & (tells[:, 1:] > 0.25 * tells[:, :1])
    broad = np.where(known, like(0)[:, 1:], 1).prod(1) * np.where(known.any(1), 1, 0.3 * (np.abs(here).max(-1) < 0.25))
    long = total = 0
    for k in range(-4, 5):
        there = np.roll(evidence, -k, 2)
        long, total = long + (like(k) * there).sum(1), total + there.sum(1)
    long = np.clip((long / np.maximum(total, 1e-6) - 0.55) / 0.25, 0, 1)
    long = long * long * (3 - 2 * long)
    calm = np.clip(1.5 - apart.reshape(len(apart), PLACES, -1).mean(2) / 20, 0.05, 1)
    w = (evidence[:, 0] * broad * long * calm)[..., None]

    def spread(x):                                        # mostly the place itself, but where that knows nothing, whoever does
        return sum(k * gaussian_filter1d(x, s, axis=1, mode="wrap") for k, s in ((1, 0.8), (0.06, 3), (0.004, 9)))
    now, sure = spread(here * w), spread(w)
    return now / (sure + 2e-6), sure / (sure + 0.03)      # a flash is bright, which tells little, but the dark before and after must not outvote it


def _haze(light, lamps, apart, tone, hue, per_second):
    """The same over time, for the renderer: (n, HUES, 3)"""
    there = np.stack([0.75 * hue + 0.25 * np.roll(hue, 1, 0), 0.75 * hue + 0.25 * np.roll(hue, -1, 0)], 1).reshape(PLACES, 3)      # as the shader reads it
    g = 0.5 * (tone[:, None, None] + there).astype(np.float32)
    some = [slice(i, i + 1024) for i in range(0, len(light), 1024)]                       # long clips would take a lot of memory at once
    now, sure = (np.concatenate(x) for x in zip(*(_stray(light[i], lamps[i], apart[i], g[i]) for i in some)))

    def over(seconds):
        x, y = (gaussian_filter1d(v, seconds * per_second, axis=0, mode="nearest") for v in (now * sure, sure))
        return x / (y + 1e-5)
    slow, quick = over(0.3), over(0.04)
    moves = np.abs(quick - slow).max(-1, keepdims=True) * 255 / 0.4                       # in steps you would see in a dark place
    more = slow + (quick - slow) * np.clip((moves - 1) / 3, 0, 1)                         # calm where nothing changes, quick where a light passes
    return np.clip(more, -0.9, 0.9).reshape(len(more), HUES, -1, 3).mean(2)


def _finish(cut, move, sure, apart, colour, light, lamps, per_second):
    """Raw measurements over time -> what the renderer uses."""
    move = steady(_median(move, 3), sure)
    low, high = limits()
    half = np.maximum(move, 0) / 2
    cut = gaussian_filter1d(gaussian_filter1d(cut, 1.4, axis=1, mode="wrap"), 0.09 * per_second, axis=0, mode="nearest")
    lo, hi = low + half + 0.25, high - half - 0.25
    cut = np.where(lo < hi, np.clip(cut, lo, np.maximum(lo, hi)), (lo + hi) / 2)
    room = np.minimum(cut - half - low, high - cut - half)
    tone, hue = _glass(colour, apart, per_second)
    haze = _haze(light, lamps, apart, tone, hue, per_second)
    # where both lenses show the same smooth thing (sky, walls) a wide blend hides the last bit of shading
    apart = gaussian_filter1d(gaussian_filter1d(apart, 2, axis=1, mode="wrap"), 0.2 * per_second, axis=0, mode="nearest")
    soft = 0.28 + 1.9 * np.exp(-(apart / 2.2) ** 2)
    soft = gaussian_filter1d(np.minimum(soft, np.maximum(room - 0.1, 0.16)), 1.0, axis=1, mode="wrap")
    return cut, move, soft, tone, np.tile(hue, (len(cut), 1, 1)), haze


def measure_frames(stage, clip, frames, progress=None):
    """frames: yields (frame number, pictures). -> raw measurements, in order."""
    matcher, out, seen, held = Matcher(stage), [], 0, []

    def add(tile, moment):
        stage.load(*moment[1])
        matcher.add(tile, clip.cams(moment[0]))

    for moment in frames:
        add(len(held), moment)
        held.append(moment)
        seen += 1
        if len(held) == BATCH:
            first = EDGE if out else 0
            out.append([m[first:BATCH - EDGE] for m in matcher.moments(BATCH)])
            held = held[-2 * EDGE:]
            for tile, m in enumerate(held):
                add(tile, m)
        if progress and seen % 16 == 0:
            progress(seen)
    first = EDGE if out else 0
    if len(held) > first:
        out.append([m[first:] for m in matcher.moments(len(held))])
    return [np.concatenate(x) for x in zip(*out)]


def spacing(clip):
    return 1 if clip.photo else max(1, round(clip.fps / PER_SECOND))


def join_path(clip):
    return clip.work / "join.npz"


_busy, _guard = {}, threading.Lock()


def ready(clip):
    """The clip's join if it has been measured, else None."""
    try:
        join = Join.load(join_path(clip))
        clip.fix = join.fix
        return join
    except (OSError, ValueError, KeyError):
        return None


def estimate(clip, progress=None, stop=None):
    """The clip's join: measured on the small preview video the first time, then kept in the clip's work folder.
    None for ready-made panoramas. progress: called with 0..1."""
    if clip.flat:
        return None
    with _guard:
        lock = _busy.setdefault(str(clip.path), threading.Lock())
    with lock:                                # two callers wait for one measurement instead of doing it twice
        join = ready(clip)
        if join:
            return join

        def report(x):
            if stop and stop.is_set():
                raise RuntimeError("stopped")
            if progress:
                progress(min(x, 1.0))

        clip.fix = calibrate.ensure(clip, lambda x: report(0.3 * x))
        every = spacing(clip)
        total = max(1, -(-clip.frames // every)) if not clip.photo else 1
        with clip.stage() as stage:
            frames = [(0, clip.pictures(0))] if clip.photo else clip.proxy_frames(every)
            raw = measure_frames(stage, clip, frames, lambda n: report(0.3 + 0.7 * n / total))
        join = Join(every, *_finish(*raw, clip.fps / every), clip.fix)
        join.save(join_path(clip))
        report(1.0)
        return join
