"""Following a person or a thing round the whole sphere.

The tracker never looks at a flat video. For every frame it points a small virtual camera at where the subject was, so
the subject is always in the middle, upright and undistorted, and neither the edge of a lens nor the join gets in the way.
"""
import base64
import functools
import io
import json
import re
import threading

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import linear_sum_assignment

from . import detect, settings, stitch
from .clip import direction, yaw_pitch
from .plan import turn

RATE = 15                    # measurements per second of footage
SURE, LOST = 0.45, 0.25      # tracker score that is good, and that is too low
MEAN, STD = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)
_h = 0.5 * (1 - np.cos(2 * np.pi * np.arange(1, 17) / 17))
WINDOW = np.outer(_h, _h)


# --- the small virtual camera (stereographic: shapes stay true even when the subject is huge) ---
def spread(half):
    """`fov` for `Stage.draw` at distance 1 so that the picture reaches `half` units from its middle."""
    return float(np.degrees(2 * np.arctan(half)))


def to_world(x, y, view):
    """Units on the picture plane of a camera with matrix `view` -> world direction."""
    r = x * x + y * y
    return view @ np.array([2 * x, 2 * y, 1 - r]) / (1 + r)


def to_plane(d, view):
    """World direction -> units on the picture plane."""
    v = view.T @ d
    return v[0] / (1 + v[2]), v[1] / (1 + v[2])


def degrees(size):
    """Length across the middle of the picture plane -> degrees."""
    return np.degrees(4 * np.arctan(size / 2))


def units(deg):
    return 2 * np.tan(np.radians(deg) / 4)


class Box:
    """Where a subject is: world direction of its middle, and its width and height in picture-plane units."""

    def __init__(self, d, w, h):
        self.d, self.w, self.h = np.asarray(d, float), float(w), float(h)

    @classmethod
    def at(cls, yaw, pitch, width, height):
        """From degrees."""
        return cls(direction(yaw, pitch), units(width), units(height))

    @property
    def view(self):
        y, p = yaw_pitch(self.d)
        return turn(y, p)

    def angles(self):
        y, p = yaw_pitch(self.d)
        return float(y), float(p), float(degrees(self.w)), float(degrees(self.h))

    def apart(self, other):
        """Distance between two boxes, where 1 = half their size."""
        x, y = to_plane(other.d, self.view)
        return float(np.hypot(x / ((self.w + other.w) / 4), y / ((self.h + other.h) / 4)))


class Eye:
    """Looks at one clip through small virtual cameras."""

    def __init__(self, clip):
        self.clip, self.join = clip, None if clip.flat else stitch.ready(clip) or stitch.default_join(clip.fix)
        self.stage, self.cam = clip.stage(), None

    def load(self, f, pictures):
        self.stage.load(*pictures)
        if self.join:
            self.stage.set_join(self.join.at(f))
        self.cam = self.clip.cams(f)

    def look(self, view, half, size):
        """rgb picture (size, size, 3), reaching `half` units from its middle."""
        return np.frombuffer(self.stage.draw(self.cam, view, (size, size), spread(half), 1.0), np.uint8).reshape(size, size, 3)

    def close(self):
        self.stage.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _ready(picture):
    return ((picture.astype(np.float32) / 255 - MEAN) / STD).transpose(2, 0, 1)[None]


class Tracker:
    """Follows one subject from frame to frame (VitTrack network)."""

    def __init__(self, eye, box):
        self.eye, self.net = eye, detect.session("vittrack_2023sep.onnx")
        self.start(box)

    def start(self, box):
        self.box, self.score = box, 1.0
        self.template = _ready(self.eye.look(box.view, min(np.sqrt(box.w * box.h), 1.2), 128))

    def step(self, wider=1.0):
        """Finds the subject on the picture that is now loaded. -> how sure it is, 0..1"""
        b, view = self.box, self.box.view
        half = min(2 * np.sqrt(b.w * b.h) * wider, 1.7)
        conf, size, shift = self.net.run(None, {"template": self.template, "search": _ready(self.eye.look(view, half, 256))})
        m = conf[0, 0] * WINDOW
        y, x = np.unravel_index(m.argmax(), m.shape)
        self.score = float(m[y, x])
        if self.score < LOST:
            return self.score
        px, py = (((v + shift[0, i, y, x]) / 16 * 2 - 1) * half for i, v in enumerate((x, y)))
        w, h = (float(size[0, i, y, x]) * 2 * half / (1 + px * px + py * py) for i in (0, 1))
        calm = 0.35
        self.box = Box(to_world(px, py, view), b.w + calm * (np.clip(w, b.w * 0.6, b.w * 1.6) - b.w), b.h + calm * (np.clip(h, b.h * 0.6, b.h * 1.6) - b.h))
        return self.score


