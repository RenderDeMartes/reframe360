"""One 360 clip: its metadata, which way the camera pointed at every frame, and pictures out of the files."""
import functools
import hashlib
import os
import tempfile
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation as Rot, Slerp

from . import NAME, ff, imu, insv, media
from .lens import Lens, camera_id, camera_model, first_fields

IMU_TO_CAM = Rot.from_matrix([[0, 0, -1], [1, 0, 0], [0, -1, 0]])
STREAM = (1, 0)       # video stream holding the front / back lens (the .lrv preview stores front on the left)
PHOTO_SECONDS = 15.0
GYRO_LAG = 0.0008     # s; frame timestamps mark the end of the exposure of the middle sensor row
ROWS = 9              # rolling shutter is corrected at this many heights of the sensor
SMALL = 832           # one lens in the preview video
LRV_SHIFT = 0.34      # the camera's own preview sits this much further right and down than the full video (px, measured)
RAW_VIDEO, RAW_PHOTO = (".insv",), (".insp",)
FLAT_VIDEO, FLAT_PHOTO = (".mp4", ".mov", ".mkv", ".webm", ".m4v"), (".jpg", ".jpeg", ".png")
WORK = "reframe360"   # folder next to the clips for plans, measurements and finished videos


def yaw_pitch(v):
    """World direction -> degrees (yaw + = right, pitch + = up)."""
    v = np.asarray(v)
    return np.degrees(np.arctan2(v[..., 0], v[..., 2])), np.degrees(np.arcsin(np.clip(-v[..., 1], -1, 1)))


def direction(yaw, pitch):
    """Degrees -> world direction. The opposite of `yaw_pitch`."""
    y, p = np.radians(yaw), np.radians(pitch)
    return np.stack([np.sin(y) * np.cos(p), -np.sin(p), np.cos(y) * np.cos(p)], -1)


def home_of(path):
    """The folder for finished videos (and one folder per clip for plans and measurements) that belongs to a clip."""
    return Path(os.environ.get("REFRAME360_WORK") or _home(Path(path).parent))


@functools.lru_cache(1000)
def _home(folder):
    """Next to the clips. If nothing can be written there, like on a locked memory card, in the person's own video folder."""
    here = folder / WORK
    try:
        with tempfile.TemporaryFile(dir=here if here.is_dir() else folder):
            return here
    except OSError:
        name = f"{folder.name or folder.drive.strip(':') or 'clips'} {hashlib.sha1(str(folder).lower().encode()).hexdigest()[:6]}"
        return Path.home() / "Videos" / NAME / name / WORK


def is_flat_360(path):
    """Is this ordinary video or picture a ready-made 2:1 panorama?"""
    path = Path(path)
    try:
        if path.suffix.lower() in FLAT_PHOTO:
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = None
            with Image.open(path) as im:
                return im.width == 2 * im.height
        v = media.describe(path)["videos"][0]
        return v["width"] == 2 * v["height"]
    except (OSError, RuntimeError, ValueError, IndexError):
        return False


