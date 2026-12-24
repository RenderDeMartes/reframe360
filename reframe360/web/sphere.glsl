// Shared by the exporter (OpenGL 3.3) and the live viewer (WebGL2), so what you see is what you get.
// Directions are unit vectors: x right, y down, z forward.
const float PI = 3.14159265359;
const float RAD = 0.01745329252;

uniform sampler2D A0, A1, C0, C1;   // front and back lens: luma (or rgb), and chroma
uniform bool yuv;                   // luma and chroma apart
uniform bool limited;               // luma from 16 to 235 instead of 0 to 255
uniform bool pair;                  // both lenses side by side in A0 / C0
uniform bool flat360;               // A0 is one ready-made 2:1 panorama
uniform bool fine;                  // sharper (bicubic) sampling
uniform mat3 cam[9];                // camera <- world, at 9 heights of the sensor
uniform mat3 M0, M1;                // lens <- camera
uniform float L0[10], L1[10];       // xi fx fy cx cy k1 k2 k3 p1 p2
uniform float px;                   // calibration units across one lens picture

// Where the two lenses meet. The cut wanders round the ring, along the places where both lenses agree.
uniform sampler2D J0;               // by angle round the ring: cut (degrees), softness (degrees)
uniform sampler2D J1;               // by angle and distance from the cut: how far each lens is moved (degrees)
uniform sampler2D J2;               // by angle: colour difference of the lenses (log front/back), and stray light only the front lens caught (less than 0: the back lens)
uniform vec3 tone;                  // colour difference of the lenses as a whole (log front/back)
uniform float reach;                // degrees from the cut over which the move melts away

vec2 place(vec3 d, float L[10]) {
  vec2 q = d.xy / (d.z + L[0]);
  float r = dot(q, q);
  vec2 g = q * (1.0 + r * (L[5] + r * (L[6] + r * L[7])));
  g += vec2(2.0 * L[8] * q.x * q.y + L[9] * (r + 2.0 * q.x * q.x), L[8] * (r + 2.0 * q.y * q.y) + 2.0 * L[9] * q.x * q.y);
  return (vec2(L[1], L[2]) * g + vec2(L[3], L[4])) / px + 0.5;
}

// World direction -> place on a lens picture. The sensor is read row by row, so the row decides when it was seen.
vec2 seen(vec3 v, mat3 M, float L[10]) {
  vec2 t = place(M * (cam[4] * v), L);
  for (int n = 0; n < 2; n++) {
    float r = clamp(t.y, 0.0, 1.0) * 8.0;
    int i = int(min(r, 7.0));
    t = place(M * normalize(mix(cam[i] * v, cam[i + 1] * v, r - float(i))), L);
  }
  return t;
}

vec4 tap(sampler2D T, vec2 t, vec2 gx, vec2 gy) {
  vec2 n = vec2(textureSize(T, 0));
  float rho = max(length(gx * n), length(gy * n));
  if (!fine || rho > 1.6) return textureGrad(T, t, gx, gy);
  // Catmull-Rom in five bilinear reads
  vec2 p = t * n, c = floor(p - 0.5) + 0.5, f = p - c;
  vec2 w0 = f * (-0.5 + f * (1.0 - 0.5 * f)), w1 = 1.0 + f * f * (-2.5 + 1.5 * f);
  vec2 w2 = f * (0.5 + f * (2.0 - 1.5 * f)), w3 = f * f * (-0.5 + 0.5 * f), w12 = w1 + w2;
  vec2 a = (c - 1.0) / n, b = (c + w2 / w12) / n, d = (c + 2.0) / n;
  vec4 s = textureLod(T, vec2(b.x, a.y), 0.0) * w12.x * w0.y + textureLod(T, vec2(a.x, b.y), 0.0) * w0.x * w12.y
         + textureLod(T, b, 0.0) * w12.x * w12.y + textureLod(T, vec2(d.x, b.y), 0.0) * w3.x * w12.y
         + textureLod(T, vec2(b.x, d.y), 0.0) * w12.x * w3.y;
  float w = w12.x * w0.y + w0.x * w12.y + w12.x * w12.y + w3.x * w12.y + w12.x * w3.y;
  return mix(s / w, textureGrad(T, t, gx, gy), smoothstep(1.2, 1.6, rho));
}

