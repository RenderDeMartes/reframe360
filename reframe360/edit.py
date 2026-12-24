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


def _last(end, fps):
    """Second of the last picture of a shot that goes on until `end`."""
    return (round(end * fps) - 1) / fps


def _near(yaw, to):
    return yaw + 360 * round((to - yaw) / 360)


def _view(shot):
    """The six values of a shot or a keyframe, without its time."""
    return {n: shot[n] for n in P.POSE if n in shot}


def _same(a, b):
    """Do two views look the same? What only one of them says does not count."""
    return all(abs(_near(a[n], b[n]) - b[n] if n == "yaw" else a[n] - b[n]) < (0.006 if n in ("distance", "straight") else 0.06) for n in P.POSE if n in a and n in b)


def _waits(shot, key):
    """Does the shot show this, its first keyframe, from its beginning on? Otherwise it begins with a view of its own and moves there."""
    return key["t"] <= shot["start"] + NEAR or _same({**P.DEF, **shot}, key)


def _tidy(shot):
    """Short numbers, and nothing written down that is the default anyway."""
    for k, v in list(shot.items()):
        if isinstance(v, float):
            shot[k] = round(v, 3 if k in ("start", "transition") else 2)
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


def _steer(yaw, was, before, after, on):
    """A view at `yaw` comes into a camera move, so that the camera takes the short way round to it and on from there.

    was: where the camera looked at that moment. before, after: yaw of the views next to it, or None. on: did the move have a view of its own at that moment?
    A longer way, like a full spin, was made on purpose: it stays, as long as the new view is about where the camera looked anyway.
    -> (yaw, degrees to add to every view after it)"""
    close = abs(_near(yaw, was) - was) < 90
    a, b = was if on or after is None else after, was if on or before is None else before
    yaw = _near(yaw, was if before is None or (close and abs(a - before) > 180) else before)
    return yaw, 0 if after is None or (close and abs(after - b) > 180) else _near(after, yaw) - after


def _shown(clip, shot, t, own, follow):
    """What a shot shows at second t, as one of its keyframes. own: what every frame of the clip shows (Path.own)."""
    s, f = {**P.DEF, **shot}, clip.frame(t)
    y, p = (0.0, 0.0) if s["aim"] == "world" else (float(a[f]) for a in follow.base(s)[:2])
    v = dict(zip(P.POSE, own[f].tolist()))
    v.update(t=t, yaw=v["yaw"] - y, pitch=v["pitch"] - p, roll=v["roll"] + s["lean"] * float(follow.lean()[f]))
    if s.get("fill"):
        del v["fov"]
    return v


def _hold(clip, plan, i, follow, own=None, moving=None):
    """Shot i gets a keyframe at each cut that its camera only passes, on its way from or to a keyframe on the other side.

    Whatever changes inside the shot then leaves the picture at the cut where it is. The camera still does not stop there.
    moving: a keyframe that is about to leave its place."""
    s, end = plan["shots"][i], end_of(plan, i, clip.duration)
    keys, last, new = s.get("keys") or [], _last(end, clip.fps), []
    if not keys:
        return
    late = [k for k in keys if abs(k["t"] - end) < NEAR]  # nobody gets to see the very end, only the last picture before it
    for t, passes in ((s["start"], keys[0]["t"] < s["start"] - NEAR), (last, keys[-1]["t"] > end + NEAR)):
        here = [k for k in keys if abs(k["t"] - t) <= 0.6 / clip.fps] + (late if t == last else [])
        if passes and len(here) == 1 and here[0] is moving:
            new.append({**moving, "t": t})
        elif passes and (not here or here == late):
            own = P.solve(clip, plan, follow=follow).own if own is None else own
            shown = _shown(clip, s, t, own, follow)
            here[0].update(shown) if here else new.append(shown)
    for k in late:
        k["t"] = last
    s["keys"] = sorted(keys + new, key=lambda k: k["t"])


