"""Corrects the small error left in a camera's factory lens numbers, using nothing but its own footage.

Where both lenses see the same thing, the two sight lines may only differ along the line between the lenses. Anything
else is calibration error: about a quarter of a degree on the camera this was written with, which is 5 pixels in an
ordinary export and enough to break every straight line that crosses the join. Six numbers describe it (see `lens.Lens`).
They belong to the camera, so they are measured once and then kept in the user's settings.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.optimize import least_squares

from . import settings
from .lens import Lens, NO_FIX

WIDE, HIGH, STEP = 1440, 181, 0.1            # the ring: 0.25 degrees per column, 0.1 per row
LIMIT = np.array([45, 45, 1.6, 1.6, 1.6, 0.012])
USUAL = np.array([12, 12, 0.3, 0.3, 0.3, 0.002])     # how large these errors normally are
_guard = threading.Lock()


def see(lens, cams, d, i):
    """Where lens i shows camera-frame directions d (n, 3) given for mid-exposure. -> x, y, camera at that row <- camera at mid-exposure."""
    turn = cams @ cams[4].T
    x, y = lens.project(d, i)
    for _ in range(3):
        r = np.clip(y / lens.size, 0, 1) * 8
        k = np.minimum(r.astype(int), 7)
        w = (r - k)[:, None, None]
        m = turn[k] * (1 - w) + turn[k + 1] * w
        v = np.einsum("nij,nj->ni", m, d)
        x, y = lens.project(v / np.linalg.norm(v, axis=1, keepdims=True), i)
    return x, y, m


def _ring(phi, e):
    phi, e = np.radians(phi), np.radians(e)
    return np.stack([np.cos(e) * np.cos(phi), np.cos(e) * np.sin(phi), np.sin(e)], -1)


def matches(clip, count, proxy=False):
    """Things both lenses show clearly, at `count` moments of the clip. -> (lens numbers, places in both lenses)"""
    import cv2
    from .stitch import Matcher
    found, mid = [], HIGH // 2
    lens = clip.lens(proxy)
    times = [0] if clip.photo else [int(f) for f in np.unique((np.linspace(0.04, 0.96, count) * (clip.frames - 1)).astype(int))]
    with clip.stage(proxy) as stage, ThreadPoolExecutor(4) as pool:
        matcher = Matcher(stage)
        for f, pictures in zip(times, pool.map(lambda f: clip.pictures(f, proxy), times)):
            stage.load(*pictures)
            cams = clip.cams(f)
            a, b = (np.frombuffer(into.read(components=4, dtype="f4"), "f4").reshape(HIGH, WIDE, 4) for into, _ in matcher.bands(cams, WIDE, HIGH, STEP))
            ga, gb = (np.pad(x[..., :3].mean(-1) * 255, ((0, 0), (40, 40)), mode="wrap") for x in (a, b))
            oa = np.pad(a[..., 3], ((0, 0), (40, 40)), mode="wrap")
            for j in range(8, WIDE, 24):
                c = j + 40
                T = ga[mid - 25:mid + 16, c - 14:c + 15]
                if oa[mid - 25:mid + 16, c - 14:c + 15].min() < 0.5 or T.std() < 12 or np.abs(np.diff(T, axis=1)).mean() < 1.5 or np.abs(np.diff(T, axis=0)).mean() < 1.0:
                    continue
                m = cv2.matchTemplate(gb[mid - 35:mid + 61, c - 22:c + 23], T, cv2.TM_CCOEFF_NORMED)
                _, v, _, (x, y) = cv2.minMaxLoc(m)
                if v < 0.93 or not (0 < x < m.shape[1] - 1 and 0 < y < m.shape[0] - 1):
                    continue
                other = m.copy()
                other[max(0, y - 6):y + 7, max(0, x - 3):x + 4] = -1
                if other.max() > v - 0.03:             # a repeating pattern: could be any of them
                    continue
                peak = lambda l, r: 0.5 * (l - r) / (l + r - 2 * v - 1e-9)
                phi = (j + 0.5) * 360 / WIDE
                found.append((f, phi, phi + (x - 8 + peak(m[y, x - 1], m[y, x + 1])) * 360 / WIDE, -0.5, (y - 10 + peak(m[y - 1, x], m[y + 1, x])) * STEP - 0.5))
    if not found:
        return None
    r = np.array(found)
    out = [[], [], [], []]
    for f in np.unique(r[:, 0]):
        q, cams = r[r[:, 0] == f], clip.cams(int(f))
        for i in (0, 1):
            x, y, turn = see(lens, cams, _ring(q[:, 1 + i], q[:, 3 + i]), i)
            out[2 * i].append(np.stack([x, y], 1))
            out[2 * i + 1].append(turn)
    return clip.meta, [np.concatenate(o) for o in out], lens.size, clip.lens(proxy).shift


def compare(meta, places, size, shift, fix):
    """-> degrees between the two sight lines: sideways (always an error), and along the lens axis (parallax, near = more)"""
    lens = Lens(meta, size, fix, shift)
    a, b = (np.einsum("nji,nj->ni", places[2 * i + 1], lens.rays(*places[2 * i].T, i)) for i in (0, 1))
    side = np.cross([0, 0, -1.0], a)
    side /= np.linalg.norm(side, axis=1, keepdims=True)
    along = np.cross(side, a)
    return np.degrees((side * b).sum(1)), np.degrees(np.arctan2((along * b).sum(1), (a * b).sum(1)))


def fit(groups):
    """groups: what `matches` returned, of any clips from one camera. -> dict with the correction and how much it helped, or None"""
    groups = [g for g in groups if g]
    total = sum(len(g[1][0]) for g in groups)
    if total < 120:
        return None

    def cost(v):
        out = []
        for g in groups:
            off, near = compare(*g, v)
            out += [np.tanh(off / 0.12) * 4, np.minimum(near, 0) / 0.05,             # nothing is further than infinity
                    np.minimum(np.abs(near), 0.25) * 1.4]                            # and far things sit at zero
        return np.concatenate([*out, v / USUAL * 3])

    v = least_squares(cost, NO_FIX, bounds=(-LIMIT, LIMIT), x_scale=[5, 5, 0.2, 0.2, 0.2, 0.002]).x
    error = [float(np.median(np.abs(np.concatenate([compare(*g, k)[0] for g in groups])))) for k in (NO_FIX, v)]
    if error[1] > 0.8 * error[0] or np.any(np.abs(v) > 0.98 * LIMIT):
        return None
    return dict(fix=[round(float(x), 5) for x in v], matches=total, before=round(error[0], 4), after=round(error[1], 4))


def relatives(clip, most=7):
    """Other clips next to this one: the more scenes, the better the measurement."""
    same = [p for p in sorted(clip.path.parent.iterdir()) if p.suffix.lower() == clip.path.suffix.lower() and p != clip.path and not p.name.startswith("._")]
    return [same[round(i)] for i in np.linspace(0, len(same) - 1, min(most, len(same)))] if same else []


def known(clip):
    """The correction for this clip's camera if it was measured before."""
    c = settings.load().get("cameras", {}).get(clip.camera)
    return np.array(c["fix"]) if c else None


def measure(clip, progress=None, more=7):
    """Measures the clip's camera now and remembers the result. -> dict or None"""
    from .clip import Clip
    groups, others = [matches(clip, 8)], relatives(clip, more)
    for i, p in enumerate(others):
        if progress:
            progress((i + 1) / (len(others) + 1))
        try:
            c = Clip(p)
            if c.camera == clip.camera:
                groups.append(matches(c, 3))
        except Exception:                      # a damaged neighbour must not stop the edit
            continue
    result = fit(groups)
    with _guard:
        cameras = settings.load().get("cameras", {})
        cameras[clip.camera] = result or dict(fix=[0.0] * 6, matches=sum(len(g[1][0]) for g in groups if g), before=0, after=0)
        cameras[clip.camera]["model"] = clip.model
        settings.update(cameras=cameras)
    return result


def ensure(clip, progress=None):
    """The correction for this clip's camera, measured the first time the camera is seen."""
    if clip.flat:
        return None
    fix = known(clip)
    if fix is None:
        measure(clip, progress)
        fix = known(clip)
    return fix