class Clip:
    """`flat` clips are ready-made 2:1 panoramas from any camera; the others hold both lens pictures of an Insta360."""

    def __init__(self, path):
        self.path = Path(path).resolve()
        if not self.path.is_file():
            raise FileNotFoundError(f"There is no file {self.path}")
        self.name, kind = self.path.stem, self.path.suffix.lower()
        self.photo = kind in RAW_PHOTO + FLAT_PHOTO
        self.flat = kind in FLAT_VIDEO + FLAT_PHOTO
        self.fix, self.meta, self.lrv = None, [], None
        if self.photo:
            self._open_photo()
        else:
            self._open_video()
        if self.flat:
            self.camera, self.model = "", "360 panorama"
            self.att = Rot.from_quat(np.tile([0, 0, 0, 1.0], (self.frames, 1)))
        else:
            self._open_motion()
        self.home = home_of(self.path)           # finished videos
        self.work = self.home / self.name        # plans and measurements

    # --- opening ---
    def _open_video(self):
        info = media.describe(self.path)
        vs, self.audio = info["videos"], info["sound"]
        if self.flat:
            if not vs or vs[0]["width"] != 2 * vs[0]["height"]:
                raise ValueError(f"{self.name} is not a 360 video. Those are twice as wide as they are high.")
            self.size = vs[0]["width"], vs[0]["height"]
        elif len(vs) != 2 or vs[0]["width"] != vs[0]["height"]:
            raise ValueError(f"{self.name} does not hold the pictures of both lenses, so it cannot be opened as a 360 clip.")
        else:
            self.size = vs[0]["width"]
        self.fps, self.fps_s = float(vs[0]["rate"]), str(vs[0]["rate"])
        self.frames = vs[0]["frames"]
        self.duration = self.frames / self.fps
        self.codec, self.limited = vs[0]["codec"], not vs[0]["full"]

    def _open_photo(self):
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        with Image.open(self.path) as im:
            if im.width != im.height * 2:
                raise ValueError(f"{self.name} is not a 360 photo. " + ("Those are twice as wide as they are high." if self.flat else "It does not hold the pictures of both lenses."))
            self.size = im.size if self.flat else im.height
        self.audio, self.codec, self.limited = False, "jpeg", False
        self.fps_s, self.fps = "30/1", 30.0
        self.duration = PHOTO_SECONDS
        self.frames = round(self.duration * self.fps)

    @functools.cached_property
    def _image(self):
        from PIL import Image
        with Image.open(self.path) as im:
            return np.asarray(im.convert("RGB"))

    def _open_motion(self):
        rec = insv.records(str(self.path))
        self.meta = insv.fields(rec[1])
        self.camera, self.model = camera_id(self.meta), camera_model(self.meta)
        lrv = self.path.with_name(self.name.replace("VID_", "LRV_").replace("_00_", "_01_") + ".lrv")
        self.lrv = lrv if lrv != self.path and lrv.is_file() else None
        first = first_fields(self.meta)
        t, acc, gyr, ft, exp = imu.load(rec)
        times, turns = imu.attitude(t, acc, gyr, hz=500)
        n = np.arange(self.frames)
        if self.photo:
            ft, exp = np.full(self.frames, first.get(24, 0) / 1e6), np.zeros(self.frames)
        full = len(ft) >= self.frames
        self.mid = (ft[n] - exp[n] / 2 if full else ft[0] + n / self.fps) + GYRO_LAG
        self.readout = first.get(25, 0.0) / 1000 * (not self.photo)      # sensor top to bottom, s
        self._track, self._lim = Slerp(times, turns), (times[0], times[-1])
        att = self._raw(self.mid)
        self.level = Rot.from_euler("y", -yaw_pitch(att[0].apply([0, 0, 1]))[0], degrees=True)
        self.att = self.level * att      # world <- camera, yaw 0 = front lens at t=0

    def _raw(self, t):
        return self._track(np.clip(t, *self._lim)) * IMU_TO_CAM.inv()

    # --- time and direction ---
    def frame(self, t):
        return int(np.clip(round(t * self.fps), 0, self.frames - 1))

    def cams(self, f):
        """camera <- world for frame f, at ROWS heights of the sensor."""
        if self.flat:
            return np.tile(np.eye(3), (ROWS, 1, 1))
        t = self.mid[f] + self.readout * (np.arange(ROWS) / (ROWS - 1) - 0.5)
        return (self.level * self._raw(t)).inv().as_matrix()

    def cam_track(self, yaw, pitch, smooth=0.5):
        """World direction, per frame, of a direction fixed to the camera body (how you follow whoever holds the stick)."""
        w = self.att.apply(direction(yaw, pitch))
        if smooth and len(w) > 1:
            w = gaussian_filter1d(w, smooth * self.fps, axis=0, mode="nearest")
        return w / np.linalg.norm(w, axis=1, keepdims=True)

    # --- pictures ---
    @property
    def kind(self):
        """What `gpu.Stage` should expect from `pictures` and `proxy_frames`."""
        if self.photo:
            return "panorgb" if self.flat else "rgb"
        return "pano" if self.flat else "pair"

    def lens(self, proxy):
        if self.flat:
            return None
        return Lens(self.meta, SMALL, self.fix, LRV_SHIFT if self.lrv else 0.0) if proxy else Lens(self.meta, self.size, self.fix)

    def small(self):
        """The small preview video, if there is one: the camera's own .lrv, or one we made."""
        if self.lrv:
            return self.lrv
        p = self.work / "preview.mp4"
        return p if p.is_file() else None

    @functools.cached_property
    def sound(self):
        """Where to read the original sound from. The camera also puts it, byte for byte, into its small preview video, and
        there it reads about 80 times faster than from between the pictures of the original."""
        return self.lrv if self.lrv and self.audio and media.same_sound(self.path, self.lrv) else self.path

    def make_small(self, progress=None):
        """Makes the preview video for clips that came without one."""
        if self.small() or self.photo:
            return self.small()
        self.work.mkdir(parents=True, exist_ok=True)
        part, out = self.work / "preview.part.mp4", self.work / "preview.mp4"
        if self.flat:
            picture = ["-filter_complex", f"[0:v:0]scale={2 * SMALL}:{SMALL}:flags=area:out_range=pc:out_color_matrix=bt709,format=yuvj420p[v]"]
        else:
            picture = ["-filter_complex", f"[0:v:{STREAM[0]}]scale={SMALL}:{SMALL}:flags=area[a];[0:v:{STREAM[1]}]scale={SMALL}:{SMALL}:flags=area[b];[a][b]hstack,format=yuvj420p[v]"]
        sound = ["-map", "0:a:0", "-c:a", "aac", "-b:a", "160k"] if self.audio else []
        import subprocess
        p = subprocess.Popen([ff.exe("ffmpeg"), "-v", "error", "-nostdin", "-y", "-hwaccel", "auto", "-i", str(self.path), *picture, "-map", "[v]", *sound,
                              *ff.encoder("h264", quality=24), "-g", "15", "-bf", "0", "-movflags", "+faststart", "-progress", "pipe:1", str(part)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, **ff.NOWIN)
        try:
            for line in p.stdout:
                if progress and line.startswith("frame="):
                    progress(min(int(line[6:]) / self.frames, 1.0))
            if p.wait():
                raise RuntimeError("the preview could not be written. Is there enough room on the disk? " + p.stderr.read()[-400:])
        finally:
            if p.poll() is None:
                p.kill()
        part.replace(out)
        return out

    def proxy_frames(self, every=1, start=0, count=None):
        """(frame, pictures) from the preview video, for `Stage.load`. count: how many frames of the clip to go through."""
        if self.photo:
            yield start, self.pictures(start)
            return
        with media.Frames(self.small() or self.make_small(), 0, start, count, every, ahead=8) as frames:
            for f, picture in frames:
                if f >= self.frames:
                    break
                yield f, [picture]

    def full_frames(self, start=0, count=None):
        """One `media.Frames` for every full-quality picture stream of a video."""
        return [media.Frames(self.path, i, start, count) for i in ((0,) if self.flat else STREAM)]

    def pictures(self, f, proxy=True):
        """The pictures of one frame, for `Stage.load`."""
        if self.photo:
            two = [self._image] if self.flat else [self._image[:, :self.size], self._image[:, self.size:]]
            if not proxy:
                return two
            from PIL import Image
            to = (2 * SMALL, SMALL) if self.flat else (SMALL, SMALL)
            return [np.asarray(Image.fromarray(x).resize(to, Image.LANCZOS)) for x in two]
        small = self.small() if proxy else None
        streams = [media.Frames(small, 0, f, 1, card=False)] if small else self.full_frames(f, 1)      # starting up the card takes longer than one small picture
        try:
            out = [s.next() for s in streams]
        finally:
            for s in streams:
                s.close()
        if None in out:
            raise RuntimeError(f"{self.name}: could not read frame {f}")
        out = [picture for _, picture in out]
        return [self._shrink(out)] if proxy and not small else out

    def _shrink(self, pictures):
        """Full-size pictures -> what the preview video would show."""
        import cv2
        w = SMALL * (2 if self.flat else 1)
        size = self.size if self.flat else (self.size, self.size)
        planes = []
        for i in (0, 1):
            shape = (size[1], size[0]) if i == 0 else (size[1] // 2, size[0] // 2, 2)
            to = (w, SMALL) if i == 0 else (w // 2, SMALL // 2)
            planes.append(np.concatenate([cv2.resize(np.frombuffer(p[i], np.uint8).reshape(shape), to, interpolation=cv2.INTER_AREA) for p in pictures], 1))
        if self.limited:                        # preview videos always use the full range
            planes = [np.clip((p.astype(np.float32) - o) * 255 / r + o * (o > 16), 0, 255).round().astype(np.uint8) for p, o, r in zip(planes, (16, 128), (219, 224))]
        return tuple(np.ascontiguousarray(p) for p in planes)

    def stage(self, proxy=True):
        """A graphics context set up for this clip's pictures."""
        from .gpu import Stage
        size = None if not self.flat else (2 * SMALL, SMALL) if proxy else self.size
        return Stage(self.lens(proxy), self.kind if proxy else self.full_kind, size, fine=not proxy, limited=self.limited and not proxy)

    @property
    def full_kind(self):
        return self.kind if self.photo or self.flat else "nv12"