def _set_key(shot, t, view, end, fps):
    """Gives a shot a keyframe at second t, or changes the one it has there."""
    own, to, keys = _view({**P.DEF, **shot}), shot.pop("to", None), shot.get("keys") or []
    if not keys and (to or not _same(own, view)):        # the first one: the camera comes from the view the shot has now, and a slow move keeps its end
        keys = [{"t": shot["start"], **own}] + ([{"t": _last(end, fps), **own, **to}] if to else [])
    waits, new, gap = not keys or _waits(shot, keys[0]), {"t": t, **view}, 0.6 / fps
    way = [k for k in ([] if waits else [{"t": shot["start"], **own}]) + keys if "yaw" in k]
    if way:
        before, here, after = [k for k in way if k["t"] < t - gap], [k for k in way if abs(k["t"] - t) <= gap], [k for k in way if k["t"] > t + gap]
        was = here[0]["yaw"] if here else float(P.through([(k["t"], k["yaw"]) for k in way], [t])[0])
        new["yaw"], turns = _steer(new["yaw"], was, before[-1]["yaw"] if before else None, after[0]["yaw"] if after else None, bool(here))
        for k in after:
            k["yaw"] += turns
    keys = sorted([k for k in keys if abs(k["t"] - t) > gap] + [new], key=lambda k: k["t"])
    if waits and keys[0]["t"] > shot["start"] - NEAR:
        shot.update(_view(keys[0]))
    shot["keys"] = keys