vec3 colour(sampler2D Y, sampler2D C, vec2 t, vec2 gx, vec2 gy) {
  if (!yuv) return tap(Y, t, gx, gy).rgb;
  float y = tap(Y, t, gx, gy).r;
  vec2 c = textureGrad(C, t, gx, gy).rg - 128.0 / 255.0;
  if (limited) { y = (y - 16.0 / 255.0) * 255.0 / 219.0; c *= 255.0 / 224.0; }
  return vec3(y + 1.5748 * c.y, y - 0.1873 * c.x - 0.4681 * c.y, y + 1.8556 * c.x);
}

vec3 lens(int i, vec2 t, vec2 gx, vec2 gy) {
  if (pair) {
    vec2 h = vec2(0.5, 1.0);
    t.x = clamp(t.x, 0.002, 0.998);
    return colour(A0, C0, (t + vec2(float(i), 0.0)) * h, gx * h, gy * h);
  }
  return i == 0 ? colour(A0, C0, t, gx, gy) : colour(A1, C1, t, gx, gy);
}

// The same angle round the ring, moved `deg` degrees towards the front lens.
vec3 tilt(vec3 c, float deg) {
  float h = max(length(c.xy), 1e-6), s = sin(deg * RAD), k = cos(deg * RAD);
  return vec3(c.xy * ((h * k - c.z * s) / h), c.z * k + h * s);
}

// Makes one lens match the other: g brightens or darkens it, but what is burnt out stays white. `stray` is light that only one
// lens caught and `own` the part of it that is in this one. It adds up in linear light. Both lenses end up with the same share of
// it: little in dark places, where it shows, and all of it in bright ones, or white would turn grey.
vec3 even(vec3 c, vec3 g, vec3 own, vec3 stray) {
  vec3 k = exp(g);
  c = clamp(c * mix(k, max(k, vec3(1.0)), smoothstep(0.7, 1.0, max(c.r, max(c.g, c.b)))), 0.0, 1.0);
  c *= c;
  vec3 x = max(c - own, 0.1 * c);
  return sqrt(min(x + stray * mix(0.38, 1.0, smoothstep(0.05, 0.6, max(x.r, max(x.g, x.b)))), 1.0));
}

// Colour of the world in direction v. `off` is the distance from the cut, for drawing it.
vec3 sphere(vec3 v, out float off) {
  if (flat360) {
    vec3 c = cam[4] * v;
    vec2 t = vec2(atan(c.x, c.z) / (2.0 * PI) + 0.5, asin(clamp(c.y, -1.0, 1.0)) / PI + 0.5);
    vec2 gx = dFdx(t), gy = dFdy(t);
    gx.x -= floor(gx.x + 0.5); gy.x -= floor(gy.x + 0.5);
    off = 90.0;
    return colour(A0, C0, t, gx, gy);
  }
  vec3 c = cam[4] * v;
  float a = atan(c.y, c.x) / (2.0 * PI), n = float(textureSize(J1, 0).y);
  vec2 j = textureLod(J0, vec2(a, 0.5), 0.0).rg;
  float y = asin(clamp(c.z, -1.0, 1.0)) / RAD - j.x, near = min(abs(y) / reach, 1.0);
  float move = textureLod(J1, vec2(a, (near * (n - 1.0) + 0.5) / n), 0.0).r;
  float w = smoothstep(-j.y, j.y, y);
  off = y;
  vec2 t0 = seen(tilt(c, -move) * cam[4], M0, L0), t1 = seen(tilt(c, move) * cam[4], M1, L1);
  vec2 x0 = dFdx(t0), y0 = dFdy(t0), x1 = dFdx(t1), y1 = dFdy(t1);
  float fall = 1.0 - smoothstep(0.0, 1.0, abs(y) / 32.0);
  vec3 g = 0.5 * (tone + textureLod(J2, vec2(a, 0.25), 0.0).rgb * fall), stray = textureLod(J2, vec2(a, 0.75), 0.0).rgb * fall * fall;
  vec3 s = vec3(0.0);
  if (w > 0.0) s += w * even(lens(0, t0, x0, y0), -g, max(stray, 0.0), abs(stray));
  if (w < 1.0) s += (1.0 - w) * even(lens(1, t1, x1, y1), g, max(-stray, 0.0), abs(stray));
  return s;
}

