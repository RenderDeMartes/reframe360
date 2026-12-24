"""Reading video inside this process: much faster than piping raw frames out of an ffmpeg program."""
import functools
import queue
import threading

import av
import numpy as np
from av.codec.hwaccel import HWAccel

av.logging.set_libav_level(av.logging.PANIC)
av.logging.restore_default_callback()       # the one that calls back into Python can lock up when several threads decode


@functools.lru_cache(None)
def _device(codec, path, stream):
    """The first graphics card decoder that really decodes this kind of video, or None."""
    for name in ("cuda", "d3d11va", "videotoolbox", "vaapi"):
        try:
            with av.open(path, hwaccel=HWAccel(device_type=name, allow_software_fallback=False)) as c:
                for frame in c.decode(c.streams.video[stream]):
                    if frame.format.name == "nv12":
                        return name
                    break
        except (av.FFmpegError, ValueError, RuntimeError, OSError, NotImplementedError):
            continue
    return None


_known = {}


def device(codec, size, path, stream):
    """As `_device`, tried only once for each kind of video."""
    key = codec, size
    if key not in _known:
        _known[key] = _device(codec, str(path), stream)
    return _known[key]


def _plane(p, w, h):
    """A copy of one plane, without the padding at the end of its rows."""
    out = np.empty((h, w), np.uint8)
    np.copyto(out, np.frombuffer(p, np.uint8).reshape(-1, p.line_size)[:h, :w])
    return out


def nv12(frame):
    """A decoded frame as (luma, chroma), for `Stage.load`. These are copies: frames that live on the graphics card must
    be let go of on the thread that decoded them, or the driver can lock up."""
    w, h, name = frame.width, frame.height, frame.format.name
    if name == "nv12":
        return _plane(frame.planes[0], w, h), _plane(frame.planes[1], w, h // 2)
    if name not in ("yuv420p", "yuvj420p"):          # 10 bit, 4:2:2 and so on
        frame = frame.reformat(format="yuv420p")
    c = np.empty((h // 2, w), np.uint8)
    for i in (1, 2):
        c[:, i - 1::2] = _plane(frame.planes[i], w // 2, h // 2)
    return _plane(frame.planes[0], w, h), c


class Frames:
    """Frames of one picture stream, in order, decoded ahead on a thread: yields (frame number, (luma, chroma)).

    start: first frame; count: how many frames of the file to go through; every: hand out only every n-th of them."""

    def __init__(self, path, stream=0, start=0, count=None, every=1, ahead=4, card=True):
        self.where = str(path), stream
        self.start, self.count, self.every, self.card = start, count, every, card
        self.queue, self.stop, self.error = queue.Queue(ahead), threading.Event(), None
        self.thread = threading.Thread(target=self._work, daemon=True)
        self.thread.start()

    def _put(self, item):
        while not self.stop.is_set():
            try:
                return self.queue.put(item, timeout=0.2)
            except queue.Full:
                pass

    def _work(self):
        try:
            self._decode()
        except Exception as e:                       # handed to whoever asks for the next frame
            self.error = e
        finally:
            self._put(None)

    def _decode(self):
        path, stream = self.where
        with av.open(path) as c:
            v = c.streams.video[stream]
            codec, size = v.codec_context.name, (v.codec_context.width, v.codec_context.height)
        name = device(codec, size, path, stream) if self.card else None
        with av.open(path, hwaccel=HWAccel(device_type=name, allow_software_fallback=True) if name else None) as c:
            v = c.streams.video[stream]
            if not name:
                v.codec_context.thread_type = "AUTO"
            fps = v.average_rate
            if self.start:
                c.seek(int((self.start - 0.5) / fps / v.time_base) + (v.start_time or 0), stream=v)
            zero, last = (v.start_time or 0) * v.time_base, None if self.count is None else self.start + self.count
            for packet in c.demux(v):
                for frame in packet.decode():
                    n = round(float((frame.pts * v.time_base - zero) * fps))
                    if n < self.start or (n - self.start) % self.every:
                        continue
                    if self.stop.is_set() or last is not None and n >= last:
                        return
                    picture = nv12(frame)
                    del frame
                    self._put((n, picture))
                    if last is not None and n + self.every >= last:
                        return

    def next(self):
        """(frame number, picture), or None at the end."""
        item = self.queue.get()
        if item is None and self.error:
            raise RuntimeError(f"a part of the video could not be read. The file may be damaged: copy it from the memory card again. ({self.error})")
        return item

    def __iter__(self):
        while (item := self.next()) is not None:
            yield item

    def close(self):
        self.stop.set()
        self.thread.join(5)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Peek:
    """Single frames of a small video in any order. The file stays open in between, which makes this more than twice as fast."""

    def __init__(self, path):
        self.box = av.open(str(path))
        self.v = v = self.box.streams.video[0]
        v.codec_context.thread_type = "AUTO"
        self.fps, self.unit, self.zero = v.average_rate, v.time_base, v.start_time or 0
        self.at, self.run = None, None

    def get(self, n):
        if self.at is None or not 0 < n - self.at <= 12:              # a short way on is quicker without a jump
            self.box.seek(int((n - 0.5) / self.fps / self.unit) + self.zero, stream=self.v)
            self.run = self.box.decode(self.v)
        self.at = None
        for frame in self.run:
            k = round(float((frame.pts - self.zero) * self.unit * self.fps))
            if k >= n:
                self.at = k
                return nv12(frame)
        raise RuntimeError(f"there is no frame {n}")

    def close(self):
        self.run = None
        self.box.close()


def describe(path):
    """Picture streams (width, height, rate, frames, codec, full range?), seconds, and whether there is sound."""
    with av.open(str(path)) as c:
        length = float(c.duration / av.time_base) if c.duration else 0.0
        videos = []
        for v in c.streams.video:
            if v.codec_context.name in ("mjpeg", "png"):          # cover pictures
                continue
            rate = v.average_rate or v.base_rate
            seconds = float(v.duration * v.time_base) if v.duration else length
            videos.append(dict(width=v.codec_context.width, height=v.codec_context.height, rate=rate, codec=v.codec_context.name,
                               frames=v.frames or round(seconds * float(rate)), full=v.codec_context.color_range == 2 or "yuvj" in (v.codec_context.pix_fmt or "")))
        return dict(videos=videos, seconds=length, sound=bool(c.streams.audio))


def same_sound(a, b, packets=40):
    """Do two files start with exactly the same sound, byte for byte?"""
    def first(path):
        with av.open(str(path)) as c:
            out = []
            for p in c.demux(c.streams.audio[0]):
                out.append((p.pts, bytes(p)))
                if len(out) == packets:
                    break
            return out
    try:
        return first(a) == first(b)
    except (OSError, IndexError, ValueError):
        return False
