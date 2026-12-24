"""Full-quality export: decode both lenses, join and reframe on the graphics card, encode with the original sound."""
import queue
import subprocess
import threading
import time

import numpy as np

from . import ff, plan as P, spherical, stitch
from .look import read_cube

QUIET_SPEED = 2.5            # faster than this, speech is only noise
GAP = 1.5                    # s; for a longer hole it is quicker to start decoding again behind it


class Source:
    """Hands out the pictures of any frame, as long as they are asked for in the order given at the start."""

    def __init__(self, clip, wanted):
        self.clip, self.now, self.run, self.readers = clip, None, -1, []
        self.runs = []                           # first and last frame of every stretch to decode
        for f in wanted:
            if self.runs and self.runs[-1][1] <= f <= self.runs[-1][1] + GAP * clip.fps:
                self.runs[-1][1] = f
            else:
                self.runs.append([f, f])

    def get(self, f):
        """-> pictures for `Stage.load`, or None if they are the same as last time."""
        if self.now == f or self.clip.photo and self.now is not None:
            return None
        if self.clip.photo:
            self.now = f
            return self.clip.pictures(f, False)
        if self.now is None or not self.now < f <= self.runs[self.run][1]:
            self.close()
            self.run += 1
            a, b = self.runs[self.run]
            self.readers = self.clip.full_frames(a, b - a + 1)
            self.now = a - 1
        while self.now < f:
            got = [r.next() for r in self.readers]
            if None in got:
                raise RuntimeError(f"the video could not be read past frame {self.now + 1}")
            self.now = got[0][0]
        return [picture for _, picture in got]

    def close(self):
        for r in self.readers:
            r.close()
        self.readers = []


def frames_for(clip, parts, fps):
    """Source position (in frames, may fall between two) of every frame of the finished video."""
    out, done = [], 0.0
    for a, b, speed in parts:
        n0, n1 = np.ceil(done * fps - 1e-6), np.ceil((done + (b - a) / speed) * fps - 1e-6)
        out.append((a + (np.arange(n0, n1) / fps - done) * speed) * clip.fps)
        done += (b - a) / speed
    return np.clip(np.concatenate(out), 0, clip.frames - 1)