// --- the virtual camera ---
uniform vec2 scale;                 // tan of half the view, across and down
uniform float dist;                 // 0 = plain lens, 1 = stereographic, in between = the usual 360 look
uniform float straight;             // 0 = curved, 1 = vertical lines stay straight (Pannini)

vec3 fish(vec2 u) {
  vec3 q = normalize(vec3(u * scale, 1.0));
  float b = dist * q.z, h = max(b * b - dist * dist + 1.0, 0.0);
  vec3 v = q * (b + sqrt(h));
  v.z -= dist;
  return v;
}
vec3 nat(vec2 u) {                  // a cylinder seen from `dist` behind its axis
  vec2 t = u * scale, r = normalize(vec2(t.x, 1.0));
  float b = dist * r.y, h = b * b - dist * dist + 1.0;
  vec2 q = r * (b + sqrt(h));
  q.y -= dist;
  return normalize(vec3(q.x, t.y * (q.y + dist), q.y));
}
vec3 ray(vec2 u) {                  // u: -1..1 across, -1..1 down
  if (straight <= 0.0) return fish(u);
  if (straight >= 1.0) return nat(u);
  return normalize(mix(fish(u), nat(u), straight));
}
vec3 globe(vec2 u) {                // the whole sphere as a 2:1 panorama
  float a = u.x * PI, b = u.y * PI / 2.0;
  return vec3(sin(a) * cos(b), sin(b), cos(a) * cos(b));
}

// --- colour ---
uniform float ev, contrast, warmth, tint, saturation, vibrance, lights, darks, fade, vignette, lutMix;
uniform sampler2D LUT;              // a cube laid out as n slices side by side
uniform float lutN;

vec3 lookup(vec3 c) {
  vec3 p = clamp(c, 0.0, 1.0) * (lutN - 1.0);
  float z = min(floor(p.b), lutN - 2.0);
  vec2 s = vec2(1.0 / (lutN * lutN), 1.0 / lutN), t = (p.rg + 0.5) * s;
  return mix(textureLod(LUT, t + vec2(z / lutN, 0.0), 0.0).rgb, textureLod(LUT, t + vec2((z + 1.0) / lutN, 0.0), 0.0).rgb, p.b - z);
}
vec3 grade(vec3 c, vec2 u) {
  const vec3 LUM = vec3(0.2126, 0.7152, 0.0722);
  c = pow(max(c, 0.0), vec3(2.2));
  c *= exp2(ev) * vec3(1.0 + 0.32 * warmth + 0.10 * tint, 1.0 - 0.18 * tint, 1.0 - 0.32 * warmth + 0.10 * tint);
  c = pow(c, vec3(1.0 / 2.2));
  float l = dot(c, LUM);
  c += c * (darks * 0.9 * pow(1.0 - clamp(l, 0.0, 1.0), 3.0) * (1.0 - exp(-l * 9.0)));      // lifts shadows, keeps black black
  c = mix(c, c + lights * (lights > 0.0 ? (1.0 - c) * 0.6 : c * 0.45), smoothstep(0.45, 1.0, l));
  vec3 s = clamp(c, 0.0, 1.0);
  c = contrast >= 0.0 ? mix(c, s * s * (3.0 - 2.0 * s), contrast) : mix(c, vec3(0.5), -contrast * 0.6);
  l = dot(c, LUM);
  float most = max(c.r, max(c.g, c.b)), least = min(c.r, min(c.g, c.b));
  c = l + (c - l) * max(0.0, 1.0 + saturation + vibrance * (1.0 - clamp((most - least) / max(most, 1e-3), 0.0, 1.0)));
  c = mix(c, 0.07 + c * 0.9, fade);
  if (lutMix > 0.0) c = mix(c, lookup(c), lutMix);
  return c * (1.0 - vignette * smoothstep(0.35, 1.45, length(u)));
}