class Track:
    """The path of one subject. rows: frame, yaw, pitch, width, height (degrees), how sure."""

    def __init__(self, id, name, kind, rows):
        self.id, self.name, self.kind, self.rows = id, name, kind, np.asarray(rows, float).reshape(-1, 6)

    def anchor(self):
        """The point to aim at, per row: chin height for people (that never jumps when the legs disappear), the middle for things."""
        _, yaw, pitch, w, h = self.rows[:, :5].T
        if self.kind != "person":
            return yaw, pitch
        return yaw, np.clip(pitch + h / 2 - np.minimum(0.55 * w, 0.45 * h), -90, 90)

    def path(self, clip, smooth=0.5):
        """-> world direction for every frame of the clip, and the subject's height in degrees."""
        f, k = np.arange(clip.frames), self.rows[:, 5] > 0
        rows = self.rows[k] if k.any() else self.rows
        yaw, pitch = (a[k] if k.any() else a for a in self.anchor())
        d = direction(yaw, pitch)
        d = np.stack([np.interp(f, rows[:, 0], d[:, i]) for i in range(3)], 1)
        size = np.interp(f, rows[:, 0], rows[:, 4])
        s = max(smooth, 0.08) * clip.fps
        d = gaussian_filter1d(d, s, axis=0, mode="nearest")
        size = np.exp(gaussian_filter1d(np.log(np.maximum(size, 1)), max(s, 0.8 * clip.fps), mode="nearest"))
        return d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9), size

    def info(self, clip, points=False):
        k = self.rows[:, 5] > 0
        out = dict(id=self.id, name=self.name, kind=self.kind, first_s=round(self.rows[0, 0] / clip.fps, 2), last_s=round(self.rows[-1, 0] / clip.fps, 2),
                   seen=round(float(k.mean()), 2), sure=round(float(self.rows[k, 5].mean()) if k.any() else 0.0, 2))
        if points:                                   # time, yaw, pitch of the anchor, height; None where it was lost
            yaw, pitch = self.anchor()
            out["points"] = [[round(r[0] / clip.fps, 2), round(y, 1), round(p, 1), round(r[4], 1)] if r[5] > 0 else [round(r[0] / clip.fps, 2), None, None, None] for r, y, p in zip(self.rows, yaw, pitch)]
        return out


# --- files ---
def folder(clip):
    return clip.work / "tracks"


def save(clip, t, picture=None):
    d = dict(id=t.id, name=t.name, kind=t.kind, rows=[[int(r[0]), *(round(float(x), 3) for x in r[1:])] for r in t.rows])
    if picture is not None:
        b = io.BytesIO()
        picture.save(b, "JPEG", quality=85)
        d["picture"] = base64.b64encode(b.getvalue()).decode()
    elif (old := _read(clip, t.id)) and "picture" in old:
        d["picture"] = old["picture"]
    settings.write_json(folder(clip) / f"{t.id}.json", d)


