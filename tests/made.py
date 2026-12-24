"""Test footage, made up so that the right answer is known."""
import functools
import struct

import av
import cv2
import numpy as np
from scipy.spatial.transform import Rotation as Rot

from reframe360.clip import IMU_TO_CAM
from reframe360.lens import Lens

MAGIC = b"8db42d694ccc418790edff439fe026bf"
SIZE, CANVAS, BASE = 832, 5888.0, 0.0324
DEPTH, SPIN, FPS, SECONDS = 1.0, 24.0, 30, 2.0          # metres to the painted ball, degrees a second


class Blank:
    """A clip of ten seconds without pictures. The camera stands still and points ahead."""
    fps, duration, frames, flat, photo = 30.0, 10.0, 300, False, False
    att = Rot.from_quat(np.tile([0, 0, 0, 1.0], (300, 1)))

    def frame(self, t):
        return int(np.clip(round(t * self.fps), 0, self.frames - 1))

    def cam_track(self, yaw, pitch, smooth=0.5):
        return np.tile([0, 0, 1.0], (self.frames, 1))


# --- the painted ball ---
@functools.lru_cache(None)
def paint(w=2048):
    """A 2:1 picture with soft blobs, thin lines and hard edges, in greys."""
    rng = np.random.default_rng(3)
    out = np.zeros((w // 2, w), np.float32)
    for size, weight in ((256, 40), (64, 30), (16, 18)):
        n = rng.normal(size=(w // 2 // size + 2, w // size)).astype(np.float32)
        n = np.concatenate([n, n[:, :2]], 1)
        y, x = np.mgrid[0:w // 2, 0:w].astype(np.float32)
        out += weight * cv2.remap(n, x / size, y / size, cv2.INTER_CUBIC)
    out += 45 * (np.sin(np.arange(w) * 2 * np.pi * 36 / w)[None] > 0.92)
    out += 45 * (np.sin(np.arange(w // 2) * 2 * np.pi * 18 / (w // 2))[:, None] > 0.92)
    return np.clip(118 + out, 20, 235)


def places(d):
    """Where on the painting world directions (x right, y down, z ahead) are."""
    h, w = paint().shape
    d = d / np.linalg.norm(d, axis=-1, keepdims=True)
    x = (np.arctan2(d[..., 0], d[..., 2]) / (2 * np.pi) + 0.5) * w - 0.5
    y = (np.arcsin(np.clip(d[..., 1], -1, 1)) / np.pi + 0.5) * h - 0.5
    return x.astype(np.float32), y.astype(np.float32)


def seen(directions, turn=0.0):
    """Grey values of the ball in these directions, seen by a camera that is turned to the right by some degrees."""
    x, y = places(directions)
    w = paint().shape[1]
    return cv2.remap(paint(), (x + turn * w / 360) % w, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)


# --- files ---
def field(k, v):
    def number(n):
        out = b""
        while True:
            n, c = n >> 7, n & 127
            out += bytes([c | (128 if n else 0)])
            if not n:
                return out
    if isinstance(v, int):
        return number(k << 3) + number(v)
    if isinstance(v, float):
        return number(k << 3 | 1) + struct.pack("<d", v)
    return number(k << 3 | 2) + number(len(v)) + v


def meta(start):
    lens = [1.0, 330 / SIZE * CANVAS, 330 / SIZE * CANVAS, None, 3000.0, 0.0, 0.0, 90.0, 0.0, 0.0, None, 0.0, 0.0, 0.0, 0.0, 0.0, 8000, 6000, 1]
    values = [2]
    for i in (0, 1):
        values += [4000.0 + 8000 * i if n == 3 else -BASE * i if n == 10 else v for n, v in enumerate(lens)]
    return (field(1, b"TEST0001") + field(2, b"Test X4") + field(24, start) + field(25, 0.0) + field(27, field(3, int(CANVAS)))
            + field(54, "_".join(str(v) for v in values).encode()) + field(65, field(1, 16.0) + field(2, 2000.0)))


def trailer(records):
    body = b"".join(data + struct.pack("<HI", kind, len(data)) for kind, data in records)
    tail = bytearray(72)
    tail[32:36] = struct.pack("<I", len(body) + 72)
    tail[40:] = MAGIC
    return body + bytes(tail)


def _sound(out, s, seconds, rate=48000):
    t = np.arange(int(seconds * rate)) / rate
    x = (0.4 * np.sin(2 * np.pi * 440 * t) * (np.sin(2 * np.pi * 2 * t) > 0)).astype(np.float32)
    for k in range(0, len(x) - 1024, 1024):
        f = av.AudioFrame.from_ndarray(np.stack([x[k:k + 1024]] * 2), format="fltp", layout="stereo")
        f.sample_rate, f.pts = rate, k
        out.mux(s.encode(f))
    out.mux(s.encode(None))


def _write(path, streams, seconds):
    """streams: one list of grey pictures per video stream."""
    with av.open(str(path), "w", format="mp4") as out:
        made = []
        for pictures in streams:
            s = out.add_stream("libx264", rate=FPS, options={"crf": "12", "preset": "ultrafast"})
            s.cctx.height, s.cctx.width = pictures[0].shape
            s.cctx.pix_fmt = "yuv420p"
            made.append(s)
        beep = out.add_stream("aac", rate=48000)
        for group in zip(*streams):
            for s, g in zip(made, group):
                h, w = g.shape
                f = av.VideoFrame.from_ndarray(np.concatenate([np.round(16 + g * 219 / 255), np.full((h // 2, w), 128)]).astype(np.uint8), format="yuv420p")
                out.mux(s.encode(f))
        for s in made:
            out.mux(s.encode(None))
        _sound(out, beep, seconds)


def insv(path, depth=DEPTH, seconds=SECONDS):
    start, n = 5_000_000, round(seconds * FPS)
    m = meta(start)
    from reframe360 import insv as reader
    lens, streams = Lens(reader.fields(m), SIZE), []
    y, x = np.mgrid[0:SIZE, 0:SIZE] + 0.5
    for i in (0, 1):
        d = lens.rays(x, y, i)
        eye = np.array([0, 0, BASE / 2 * (1 - 2 * i)])
        b = d @ eye
        hit = eye + d * (-b + np.sqrt(b * b - eye @ eye + depth * depth))[..., None]
        good = np.hypot(x - SIZE / 2, y - SIZE / 2) < SIZE / 2
        x0, y0 = places(hit)
        w = paint().shape[1]
        streams.append([cv2.remap(paint(), (x0 + SPIN * f / FPS * w / 360) % w, y0, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP) * good for f in range(n)])
    _write(path, streams[::-1], seconds)                  # the front lens is in the second stream
    t = np.arange(-0.2, seconds + 0.2, 0.002)
    gyr = IMU_TO_CAM.inv().apply([0, np.radians(SPIN), 0])
    acc = IMU_TO_CAM.inv().apply([0, -1.0, 0])
    raw = np.round(np.concatenate([acc / 16, np.degrees(gyr) / 2000]) * 32768 + 32768).astype("<u2")
    imu = np.zeros(len(t), dtype=[("t", "<u8"), ("v", "<u2", 6)])
    imu["t"], imu["v"] = np.round(start + t * 1e6), raw
    frames = np.zeros(n, dtype=[("t", "<u8"), ("e", "<f8")])
    frames["t"], frames["e"] = np.round(start + np.arange(n) / FPS * 1e6), 0.0
    with open(path, "ab") as f:
        f.write(trailer([(0x400, frames.tobytes()), (0x300, imu.tobytes()), (0x101, m)]))
    return path


def panorama(path, seconds=3.0, size=1024):
    """A ready-made 360 video of the ball. The brightness of the lowest rows counts the frames."""
    p, out = cv2.resize(paint(), (size, size // 2), interpolation=cv2.INTER_AREA), []
    for f in range(round(seconds * FPS)):
        g = p.copy()
        g[-size // 8:] = 20 + 2 * f
        out.append(g)
    _write(path, [out], seconds)
    return path
