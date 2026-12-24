"""The edit plan: a list of shots -> where the virtual camera looks, for every frame.

Plans are plain JSON, written by people, by the studio or by Claude. Old plans (only `shots`) stay valid.
"""
import json
import time

import numpy as np
from scipy.interpolate import CubicHermiteSpline, PchipInterpolator
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation as Rot

from . import settings
from .clip import direction, yaw_pitch

FORMAT = """{
"shots": [ {
  "start": seconds (first shot must be 0),
  "aim": "me" | "world" | "track",
     me    = follows whoever holds the stick: yaw/pitch are offsets from the front-lens direction, moving with the camera
     world = fixed place in the stabilized panorama: yaw (+right) / pitch (+up) in degrees, as read on the panorama grid
     track = follows a person or thing (give "track": its id, from the list of followed subjects); yaw/pitch are offsets from it
  "yaw": deg, "pitch": deg, "roll": deg (default 0; + turns the picture clockwise),
  "fov": 20-160 (default 80; 55-70 tight, 80-95 normal, 110+ wide), "distance": 0-1 (default 0.8; 0 = plain lens, 0.8-0.95 = Insta360 look),
     tiny planet: aim world, pitch -90, fov 145, distance 1. Tunnel: the same with pitch 90
  "straight": 0-1 (default 0; 0 = Insta360's curved look, 1 = vertical lines stay straight, for buildings, rooms and landscapes; 0.5 = in between),
  "to": optional {"yaw","pitch","roll","fov","distance","straight"} reached at the end of the shot, for a slow pan, tilt or push-in,
  "keys": optional keyframes, a list of {"t": clip seconds inside the shot, and any of the same six values}: the camera starts with the shot's own values and moves from one keyframe to the next,
  "transition": seconds spent swinging in from the previous shot, starting at "start" (default 1.2; 0 = hard cut),
  "goes_on": only where a shot was cut in two: a swing into the first part that is not over yet keeps its pace, and either goes on in this shot (true) or makes way for this shot's own "transition" (false),
  "smooth": 0-3 s, how lazily "me" and "track" follow (default 0.5),
  "fill": optional 0.05-0.95, only with "track": zoom by itself so that the subject fills this part of the picture height,
  "lean": 0-1 (default 0 = level horizon; 1 = the picture banks with the camera, for action),
  "speed": 0.1-20 (default 1; over 2.5 the sound is muted), "skip": true leaves this part out of the video,
  "why": short note
} ],
"aspect": optional "16:9" (default) | "9:16" | "1:1" | "4:5" | "4:3" | "21:9",
"blur": optional 0-1, natural motion blur on fast camera moves (default 0.5),
"look": optional colour, each default 0: {"ev": -2..2 stops, "contrast","saturation","vibrance","warmth","tint","lights","darks": -1..1, "fade","vignette","sharpen": 0..1, "lut": path of a .cube file, "lutMix": 0..1}
}"""
POSE = ("yaw", "pitch", "roll", "fov", "distance", "straight")
DEF = {"aim": "me", "yaw": 0.0, "pitch": 0.0, "roll": 0.0, "fov": 80.0, "distance": 0.8, "straight": 0.0, "transition": 1.2,
       "smooth": 0.5, "lean": 0.0, "speed": 1.0}
LIMITS = {"yaw": (-1440, 1440), "pitch": (-90, 90), "roll": (-360, 360), "fov": (20, 160), "distance": (0, 1), "straight": (0, 1),
          "transition": (0, 10), "smooth": (0, 3), "lean": (0, 1), "speed": (0.1, 20), "fill": (0.05, 0.95)}
LOOK = {"ev": (-2, 2), "contrast": (-1, 1), "saturation": (-1, 1), "vibrance": (-1, 1), "warmth": (-1, 1), "tint": (-1, 1),
        "lights": (-1, 1), "darks": (-1, 1), "fade": (0, 1), "vignette": (0, 1), "sharpen": (0, 1), "lutMix": (0, 1)}
ASPECTS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5), "4:3": (4, 3), "21:9": (64, 27)}
PLANET = {"aim": "world", "pitch": -90.0, "fov": 145.0, "distance": 1.0, "straight": 0.0}


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and np.isfinite(x)


