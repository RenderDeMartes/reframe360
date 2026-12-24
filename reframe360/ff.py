"""The ffmpeg program: finding it, running it, and choosing how to encode. (Reading video is in `media`.)"""
import functools
import shutil
import subprocess
import sys
from pathlib import Path

NOWIN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


@functools.lru_cache(None)
def exe(name):
    """The bundled ffmpeg if the app came with one, else the one on the PATH."""
    if getattr(sys, "frozen", False):
        for folder in (Path(sys._MEIPASS) / "ffmpeg", Path(sys.executable).parent):
            p = folder / (name + (".exe" if sys.platform == "win32" else ""))
            if p.is_file():
                return str(p)
    p = shutil.which(name)
    if not p:
        raise RuntimeError(f"{name} was not found. Install it with: winget install Gyan.FFmpeg")
    return p


def run(cmd, **kw):
    """Runs ffmpeg to the end and returns what it wrote."""
    r = subprocess.run([exe(cmd[0]), *cmd[1:]], capture_output=True, stdin=subprocess.DEVNULL, **NOWIN, **kw)
    if r.returncode:
        raise RuntimeError(f"{cmd[0]} failed: {r.stderr.decode(errors='replace')[-600:]}")
    return r.stdout


@functools.lru_cache(None)
def works(encoder):
    """Can this computer really use the encoder? (Being compiled in is not enough.)"""
    r = subprocess.run([exe("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=s=256x256:d=0.1", "-c:v", encoder, "-f", "null", "-"],
                       capture_output=True, stdin=subprocess.DEVNULL, **NOWIN)
    return r.returncode == 0


def encoder(codec, mbps=None, quality=None):
    """ffmpeg arguments for 'h264' or 'hevc', on the graphics card when possible.
    mbps: a data rate, or quality: a constant quality (about 18 = very good, 28 = small)."""
    card = next((c for c in ("nvenc", "qsv", "amf") if works(f"{codec}_{c}")), None)
    if card:
        out = ["-c:v", f"{codec}_{card}"]
        if card == "nvenc":
            out += ["-preset", "p5", "-tune", "hq", "-rc", "vbr", "-spatial-aq", "1", "-temporal-aq", "1", "-rc-lookahead", "16"] + ([] if mbps else ["-cq", str(quality), "-b:v", "0"])
        elif not mbps:
            out += {"qsv": ["-global_quality", str(quality)], "amf": ["-rc", "cqp", "-qp_i", str(quality), "-qp_p", str(quality)]}[card]
    else:
        out = ["-c:v", {"h264": "libx264", "hevc": "libx265"}[codec], "-preset", "medium"] + ([] if mbps else ["-crf", str(quality)])
    if codec == "hevc":
        out += ["-tag:v", "hvc1"]
    if mbps:
        out += ["-b:v", f"{mbps}M", "-maxrate", f"{mbps * 1.6:g}M", "-bufsize", f"{mbps * 2:g}M"]
    return out
