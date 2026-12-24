"""Camera attitude from the gyro/accelerometer record: world(y down, level)-from-camera per frame."""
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

def _times(a, b):
    """Quaternion product, x y z w."""
    ax, ay, az, aw = np.moveaxis(a, -1, 0)
    bx, by, bz, bw = np.moveaxis(b, -1, 0)
    return np.stack([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz], -1)

def _chain(dq):
    """Running product of quaternions, starting at no turn. Done in blocks, so that numpy does the work."""
    n = len(dq); k = max(1, int(n ** 0.5)); m = -(-n // k)
    d = np.concatenate([dq, np.tile([0, 0, 0, 1.0], (m * k - n, 1))]).reshape(m, k, 4)
    for i in range(1, k): d[:, i] = _times(d[:, i - 1], d[:, i])
    for i in range(1, m): d[i] = _times(d[i - 1, -1][None], d[i])
    q = np.concatenate([[[0, 0, 0, 1.0]], d.reshape(-1, 4)[:n]])
    return q / np.linalg.norm(q, axis=1, keepdims=True)

def attitude(t, acc, gyr, hz=200, grav_s=2.0):
    """Returns (times, Rotation[]) imu->level world, zero-phase gravity correction."""
    gyr = still_fix(t, gyr)
    T = np.arange(t[0], t[-1], 1 / hz)
    ci = lambda x: np.interp(T, t, x)
    cg = np.cumsum(np.vstack([np.zeros(3), (gyr[1:] + gyr[:-1]) / 2 * np.diff(t)[:, None]]), 0)
    G = np.stack([ci(cg[:, i]) for i in range(3)], 1)
    Q = Rot.from_quat(_chain(Rot.from_rotvec(np.diff(G, axis=0)).as_quat()))
    k = max(1, int(len(t) / (t[-1] - t[0]) / hz))
    sa = np.stack([ci(gaussian_filter1d(acc[:, i], k)) for i in range(3)], 1)
    # The average over seconds changes slowly: 20 values per second are plenty, and 25 times faster. At both ends of the
    # clip only real samples count.
    raw = Q.apply(sa); step = max(1, round(hz / 20)); m = -(-len(raw) // step)
    slow = np.concatenate([raw, np.repeat(raw[-1:], m * step - len(raw), 0)]).reshape(m, step, 3).mean(1)
    wide = lambda x: gaussian_filter1d(x, grav_s * hz / step, axis=0, mode="constant")
    slow = wide(slow) / wide(np.ones((m, 1))); at = (np.arange(m) + 0.5) * step - 0.5
    up = np.stack([np.interp(np.arange(len(raw)), at, slow[:, i]) for i in range(3)], 1)
    up /= np.linalg.norm(up, axis=1, keepdims=True)
    # rotate the slowly drifting gravity estimate onto world up (0,-1,0)
    tgt = np.array([0, -1.0, 0]); ax = np.cross(up, tgt); s = np.linalg.norm(ax, axis=1); c = up @ tgt
    fix = Rot.from_rotvec(ax / np.maximum(s, 1e-9)[:, None] * np.arctan2(s, c)[:, None])
    return T, fix * Q