def _range(values, limits, where):
    for k, (a, b) in limits.items():
        if k in values and not (_number(values[k]) and a <= values[k] <= b):
            raise ValueError(f"{where}: {k} must be between {a} and {b}")


def validate(plan, duration, tracks=None):
    """Checks a plan and fills in the defaults. tracks: ids of the tracked subjects, to check those as well."""
    shots = plan.get("shots") if isinstance(plan, dict) else None
    if not shots or not isinstance(shots, list):
        raise ValueError("plan needs a non-empty 'shots' list. Format:\n" + FORMAT)
    bad = set(plan) - {"shots", "aspect", "blur", "look", "version"}
    if bad:
        raise ValueError(f"unknown keys {sorted(bad)} in the plan")
    out = []
    for i, s in enumerate(shots):
        where = f"shot {i}"
        bad = set(s) - set(DEF) - {"start", "to", "why", "keys", "track", "fill", "skip", "goes_on"}
        if bad:
            raise ValueError(f"{where}: unknown keys {sorted(bad)}")
        s = {**DEF, **s}
        if s["aim"] not in ("me", "world", "track"):
            raise ValueError(f"{where}: aim must be 'me', 'world' or 'track'")
        if s["aim"] == "track" and not isinstance(s.get("track"), str):
            raise ValueError(f"{where}: aim 'track' needs 'track', the id of a tracked subject")
        if s["aim"] == "track" and tracks is not None and s["track"] not in tracks:
            raise ValueError(f"{where}: there is no tracked subject '{s['track']}'. There are: {', '.join(tracks) or 'none yet'}")
        if not _number(s.get("start")):
            raise ValueError(f"{where}: start is missing")
        if i == 0 and s["start"] != 0:
            raise ValueError("first shot must start at 0")
        if i and s["start"] <= out[-1]["start"]:
            raise ValueError(f"{where}: starts must increase")
        if s["start"] >= duration:
            raise ValueError(f"{where}: starts after the clip ends ({duration:.1f}s)")
        to, keys = s.get("to") or {}, s.get("keys") or []
        if set(to) - set(POSE):
            raise ValueError(f"{where}: bad key in 'to'")
        _range(s, LIMITS, where)
        _range(to, LIMITS, where)
        for k in keys:
            if not isinstance(k, dict) or set(k) - set(POSE) - {"t"} or not _number(k.get("t")):
                raise ValueError(f"{where}: every entry of 'keys' needs a time 't' and any of {', '.join(POSE)}")
            _range(k, LIMITS, where)
        if keys:
            s["keys"] = sorted(keys, key=lambda k: k["t"])
        if not isinstance(s.get("goes_on", False), bool):
            raise ValueError(f"{where}: goes_on must be true or false")
        for k in ("to", "keys", "skip"):
            if k in s and not s[k]:
                del s[k]
        if i == 0:
            s.pop("goes_on", None)
        out.append(s)
    if all(s.get("skip") for s in out):
        raise ValueError("every shot is skipped, nothing would be left")
    plan = {**plan, "shots": out}
    if plan.setdefault("aspect", "16:9") not in ASPECTS:
        raise ValueError(f"aspect must be one of {', '.join(ASPECTS)}")
    _range(plan, {"blur": (0, 1)}, "plan")
    look = plan.get("look") or {}
    bad = set(look) - set(LOOK) - {"lut"}
    if bad:
        raise ValueError(f"look: unknown keys {sorted(bad)}")
    _range(look, LOOK, "look")
    return plan


def brief(plan):
    """The same plan without the values that are the default anyway, in the order people think of them."""
    order = ["start", "aim", "track", "yaw", "pitch", "roll", "fov", "distance", "straight", "to", "keys", "transition", "goes_on", "smooth", "fill", "lean", "speed", "skip", "why"]
    return {"shots": [{k: s[k] for k in order if k in s and (k in ("start", "aim") or s[k] != DEF.get(k))} for s in plan["shots"]], **{k: v for k, v in plan.items() if k != "shots" and v}}


