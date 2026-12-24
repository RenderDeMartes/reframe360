"""Folders of clips: what is in them, what was made of them, and a picture of each."""
import functools
import hashlib
import json
import re
import tempfile
import threading
from pathlib import Path

from . import ff, media
from .clip import FLAT_PHOTO, FLAT_VIDEO, RAW_PHOTO, RAW_VIDEO, WORK, Clip, home_of, is_flat_360, yaw_pitch

THUMBS = Path(tempfile.gettempdir()) / "reframe360-thumbs"
UP, DOWN, WIDE = 34.0, -38.0, 1600       # the part of the panorama on a clip's card, degrees; picture width
_drawing = threading.Semaphore(2)


@functools.lru_cache(4096)
def _flat(path, size, time):
    return is_flat_360(path)


def is_made(p):
    """Is this a finished video or picture, not a clip?"""
    return p.suffix.lower() in (".mp4", ".jpg", ".png", ".srt") and (p.parent.name == WORK or p.parent == home_of(p))


def is_clip(p):
    if p.name.startswith((".", "._")) or not p.is_file():
        return False
    kind = p.suffix.lower()
    if kind in RAW_VIDEO + RAW_PHOTO:
        return True
    if kind in FLAT_VIDEO + FLAT_PHOTO and not is_made(p) and not p.name.endswith(".part.mp4"):
        st = p.stat()
        return _flat(str(p), st.st_size, st.st_mtime_ns)
    return False


def exports(p):
    """Finished videos and pictures of one clip, oldest first."""
    home = home_of(p)
    if not home.is_dir():
        return []
    mine = re.compile(re.escape(p.stem) + r"(_[a-z0-9]+)*\.(mp4|jpg|png|srt)", re.I)
    return sorted((x for x in home.glob(p.stem + "*") if x.is_file() and mine.fullmatch(x.name)), key=lambda x: x.stat().st_mtime)


def when(name):
    """Date and time out of the names Insta360 cameras give, as '2026-01-04T08:23:57', or None."""
    m = re.search(r"_(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)_", name)
    return "{}-{}-{}T{}:{}:{}".format(*m.groups()) if m else None


def entry(p):
    kind = p.suffix.lower()
    out = exports(p)
    return dict(path=str(p), name=p.stem, mb=round(p.stat().st_size / 1e6), photo=kind in RAW_PHOTO + FLAT_PHOTO, flat=kind in FLAT_VIDEO + FLAT_PHOTO, when=when(p.name),
                plan=(home_of(p) / p.stem / "plan.json").is_file(), videos=[str(x) for x in out if x.suffix.lower() == ".mp4"], others=[str(x) for x in out if x.suffix.lower() != ".mp4"])


def listing(folder):
    """Every 360 clip in a folder, oldest first."""
    return [entry(p) for p in sorted(Path(folder).iterdir()) if is_clip(p)]


def folders(folder):
    """Folders inside this one that hold raw clips themselves or a level further down: [(path, how many)]"""
    out = []
    for d in sorted(Path(folder).iterdir()):
        if d.is_dir() and d.name != WORK and not d.name.startswith((".", "$")):
            try:
                n = sum(1 for x in d.iterdir() if x.suffix.lower() in RAW_VIDEO + RAW_PHOTO and not x.name.startswith("._"))
                deep = n or any(x.suffix.lower() in RAW_VIDEO + RAW_PHOTO and not x.name.startswith("._") for y in d.iterdir() if y.is_dir() and y.name != WORK for x in y.iterdir())
            except OSError:
                continue
            if deep:
                out.append(dict(path=str(d), name=d.name, clips=n))
    return out


def thumb(path):
    """A small picture of a clip or a finished video: {file, seconds, yaw}. A clip's picture is a band all the way round, and yaw
    says where its front lens looks. Kept in the temp folder."""
    p = Path(path)
    st = p.stat()
    base = THUMBS / hashlib.sha1(f"3|{p}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()
    info, pic = base.with_suffix(".json"), base.with_suffix(".jpg")
    if info.is_file() and pic.is_file():
        return {**json.loads(info.read_text()), "file": str(pic)}
    THUMBS.mkdir(exist_ok=True)
    with _drawing:
        if is_made(p):
            if p.suffix.lower() == ".mp4":
                d = dict(seconds=round(media.describe(p)["seconds"], 2), yaw=None)
                ff.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{d['seconds'] / 4:.2f}", "-i", str(p), "-frames:v", "1", "-vf", "scale=-2:360", "-q:v", "4", "-f", "mjpeg", str(pic)])
            else:
                from PIL import Image
                with Image.open(p) as im:
                    im = im.convert("RGB")
                    im.thumbnail((1200, 720))
                    im.save(pic, "JPEG", quality=84)
                d = dict(seconds=0, yaw=None)
        else:
            from . import look
            c = Clip(p)
            f = c.frame(c.duration / 4)
            size = WIDE, round(WIDE * (UP - DOWN) / 360 / 4) * 4
            im = look.band(c, f, UP, DOWN, size)
            im.save(pic, "JPEG", quality=80)
            d = dict(seconds=round(c.duration, 2), yaw=round(float(yaw_pitch(c.cam_track(0, 0)[f])[0]), 1))
    info.write_text(json.dumps(d))
    return {**d, "file": str(pic)}
