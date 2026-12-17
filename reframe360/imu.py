"""Camera attitude from the gyro/accelerometer record: world(y down, level)-from-camera per frame."""
import struct
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation as Rot
from . import insv

def load(rec):
    meta = {}
    for k, v in insv.fields(rec[1]): meta.setdefault(k, v)
    rng = dict(insv.fields(meta[65]))
    a = np.frombuffer(rec[3], dtype=[("t", "<u8"), ("v", "<u2", 6)])
    v = a["v"].astype(float) - 32768
    e = np.frombuffer(rec.get(4, b""), dtype=[("t", "<u8"), ("e", "<f8")])
    ft = e["t"][e["t"] >= meta[24]] / 1e6
    return a["t"] / 1e6, v[:, :3] * rng[1] / 32768, np.radians(v[:, 3:] * rng[2] / 32768), ft, e["e"][e["t"] >= meta[24]]

def still_fix(t, gyr, win=1.0, thr=0.012):
    """Zero the gyro's bias wherever the camera is parked (tripod), as Studio does."""
    n = int(win * len(t) / (t[-1] - t[0])); m = len(t) // n
    g = gyr.copy()
    for i in range(m):
        s = slice(i * n, (i + 1) * n if i < m - 1 else len(t))
        if np.all(gyr[s].std(0) < thr) and np.linalg.norm(gyr[s].mean(0)) < 0.03: g[s] -= gyr[s].mean(0)
    return g

def attitude(t, acc, gyr, hz=200, grav_s=2.0):
    """Returns (times, Rotation[]) imu->level world, zero-phase gravity correction."""
    gyr = still_fix(t, gyr)
    T = np.arange(t[0], t[-1], 1 / hz)
    ci = lambda x: np.interp(T, t, x)
    cg = np.cumsum(np.vstack([np.zeros(3), (gyr[1:] + gyr[:-1]) / 2 * np.diff(t)[:, None]]), 0)
    G = np.stack([ci(cg[:, i]) for i in range(3)], 1)
    dq = Rot.from_rotvec(np.diff(G, axis=0)).as_quat()
    q = np.zeros((len(T), 4)); q[0] = (0, 0, 0, 1)
    x, y, z, w = 0., 0., 0., 1.
    for i, (a, b, c, d) in enumerate(dq.tolist(), 1):
        x, y, z, w = w*a+x*d+y*c-z*b, w*b-x*c+y*d+z*a, w*c+x*b-y*a+z*d, w*d-x*a-y*b-z*c
        q[i] = (x, y, z, w)
    Q = Rot.from_quat(q)
    k = max(1, int(len(t) / (t[-1] - t[0]) / hz))
    sa = np.stack([ci(gaussian_filter1d(acc[:, i], k)) for i in range(3)], 1)
    up = gaussian_filter1d(Q.apply(sa), grav_s * hz, axis=0, mode="nearest")
    up /= np.linalg.norm(up, axis=1, keepdims=True)
    # rotate the slowly drifting gravity estimate onto world up (0,-1,0)
    tgt = np.array([0, -1.0, 0]); ax = np.cross(up, tgt); s = np.linalg.norm(ax, axis=1); c = up @ tgt
    fix = Rot.from_rotvec(ax / np.maximum(s, 1e-9)[:, None] * np.arctan2(s, c)[:, None])
    return T, fix * Q
