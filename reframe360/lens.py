"""X4 dual-fisheye model. Camera frame: x right, y down, z out of the front lens."""
import numpy as np
from . import insv

CANVAS_LENS_W, CANVAS_H = 8000.0, 6000.0

class Lens:
    def __init__(self, meta, size):
        """meta: protobuf fields; size: pixel size of one (square) fisheye frame."""
        f = {}
        for k, v in meta: f.setdefault(k, v)
        v = [float(x) for x in f[54].decode().split("_")]
        crop = dict(insv.fields(f[27]))
        self.s = size / crop[3]                    # canvas px -> frame px
        self.half = size / 2
        self.l = []
        for i in range(2):
            a = v[1 + i * 19: 1 + i * 19 + 16]   # 16 lens values, then canvas w, h and a tag
            self.l.append(dict(xi=a[0], fx=a[1], fy=a[2], cx=a[3] - i * CANVAS_LENS_W - CANVAS_LENS_W / 2,
                               cy=a[4] - CANVAS_H / 2, ypr=a[5:8], k=a[11:14],
                               roll=np.radians(90 - a[7]) if i == 0 else 0.0))   # front sensor sits ~0.5 deg off level
    def project(self, d, i):
        """unit dirs (...,3) -> pixel x,y in lens i frame, and cos angle to its axis."""
        L = self.l[i]
        if i == 1: d = d * np.array([-1, 1, -1.0])
        c, s = np.cos(L["roll"]), np.sin(L["roll"]); d = np.stack([c * d[..., 0] - s * d[..., 1], s * d[..., 0] + c * d[..., 1], d[..., 2]], -1)
        z = d[..., 2] + L["xi"]
        x, y = d[..., 0] / z, d[..., 1] / z
        r2 = x * x + y * y
        g = 1 + r2 * (L["k"][0] + r2 * (L["k"][1] + r2 * L["k"][2]))
        return (L["fx"] * x * g + L["cx"]) * self.s + self.half, (L["fy"] * y * g + L["cy"]) * self.s + self.half, d[..., 2]