def _read(clip, id):
    if not re.fullmatch(r"[\w-]{1,40}", id):
        raise ValueError(f"'{id}' is not the id of a tracked subject")
    try:
        return json.loads((folder(clip) / f"{id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load(clip, id):
    d = _read(clip, id)
    return Track(d["id"], d["name"], d["kind"], d["rows"]) if d else None


def load_all(clip):
    """{id: Track} of everything tracked in this clip."""
    out = {}
    if folder(clip).is_dir():
        for p in sorted(folder(clip).glob("*.json"), key=lambda p: p.stat().st_mtime):
            t = load(clip, p.stem)
            if t is not None:
                out[t.id] = t
    return out


def picture(clip, id):
    """Small JPEG of the subject, or None."""
    d = _read(clip, id)
    return base64.b64decode(d["picture"]) if d and "picture" in d else None


def rename(clip, id, name):
    t = load(clip, id)
    if t is None:
        raise ValueError(f"there is no tracked subject '{id}'")
    t.name = name.strip()[:60] or t.name
    save(clip, t)


def remove(clip, id):
    if _read(clip, id) is not None:
        (folder(clip) / f"{id}.json").unlink()


def free_id(clip, kind):
    base, have, i = re.sub(r"\W+", "-", kind.lower()).strip("-") or "subject", load_all(clip), 1
    while f"{base}-{i}" in have:
        i += 1
    return f"{base}-{i}"


# --- following ---
def guess(eye, yaw, pitch, size=None):
    """What is at this spot? -> (kind, Box). size: roughly how large it is, in degrees."""
    view, half = turn(yaw, pitch), units(min(max((size or 40) * 2.5, 40), 150)) / 2
    d = direction(yaw, pitch)
    best = None
    for half in (half, min(half * 2.2, 1.6)):
        for name, score, x0, y0, x1, y1 in detect.things(eye.look(view, half, 640), 0.35):
            x0, y0, x1, y1 = ((v / 320 - 1) * half for v in (x0, y0, x1, y1))
            if x0 <= 0 <= x1 and y0 <= 0 <= y1 and max(x1 - x0, y1 - y0) < 1.9 * half:
                area = (x1 - x0) * (y1 - y0)
                fit = score / (1 + 3 * area) * (1.25 if name == "person" else 1)
                if best is None or fit > best[0]:
                    best = fit, name, _centred(x0, y0, x1, y1, view)
        if best:
            return best[1], best[2]
    s = units(size or 14)
    return "spot", Box(d, s, s)


def _centred(x0, y0, x1, y1, view):
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    k = 1 + cx * cx + cy * cy
    return Box(to_world(cx, cy, view), (x1 - x0) / k, (y1 - y0) / k)


def portrait(eye, box, kind):
    """Small picture to recognise the subject by."""
    from PIL import Image
    b = box
    if kind == "person":                             # head and shoulders
        w = min(b.w * 1.15, b.h)
        b = Box(to_world(0, -b.h / 2 + w * 0.5, b.view), w, w)
    return Image.fromarray(eye.look(b.view, min(max(b.w, b.h) * 0.62, 1.4), 200))


def _backwards(clip, every, first):
    """Frames from `first` down to 0, decoded in short forward pieces."""
    end = first
    while end >= 0:
        start = max(0, end - every * 47)
        start += (end - start) % every
        for item in reversed(list(clip.proxy_frames(every, start, end - start + 1))):
            yield item
        end = start - every


def follow(clip, seeds, name=None, kind=None, id=None, progress=None, stop=None, start=None, end=None):
    """Follows a subject through the clip and saves the track.

    seeds: [(seconds, yaw, pitch, width, height)] in degrees, places where the subject certainly is; one is enough.
    width and height may be None: then it is worked out what is at that spot. start, end: seconds to stay within.
    -> Track
    """
    if clip.photo:
        raise ValueError("nothing moves in a photo: aim at the place instead")
    every = max(1, round(clip.fps / RATE))
    lo, hi = clip.frame(start or 0) // every, clip.frame(clip.duration if end is None else end) // every
    marks = {min(max(clip.frame(s[0]) // every, lo), hi): s for s in seeds}      # everything below counts in steps, not frames
    order = sorted(marks)
    total, done, rows = max(1, hi - lo), 0, {}

    def report():
        if stop and stop.is_set():
            raise RuntimeError("stopped")
        if progress:
            progress(min(done / total, 1.0))

    with Eye(clip) as eye:
        def box_of(s):
            nonlocal kind
            if s[3] and s[4]:
                return Box.at(*s[1:5])
            k, b = guess(eye, s[1], s[2], s[3] or s[4])
            kind = kind or k
            return b

        eye.load(order[0] * every, clip.pictures(order[0] * every))
        first = box_of(marks[order[0]])
        kind = kind or guess(eye, *first.angles()[:2], max(first.angles()[2:]))[0]
        face = portrait(eye, first, kind)

        def run(frames, tracker, anchors, way):
            nonlocal done
            lost, last = 0, order[0]                 # last: when we were certain
            sizes, scores = [tracker.box.h] * RATE, [1.0] * RATE       # of the last second
            for f, pictures in frames:
                k = f // every
                if not lo <= k <= hi:
                    continue
                eye.load(f, pictures)
                before = tracker.box
                score = tracker.step(1.0 + 0.5 * min(lost, 3))
                if not 0.5 < tracker.box.h / sizes[0] < 2.0:      # nothing grows or shrinks that fast: this is something else
                    tracker.box, score = Box(before.d, before.w, sizes[0]), 0.0
                sizes = sizes[1:] + [tracker.box.h]
                if k in anchors:
                    b = box_of(marks[k])
                    apart = tracker.box.apart(b)
                    if score < LOST or apart > 0.8:  # we had drifted off: go straight from the last certain place to this one
                        for j in range(last + way, k, way):
                            rows[j] = _between(rows[last], b.angles(), (j - last) / (k - last)) if abs(k - last) <= 4 * RATE else (*rows[last][:4], 0.0)
                    if score < 0.6 or apart > 0.8:   # the subject looks different by now
                        tracker.start(b)
                        score, sizes = max(score, SURE), [b.h] * RATE
                    last = k
                lost = 0 if score >= LOST else lost + 1
                rows[k] = (*tracker.box.angles(), score if score >= LOST else 0.0)
                done += 1
                if done % 8 == 0:
                    report()
                scores = scores[1:] + [score]
                if sum(scores) < 0.42 * RATE and not any((a - k) * way > 0 for a in anchors):
                    good = [j for j in rows if (j - order[0]) * way >= 0 and (rows[j][4] >= 0.5 or j in anchors)]
                    for j in range(max(good, key=lambda j: j * way) + way, k + way, way):
                        rows.pop(j, None)            # it is gone: do not pretend to know where it is
                    break

        rows[order[0]] = (*first.angles(), 1.0)
        run(clip.proxy_frames(every, (order[0] + 1) * every, (hi - order[0]) * every), Tracker(eye, first), set(order[1:]), 1)
        if order[0] > lo:
            eye.load(order[0] * every, clip.pictures(order[0] * every))
            run(_backwards(clip, every, (order[0] - 1) * every), Tracker(eye, first), set(), -1)
    t = Track(id or free_id(clip, name or kind), name or kind.capitalize(), kind, [(k * every, *rows[k]) for k in sorted(rows)])
    save(clip, t, face)
    if progress:
        progress(1.0)
    return t


def _between(a, b, k):
    """Row k of the way from place a to place b (yaw, pitch, width, height, ...)."""
    d = (1 - k) * direction(a[0], a[1]) + k * direction(b[0], b[1])
    y, p = yaw_pitch(d / max(np.linalg.norm(d), 1e-9))
    return float(y), float(p), a[2] + (b[2] - a[2]) * k, a[3] + (b[3] - a[3]) * k, SURE


# --- finding everybody ---
STRIP_W, STRIP_H, SPAN, TOP = 1536, 480, 390.0, 60.0    # the sphere as one long picture, with some overlap where it closes
PER_DEG = STRIP_W / SPAN
SCAN, PEOPLE = 4, [4, 3]                                 # versions of the saved scan and of the saved list of people
_guard = threading.Lock()


def strip(eye):
    """A levelled band round the whole sphere: yaw -195..195, pitch 60..-62."""
    tall = STRIP_H / PER_DEG
    return np.frombuffer(eye.stage.draw(eye.cam, size=(STRIP_W, STRIP_H), pano=True, part=(0, -(TOP - tall / 2) / 90, SPAN / 360, tall / 180)), np.uint8).reshape(STRIP_H, STRIP_W, 3)


def everything(eye, least=0.4):
    """What is on the picture now loaded: [(name, score, yaw, pitch, width, height, colours)]"""
    pic, found = strip(eye), []
    for name, score, *box in _closed(detect.things(pic, least)):
        x0, y0, x1, y1 = box
        yaw, pitch = ((x0 + x1) / 2 - STRIP_W / 2) / PER_DEG, TOP - (y0 + y1) / 2 / PER_DEG
        yaw = (yaw + 180) % 360 - 180
        w, h = (x1 - x0) / PER_DEG, (y1 - y0) / PER_DEG
        if any(n == name and _same(yaw, pitch, w, h, *b) for n, b, _ in found):
            continue                                     # seen at both ends of the band, or boxed twice
        x = np.arange(int(x0), max(int(x1), int(x0) + 2)) % int(360 * PER_DEG) if x1 > STRIP_W else np.arange(int(max(x0, 0)), int(min(max(x1, x0 + 2), STRIP_W)))
        cut = pic[int(max(y0, 0)):int(max(y1, y0 + 2)), x].astype(np.float32)
        found.append((name, (yaw, pitch, w, h), (round(score, 3), round(yaw, 2), round(pitch, 2), round(w * float(np.cos(np.radians(pitch))), 2), round(h, 2), _colours(cut))))
    return [(n, *rest) for n, _, rest in found]


def _closed(found):
    """Puts together what the two ends of the band cut in half."""
    out, turn = list(found), 360 * PER_DEG
    for a in found:
        for b in found:
            if a is not b and a[0] == b[0] and a[4] > STRIP_W - 6 and b[2] < 6 and a in out and b in out:      # a ends at the right, b starts at the left
                tall = min(a[5], b[5]) - max(a[3], b[3])
                if tall > 0.6 * max(a[5] - a[3], b[5] - b[3]) and a[2] < b[4] + turn:
                    out[out.index(a)] = (a[0], max(a[1], b[1]), a[2], min(a[3], b[3]), max(b[4] + turn, a[4]), max(a[5], b[5]))
                    out.remove(b)
    return sorted(out, key=lambda f: -f[1])


def _same(yaw, pitch, w, h, yaw2, pitch2, w2, h2):
    """Are these two boxes (degrees) round the same thing?"""
    x = (w + w2) / 2 - abs((yaw - yaw2 + 180) % 360 - 180)
    y = (h + h2) / 2 - abs(pitch - pitch2)
    x, y = min(x, w, w2), min(y, h, h2)
    if x <= 0 or y <= 0:
        return False
    a, b, both = w * h, w2 * h2, x * y
    return both > 0.55 * (a + b - both) or both > 0.85 * min(a, b) and min(a, b) > 0.25 * max(a, b)


def _colours(cut):
    """Average colours at a few heights of a picture, to tell people apart by their clothes."""
    h, w = cut.shape[:2]
    if not h or not w:
        return [0.0] * 18
    cells = [cut[int(h * a):max(int(h * b), int(h * a) + 1), int(w * 0.25):max(int(w * 0.75), int(w * 0.25) + 1)].mean((0, 1)) for a, b in ((0.02, 0.12), (0.12, 0.25), (0.25, 0.4), (0.4, 0.55), (0.55, 0.75), (0.75, 0.95))]
    return [round(float(v) / 255, 3) for v in np.concatenate(cells)]


def scan(clip, progress=None, stop=None, again=False):
    """Looks for people and things all round, about once a second. Saved, so it happens once per clip.
    -> (frames between two looks, [(frame, everything(...))])"""
    file = clip.work / "scan.json"
    with _guard:
        if not again:
            try:
                d = json.loads(file.read_text(encoding="utf-8"))
                if d["version"] == SCAN:
                    return d["every"], d["moments"]
            except (OSError, ValueError, KeyError):
                pass
        every = clip.frames if clip.photo else max(1, round(clip.fps * float(np.clip(clip.duration / 120, 0.5, 2.0))))
        total, moments = -(-clip.frames // every), []
        with Eye(clip) as eye:
            for f, pictures in clip.proxy_frames(every):
                if stop and stop.is_set():
                    raise RuntimeError("stopped")
                eye.load(f, pictures)
                moments.append([f, everything(eye)])
                if progress:
                    progress(len(moments) / total)
        settings.write_json(file, dict(version=SCAN, every=every, moments=moments))
        return every, moments


class Person:
    """One person, seen at several moments. rows: frame, score, yaw, pitch, width, height."""

    def __init__(self, rows, colours, body):
        self.rows, self.colours, self.body = np.array(rows, float).reshape(-1, 6), np.array(colours).reshape(-1, 18), np.array(body).reshape(-1, 3)

    def only(self, which):
        return Person(self.rows[which], self.colours[which], self.body[which])

    def __add__(self, other):
        rows = np.concatenate([self.rows, other.rows])
        o = np.argsort(rows[:, 0], kind="stable")
        return Person(rows[o], np.concatenate([self.colours, other.colours])[o], np.concatenate([self.body, other.body])[o])

    @functools.cached_property
    def look(self):
        return np.median(self.colours, 0)

    @functools.cached_property
    def height(self):
        return float(np.median(self.rows[:, 5]))

    @functools.cached_property
    def width(self):
        return float(np.median(self.rows[:, 4]))

    @functools.cached_property
    def place(self):
        """Usual direction from the camera, seen from the camera itself. Steady for whoever holds the stick."""
        d = self.body.mean(0)
        return d / max(np.linalg.norm(d), 1e-9)

    @functools.cached_property
    def wander(self):
        """How far this person strays from the usual place, degrees."""
        return float(np.degrees(np.arccos(np.clip(self.body @ self.place, -1, 1))).mean())

    @property
    def holding(self):
        """How well this fits whoever carries the camera: there all the time, close, always at the same side of it, and towards the stick (the camera's y axis)."""
        stick = np.degrees(np.arccos(np.clip(self.place[1], -1, 1)))
        return float(len(self.rows) * (self.height + self.width) ** 1.5 / (20 + self.wander) * np.interp(stick, (35, 55), (2, 1)))

    @property
    def weight(self):
        return float((self.rows[:, 1] * np.minimum(self.rows[:, 5], 60) ** 0.7).sum())


def _angle(a, b):
    return np.degrees(np.arccos(np.clip(a @ b, -1, 1)))


ALIKE = {"car", "truck", "bus", "train"}, {"dog", "cat", "horse", "sheep", "cow", "bear"}, {"bicycle", "motorcycle"}      # easily taken for each other


def _look(a, b):
    """How different two sets of colours are. Counts for more in the dark, where everything looks alike."""
    a, b = np.asarray(a), np.asarray(b)
    return np.abs(a - b).mean(-1) * 0.3 / (0.12 + 0.6 * np.maximum(a.mean(-1), b.mean(-1)))


def link(clip, every, moments, kind="person"):
    """Who is who in a scan. -> [Person], most important first"""
    seen, kinds = [], next((k for k in ALIKE if kind in k), {kind})
    for f, found in moments:
        q = [x for x in found if x[0] in kinds]
        d = direction(np.array([x[2] for x in q]), np.array([x[3] for x in q])).reshape(-1, 3)
        seen.append((f, q, d, clip.att[f].inv().apply(d).reshape(-1, 3) if len(q) else d))
    # 1. short pieces nobody can argue about: the same place (in the world, or seen from the camera), size and clothes
    pieces, live = [], []
    for f, q, world, body in seen:
        live = [p for p in live if f - p["f"] <= 2 * every]
        cost = np.full((len(live), len(q)), 3.0)         # 3 = rather start a new piece
        for i, p in enumerate(live):
            for j, x in enumerate(q):
                far = min(_angle(p["world"], world[j]), _angle(p["body"], body[j]))
                reach = 0.5 * max(p["w"], x[4]) + 8 * (f - p["f"]) / clip.fps + 2
                look = float(_look(p["look"], x[6]))
                size = abs(np.log(max(x[5], 1) / max(p["h"], 1))) + 0.5 * abs(np.log(max(x[4], 1) / max(p["w"], 1)))
                if far < reach and look < 0.13 and size < 0.9:
                    cost[i, j] = min(far / reach + look / 0.1 + 1.5 * size, 2.9)
        taken = set()
        for i, j in zip(*linear_sum_assignment(cost)) if cost.size else ():
            if cost[i, j] < 3:
                p, x = live[i], q[j]
                p["rows"].append((f, *x[1:6])), p["colours"].append(x[6]), p["bodies"].append(body[j])
                p.update(f=f, world=world[j], body=body[j], w=x[4], h=x[5], look=0.6 * p["look"] + 0.4 * np.array(x[6]))
                taken.add(j)
        for j, x in enumerate(q):
            if j not in taken:
                p = dict(f=f, world=world[j], body=body[j], w=x[4], h=x[5], look=np.array(x[6]), rows=[(f, *x[1:6])], colours=[x[6]], bodies=[body[j]])
                pieces.append(p), live.append(p)
    people = [Person(p["rows"], p["colours"], p["bodies"]) for p in pieces]
    # 2. pieces that belong together, the most alike first
    people = sorted(people, key=lambda p: -p.weight)[:240]
    cost = np.full((len(people), len(people)), 9.0)
    for i, a in enumerate(people):
        cost[i, i + 1:] = _alike(a, people[i + 1:], clip.fps)
    while cost.size and cost.min() < 1:
        i, j = np.unravel_index(cost.argmin(), cost.shape)
        people[i], people[j] = people[i] + people[j], None
        cost[j], cost[:, j] = 9, 9
        rest = [k for k, p in enumerate(people) if p is not None and k != i]
        cost[i], cost[:, i] = 9, 9
        cost[i, rest] = _alike(people[i], [people[k] for k in rest], clip.fps)
    return sorted((p for p in people if p is not None), key=lambda p: -p.weight)


def _alike(a, others, fps):
    """Could these be the same person as `a`? One number each: under 1 means yes, lower is surer."""
    if not others:
        return np.zeros(0)
    look = _look(np.array([b.look for b in others]), a.look)
    height = np.array([b.height for b in others])
    size = np.abs(np.log(np.maximum(height, 1) / max(a.height, 1)))
    out = np.full(len(others), 9.0)
    for k in np.flatnonzero((look < 0.12) & (size < 0.7)):
        b = others[k]
        gap = max(b.rows[0, 0] - a.rows[-1, 0], a.rows[0, 0] - b.rows[-1, 0], 0) / fps
        if not gap and np.isin(a.rows[:, 0], b.rows[:, 0], assume_unique=True).sum() > 0.04 * min(len(a.rows), len(b.rows)):
            continue                                     # both in the same picture
        if min(a.height, b.height) > 32:                 # close by: judged by the place next to the camera
            out[k] = look[k] / 0.12 * 0.45 + size[k] * 0.35 + _angle(a.place, b.place) / 90 * 0.6
        else:
            ra, rb = (a.rows[-1], b.rows[0]) if a.rows[-1, 0] <= b.rows[0, 0] else (a.rows[0], b.rows[-1])
            far = _angle(direction(ra[2], ra[3]), direction(rb[2], rb[3]))
            out[k] = look[k] / 0.08 * 0.4 + size[k] * 0.5 + far / (15 + 10 * min(gap, 4)) * 0.4 + 0.1 * min(gap, 10)
    return out


def _holder(clip, moments, people):
    """Whoever carries the camera, or put it down in front of them: close by, and there most of the time. -> Person or None"""
    near = [p for p in people if max(p.height, p.width) > 38 and (p.wander < 30 or len(p.rows) > 0.7 * len(moments))]
    for share in (0.35, 0.2):                            # some lower the camera for a while, and are not to be seen then
        some = [p for p in near if len(p.rows) > share * len(moments)]
        if some:
            return _steady(clip, moments, max(some, key=lambda p: p.holding))


def _steady(clip, moments, who, gone=1.7, known=0.6):
    """Puts the holder together again where `link` lost them, because somebody passed in front for example: at every moment the one who
    looks most like them, as one path through the clip (dynamic programming). gone: the price of not being there."""
    first, seen = {(r[0], r[2], r[3]) for r in who.rows}, []
    for f, found in moments:
        q = [x for x in found if x[0] == "person"]
        box = np.array([x[1:6] for x in q], float).reshape(-1, 5)        # score, yaw, pitch, width, height
        seen.append((f, box, np.array([x[6] for x in q]).reshape(-1, 18), clip.att[f].inv().apply(direction(box[:, 1], box[:, 2]).reshape(-1, 3)).reshape(-1, 3) if q else np.zeros((0, 3))))
    for _ in range(3):
        cost, back, before = np.zeros(1), [], None
        for f, box, looks, body in seen:
            size = np.abs(np.log(np.maximum(box[:, 3:], 1) / (who.width, who.height)))
            own = _angle(body, who.place) / (50 + 2 * who.wander) + size @ (0.4, 0.7) + _look(looks, who.look) / 0.2
            own = np.append(own - known * np.array([(f, b[1], b[2]) in first for b in box], float), gone)
            step = np.full((len(cost), len(own)), 0.15)
            if before is not None and len(box) and len(before[0]):
                far = np.degrees(np.arccos(np.clip(before[0] @ body.T, -1, 1)))
                step[:-1, :-1] = np.minimum(far / 40, 1.5) + _look(before[1][:, None], looks[None]) / 0.33
            total = cost[:, None] + step
            back.append(total.argmin(0))
            cost, before = total.min(0) + own, (body, looks)
        i, picked = int(cost.argmin()), []
        for (f, box, looks, body), k in zip(reversed(seen), reversed(back)):
            if i < len(box):
                picked.append(((f, *box[i]), looks[i], body[i]))
            i = int(k[i])
        if len(picked) < 2:
            return who
        new = Person(*zip(*picked[::-1]))
        if sum((r[0], r[2], r[3]) in first for r in new.rows) < 0.7 * len(first):
            return who                                   # that would be somebody else
        who = new
    return who


def everybody(clip, progress=None, stop=None, kind="person"):
    every, moments = scan(clip, progress, stop)
    return every, moments, link(clip, every, moments, kind)


def found_people(clip):
    """What `find_people` found earlier, or None."""
    try:
        d = json.loads((clip.work / "people.json").read_text(encoding="utf-8"))
        return d["people"] if d.get("version") == PEOPLE else None
    except (OSError, ValueError, KeyError):
        return None


def find_people(clip, progress=None, stop=None, most=12, again=False):
    """Everybody who matters in the clip, most important first: [{id, name, holder, seconds, share, size, best_s, seeds, picture}].
    holder: this is the one carrying the camera. `seeds` can be given to `follow`."""
    if not again and (old := found_people(clip)) is not None:
        return old
    every, moments, people = everybody(clip, lambda x: progress and progress(0.9 * x), stop)
    total = len(moments)
    people = [p for p in people if len(p.rows) >= min(3, total) and p.height > 5]            # smaller ones are dots far away
    out, holder = [], _holder(clip, moments, people)
    if holder is not None:                               # what is left of the others
        theirs = {(r[0], r[2], r[3]) for r in holder.rows}
        rest = [(p, np.array([(r[0], r[2], r[3]) not in theirs for r in p.rows])) for p in people]
        people = [holder] + [p.only(k) for p, k in rest if k.sum() >= max(min(3, total), 0.4 * len(k))]
    people = people[:most]
    with Eye(clip) as eye:
        for n, p in enumerate(people):
            best = None                                  # the moment with the clearest face, or else the clearest view
            for r in sorted(p.rows, key=lambda r: -r[1] * min(r[5], 70))[::max(1, len(p.rows) // 10)][:5]:
                f = int(r[0])
                eye.load(f, clip.pictures(f))
                pic = portrait(eye, Box.at(*r[2:6]), "person")
                face = max((s for s, *_ in detect.faces(np.asarray(pic.resize((640, 640))))), default=0.0)
                if best is None or face + 0.3 * r[1] > best[0]:
                    best = face + 0.3 * r[1], pic, r
            b = io.BytesIO()
            best[1].save(b, "JPEG", quality=85)
            out.append(dict(id=f"person-{n + 1}", name="Camera holder" if p is holder else f"Person {n + (holder is None)}", holder=p is holder,
                            seconds=round(min(len(p.rows) * every / clip.fps, clip.duration), 1), share=round(len(p.rows) / total, 2), size=round(p.height, 1),
                            first_s=round(p.rows[0, 0] / clip.fps, 2), last_s=round(p.rows[-1, 0] / clip.fps, 2), best_s=round(best[2][0] / clip.fps, 2),
                            seeds=[[round(r[0] / clip.fps, 3), *(round(float(v), 1) for v in r[2:6])] for r in p.rows if r[1] > 0.5 or len(p.rows) < 6],
                            picture=base64.b64encode(b.getvalue()).decode()))
    settings.write_json(clip.work / "people.json", dict(version=PEOPLE, people=out))
    if progress:
        progress(1.0)
    return out


def follow_person(clip, person, progress=None, stop=None):
    """Follows somebody `find_people` found, from their id. -> Track"""
    p = next((p for p in find_people(clip) if p["id"] == person), None)
    if p is None:
        raise ValueError(f"nobody has the id '{person}'")
    return follow(clip, p["seeds"] or [[p["best_s"], None, None, None, None]], p["name"], "person", p["id"], progress, stop)


def holder(clip):
    """The id of the person who carries the camera, if they were found."""
    return next((p["id"] for p in found_people(clip) or [] if p["holder"]), None)


def follow_holder(clip, progress=None, stop=None):
    """Follows whoever carries the camera, once. -> Track or None"""
    id = holder(clip)
    return None if id is None else load(clip, id) or follow_person(clip, id, progress, stop)


def follow_at(clip, t, yaw, pitch, size=None, name=None, progress=None, stop=None):
    """Follows whatever is at a spot at second `t`. size: roughly how large it is, degrees. -> Track"""
    f = clip.frame(t)
    with Eye(clip) as eye:
        eye.load(f, clip.pictures(f))
        kind, box = guess(eye, yaw, pitch, size)
    seeds, id = [(t, *box.angles())], None
    if kind != "spot":                                   # everything the scan saw of the same subject helps to stay on track
        every, moments, people = everybody(clip, lambda x: progress and progress(0.3 * x), stop, kind)
        near = [(box.apart(Box.at(*r[2:6])), p) for p in people for r in p.rows if abs(r[0] - f) <= every]
        near = min(near, key=lambda n: n[0], default=(9, None))
        if near[0] < 0.7:
            rows = near[1].rows
            seeds = [(r[0] / clip.fps, *r[2:6]) for r in rows if r[1] > 0.5 and abs(r[0] - f) > every / 2] + seeds
            known = kind == "person" and next((p for p in found_people(clip) or [] if p["seeds"] and any(abs(p["seeds"][0][0] - r[0] / clip.fps) < 0.02 and abs(p["seeds"][0][1] - r[2]) < 0.2 for r in rows)), None)
            if known:
                id, name = known["id"], name or known["name"]
    return follow(clip, seeds, name, kind, id, lambda x: progress and progress(0.3 + 0.7 * x), stop)


def things_seen(clip):
    """What the scan recognised with some certainty: {name: {"seconds", "best_s", "yaw", "pitch", "size"}}, best = the clearest view of it."""
    every, moments = scan(clip)
    out, often = {}, 1 if clip.photo else min(3, max(2, len(moments) // 6))     # once in passing is mostly a mistake
    for f, found in moments:
        found = [x for x in found if x[0] == "person" or (x[3] > -30 or max(x[4], x[5]) < 35) and x[4] < 150]     # not the hand, the stick, or a room all around
        for name in {x[0] for x in found}:
            x = max((x for x in found if x[0] == name), key=lambda x: x[1] * x[5])
            o = out.setdefault(name, dict(seconds=0.0, value=0.0, times=0, sure=0.0))
            o.update(times=o["times"] + 1, sure=max(o["sure"], x[1]))
            o["seconds"] = round(min(o["seconds"] + every / clip.fps, clip.duration), 1)
            if x[1] * x[5] > o["value"]:
                o.update(value=x[1] * x[5], best_s=round(f / clip.fps, 2), yaw=x[2], pitch=x[3], size=round(max(x[4], x[5]), 1))
    out = {k: {n: v for n, v in o.items() if n not in ("value", "times", "sure")} for k, o in out.items() if k == "person" or o["times"] >= often and o["sure"] >= 0.5}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["seconds"]))
