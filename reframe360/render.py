"""Full-quality export: decode both lenses, reproject on the GPU, encode H.264 with the original audio."""
import queue, subprocess, threading
from .clip import NOWIN, STREAM
from .gpu import Gpu
from . import plan as P

def _has_nvenc(codec):
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=256x256:d=0.1", "-c:v", codec + "_nvenc", "-f", "null", "-"], capture_output=True, stdin=subprocess.DEVNULL, **NOWIN)
    return r.returncode == 0

def render(clip, plan, out, width=1920, height=1080, mbps=30, start=0.0, end=None, progress=None, codec="h264", fps=None, frames=None):
    """Writes `out` (never overwrites). fps: output rate if not the clip's own. frames: exact output length. Returns the path."""
    if out.exists(): raise FileExistsError(out)
    R, fov, dist, _ = P.solve(clip, plan)
    a = clip.frame(start); b = clip.frames if end is None else min(clip.frames, clip.frame(end) + 1); n = b - a
    if n < 1: raise ValueError("empty time range")
    S = clip.size; fb = S * S * 3 // 2; stop = threading.Event()
    def decode(i, q):
        cmd = ["ffmpeg", "-v", "error", "-hwaccel", "auto", "-ss", f"{a / clip.fps:.5f}", "-i", str(clip.path), "-map", f"0:v:{STREAM[i]}", "-frames:v", str(n), "-vf", "format=nv12", "-f", "rawvideo", "-pix_fmt", "nv12", "-"]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0, **NOWIN)
        try:
            while not stop.is_set():
                buf = bytearray(fb); m = memoryview(buf); k = 0
                while k < fb:
                    r = p.stdout.readinto(m[k:])
                    if not r: break
                    k += r
                q.put(buf if k == fb else None)
                if k < fb: break
        finally: p.kill()
    qs = [queue.Queue(4) for _ in range(2)]
    if not clip.photo:
        for i in (0, 1): threading.Thread(target=decode, args=(i, qs[i]), daemon=True).start()
    tmp = out.with_name(out.stem + ".part.mp4"); out.parent.mkdir(parents=True, exist_ok=True)
    enc = ["-c:v", codec + "_nvenc", "-preset", "p5", "-rc", "vbr"] if _has_nvenc(codec) else ["-c:v", {"h264": "libx264", "hevc": "libx265"}[codec], "-preset", "medium"]
    if codec == "hevc": enc += ["-tag:v", "hvc1"]
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", clip.fps_s, "-i", "-"]
    if clip.audio: cmd += ["-ss", f"{a / clip.fps:.5f}", "-t", f"{n / clip.fps:.5f}", "-i", str(clip.path), "-map", "0:v", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k"]
    elif clip.photo: cmd += ["-f", "lavfi", "-t", f"{n / clip.fps:.5f}", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a", "-c:a", "aac"]
    rate = f"fps={fps}," if fps else ""
    if frames: rate += "tpad=stop_mode=clone:stop=3,"; enc += ["-frames:v", str(frames)]
    cmd += ["-vf", rate + "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", *enc, "-b:v", f"{mbps}M", "-maxrate", f"{mbps * 2}M", "-bufsize", f"{mbps * 2}M",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv", "-movflags", "+faststart", str(tmp)]
    e = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, **NOWIN)
    g = Gpu(clip.lens(False), S, width, height, not clip.photo); done = 0
    if clip.photo:
        for i, im in enumerate(clip.grab(0, False)): g.upload(i, im)
    try:
        for k in range(n):
            if not clip.photo:
                fr = [q.get() for q in qs]
                if None in fr: break
                for i in (0, 1): g.upload(i, fr[i])
            e.stdin.write(g.draw(clip.cams(a + k, R[a + k]), fov[a + k], dist[a + k])); done += 1
            if progress and k % 30 == 0: progress(k / n)
        e.stdin.close(); err = e.stderr.read().decode(errors="replace"); e.wait()
        if e.returncode: raise RuntimeError("encoder failed: " + err[-500:])
        if done < n - 2: raise RuntimeError(f"decoder stopped early: {done} of {n} frames")
        tmp.rename(out)
    finally:
        stop.set(); g.close()
        if e.poll() is None: e.kill()
        for q in qs:
            while not q.empty(): q.get_nowait()
    if progress: progress(1.0)
    return out

def next_output(clip, folder=None):
    base = folder or clip.path.parent / "reframe360"; i = 1
    while (p := base / (clip.name + (f"_v{i}" if i > 1 else "") + ".mp4")).exists(): i += 1
    return p