def ease(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def through(points, t):
    """Values at the seconds `t` on the way through all points [(second, value)]: never beyond them, with a gentle start and a gentle stop."""
    x, y = np.array(points, float).T
    if len(x) < 2:
        return np.full(len(t), y[0])
    slope = PchipInterpolator(x, y)(x, 1)
    slope[[0, -1]] = 0
    return CubicHermiteSpline(x, y, slope)(np.clip(t, x[0], x[-1]))


class Follow:
    """The moving directions a shot can follow, worked out once and shared by all shots of a plan."""

    def __init__(self, clip, tracks=None):
        self.clip, self.kept = clip, {}
        self.tracks = tracks

    def track(self, name):
        if self.tracks is None:
            from . import track
            self.tracks = track.load_all(self.clip)
        return self.tracks.get(name)

    def base(self, shot):
        """-> unwrapped yaw and pitch of what the shot follows, and the subject's height in degrees (None unless tracked)."""
        key = shot["aim"], shot.get("track"), shot["smooth"]
        if key not in self.kept:
            clip, size = self.clip, None
            if shot["aim"] == "me":
                w = clip.cam_track(0, 0, shot["smooth"])
            else:
                t = self.track(shot["track"])
                if t is None:                    # the subject was deleted: the plan still plays
                    w = clip.cam_track(0, 0, 0.5)
                else:
                    w, size = t.path(clip, shot["smooth"])
            y, p = yaw_pitch(w)
            self.kept[key] = np.degrees(np.unwrap(np.radians(y))), p, size
        return self.kept[key]

    def lean(self):
        """How far the camera is banked, per frame (degrees, + = clockwise)."""
        if "lean" not in self.kept:
            side = self.clip.att.apply([1.0, 0, 0])
            self.kept["lean"] = gaussian_filter1d(np.degrees(np.arcsin(np.clip(side[:, 1], -1, 1))), 0.15 * self.clip.fps, mode="nearest")
        return self.kept["lean"]


class Path:
    """Where the virtual camera is on every frame of the clip."""

    def __init__(self, values, own=None):
        self.values = values                                     # (frames, 6), in the order of POSE
        self.own = values if own is None else own                # the same without the swings between shots

    def __getattr__(self, name):
        if name in POSE:
            return self.values[:, POSE.index(name)]
        raise AttributeError(name)

    def at(self, frame):
        """The six values at a frame number, which may fall between two frames."""
        k = min(max(float(frame), 0.0), len(self.values) - 1.0)
        i = int(k)
        return self.values[i] if k == i else self.values[i] * (1 - k + i) + self.values[i + 1] * (k - i)

    def view(self, frame):
        """What `Stage.draw` needs at this frame."""
        return view(*self.at(frame))


def turn(yaw, pitch, roll=0.0):
    """world <- view matrix of a camera pose."""
    return Rot.from_euler("YXZ", [yaw, pitch, -roll], degrees=True).as_matrix()


def view(yaw=0.0, pitch=0.0, roll=0.0, fov=80.0, distance=0.8, straight=0.0):
    return dict(turn=turn(yaw, pitch, roll), fov=float(fov), distance=float(distance), straight=float(straight))


def goes_on(shot):
    """Does the swing into the shot before this one go on in it, as if there were no cut?"""
    return bool(shot.get("goes_on")) and not shot.get("transition", DEF["transition"])


def swing(shots, i, duration):
    """The swing at the beginning of shot i, or the one that still goes on there. -> (first and last shot it goes across, the second it begins, how many seconds it takes)"""
    a = b = i
    while a and goes_on(shots[a]):
        a -= 1
    while b + 1 < len(shots) and goes_on(shots[b + 1]):
        b += 1
    begin, after = shots[a]["start"], shots[b + 1] if b + 1 < len(shots) else None
    long = shots[a].get("transition", DEF["transition"]) if a else 0.0
    if not (after and "goes_on" in after):               # the camera arrives before its shot is over, unless somebody cut in between
        long = min(long, (after["start"] if after else duration) - begin)
    return a, b, begin, long


def solve(clip, plan, tracks=None, follow=None):
    """-> Path. tracks: {id: track.Track}, read from the clip's work folder unless given. follow: a Follow to use again."""
    shots = validate(plan, clip.duration)["shots"]
    follow = follow or Follow(clip, tracks)
    t = np.arange(clip.frames) / clip.fps
    ends = [s["start"] for s in shots[1:]] + [clip.duration]

    def pose(s, end, idx):
        tt, v = t[idx], {}
        if s.get("keys"):                                # those on the other side of a cut count as well: moving the cut does not change the way
            for n in POSE:
                at = [(k["t"], k[n]) for k in s["keys"] + [{"t": end, **(s.get("to") or {})}] if n in k]
                if not at or at[0][0] > s["start"]:
                    at.insert(0, (s["start"], s[n]))
                v[n] = through([p for j, p in enumerate(at) if j == 0 or p[0] > at[j - 1][0] + 1e-6], tt)
        else:
            to, k = s.get("to") or {}, ease((tt - s["start"]) / max(end - s["start"], 1e-6))
            for n in POSE:
                v[n] = s[n] + (to.get(n, s[n]) - s[n]) * k
        if s["aim"] != "world":
            y, p, size = follow.base(s)
            v["yaw"], v["pitch"] = v["yaw"] + y[idx], v["pitch"] + p[idx]
            if s.get("fill") and size is not None:
                v["fov"] = np.clip(size[idx] / s["fill"], 25, 130)
        if s["lean"]:
            v["roll"] = v["roll"] - s["lean"] * follow.lean()[idx]
        v["pitch"] = np.clip(v["pitch"], -90, 90)
        return np.stack([v[n] for n in POSE], 1)

    def joined(*parts):
        """One way after the other, with no full turn in between."""
        parts = [p for p in parts if len(p)]
        for p, q in zip(parts, parts[1:]):
            q[:, 0] += 360 * np.round((p[-1, 0] - q[0, 0]) / 360)
        return np.concatenate(parts)

    out, own = np.zeros((clip.frames, len(POSE))), np.zeros((clip.frames, len(POSE)))
    edge = [clip.frame(s["start"]) for s in shots] + [clip.frames]
    i, last, ahead = 0, -1, out[:0]                      # ahead: where the camera would have gone if there had been no cut in the middle of its swing
    while last + 1 < len(shots):
        i = last + 1
        _, last, begin, d = swing(shots, i, clip.duration)
        a, b = edge[i], edge[last + 1]
        if b <= a:
            continue
        for n in range(i, last + 1):
            if edge[n + 1] > edge[n]:
                own[edge[n]:edge[n + 1]] = pose(shots[n], ends[n], np.arange(edge[n], edge[n + 1]))
        cur = joined(*(own[edge[n]:edge[n + 1]].copy() for n in range(i, last + 1)))
        if i and d > 0 and a:
            n = min(int(round(d * clip.fps)) + 1, b - a if begin + d < ends[last] + 1e-6 else clip.frames - a)
            if a + n > b:
                cur = joined(cur, pose(shots[last], ends[last], np.arange(b, a + n)))
            prev = joined(ahead[:n], pose(shots[i - 1], ends[i - 1], np.arange(a + len(ahead[:n]), a + n)))
            # keep going from where the previous frame ended, the short way round
            prev[:, 0] += 360 * np.round((out[a - 1, 0] - prev[0, 0]) / 360)
            k = ease((t[a:a + n] - begin) / d)[:, None]
            near = 360 * np.round((prev[n - 1, 0] - cur[n - 1, 0]) / 360)
            rush = {w: np.abs(np.diff(prev[:, 0] * (1 - k[:, 0]) + (cur[:n, 0] + near + w) * k[:, 0])).max(initial=0) for w in (0, -360, 360)}
            cur[:, 0] += near + min(rush, key=lambda w: rush[w] * (1.3 if w else 1))      # the other way, if what was followed runs off so fast that it is clearly calmer
            cur[:n] = prev * (1 - k) + cur[:n] * k
        out[a:b], ahead = cur[:b - a], cur[b - a:]
    return Path(out, own)


def pieces(clip, plan, start=0.0, end=None):
    """The parts of the clip that make it into the video: [(first second, last second, speed)]"""
    shots = validate(plan, clip.duration)["shots"]
    end = clip.duration if end is None else min(end, clip.duration)
    out = []
    for s, stop in zip(shots, [s["start"] for s in shots[1:]] + [clip.duration]):
        a, b = max(s["start"], start), min(stop, end)
        if s.get("skip") or b - a < 0.5 / clip.fps:
            continue
        if out and abs(out[-1][1] - a) < 1e-6 and out[-1][2] == s["speed"]:
            out[-1] = (out[-1][0], b, s["speed"])
        else:
            out.append((a, b, s["speed"]))
    if not out:
        raise ValueError("nothing to export: that part of the clip is empty or skipped")
    return out


def length(parts):
    """Seconds of finished video."""
    return sum((b - a) / v for a, b, v in parts)


def moments(clip, plan, most=16):
    """Seconds worth a look: where every shot has arrived, and if there is room, where the moving ones end."""
    shots = [s for s in validate(plan, clip.duration)["shots"]]
    first, last = [], []
    for i, (s, stop) in enumerate(zip(shots, [s["start"] for s in shots[1:]] + [clip.duration])):
        if s.get("skip"):
            continue
        long, (_, _, begin, d) = stop - s["start"], swing(shots, i, clip.duration)
        arrives = max(d - (s["start"] - begin), 0) if goes_on(s) else s["transition"]
        first.append(s["start"] + min(arrives + 0.3, 0.6 * long))
        if (s.get("to") or s.get("keys")) and long > 3:
            last.append(stop - 0.3)
    if len(first) > most:
        first = [first[round(i * (len(first) - 1) / (most - 1))] for i in range(most)]
    return [round(t, 2) for t in sorted(first + last[-(most - len(first)):] * (len(first) < most))]


def doubts(clip, plan, follow=None, heard=None):
    """What may be wrong with a plan, in words, for somebody who wrote it without seeing it move. heard: the transcript."""
    plan = validate(plan, clip.duration)
    shots, follow = plan["shots"], follow or Follow(clip)
    path, out = solve(clip, plan, follow=follow), []
    aim = direction(path.yaw, path.pitch)
    speed = np.degrees(np.arccos(np.clip((aim[1:] * aim[:-1]).sum(1), -1, 1))) * clip.fps       # degrees a second
    words = [(w[0], n[0] if n else x["end"], w[1]) for x in heard or [] for w, n in zip(x.get("words") or [], (x.get("words") or [])[1:] + [None])]
    ends = [s["start"] for s in shots[1:]] + [clip.duration]
    for i, (s, end) in enumerate(zip(shots, ends)):
        start, before = s["start"], shots[i - 1] if i else None
        long, at = end - start, f"at {start:.1f} s"
        if before and bool(before.get("skip")) != bool(s.get("skip")):
            hit = next((w for a, b, w in words if a + 0.06 < start < min(b, a + 0.45) - 0.03), None)
            if hit:
                out.append(f"the cut {at} goes through the word \"{hit}\"")
        if s.get("skip"):
            lost = [w for a, b, w in words if start <= a < end - 0.15]
            if lost:
                out.append(f"{start:.1f}-{end:.1f} s is left out although something is said there: \"{' '.join(lost[:14])}{' ...' if len(lost) > 14 else ''}\"")
            continue
        _, last, begin, d = swing(shots, i, clip.duration)
        turns = min(max(d - (start - begin), 0.0), long)                       # how long this shot swings
        whole = 0.0 if goes_on(s) else min(d, ends[last] - begin)              # the swing that begins here, across cuts too
        if long < 1.5 and len(shots) > 1:
            out.append(f"the shot {at} lasts only {long:.1f} s")
        elif turns > 0.75 * long and not (i + 1 < len(shots) and goes_on(shots[i + 1])):
            out.append(f"the shot {at} is {long:.1f} s long and swings for {turns:.1f} s of that, so the picture never rests")
        a, b, m = clip.frame(start), max(clip.frame(end), 1), clip.frame(start + turns)
        turning = speed[a:clip.frame(start + whole)] if whole and not before.get("skip") else speed[:0]
        top, turned = turning.max(initial=0), turning.sum() / clip.fps
        if top > 125 and turned > 25:
            calm = max(turned / 60, 1.5)
            if calm > whole:
                out.append(f"the swing {at} turns {turned:.0f} degrees in {whole:.1f} s; {calm:.1f} s would be calmer")
            else:
                out.append(f"the swing {at} gets fast, up to {top:.0f} degrees a second, because what it follows turns quickly just then; start it a little earlier or later, or cut")
        keys = s.get("keys") or []
        yaws = [s["yaw"]] * (not keys or keys[0]["t"] > start) + [k["yaw"] for k in keys + [s.get("to") or {}] if "yaw" in k]
        far = next(((x, y) for x, y in zip(yaws, yaws[1:]) if abs(y - x) > 180), None)
        if far:
            near = far[0] + (far[1] - far[0] + 180) % 360 - 180
            out.append(f"the pan {at} goes the long way round, from yaw {far[0]:.0f} to {far[1]:.0f}; for the short way write {near:.0f}")
        elif s["aim"] == "world" and len(speed[m:b - 1]) and np.percentile(speed[m:b - 1], 90) > 40:
            out.append(f"the pan {at} is fast, up to {np.percentile(speed[m:b - 1], 90):.0f} degrees a second")
        if s["aim"] == "track" and (who := follow.track(s["track"])) is not None:
            rows = who.rows[(who.rows[:, 0] >= a) & (who.rows[:, 0] < b)]
            share = float((rows[:, 5] > 0).sum() * np.median(np.diff(who.rows[:, 0])) / max(b - a, 1)) if len(who.rows) > 1 else 0.0
            if share < 0.6:
                out.append(f"{s['track']} is only visible for {min(share, 1):.0%} of the shot {at}")
        low = (path.own[a:b, 1] < -62) & ~((path.own[a:b, 3] > 115) & (path.own[a:b, 4] > 0.9))
        if low.sum() > 0.5 * clip.fps:
            out.append(f"the shot {at} looks straight down, where the hand and the stick are")
    return out


def picture_size(aspect, height=1080):
    """Width and height for an aspect ratio. height: the short side, so 1080 means 1920x1080 as well as 1080x1920."""
    a, b = ASPECTS[aspect]
    w, h = (height * a / b, height) if a >= b else (height, height * b / a)
    return round(w / 4) * 4, round(h / 4) * 4


def starter(clip):
    """What a clip looks like before anybody edited it: the camera holder, if they are known by then."""
    if clip.flat or clip.photo:
        return {"shots": [{"start": 0, "aim": "world", "yaw": 0, "pitch": 0, "fov": 85}]}
    from . import track
    who = track.holder(clip)
    if who and track.load(clip, who):
        return {"shots": [{"start": 0, "aim": "track", "track": who, "yaw": 0, "pitch": 0, "fov": 85, "straight": 0.5, "smooth": 0.8}]}
    return {"shots": [{"start": 0, "aim": "me", "yaw": 0, "pitch": 0, "fov": 85, "straight": 0.5}]}


def path(clip):
    return clip.work / "plan.json"


def save(clip, plan, tracks=None):
    plan = validate(plan, clip.duration, tracks)
    settings.write_json(path(clip), plan, indent=1)
    return plan


def keep(clip, why=""):
    """Puts the saved plan aside before something else than the person at the studio replaces it. The last 40 are kept."""
    try:
        now = load(clip)
    except (OSError, ValueError):
        return
    folder = clip.work / "earlier"
    old = sorted(folder.glob("*.json"))
    if old and json.loads(old[-1].read_text(encoding="utf-8"))["plan"] == now:
        return
    folder.mkdir(parents=True, exist_ok=True)
    settings.write_json(folder / (time.strftime("%Y%m%d-%H%M%S") + ".json"), dict(before=why, plan=now))
    for p in old[:-39]:
        p.unlink(missing_ok=True)


def earlier(clip):
    """Plans that were put aside, newest first: [{id, at (seconds since 1970), before (what replaced it), shots, plan}]"""
    out = []
    for p in sorted((clip.work / "earlier").glob("*.json"), reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append(dict(id=p.stem, at=p.stat().st_mtime, before=d["before"], shots=len(d["plan"]["shots"]), plan=d["plan"]))
        except (OSError, ValueError, KeyError):
            pass
    return out


def load(clip):
    return json.loads(path(clip).read_text(encoding="utf-8"))


def load_or_start(clip):
    try:
        return load(clip)
    except (OSError, ValueError):
        return starter(clip)
