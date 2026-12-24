"""Dual-fisheye lens model. Camera frame: x right, y down, z out of the front lens."""
import hashlib

import numpy as np
from scipy.spatial.transform import Rotation as Rot

from . import insv

CANVAS_LENS_W, CANVAS_H = 8000.0, 6000.0
MIRROR = np.diag([-1.0, 1.0, -1.0])        # the back lens looks the other way
NO_FIX = np.zeros(6)


def first_fields(meta):
    out = {}
    for k, v in meta:
        out.setdefault(k, v)
    return out


def camera_id(meta):
    """Anonymous name of one physical camera: every unit has its own small calibration error."""
    f = first_fields(meta)
    return hashlib.sha1(f.get(1, b"?") + b"/" + f.get(2, b"?")).hexdigest()[:12]


def camera_model(meta):
    return first_fields(meta).get(2, b"").decode(errors="replace") or "360 camera"


class Lens:
    """Both lenses of one camera, for lens pictures of a given size.

    fix: what `calibrate` measured on real footage, on top of the factory numbers:
    [shift x, shift y (calibration px), turn x, y, z (degrees), scale]. Half goes to each lens.
    shift: how far right and down these pictures sit compared to the full-size ones (picture px).
    """

    def __init__(self, meta, size, fix=None, shift=0.0):
        f = first_fields(meta)
        v = [float(x) for x in f[54].decode().split("_")]
        crop = first_fields(insv.fields(f[27]))
        self.size, self.half = size, size / 2
        self.s = size / crop[3]                     # calibration px -> picture px
        fix = NO_FIX if fix is None else np.asarray(fix, float)
        self.fix, self.shift = fix, shift
        self.l = []
        for i in (0, 1):
            a = v[1 + i * 19: 1 + i * 19 + 19]      # 16 lens values, then canvas w, h and a tag
            sign = 1 if i == 0 else -1
            zoom = 1 + fix[5] / 2
            # lens <- camera, from yaw, pitch and roll (degrees, roll 90 = level)
            turn = Rot.from_euler("zyx", [90 - a[7], -a[5], -a[6]], degrees=True).as_matrix()
            undo = Rot.from_rotvec(np.radians(fix[2:5]) / 2 * sign).as_matrix().T
            self.l.append(dict(
                xi=a[0], fx=a[1] * zoom, fy=a[2] * zoom,
                cx=a[3] - i * CANVAS_LENS_W - CANVAS_LENS_W / 2 + fix[0] / 2 + shift / self.s,
                cy=a[4] - CANVAS_H / 2 + sign * fix[1] / 2 + shift / self.s,
                k=a[11:14], p=a[14:16],
                M=turn @ (MIRROR if i else np.eye(3)) @ undo))
        # the back lens sits about 3 cm behind the front one, straight along z
        self.base = abs(v[1 + 19 + 10] - v[1 + 10]) or 0.0324

    def project(self, d, i):
        """camera-frame directions (..., 3) -> x, y in the picture of lens i."""
        L = self.l[i]
        d = d @ L["M"].T
        z = d[..., 2] + L["xi"]
        x, y = d[..., 0] / z, d[..., 1] / z
        r2 = x * x + y * y
        g = 1 + r2 * (L["k"][0] + r2 * (L["k"][1] + r2 * L["k"][2]))
        p1, p2 = L["p"]
        gx = x * g + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
        gy = y * g + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
        return (L["fx"] * gx + L["cx"]) * self.s + self.half, (L["fy"] * gy + L["cy"]) * self.s + self.half

    def rays(self, x, y, i):
        """x, y in the picture of lens i -> camera-frame directions. The inverse of `project`."""
        L = self.l[i]
        gx = ((np.asarray(x, float) - self.half) / self.s - L["cx"]) / L["fx"]
        gy = ((np.asarray(y, float) - self.half) / self.s - L["cy"]) / L["fy"]
        p1, p2 = L["p"]
        qx, qy = gx, gy
        for _ in range(20):
            r2 = qx * qx + qy * qy
            g = 1 + r2 * (L["k"][0] + r2 * (L["k"][1] + r2 * L["k"][2]))
            qx, qy = ((gx - 2 * p1 * qx * qy - p2 * (r2 + 2 * qx * qx)) / g,
                      (gy - p1 * (r2 + 2 * qy * qy) - 2 * p2 * qx * qy) / g)
        r2 = qx * qx + qy * qy
        eta = (L["xi"] + np.sqrt(np.maximum(1 + (1 - L["xi"] ** 2) * r2, 0))) / (r2 + 1)
        d = np.stack([eta * qx, eta * qy, eta - L["xi"]], -1)
        return d @ L["M"]

    def numbers(self, i):
        """The ten values the shader needs: xi fx fy cx cy k1 k2 k3 p1 p2."""
        L = self.l[i]
        return [float(x) for x in (L["xi"], L["fx"], L["fy"], L["cx"], L["cy"], *L["k"], *L["p"])]

    @property
    def px(self):
        """calibration px across one lens picture."""
        return self.size / self.s
