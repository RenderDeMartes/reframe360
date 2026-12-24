"""Pictures of a clip to look at: panorama with a degree grid, single views, and sheets of a planned edit.

Used by Claude, by the studio's thumbnails and for still pictures. Everything is drawn with the same shaders as the
export, on one thread that owns the graphics context.
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import media, plan as P, stitch
from .clip import yaw_pitch

MONO = Path(__file__).parent / "web" / "red-hat-mono-latin-600-normal.woff2"
CAMERA, SUBJECT = "#6db8ff", "#f57ccb"                   # --sky and --follow of the page: these colours mean the same everywhere
_painter = ThreadPoolExecutor(1, thread_name_prefix="painter")
_stage = {}
_here = threading.local()


def _paint(fn, *a, **kw):
    """Runs fn on the painter thread."""
    if getattr(_here, "painter", False):
        return fn(*a, **kw)

    def go():
        _here.painter = True
        return fn(*a, **kw)
    return _painter.submit(go).result()


def _join(clip):
    join = stitch.ready(clip) if not clip.flat else None
    if join is None and not clip.flat:
        from . import calibrate
        clip.fix = calibrate.known(clip)
        join = stitch.default_join(clip.fix)
    return join


def _shut():
    for k in ("stage", "peek"):
        if k in _stage:
            _stage.pop(k).close()
    _stage.clear()


def _open(clip, proxy):
    """The stage for this clip, kept until another clip is asked for."""
    join = _join(clip)
    fix = None if clip.fix is None else tuple(np.round(clip.fix, 6))
    key = str(clip.path), proxy, fix
    if _stage.get("key") != key:
        _shut()
        _stage["stage"] = clip.stage(proxy)
        if proxy and not clip.photo and clip.small():
            _stage["peek"] = media.Peek(clip.small())
        _stage["key"], _stage["frame"], _stage["lut"] = key, None, None
    _stage["join"] = join
    return _stage["stage"]


def _draw(clip, f, size, proxy=True, look=None, **view):
    stage = _open(clip, proxy)
    if _stage["frame"] != f:
        _stage["frame"] = None
        stage.load(*([_stage["peek"].get(f)] if "peek" in _stage else clip.pictures(f, proxy)))
        _stage["frame"] = f
    stage.set_join(_stage["join"].at(f) if _stage["join"] else None)
    lut = (look or {}).get("lut")
    if _stage["lut"] != lut:
        stage.set_lut(read_cube(lut) if lut else None)
        _stage["lut"] = lut
    return Image.frombytes("RGB", size, stage.draw(clip.cams(f), size=size, look=look, **view))


def read_cube(path):
    """A .cube colour table -> (n, n, n, 3) numbers indexed blue, green, red."""
    n, rows, low, high = 0, [], np.zeros(3), np.ones(3)
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        p = line.split()
        if not p or p[0].startswith("#"):
            continue
        if p[0] == "LUT_3D_SIZE":
            n = int(p[1])
        elif p[0] == "DOMAIN_MIN":
            low = np.array(p[1:4], float)
        elif p[0] == "DOMAIN_MAX":
            high = np.array(p[1:4], float)
        elif p[0] == "LUT_1D_SIZE":
            raise ValueError(f"{Path(path).name} is a 1D look. Only 3D .cube files work here.")
        elif len(p) == 3:
            try:
                rows.append([float(x) for x in p])
            except ValueError:
                continue
    if not 2 <= n <= 129 or len(rows) != n ** 3:
        raise ValueError(f"{Path(path).name} is not a complete 3D .cube file")
    if np.any(low != 0) or np.any(high != 1):
        raise ValueError(f"{Path(path).name} uses an unusual input range, which is not supported")
    return np.array(rows, "f4").reshape(n, n, n, 3)


# --- drawing ---
def font(s, plain=True):
    """The typeface of the app for figures and names. plain=False: other alphabets than ours, which it does not have."""
    for name in (*[str(MONO)] * plain, "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, s)
        except OSError:
            pass
    return ImageFont.load_default(s)


def label(d, xy, s, size=20, fill="white"):
    d.text(xy, s, font=font(size, max(s, default=" ") < "\u0100"), fill=fill, stroke_width=3, stroke_fill="black")


def panorama(clip, t, w=1600, grid=True, marks=()):
    """The whole levelled sphere. marks: (yaw, pitch, text) to point out."""
    f, h = clip.frame(t), w // 2
    im = _paint(_draw, clip, f, (w, h), pano=True)
    if not grid:
        return im
    d = ImageDraw.Draw(im, "RGBA")
    for y in range(-150, 180, 30):
        x = (y + 180) / 360 * w
        d.line([(x, 0), (x, h)], fill=(255, 255, 255, 70 if y else 160))
        label(d, (x + 3, h // 2 + 2), str(y), 18)
    for p in range(-60, 90, 30):
        y = (90 - p) / 180 * h
        d.line([(0, y), (w, y)], fill=(255, 255, 255, 70 if p else 160))
        label(d, (3, y + 2), str(p), 18)
    a, b = yaw_pitch(clip.cam_track(0, 0)[f])
    for yaw, pitch, text, colour in [(a, b, "ME 0/0", CAMERA), *((*m, SUBJECT) for m in marks)]:
        x, y = ((yaw + 180) % 360) / 360 * w, (90 - pitch) / 180 * h
        d.ellipse([x - 9, y - 9, x + 9, y + 9], outline=colour, width=4)
        label(d, (x + 12, y - 12), text, 18, colour)
    label(d, (8, 6), f"t={t:.1f}s  yaw/pitch deg", 24)
    return im


def band(clip, f, up, down, size):
    """The levelled panorama between two heights (degrees), all the way round."""
    return _paint(_draw, clip, f, size, pano=True, part=(0, -(up + down) / 180, 1, (up - down) / 180))


def view(clip, t, yaw, pitch, fov=80, distance=0.8, aim="world", w=1280, h=720, straight=0.0, roll=0.0, look=None, proxy=True):
    """One framing. aim 'me': yaw and pitch are offsets from the front lens."""
    f = clip.frame(t)
    if aim == "me":
        a, b = yaw_pitch(clip.cam_track(0, 0)[f])
        yaw, pitch = yaw + a, pitch + b
    return _paint(_draw, clip, f, (w, h), proxy, look, **P.view(yaw, pitch, roll, fov, distance, straight))


def shot(clip, plan, t, height=720, proxy=True, path=None):
    """One frame of the planned edit."""
    f = clip.frame(t)
    path = path or P.solve(clip, plan)
    return _paint(_draw, clip, f, P.picture_size(plan.get("aspect", "16:9"), height), proxy, plan.get("look"), **path.view(f))


def still(clip, f, size, look, view, full=True):
    """One picture, in full quality unless `full` is false."""
    return _paint(_draw, clip, f, size, not full, look, **view)


def sheet(clip, plan, times, w=480, cols=4):
    """What the planned edit shows at each time."""
    path, (a, b) = P.solve(clip, plan), P.ASPECTS[plan.get("aspect", "16:9")]
    if a < b:
        w, cols = 270, 6
    h = round(w * b / a / 2) * 2
    cols = min(cols, len(times))
    out = Image.new("RGB", (w * cols, h * -(-len(times) // cols)))
    d = ImageDraw.Draw(out)
    for n, t in enumerate(times):
        f, x, y = clip.frame(t), n % cols * w, n // cols * h
        out.paste(_paint(_draw, clip, f, (w, h), True, plan.get("look"), **path.view(f)), (x, y))
        label(d, (x + 6, y + 4), f"{t:.1f}s", 22)
    return out


def overview(clip, times, w=800):
    """Several panoramas on one picture."""
    ims = [panorama(clip, t, w) for t in times]
    out = Image.new("RGB", (w * 2 if len(ims) > 1 else w, (w // 2) * -(-len(ims) // 2)))
    for n, im in enumerate(ims):
        out.paste(im, (n % 2 * w, n // 2 * (w // 2)))
    return out


def close():
    """Lets go of the graphics memory."""
    _paint(_shut)
