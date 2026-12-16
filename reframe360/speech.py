"""Transcript with word timing (faster-whisper, runs locally)."""
import json
from .clip import run

def transcript(clip, language=None, model="small", log=print):
    f = clip.work / "transcript.json"
    if f.is_file(): return json.loads(f.read_text(encoding="utf-8"))
    if not clip.audio: return []
    import numpy as np
    from faster_whisper import WhisperModel
    clip.work.mkdir(parents=True, exist_ok=True); log("listening to the audio")
    pcm = run(["ffmpeg", "-v", "error", "-i", str(clip.path), "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"])
    segs, _ = WhisperModel(model, device="cpu", compute_type="int8").transcribe(np.frombuffer(pcm, "<i2").astype("f4") / 32768, language=language, vad_filter=True, word_timestamps=True)
    out = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
            "words": [[round(w.start, 2), w.word.strip()] for w in s.words or []]} for s in segs]
    f.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8"); return out

def as_text(tr):
    return "\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] " + " ".join(w if i % 6 else f"({t:.1f}){w}" for i, (t, w) in enumerate(s["words"])) for s in tr) or "(no speech found)"
