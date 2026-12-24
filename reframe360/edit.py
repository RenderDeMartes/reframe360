"""Changes to a plan, as an editor thinks of them. Every function returns a new plan and leaves the old one alone."""
import copy

import numpy as np

from . import plan as P

NEAR = 0.008                 # seconds: less than half a frame, more than what rounding can do


def shot_at(plan, t):
    """Number of the shot playing at second t."""
    return max(i for i, s in enumerate(plan["shots"]) if i == 0 or s["start"] <= t + NEAR)


def end_of(plan, i, duration):
    return plan["shots"][i + 1]["start"] if i + 1 < len(plan["shots"]) else duration


def _near(yaw, to):
    return yaw + 360 * round((to - yaw) / 360)


def _tidy(shot):
    """Short numbers, and nothing written down that is the default anyway."""
    for k, v in list(shot.items()):
        if isinstance(v, float):
            shot[k] = round(v, 3 if k == "start" else 2)
        if k in P.DEF and k not in ("aim", "yaw", "pitch", "fov") and shot[k] == P.DEF[k]:
            del shot[k]
    for part in [shot.get("to") or {}, *(shot.get("keys") or [])]:
        for k, v in part.items():
            part[k] = round(float(v), 3 if k == "t" else 2)
    return shot


def local(clip, shot, t, pose, follow):
    """A pose in the world (dict of yaw, pitch, roll, fov, distance, straight) -> the values this shot needs to show it at second t."""
    s, f = {**P.DEF, **shot}, clip.frame(t)
    out = {k: float(v) for k, v in pose.items() if k in P.POSE and v is not None}
    y, p = (0.0, 0.0) if s["aim"] == "world" else (a[f] for a in follow.base(s)[:2])
    if "yaw" in out:
        out["yaw"] = _near(out["yaw"] - y, s["yaw"] if s["aim"] == "world" else 0)
    if "pitch" in out:
        out["pitch"] = float(np.clip(out["pitch"] - p, -90, 90))
    if "roll" in out:
        out["roll"] = (out["roll"] + s["lean"] * follow.lean()[f] + 180) % 360 - 180
    for k, (a, b) in P.LIMITS.items():
        if k in out:
            out[k] = float(np.clip(out[k], a, b))
    return out


def frame(clip, plan, t, pose, where="auto", follow=None):
    """Makes the shot at second t show `pose` at that moment.

    where: 'start' or 'end' of the shot's slow move, 'key' for a point of a free move, 'all' for a still shot,
    'auto' for whichever fits what the shot does now."""
    follow = follow or P.Follow(clip)
    plan = copy.deepcopy(plan)
    i = shot_at(plan, t)
    s, end = plan["shots"][i], end_of(plan, i, clip.duration)
    new = local(clip, s, t, pose, follow)
    if where == "auto":
        where = "key" if s.get("keys") else ("start" if t - s["start"] <= (end - s["start"]) / 2 else "end") if s.get("to") else "all"
    if "fov" in new and s.get("fill") and abs(new["fov"] - P.solve(clip, plan, follow=follow).own[clip.frame(t), P.POSE.index("fov")]) > 0.5:
        del s["fill"]                                    # zoomed by hand: the automatic zoom would undo it
    if where == "key":
        keys = [k for k in s.get("keys") or [{"t": s["start"], **{n: s.get(n, P.DEF[n]) for n in P.POSE}}] if abs(k["t"] - t) > 0.6 / clip.fps]
        s["keys"] = sorted(keys + [{"t": t, **new}], key=lambda k: k["t"])
        s.pop("to", None)
    elif where == "end":
        s["to"] = {**(s.get("to") or {}), **{k: v for k, v in new.items() if abs(v - s.get(k, P.DEF[k])) > 0.01}}
        if not s["to"]:
            del s["to"]
    else:
        if where == "start" and s.get("to"):             # the end stays where it was
            s["to"] = {**{k: s.get(k, P.DEF[k]) for k in new}, **s["to"]}
        s.update(new)
        if where == "all":
            s.pop("keys", None), s.pop("to", None)
    _tidy(s)
    return plan


