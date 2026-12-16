"""Pictures for Claude to look at: stabilized panorama with a degree grid, single views, and result sheets."""
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.spatial.transform import Rotation as Rot
from .clip import yaw_pitch
from .gpu import Gpu
from . import plan as P

def font(s):
    try: return ImageFont.truetype("arial.ttf", s)
    except OSError: return ImageFont.load_default(s)

def label(d, xy, s, size=20, fill="white"):
    d.text(xy, s, font=font(size), fill=fill, stroke_width=3, stroke_fill="black")

def panorama(clip, t, w=1600):
    h = w // 2; g = Gpu(clip.lens(True), 832, w, h, False)
    for i, im in enumerate(clip.grab(t)): g.upload(i, im)
    f = clip.frame(t); im = Image.frombytes("RGB", (w, h), g.draw(clip.cams(f, Rot.identity()), pano=True)); g.close()
    d = ImageDraw.Draw(im, "RGBA")
    for y in range(-150, 180, 30):
        x = (y + 180) / 360 * w; d.line([(x, 0), (x, h)], fill=(255, 255, 255, 70 if y else 160)); label(d, (x + 3, h // 2 + 2), str(y), 18)
    for p in range(-60, 90, 30):
        y = (90 - p) / 180 * h; d.line([(0, y), (w, y)], fill=(255, 255, 255, 70 if p else 160)); label(d, (3, y + 2), str(p), 18)
    a, b = yaw_pitch(clip.cam_track(0, 0)[f]); x, y = (a + 180) / 360 * w, (90 - b) / 180 * h
    d.ellipse([x - 9, y - 9, x + 9, y + 9], outline=(255, 60, 60, 255), width=4); label(d, (x + 12, y - 12), "ME 0/0", 18, "#ff6060")
    label(d, (8, 6), f"t={t:.1f}s  yaw/pitch deg", 24)
    return im

def view(clip, t, yaw, pitch, fov=80, distance=0.8, aim="world", w=1280, h=720):
    f = clip.frame(t)
    if aim == "me":
        a, b = yaw_pitch(clip.cam_track(0, 0)[f]); yaw, pitch = yaw + a, pitch + b
    g = Gpu(clip.lens(True), 832, w, h, False)
    for i, im in enumerate(clip.grab(t)): g.upload(i, im)
    r = Rot.from_euler("YX", [yaw, pitch], degrees=True)
    im = Image.frombytes("RGB", (w, h), g.draw(clip.cams(f, r), fov, distance)); g.close(); return im

def sheet(clip, plan, times, w=480, cols=4):
    """What the planned edit shows at each time."""
    R, fov, dist, _ = P.solve(clip, plan); h = w * 9 // 16
    g = Gpu(clip.lens(True), 832, w, h, False); rows = -(-len(times) // cols)
    out = Image.new("RGB", (w * min(cols, len(times)), h * rows)); d = ImageDraw.Draw(out)
    for n, t in enumerate(times):
        for i, im in enumerate(clip.grab(t)): g.upload(i, im)
        f = clip.frame(t); x, y = n % cols * w, n // cols * h
        out.paste(Image.frombytes("RGB", (w, h), g.draw(clip.cams(f, R[f]), fov[f], dist[f])), (x, y)); label(d, (x + 6, y + 4), f"{t:.1f}s", 22)
    g.close(); return out

def overview(clip, times, w=800):
    ims = [panorama(clip, t, w) for t in times]
    out = Image.new("RGB", (w * 2 if len(ims) > 1 else w, (w // 2) * -(-len(ims) // 2)))
    for n, im in enumerate(ims): out.paste(im, (n % 2 * w, n // 2 * (w // 2)))
    return out