def _sound(clip, parts, total):
    """ffmpeg input and filter for the sound of the finished video, `total` seconds long."""
    if not clip.audio:
        return ["-f", "lavfi", "-t", f"{total:.5f}", "-i", "anullsrc=r=48000:cl=stereo"], "[1:a]anull[a]"
    chain = [f"[1:a]asplit={len(parts)}" + "".join(f"[s{i}]" for i in range(len(parts)))] if len(parts) > 1 else []
    for i, (a, b, speed) in enumerate(parts):
        n, f = (b - a) / speed, [f"atrim={a:.5f}:{b:.5f}", "asetpts=PTS-STARTPTS"]
        rest = speed
        while abs(rest - 1) > 1e-3:
            step = min(max(rest, 0.5), 2.0)
            f.append(f"atempo={step:.5f}")
            rest /= step
        if speed > QUIET_SPEED:
            f.append("volume=0")
        f += ["aresample=48000:async=1:first_pts=0", f"apad=whole_dur={n:.5f}", f"atrim=0:{n:.5f}"]
        if len(parts) > 1:                       # no clicks where pieces meet
            f += ["afade=t=in:d=0.008", f"afade=t=out:st={max(n - 0.008, 0):.5f}:d=0.008"]
        chain.append((f"[s{i}]" if len(parts) > 1 else "[1:a]") + ",".join(f) + f"[p{i}]")
    chain.append("".join(f"[p{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1,apad=whole_dur={total:.5f},atrim=0:{total:.5f}[a]")
    return ["-i", str(clip.sound)], ";".join(chain)


def render(clip, plan, out, width=None, height=None, mbps=None, start=0.0, end=None, progress=None, codec="h264", fps=None, frames=None,
           kind="flat", stop=None, note=None):
    """Writes `out` (never overwrites) and returns its path.

    width, height: size of the video; default 1080p in the plan's own shape. fps: output rate if not the clip's own.
    mbps: data rate, default by size. frames: exact number of frames. kind: 'flat' for the edit, '360' for a stitched and
    levelled panorama that other programs and YouTube understand. progress: called with 0..1. note: called with a line of text.
    """
    if out.exists():
        raise FileExistsError(f"{out} already exists")
    plan = P.validate(plan, clip.duration)
    pano = kind == "360"
    if not width:
        width, height = (3840, 1920) if pano else P.picture_size(plan["aspect"], height or 1080)
    if width % 4 or height % 4:
        raise ValueError("width and height must be multiples of 4")
    parts = [(max(start, 0.0), clip.duration if end is None else min(end, clip.duration), 1.0)] if pano else P.pieces(clip, plan, start, end)
    rate = fps or clip.fps_s
    a, _, b = str(rate).partition("/")
    rate_n = float(a) / float(b or 1)
    if not mbps:
        mbps = max(4, round(30 * (width * height / 2073600) ** 0.8 * max(rate_n / 30, 1) ** 0.6 * (0.65 if codec == "hevc" else 1)))
    at = frames_for(clip, parts, rate_n)
    if frames:
        at = np.concatenate([at, np.repeat(at[-1:], max(0, frames - len(at)))])[:frames]
    if not len(at):
        raise ValueError("empty time range")
    whole = np.floor(at + 0.5).astype(int).clip(0, clip.frames - 1)
    report = lambda x: progress and progress(min(max(x, 0.0), 1.0))
    halted = lambda: stop is not None and stop.is_set()

    if note and not clip.flat and not stitch.ready(clip):
        note("Lining up both lenses")
    join = stitch.estimate(clip, lambda x: report(0.12 * x), stop)
    path = None if pano else P.solve(clip, plan)
    look = plan.get("look") or {}
    if note:
        note("Exporting")

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part.mp4")
    sound, chain = _sound(clip, parts, len(at) / rate_n)
    cmd = [ff.exe("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "nv12", "-s", f"{width}x{height}", "-r", str(rate),
           "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-i", "-", *sound,
           "-filter_complex", chain, "-map", "0:v", "-map", "[a]", "-c:a", "aac", "-b:a", "256k", *ff.encoder(codec, mbps=mbps),
           "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           *([] if pano else ["-movflags", "+faststart"]), str(tmp)]
    encoder = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, **ff.NOWIN)
    ready, trouble = queue.Queue(6), []
    errors = []
    threading.Thread(target=lambda: errors.append(encoder.stderr.read()), daemon=True).start()

    def write():
        try:
            while (d := ready.get()) is not None:
                encoder.stdin.write(d)
            encoder.stdin.close()
        except OSError as e:
            trouble.append(e)
            while ready.get() is not None:
                pass

    writer = threading.Thread(target=write, daemon=True)
    writer.start()
    source, blur = Source(clip, whole.tolist()), plan.get("blur", 0.5)
    done = False
    try:
        with clip.stage(proxy=False) as stage:
            if look.get("lut"):
                stage.set_lut(read_cube(look["lut"]))
            shown = None
            for k, (x, f) in enumerate(zip(at.tolist(), whole.tolist())):
                if halted():
                    raise RuntimeError("stopped")
                if trouble:
                    break
                pictures = source.get(f)
                if pictures:
                    stage.load(*pictures)
                if f != shown:
                    stage.set_join(join.at(f) if join else None)
                    cam, shown = clip.cams(f), f
                if pano:
                    ready.put(stage.draw(cam, size=(width, height), pano=True, look=look, pack=True))
                else:
                    ready.put(stage.draw(cam, size=(width, height), look=look, pack=True, blur=_smear(path, at, k, blur), **path.view(x)))
                if k % 8 == 0:
                    report(0.12 + 0.87 * k / len(at))
        ready.put(None)
        writer.join()
        encoder.wait()
        if encoder.returncode or trouble:
            time.sleep(0.1)
            raise RuntimeError("the file could not be written. Is there enough room on the disk? " + b"".join(errors).decode(errors="replace")[-500:])
        if pano:
            spherical.mark(tmp)
        tmp.rename(out)
        done = True
    finally:
        source.close()
        if encoder.poll() is None:
            encoder.kill()
            encoder.wait()
        if writer.is_alive():
            ready.put(None)
        if not done:
            tmp.unlink(missing_ok=True)
    report(1.0)
    return out


def _smear(path, at, k, amount):
    """Camera poses during the exposure of frame k, when the virtual camera moves fast enough for it to show."""
    if not amount or not 0 < k < len(at) - 1:
        return None
    a, b = path.at(at[k - 1]), path.at(at[k + 1])
    if at[k + 1] - at[k - 1] > 12 or abs(b[0] - a[0]) > 170:
        return None                              # a jump in time, not a move
    p, half = path.at(at[k]), amount / 4          # half the exposure, as part of two frames
    move = max(abs(b[0] - a[0]) * np.cos(np.radians(p[1])), abs(b[1] - a[1]), abs(b[2] - a[2]) * 0.5) * half * 2 / p[3]   # part of the picture height
    if move < 0.004:
        return None
    # a hard cut is not a move either: the steps on both sides must be alike
    left, right = p - a, b - p
    if np.abs(left[:3] - right[:3]).max() > 0.7 * max(np.abs(left[:3]).max(), np.abs(right[:3]).max()) + 0.3:
        return None
    n = int(np.clip(move * 220, 3, 16))
    return [P.turn(*(p + (b - a) * u)[:3]) for u in np.linspace(-half, half, n)]


def next_output(clip, folder=None, tag=""):
    """A file name that is still free."""
    base, i = folder or clip.home, 1
    while (p := base / (clip.name + tag + (f"_v{i}" if i > 1 else "") + ".mp4")).exists() or p.with_name(p.stem + ".part.mp4").exists():
        i += 1
    return p
