"""Edit plan: a list of shots -> view rotation, fov and distance for every frame."""
import json
import numpy as np
from scipy.spatial.transform import Rotation as Rot
from .clip import yaw_pitch

FORMAT = """{"shots": [ {
  "start": seconds (first shot must be 0),
  "aim": "me" | "world",
     me    = follows whoever holds the stick: yaw/pitch are offsets from the front-lens direction, moving with the camera
     world = fixed place in the stabilized panorama: yaw (+right) / pitch (+up) in degrees, as read on the look() grid
  "yaw": deg, "pitch": deg,
  "fov": 30-150 (default 80; 55-70 tight, 80-95 normal, 110+ wide), "distance": 0-1 (default 0.8; 0 = plain lens, 0.8-0.95 = Insta360 look),
  "to": optional {"yaw","pitch","fov","distance"} reached at the end of the shot, for a slow pan, tilt or push-in,
  "transition": seconds spent swinging in from the previous shot, starting at "start" (default 1.2; 0 = hard cut),
  "why": short note
} ] }"""
DEF = {"aim": "me", "yaw": 0.0, "pitch": 0.0, "fov": 80.0, "distance": 0.8, "transition": 1.2}
LIMITS = {"yaw": (-720, 720), "pitch": (-90, 90), "fov": (20, 160), "distance": (0, 1), "transition": (0, 10)}

def validate(plan, duration):
    shots = plan.get("shots") if isinstance(plan, dict) else None
    if not shots: raise ValueError("plan needs a non-empty 'shots' list. Format:\n" + FORMAT)
    out = []
    for i, s in enumerate(shots):
        bad = set(s) - set(DEF) - {"start", "to", "why"}
        if bad: raise ValueError(f"shot {i}: unknown keys {sorted(bad)}")
        s = {**DEF, **s}
        if s["aim"] not in ("me", "world"): raise ValueError(f"shot {i}: aim must be 'me' or 'world'")
        if not isinstance(s.get("start"), (int, float)): raise ValueError(f"shot {i}: start is missing")
        if i == 0 and s["start"] != 0: raise ValueError("first shot must start at 0")
        if i and s["start"] <= out[-1]["start"]: raise ValueError(f"shot {i}: starts must increase")
        if s["start"] >= duration: raise ValueError(f"shot {i}: starts after the clip ends ({duration:.1f}s)")
        to = s.get("to") or {}
        if set(to) - {"yaw", "pitch", "fov", "distance"}: raise ValueError(f"shot {i}: bad key in 'to'")
        for src in (s, to):
            for k, (a, b) in LIMITS.items():
                if k in src and not (isinstance(src[k], (int, float)) and a <= src[k] <= b):
                    raise ValueError(f"shot {i}: {k} must be between {a} and {b}")
        out.append(s)
    return {"shots": out}

def ease(x):
    x = np.clip(x, 0, 1); return x * x * x * (x * (6 * x - 15) + 10)

def solve(clip, plan):
    """-> world<-view rotations, fov, distance, one per frame."""
    shots = validate(plan, clip.duration)["shots"]
    t = np.arange(clip.frames) / clip.fps
    ends = [s["start"] for s in shots[1:]] + [clip.duration]
    base = {}
    def pose(s, end, tt, idx):
        k = ease((tt - s["start"]) / max(end - s["start"], 1e-6)); to = s.get("to") or {}
        v = {n: s[n] + (to.get(n, s[n]) - s[n]) * k for n in ("yaw", "pitch", "fov", "distance")}
        if s["aim"] == "me":
            if "me" not in base:
                y, p = yaw_pitch(clip.cam_track(0, 0)); base["me"] = np.degrees(np.unwrap(np.radians(y))), p
            v["yaw"] = v["yaw"] + base["me"][0][idx]; v["pitch"] = v["pitch"] + base["me"][1][idx]
        return np.stack([v["yaw"], np.clip(v["pitch"], -89, 89), v["fov"], v["distance"]], 1)
    out = np.zeros((clip.frames, 4))
    for i, s in enumerate(shots):
        a, b = clip.frame(s["start"]), clip.frames if i == len(shots) - 1 else clip.frame(ends[i])
        idx = np.arange(a, b)
        if not len(idx): continue
        cur = pose(s, ends[i], t[idx], idx)
        d = min(s["transition"], ends[i] - s["start"])
        if i and d > 0:
            n = min(len(idx), int(round(d * clip.fps)) + 1); j = idx[:n]
            prev = pose(shots[i - 1], ends[i - 1], t[j], j)
            # keep going from where the previous frame ended, the short way round
            prev[:, 0] += 360 * np.round((out[a - 1, 0] - prev[0, 0]) / 360)
            cur[:, 0] += 360 * np.round((prev[n - 1, 0] - cur[n - 1, 0]) / 360)
            k = ease((t[j] - s["start"]) / d)[:, None]
            cur[:n] = prev * (1 - k) + cur[:n] * k
        out[idx] = cur
    return Rot.from_euler("YX", out[:, :2], degrees=True), out[:, 2], out[:, 3], out

def path(clip): return clip.work / "plan.json"
def save(clip, plan):
    plan = validate(plan, clip.duration); clip.work.mkdir(parents=True, exist_ok=True)
    path(clip).write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8"); return plan
def load(clip): return json.loads(path(clip).read_text(encoding="utf-8"))