def split(clip, plan, t, pose=None, aim=None, track=None, follow=None):
    """A new shot from second t on. pose: what it shows; without one the picture does not change."""
    follow = follow or P.Follow(clip)
    plan = copy.deepcopy(plan)
    i = shot_at(plan, t)
    old, end = plan["shots"][i], end_of(plan, i, clip.duration)
    if t - old["start"] < 2 / clip.fps or end - t < 2 / clip.fps:
        raise ValueError("there is already a cut here")
    new = copy.deepcopy(old)
    new.pop("why", None)
    new["start"] = t
    if aim:
        new["aim"] = aim
        new.pop("track", None), new.pop("fill", None)
        if track:
            new["track"] = track
    now = dict(zip(P.POSE, P.solve(clip, plan, follow=follow).own[clip.frame(t)].tolist()))
    there = local(clip, old, t, now, follow)
    if old.get("keys"):
        old["keys"] = [k for k in old["keys"] if k["t"] < t] + [{"t": t, **there}]
        new["keys"] = [k for k in new["keys"] if k["t"] > t]
    elif old.get("to"):
        old["to"] = {k: there[k] for k in old["to"]}
    if pose or aim:
        new.pop("keys", None), new.pop("to", None)
    new.update(local(clip, new, t, {**now, **(pose or {})}, follow))
    new["transition"] = P.DEF["transition"] if pose else 0.0
    if not new.get("keys"):
        new.pop("keys", None)
    _tidy(old), _tidy(new)
    plan["shots"].insert(i + 1, new)
    return plan


def remove(plan, i):
    """Takes a cut out: the shot before it goes on."""
    plan = copy.deepcopy(plan)
    if len(plan["shots"]) < 2:
        raise ValueError("this is the only shot")
    gone = plan["shots"].pop(i)
    if i == 0:
        plan["shots"][0]["start"] = 0
        plan["shots"][0].pop("transition", None)
        for k in plan["shots"][0].get("keys") or []:
            k["t"] = max(k["t"], gone["start"])
    return plan


def skip(clip, plan, a, b, out=True, follow=None):
    """Leaves seconds a to b out of the video, or takes them back in. The picture around them does not change."""
    for t in (a, b):
        if 3 / clip.fps < t < clip.duration - 3 / clip.fps and all(abs(s["start"] - t) > 3 / clip.fps for s in plan["shots"]):
            plan = split(clip, plan, t, follow=follow)
    plan = copy.deepcopy(plan)
    for i, s in enumerate(plan["shots"]):
        if s["start"] > a - 4 / clip.fps and end_of(plan, i, clip.duration) < b + 4 / clip.fps:
            s.pop("skip", None)
            if out:
                s["skip"] = True
    return plan


def move(clip, plan, i, start):
    """Shot i begins at another second."""
    plan = copy.deepcopy(plan)
    if not 0 < i < len(plan["shots"]):
        raise ValueError("this shot always begins at 0")
    low, high = plan["shots"][i - 1]["start"], end_of(plan, i, clip.duration)
    least = min(4 / clip.fps, (high - low) / 3)
    plan["shots"][i]["start"] = round(float(np.clip(start, low + least, high - least)), 3)
    return plan


def aim(clip, plan, i, t, to, track=None, follow=None):
    """Shot i follows something else from now on, and still shows the same at second t."""
    follow = follow or P.Follow(clip)
    s = plan["shots"][i]
    now = dict(zip(P.POSE, P.solve(clip, plan, follow=follow).own[clip.frame(t)].tolist()))
    plan = copy.deepcopy(plan)
    s = plan["shots"][i]
    s["aim"] = to
    for k in ("track", "fill", "to", "keys"):
        s.pop(k, None)
    if to == "track":
        s["track"] = track
        now.pop("yaw"), now.pop("pitch")                 # look at the subject, that is why it is followed
        s["yaw"], s["pitch"] = 0.0, 0.0
    s.update(local(clip, s, t, now, follow))
    _tidy(s)
    return plan