def frame(clip, plan, t, pose, where="auto", follow=None):
    """Makes the shot at second t show `pose` at that moment.

    where: 'start' or 'end' of the shot's slow move, 'key' for a keyframe, 'all' for a still shot,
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
        own = None
        if len(new) < len(P.POSE):                       # a keyframe is a whole view: the rest of it is what the shot shows there now
            own = P.solve(clip, plan, follow=follow).own
            new = {**local(clip, s, t, dict(zip(P.POSE, own[clip.frame(t)].tolist())), follow), **new}
        if s.get("fill"):
            new.pop("fov")
        _hold(clip, plan, i, follow, own)
        _set_key(s, t, new, end, clip.fps)
    elif where == "end":
        if "yaw" in new:
            own = s.get("yaw", P.DEF["yaw"])
            new["yaw"] = _steer(new["yaw"], (s.get("to") or {}).get("yaw", own), own, None, True)[0]
        s["to"] = {k: v for k, v in {**(s.get("to") or {}), **new}.items() if abs(v - s.get(k, P.DEF[k])) > 0.01}
        if not s["to"]:
            del s["to"]
    else:
        if where == "start" and s.get("to"):             # the end stays where it was
            s["to"] = {**{k: s.get(k, P.DEF[k]) for k in new}, **s["to"]}
            if "yaw" in new:
                new["yaw"], turns = _steer(new["yaw"], s.get("yaw", P.DEF["yaw"]), None, s["to"]["yaw"], True)
                s["to"]["yaw"] += turns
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
    first, _, _, long = P.swing(plan["shots"], i, clip.duration)
    if old.get("to"):                                    # said with keyframes, so that both parts can keep the whole way
        own = {} if old.get("keys") else _view({**P.DEF, **old})
        old["keys"] = (old.get("keys") or [{"t": old["start"], **own}]) + [{"t": end, **own, **old.pop("to")}]
    new = copy.deepcopy(old)
    new.pop("why", None)
    new["start"] = t
    if aim:
        new["aim"] = aim
        new.pop("track", None), new.pop("fill", None)
        if track:
            new["track"] = track
    now = dict(zip(P.POSE, P.solve(clip, plan, follow=follow).own[clip.frame(t)].tolist()))
    if old.get("keys"):                                  # both parts keep the whole way, unless nothing moves in one of them
        if new["keys"][-1]["t"] <= t:
            del new["keys"]
        else:                                            # it no longer begins where the first part does
            late = {n: v for n, v in _view({**P.DEF, **old}).items() if next((k["t"] for k in old["keys"] if n in k), 0) > old["start"]}
            new["keys"] = [{"t": old["start"], **late}] * bool(late) + new["keys"]
        if old["keys"][0]["t"] >= t and _same({**P.DEF, **old}, {n: v for k in old["keys"][::-1] for n, v in _view(k).items()}):
            del old["keys"]
    if pose or aim:
        new.pop("keys", None)
    new.update(local(clip, new, t, {**now, **(pose or {})}, follow))
    new["transition"] = P.DEF["transition"] if pose else 0.0
    new.pop("goes_on", None)
    if pose and i + 1 < len(plan["shots"]):              # what comes next does not go on from this new view
        plan["shots"][i + 1].pop("goes_on", None)
    if first:                                            # a cut does not hurry the camera: if it is still swinging, it goes on here, or from there to the new view
        new["goes_on"] = not pose
        if pose:                                         # it was in a hurry already, because its shot is short: just as much as before
            plan["shots"][first]["transition"] = min(long, plan["shots"][first].get("transition", P.DEF["transition"]))
    for s in (old, new, plan["shots"][first]):
        _tidy(s)
    plan["shots"].insert(i + 1, new)
    return plan


def remove(plan, i):
    """Takes a cut out: the shot before it goes on."""
    plan = copy.deepcopy(plan)
    if len(plan["shots"]) < 2:
        raise ValueError("this is the only shot")
    gone = plan["shots"].pop(i)
    after = plan["shots"][i] if i < len(plan["shots"]) else {}
    if i == 0:
        after["start"] = 0
        after.pop("transition", None), after.pop("goes_on", None)
        for k in after.get("keys") or []:
            k["t"] = max(k["t"], gone["start"])
    elif "goes_on" in after:
        if P.goes_on(after) and not P.goes_on(gone):     # the beginning of the swing is gone: the camera swings into what is left
            after.update(transition=gone.get("transition", P.DEF["transition"]), goes_on=False)
        if "goes_on" not in gone:
            del after["goes_on"]
        _tidy(after)
    return plan


def _visible(shot, end):
    """The keyframes of a shot that are not on the other side of a cut."""
    return [k for k in shot.get("keys") or [] if shot["start"] - NEAR < k["t"] < end + NEAR]


def _find_key(plan, i, k):
    keys = plan["shots"][i].get("keys") or []
    if not 0 <= k < len(keys):
        raise ValueError("there is no such keyframe")
    return keys[k]


def drop_key(clip, plan, i, k, follow=None):
    """Takes keyframe number k out of shot i. Without any keyframes the shot stands still."""
    plan = copy.deepcopy(plan)
    s, end, gone = plan["shots"][i], end_of(plan, i, clip.duration), _find_key(plan, i, k)
    had = s["keys"]
    _hold(clip, plan, i, follow or P.Follow(clip))
    s["keys"] = [x for x in s["keys"] if x is not gone]
    left, start, last = _visible(s, end), s["start"], _last(end, clip.fps)
    still = not any(a["t"] < last - NEAR and b["t"] > start + NEAR for a, b in zip(s["keys"], s["keys"][1:]))
    alone = still and not any(x is y for x in left for y in had)       # nobody made the one that is left: it is only what the shot shows at the cut
    if (k == 0 and _waits(s, gone)) or (alone and left):               # nobody sees where the shot itself looks: it now waits for the next one
        s.update(_view(left[0] if left else gone))
    if not left or alone:
        del s["keys"]
    _tidy(s)
    return plan


def move_key(clip, plan, i, k, t, follow=None):
    """Keyframe number k of shot i happens at second t instead, as far as those next to it leave room. -> (plan, that second)"""
    plan = copy.deepcopy(plan)
    s, end, key = plan["shots"][i], end_of(plan, i, clip.duration), _find_key(plan, i, k)
    _hold(clip, plan, i, follow or P.Follow(clip), moving=key)
    was, fps = key["t"], clip.fps                        # always on a whole picture, two away from the next one: so each of them is really shown
    low = max([s["start"], *(np.ceil(x["t"] * fps + 1.99) / fps for x in s["keys"] if x["t"] < was - NEAR)])
    high = min([_last(end, fps), *(np.floor(x["t"] * fps - 1.99) / fps for x in s["keys"] if x["t"] > was + NEAR)])
    if low <= high:
        key["t"] = round(float(np.clip(round(t * fps) / fps, low, high)), 3)
    if k == 0 and was < s["start"] + NEAR:               # the shot still shows it from its beginning on
        s.update(_view(key))
    s["keys"] = sorted([x for x in s["keys"] if x is key or abs(x["t"] - key["t"]) > 0.6 / fps], key=lambda x: x["t"])
    _tidy(s)
    return plan, key["t"]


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


def _inside(clip, plan, i, own, follow):
    """The keyframes of shot i, with what it shows at its first and last moment in place of those on the other side of a cut. None if it stands still."""
    s, had = plan["shots"][i], plan["shots"][i]["keys"]
    _hold(clip, plan, i, follow, own)
    out = _visible(s, end_of(plan, i, clip.duration))
    return out if len(out) > 1 or any(x is y for x in out for y in had) or (out and not _waits(s, out[0])) else []


def aim(clip, plan, i, t, to, track=None, follow=None):
    """Shot i follows something else from now on, and still shows the same at second t. If it moves, its keyframes or both its ends stay the same."""
    follow = follow or P.Follow(clip)
    own = P.solve(clip, plan, follow=follow).own
    now = dict(zip(P.POSE, own[clip.frame(t)].tolist()))
    plan = copy.deepcopy(plan)
    s, end = plan["shots"][i], end_of(plan, i, clip.duration)
    if s.get("keys") and to != "track":
        s["keys"] = _inside(clip, plan, i, own, follow)
    was, move = {**P.DEF, **s}, {k: s.pop(k) for k in ("to", "keys") if s.get(k) and to != "track"}
    waits = bool(move.get("keys")) and _waits(was, move["keys"][0])
    s["aim"] = to
    for k in ("track", "fill", "to", "keys"):
        s.pop(k, None)
    if to == "track":
        s["track"] = track
        now.pop("yaw"), now.pop("pitch")                 # look at the subject, that is why it is followed
        s["yaw"], s["pitch"] = 0.0, 0.0
    if move:                                             # the same directions, said from what it follows now
        s.update(_view(was))
        old, new = ((np.zeros(clip.frames),) * 2 if x["aim"] == "world" else follow.base(x)[:2] for x in (was, {**P.DEF, **s}))
        views = [(s["start"], s), *((k["t"], k) for k in move.get("keys", [])), (end, move.get("to", {}))]
        f = clip.frame(s["start"])
        turns = 360 * round(float(s["yaw"] + old[0][f] - new[0][f]) / 360)
        for at, v in views:
            f = clip.frame(at)
            if "yaw" in v:
                v["yaw"] = float(v["yaw"] + old[0][f] - new[0][f]) - turns
            if "pitch" in v:
                v["pitch"] = float(np.clip(v["pitch"] + old[1][f] - new[1][f], -90, 90))
        s.update(move)
        if waits:
            s.update(_view(s["keys"][0]))
    else:
        s.update(local(clip, s, t, now, follow))
    _tidy(s)
    return plan


def without(clip, plan, id, follow=None):
    """A plan that can do without subject `id`, before its track is deleted: its shots begin with the same view and no longer follow it."""
    for i, s in enumerate(plan["shots"]):
        if s.get("aim") == "track" and s.get("track") == id:
            plan = aim(clip, plan, i, s["start"], "world" if clip.flat else "me", follow=follow)
    return plan


def mended(clip, plan, tracks):
    """The plan without subjects that are gone already. Their shots look ahead from the camera, as the preview shows them (plan.Follow.base)."""
    plan = copy.deepcopy(plan)
    for s in plan["shots"]:
        if s["aim"] == "track" and s.get("track") not in tracks:
            s["aim"] = "world" if clip.flat else "me"
            for k in ("track", "fill", "smooth"):
                s.pop(k, None)
    return plan
