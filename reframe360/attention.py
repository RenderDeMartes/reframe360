"""What is worth looking at: where the camera holder looks, and how much there is to see in every direction. One pass over the
small preview video, saved with the clip."""
import json

import numpy as np

from . import detect, settings, track

VERSION = 2
UP, DOWN, W, H = 40.0, -35.0, 144, 30          # the band of the panorama that is judged, 2.5 degrees per cell
WORTH = {"person": 0.5, "dog": 2, "cat": 2, "bird": 1.2, "horse": 2, "boat": 1.5, "train": 1.6, "airplane": 2, "bus": 0.8, "bicycle": 0.8, "motorcycle": 0.8, "truck": 0.6, "car": 0.3,
         "teddy bear": 1, "cake": 1, "pizza": 1, "clock": 0.6, "bench": 0.2}


def _face(eye, box):
    """How far the head of this person is turned, in degrees (+ = towards the right of the picture), or None without a face."""
    look = track.Box.at(box[1], min(box[2] + box[4] * 0.28, 85), 10, 10)
    pic = eye.look(look.view, track.units(float(np.clip(box[4] * 0.34, 12, 55))), 640)
    found = [f for f in detect.faces(pic, 0.55) if abs((f[1] + f[3]) / 2 - 320) < 200]
    if not found:
        return None
    _, x0, y0, x1, y1, p = max(found, key=lambda f: (f[3] - f[1]) * (f[4] - f[2]))
    eyes, nose, gap = (p[0] + p[1]) / 2, p[2], np.linalg.norm(p[1] - p[0])
    return float(np.degrees(np.arctan2((nose[0] - eyes[0]) * 2.1, max(gap, (x1 - x0) * 0.12))))


def look(clip, progress=None, stop=None):
    """-> dict: every (frames between two looks), turn (degrees the holder's head is turned, None = no face seen),
    interest (moments, directions; 0..1, 0 = straight at -180 degrees), tilt (where in that direction, degrees), change (how much moves, 0..1)"""
    file = clip.work / "attention.json"
    try:
        d = json.loads(file.read_text(encoding="utf-8"))
        if d["version"] == VERSION:
            return _unpack(d)
    except (OSError, ValueError, KeyError):
        pass
    import cv2
    track.find_people(clip, stop=stop)
    me = None if clip.photo else track.follow_holder(clip, stop=stop)
    every = clip.frames if clip.photo else max(1, round(clip.fps * float(np.clip(clip.duration / 300, 0.5, 1.5))))
    total, turn, interest, tilt, change, last = -(-clip.frames // every), [], [], [], [], None
    where = {} if me is None else {int(r[0]): r for r in me.rows if r[5] > 0}
    at = np.array(sorted(where)) if where else np.zeros(0, int)
    pitch = UP - (np.arange(H) + 0.5) * (UP - DOWN) / H
    level = np.exp(-((pitch - 5) / 26) ** 2)[:, None]
    with track.Eye(clip) as eye:
        for f, pictures in clip.proxy_frames(every):
            if stop and stop.is_set():
                raise RuntimeError("stopped")
            eye.load(f, pictures)
            box = where[at[np.abs(at - f).argmin()]] if len(at) and np.abs(at - f).min() < clip.fps else None
            turn.append(None if box is None else _face(eye, box))
            pic = np.frombuffer(eye.stage.draw(eye.cam, size=(W * 4, H * 4), pano=True, part=(0, -(UP + DOWN) / 180, 1, (UP - DOWN) / 180)), np.uint8).reshape(H * 4, W * 4, 3).astype(np.float32) / 255
            grey = pic @ np.array([0.2126, 0.7152, 0.0722], np.float32)
            edge = np.hypot(cv2.Sobel(grey, cv2.CV_32F, 1, 0, borderType=cv2.BORDER_REPLICATE), cv2.Sobel(grey, cv2.CV_32F, 0, 1, borderType=cv2.BORDER_REPLICATE))
            colour = pic.max(2) - pic.min(2)
            seen = np.minimum(edge, 0.6) + 0.35 * colour * (grey > 0.12)
            seen = cv2.resize(seen, (W, H), interpolation=cv2.INTER_AREA)
            small = cv2.resize(grey, (W, H), interpolation=cv2.INTER_AREA)
            moved = np.zeros_like(small) if last is None else np.abs(small - last)
            last = small
            seen = seen + 0.8 * np.minimum(moved, 0.3)
            mask = np.ones(W, np.float32)
            if box is not None:                          # the holder is not part of the surroundings
                x = (np.arange(W) + 0.5) * 360 / W - 180
                mask = (np.abs((x - box[1] + 180) % 360 - 180) > box[3] * 0.6 + 6).astype(np.float32)
            weighed = seen * level * mask
            interest.append(weighed.sum(0))
            tilt.append((weighed * pitch[:, None]).sum(0) / np.maximum(weighed.sum(0), 1e-6))
            change.append(float((moved * mask).sum() / max(mask.sum() * H, 1)))
            if progress:
                progress(len(turn) / total)
    d = dict(version=VERSION, every=every, turn=[None if x is None else round(x, 1) for x in turn], change=[round(x, 4) for x in change],
             interest=np.round(np.array(interest), 3).tolist(), tilt=np.round(np.array(tilt), 1).tolist())
    settings.write_json(file, d)
    return _unpack(d)


def _unpack(d):
    from scipy.ndimage import gaussian_filter1d
    x = np.array(d["interest"], float)
    x = gaussian_filter1d(gaussian_filter1d(x, 7, axis=1, mode="wrap"), 1.0, axis=0, mode="nearest")         # a view is about 60 degrees wide
    low, high = np.percentile(x, 5), np.percentile(x, 98)
    c = np.array(d["change"], float)
    return dict(every=d["every"], turn=np.array([np.nan if v is None else v for v in d["turn"]], float), interest=np.clip((x - low) / max(high - low, 1e-6), 0, 1),
                tilt=gaussian_filter1d(np.array(d["tilt"], float), 5, axis=1, mode="wrap"), change=np.clip(c / max(np.percentile(c, 97), 1e-6), 0, 1))
