"""One 360 clip: metadata, leveled world orientation per frame, and frame decoding."""
import json, os, subprocess, sys
from pathlib import Path
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation as Rot, Slerp
from . import imu, insv
from .lens import Lens

IMU_TO_CAM = Rot.from_matrix([[0, 0, -1], [1, 0, 0], [0, -1, 0]])
STREAM = (1, 0)    # video stream holding the front / back lens (the .lrv proxy stores front on the left)
PHOTO_SECONDS = 15.0
GYRO_LAG = 0.0008  # s; frame timestamps mark the end of the exposure of the middle sensor row
ROWS = 9           # rolling shutter is corrected at this many heights of the sensor
NOWIN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}

def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, **NOWIN, **kw)
    if r.returncode: raise RuntimeError(f"{cmd[0]} failed: {r.stderr.decode(errors='replace')[-600:]}")
    return r.stdout

def yaw_pitch(v):
    """World direction -> degrees (yaw + = right, pitch + = up)."""
    v = np.asarray(v)
    return np.degrees(np.arctan2(v[..., 0], v[..., 2])), np.degrees(np.arcsin(np.clip(-v[..., 1], -1, 1)))

class Clip:
    def __init__(self, path):
        self.path = Path(path).resolve()
        if not self.path.is_file(): raise FileNotFoundError(self.path)
        self.name = self.path.stem
        rec = insv.records(str(self.path))
        self.meta = insv.fields(rec[1])
        self.photo = self.path.suffix.lower() == ".insp"
        if self.photo: self._open_photo()
        else: self._open_video()
        lrv = self.path.with_name(self.name.replace("VID_", "LRV_").replace("_00_", "_01_") + ".lrv")
        self.lrv = lrv if lrv != self.path and lrv.is_file() else None
        t, acc, gyr, ft, exp = imu.load(rec)
        T, Q = imu.attitude(t, acc, gyr, hz=500)
        n = np.arange(self.frames)
        if self.photo: ft = np.full(self.frames, dict(self.meta).get(24, 0) / 1e6); exp = np.zeros(self.frames)
        full = len(ft) >= self.frames
        self.mid = (ft[n] - exp[n] / 2 if full else ft[0] + n / self.fps) + GYRO_LAG
        self.readout = dict(self.meta).get(25, 0.0) / 1000 * (not self.photo)   # sensor top to bottom, s
        self._track = Slerp(T, Q); self._lim = T[0], T[-1]; att = self._raw(self.mid)
        y0 = yaw_pitch(att[0].apply([0, 0, 1]))[0]
        self.level = Rot.from_euler("y", -y0, degrees=True)
        self.att = self.level * att      # world <- camera, yaw 0 = front lens at t=0
        self.work = self.path.parent / "reframe360" / self.name

    def _open_video(self):
        info = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(self.path)]))
        vs = [s for s in info["streams"] if s["codec_type"] == "video"]
        self.audio = any(s["codec_type"] == "audio" for s in info["streams"])
        if len(vs) != 2 or vs[0]["width"] != vs[0]["height"]:
            raise ValueError(f"{self.name}: expected a 360 .insv with two square lens streams")
        self.size = vs[0]["width"]
        self.fps_s = vs[0]["r_frame_rate"]; a, b = self.fps_s.split("/"); self.fps = int(a) / int(b)
        self.frames = int(vs[0]["nb_frames"]); self.duration = self.frames / self.fps
        self.codec = vs[0]["codec_name"]

    def _open_photo(self):
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        with Image.open(self.path) as im:
            if im.width != im.height * 2: raise ValueError(f"{self.name}: expected two square lens images side by side")
            self._image = np.asarray(im.convert("RGB"))
        self.size = self._image.shape[0]; self.audio = False; self.codec = "jpeg"
        self.fps_s, self.fps = "30/1", 30.0; self.duration = PHOTO_SECONDS; self.frames = round(self.duration * self.fps)

    def _raw(self, t): return self._track(np.clip(t, *self._lim)) * IMU_TO_CAM.inv()

    def cams(self, f, R):
        """camera<-view matrices for frame f at ROWS sensor heights, given world<-view R."""
        t = self.mid[f] + self.readout * (np.arange(ROWS) / (ROWS - 1) - 0.5)
        return ((self.level * self._raw(t)).inv() * R).as_matrix()

    def frame(self, t): return int(np.clip(round(t * self.fps), 0, self.frames - 1))

    def lens(self, proxy):
        return Lens(self.meta, 832 if proxy else self.size)

    def cam_track(self, yaw, pitch, smooth=0.5):
        """World direction, per frame, of a direction fixed to the camera body (how you follow whoever holds the stick)."""
        d = Rot.from_euler("yx", [yaw, pitch], degrees=True).apply([0, 0, 1])
        w = gaussian_filter1d(self.att.apply(d), smooth * self.fps, axis=0, mode="nearest")
        return w / np.linalg.norm(w, axis=1, keepdims=True)

    def grab(self, t, proxy=True):
        """Both lens images (rgb) at time t."""
        if self.photo:
            s = self.size; two = self._image[:, :s], self._image[:, s:]
            if not proxy: return two
            from PIL import Image
            return [np.asarray(Image.fromarray(x).resize((832, 832), Image.LANCZOS)) for x in two]
        t = self.frame(t) / self.fps
        if proxy and self.lrv:
            b = run(["ffmpeg", "-v", "error", "-ss", f"{t:.4f}", "-i", str(self.lrv), "-frames:v", "1", "-vf", "scale=1664:832", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
            im = np.frombuffer(b, np.uint8).reshape(832, 1664, 3); return im[:, :832], im[:, 832:]
        s = 832 if proxy else self.size
        out = []
        for i in (0, 1):
            b = run(["ffmpeg", "-v", "error", "-ss", f"{t:.4f}", "-i", str(self.path), "-map", f"0:v:{STREAM[i]}", "-frames:v", "1", "-vf", f"scale={s}:{s}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
            out.append(np.frombuffer(b, np.uint8).reshape(s, s, 3))
        return out
