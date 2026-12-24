"""What can be told from the sound: loudness over time, pauses, and subtitles."""
import base64
import json

import numpy as np

from . import ff, settings

RATE = 25                    # loudness values per second


def pcm(clip, rate=16000):
    """The sound as mono numbers, -1..1."""
    from_ = clip.sound if clip.lrv else clip.small() or clip.path
    return np.frombuffer(ff.run(["ffmpeg", "-v", "error", "-i", str(from_), "-map", "0:a:0", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"]), "<i2").astype("f4") / 32768


def loudness(clip):
    """Peak loudness, 0..255, RATE times a second. Saved with the clip."""
    if not clip.audio:
        return np.zeros(0, np.uint8)
    file = clip.work / "sound.json"
    try:
        d = json.loads(file.read_text(encoding="utf-8"))
        if d["rate"] == RATE:
            return np.frombuffer(base64.b64decode(d["peaks"]), np.uint8)
    except (OSError, ValueError, KeyError):
        pass
    x, n = pcm(clip, 8000), 8000 // RATE
    x = np.abs(x[:len(x) // n * n].reshape(-1, n))
    x = 0.6 * x.max(1) + 0.4 * np.sqrt((x ** 2).mean(1)) * 3
    top = max(np.percentile(x, 99.5) if len(x) else 1, 0.02)
    out = np.clip((x / top) ** 0.7 * 255, 0, 255).astype(np.uint8)
    settings.write_json(file, dict(rate=RATE, peaks=base64.b64encode(out.tobytes()).decode()))
    return out


def pauses(transcript, duration, least=1.0):
    """Stretches of at least `least` seconds in which nobody speaks: [(start, end)]"""
    talk, out, at = [], [], 0.0
    for s in transcript:                                 # the words are more exact than the sentences
        words = [w[0] for w in s.get("words") or []]
        talk += [(a, min(b, a + 1.2)) for a, b in zip(words, words[1:] + [s["end"]])] or [(s["start"], s["end"])]
    for a, b in talk:
        if a - at >= least:
            out.append((round(at, 2), round(a, 2)))
        at = max(at, b)
    if duration - at >= least:
        out.append((round(at, 2), round(duration, 2)))
    return out


def captions(transcript, parts=None, most=42, longest=4.0):
    """Subtitles for the finished video: [(start, end, text)]. parts: what `plan.pieces` returned, if the video is not the whole clip."""
    lines = []
    for s in transcript:
        words, now = s.get("words") or [], []
        if not words:
            lines.append((s["start"], s["end"], s["text"]))
            continue
        ends = [w[0] for w in words[1:]] + [s["end"]]
        for (t, w), e in zip(words, ends):
            if now and (len(" ".join(x[1] for x in now)) + len(w) + 1 > most or e - now[0][0] > longest or t - now[-1][2] > 0.8):
                lines.append((now[0][0], min(now[-1][2], now[-1][0] + 1.5), " ".join(x[1] for x in now)))
                now = []
            now.append((t, w, e))
            if w[-1:] in ".?!" and len(" ".join(x[1] for x in now)) > most / 3:
                lines.append((now[0][0], min(now[-1][2], now[-1][0] + 1.5), " ".join(x[1] for x in now)))
                now = []
        if now:
            lines.append((now[0][0], min(now[-1][2], now[-1][0] + 1.5), " ".join(x[1] for x in now)))
    if parts is None:
        return [x for x in lines if x[1] > x[0]]
    out, done = [], 0.0
    for a, b, speed in parts:
        for t0, t1, text in lines:
            if t0 < b - 0.2 and t1 > a + 0.2 and speed <= 2.5:
                out.append((done + (max(t0, a) - a) / speed, done + (min(t1, b) - a) / speed, text))
        done += (b - a) / speed
    return out


def srt(lines):
    def clock(t):
        ms = round(t * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    return "".join(f"{i}\n{clock(a)} --> {clock(b)}\n{text}\n\n" for i, (a, b, text) in enumerate(lines, 1))
