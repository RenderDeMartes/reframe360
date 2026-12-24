"""Transcript with word timing (faster-whisper; it runs on this computer)."""
import functools
import json
import os
import threading
from pathlib import Path

from . import settings, sound

MODEL = "small"
_guard = threading.Lock()


@functools.lru_cache(1)
def _model(folder):
    from faster_whisper import BatchedInferencePipeline, WhisperModel
    return BatchedInferencePipeline(WhisperModel(folder, device="cpu", compute_type="int8", cpu_threads=min(8, os.cpu_count() or 4)))


def _folder(say):
    """Where the speech model is on this computer. It is fetched the first time it is needed."""
    from faster_whisper.utils import download_model
    try:
        there = download_model(MODEL, local_files_only=True)
        if (Path(there) / "model.bin").is_file():
            return there
    except Exception:                                    # there is none yet
        pass
    say("Getting the speech model, only this once (480 MB)")
    try:
        return download_model(MODEL)
    except Exception as e:
        raise RuntimeError("The speech model is not on this computer yet and could not be fetched. Connect to the internet and try again.") from e


def path(clip):
    return clip.work / "transcript.json"


def saved(clip):
    """The transcript if there already is one: [{start, end, text, words: [[second, word], ...]}, ...], else None."""
    try:
        return json.loads(path(clip).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def sentences(words, end=None):
    """[(start, end, word)] -> sentences, cut at full stops and at pauses."""
    out, now = [], []

    def close():
        if now:
            out.append(dict(start=round(now[0][0], 2), end=round(now[-1][1], 2), text=" ".join(w for _, _, w in now), words=[[round(a, 2), w] for a, _, w in now]))
            now.clear()
    for a, b, w in words:
        if now and (a - now[-1][1] > 0.7 or b - now[0][0] > 14):
            close()
        now.append((a, b, w))
        if w[-1:] in ".?!…" and b - now[0][0] > 1.2:
            close()
    close()
    return out


def transcript(clip, language=None, log=None, progress=None, stop=None, again=False):
    """What is said and when. Saved with the clip, so it happens once."""
    old = None if again else saved(clip)
    if old is not None or not clip.audio:
        return old or []
    if log:
        log("Listening to what is said")
    while not _guard.acquire(timeout=0.3):               # somebody else is listening, maybe to this very clip
        if stop and stop.is_set():
            raise RuntimeError("stopped")
    try:
        old = None if again else saved(clip)
        if old is not None:
            return old
        model = _model(_folder(log or (lambda text: None)))
        if log:
            log("Listening to what is said")
        segs, _ = model.transcribe(sound.pcm(clip), batch_size=8, language=language or None, vad_filter=True, word_timestamps=True)
        words = []
        for s in segs:
            if stop and stop.is_set():
                raise RuntimeError("stopped")
            words += [(float(w.start), float(w.end), w.word.strip()) for w in s.words or [] if w.word.strip()]
            if progress:
                progress(min(s.end / clip.duration, 1.0))
        out = sentences(words)
        settings.write_json(path(clip), out)
        return out
    finally:
        _guard.release()


def as_text(tr):
    """For reading: sentences with their times, and the time of every sixth word."""
    return "\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] " + (" ".join(w[1] if i % 6 else f"({w[0]:.1f}){w[1]}" for i, w in enumerate(s.get("words") or [])) or s["text"]) for s in tr) or "(no speech found)"
