"""Edits a clip without Claude. Knows who holds the camera, what is said, where they look, and where there is something to see.

The rules are those of a vlog: stay with the person while they talk, look at what they look at, look around when it is quiet,
change the size of the picture at the end of a sentence and not in the middle of one."""
import numpy as np

from . import attention, plan as P, sound, speech, track

POINTING = {"mira", "miren", "mire", "miralo", "mirala", "miremos", "vean", "ve", "vea", "ven", "fijense", "fijate", "observen", "look", "see", "check", "watch", "behold", "regarde", "regardez", "voila",
            "olha", "olhem", "veja", "vejam", "guarda", "guardate", "schau", "schaut", "guck"}
NAME = {"vlog": "Vlog", "calm": "Calm", "highlights": "Highlights"}


def _turn(a, b):
    """Shortest way from a to b, degrees."""
    return (b - a + 180) % 360 - 180


def _swing(turn):
    """Seconds a calm swing over this many degrees takes."""
    return float(np.clip(1.4 + abs(turn) / 60, 1.8, 3.6))


class Scene:
    """Everything the rules look at, by the second."""

    def __init__(self, clip, say, report, stop):
        self.clip, share = clip, lambda a, b: (lambda x: report(a + (b - a) * x))
        say("Looking for people")
        track.find_people(clip, share(0, 0.25), stop)
        self.who, rows, anchor = track.holder(clip), None, None     # who: the id of the camera holder, if there is one
        if self.who and not clip.photo:
            say("Following the camera holder")
            me = track.follow_holder(clip, share(0.25, 0.45), stop)
            rows, anchor = me.rows, me.anchor()
        elif self.who:
            seen = next(p for p in track.find_people(clip) if p["id"] == self.who)["seeds"]
            rows = np.array([[0, *x[1:5], 1] for x in seen], float)
            anchor = rows[:, 1], rows[:, 2]
        say("Seeing what there is to look at")
        self.a = attention.look(clip, share(0.45, 0.8), stop)
        self.step = self.a["every"] / clip.fps
        self.words = []
        self.text = speech.saved(clip) or []
        if clip.audio and speech.saved(clip) is None:
            say("Listening to what is said")
            self.text = speech.transcript(clip, progress=share(0.8, 0.98), stop=stop)
        for s in self.text:
            w = s.get("words") or [[s["start"], s["text"]]]
            self.words += [(a[0], min(b[0] if b else s["end"], a[0] + 1.2), a[1]) for a, b in zip(w, w[1:] + [None])]
        self.loud = sound.loudness(clip).astype(float) / 255 if clip.audio else np.zeros(1)
        if self.who:
            k = rows[:, 5] > 0
            self.t, self.y, self.p = rows[k, 0] / clip.fps, np.degrees(np.unwrap(np.radians(anchor[0][k]))), anchor[1][k]
            self.w, self.h = rows[k, 3], rows[k, 4]
            self.pace = float(np.median(np.diff(rows[:, 0]))) / clip.fps if len(rows) > 1 else clip.duration
        every, moments = track.scan(clip)
        self.seen = [(f / clip.fps, x) for f, found in moments for x in found]

    def n(self, t):
        return int(np.clip(round(t / self.step), 0, len(self.a["interest"]) - 1))

    def holder(self, a, b=None):
        """Where the camera holder is around these seconds: yaw, pitch, height."""
        k = (self.t >= a - 0.3) & (self.t <= (b or a) + 0.3)
        if not k.any():
            k = np.abs(self.t - a) == np.abs(self.t - a).min()
        return float(np.median(self.y[k])), float(np.median(self.p[k])), float(np.percentile(self.h[k], 70))

    def there(self, a, b):
        """For how much of the time between two seconds the holder is in the picture, 0..1."""
        return min(float(((self.t >= a) & (self.t < b)).sum()) * self.pace / max(b - a, 0.1), 1.0) if self.who else 0.0

    def comings(self, least=3.0):
        """Seconds at which the holder comes into the picture or leaves it for longer."""
        if not self.who:
            return []
        t = np.concatenate([[0.0], self.t, [self.clip.duration]])
        return [float(x) for a, b in zip(t, t[1:]) if b - a > least for x in (a, b) if 0 < x < self.clip.duration]

    def width(self, a, b):
        """How wide the holder is, degrees. Tells better than the height how far away the camera is held."""
        k = (self.t >= a - 0.3) & (self.t <= b + 0.3)
        return float(np.median(self.w[k] if k.any() else self.w))

    def talk(self, gap):
        """Stretches in which somebody speaks; pauses shorter than `gap` belong to them."""
        out = []
        for a, b, _ in self.words:
            if out and a - out[-1][1] < gap:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return [(a, b) for a, b in out if b - a > 0.6]

    def ends(self, a, b):
        """Good moments for a cut between two seconds: ends of sentences, then breaths."""
        s = [x["end"] + 0.05 for x in self.text if a < x["end"] < b]
        gaps = [(y[0] - x[1], (x[1] + y[0]) / 2) for x, y in zip(self.words, self.words[1:]) if a < y[0] < b]
        breaths = [t for g, t in gaps if g > 0.28] or ([max(gaps)[1]] if gaps and max(gaps)[0] > 0.1 else [])
        return sorted({round(x, 2) for x in s + breaths})

    def gap(self, t, first, last):
        """The moment closest to t, between two others, that does not cut a word in two."""
        near = [(a, min(b, a + 0.45)) for a, b, _ in self.words if first - 1.2 < a < last + 0.1]
        for d in np.arange(0, last - first + 0.04, 0.04):
            for x in (t - d, t + d):
                if first <= x <= last and not any(a + 0.05 < x < b - 0.02 for a, b in near):
                    return float(x)
        return t

    def best(self, a, b, near=None, far=(), width=40, last=None):
        """The direction with the most to see between two seconds -> yaw, pitch, how good (0..1).
        near: (yaw, reach). far: directions to avoid. last: where the picture was before; a shorter way is a little better."""
        x = self.a["interest"][self.n(a):self.n(b) + 1].mean(0)
        yaw = (np.arange(len(x)) + 0.5) * 360 / len(x) - 180
        value = x.copy()
        for t, (name, sure, y, p, w, h) in ((t, o[:6]) for t, o in self.seen if a - 0.6 <= t <= b + 0.6):
            if self.who and abs(_turn(y, self.holder(t)[0])) < 14:
                continue
            value += attention.WORTH.get(name, 0.1) * sure * min(h / 25, 1.2) * 0.35 * np.exp(-(_turn(yaw, y) / 14) ** 2) / max((b - a), 1)
        for y in far:
            value *= 1 - np.exp(-(_turn(yaw, y) / width) ** 2)
        if last is not None:
            value *= 0.65 + 0.35 * np.exp(-(_turn(yaw, last) / 110) ** 2)
        if near is not None:
            value = (value + 0.25) * np.exp(-(_turn(yaw, near[0]) / near[1]) ** 2)
        i = int(value.argmax())
        return float(yaw[i]), float(np.clip(self.a["tilt"][self.n((a + b) / 2)][i] * 0.8, -12, 22)), float(value[i])

    def glances(self):
        """Moments the holder looks at something other than the camera while talking: [(start, end, yaw, strength)]"""
        if not self.who:
            return []
        turn, out, i = self.a["turn"].copy(), [], 0
        for k in range(1, len(turn)):                    # a face that vanishes while turning has turned further
            if np.isnan(turn[k]) and abs(turn[k - 1]) > 24:
                turn[k] = np.sign(turn[k - 1]) * 75
        away = np.abs(np.nan_to_num(turn)) > 32
        while i < len(away):
            if not away[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(away) and (away[j + 1] or (j + 2 < len(away) and away[j + 2])) and np.sign(np.nan_to_num(turn[j + 1])) in (0, np.sign(turn[i])):
                j += 1
            a, b = i * self.step, (j + 1) * self.step
            if b - a >= max(0.9, 2 * self.step - 0.01):
                angle = float(np.nanmedian(turn[i:j + 1]))
                said = any(a - 1.5 < t < b + 0.5 and "".join(c for c in w.lower() if c.isalpha()).translate(PLAIN) in POINTING for t, _, w in self.words)
                out.append((a, b, self.holder(a, b)[0] + 180 - 1.15 * angle, min(b - a, 4) / 4 + 0.8 * said))
            i = j + 1
        return out


PLAIN = str.maketrans("áàâãéèêíìóòôõúùüñç", "aaaaeeeiioooouuunc")


def edit(clip, style="vlog", seconds=None, planet=False, cut=False, aspect=None, colour=False, say=lambda x: None, report=lambda x: None, stop=None):
    """-> a new plan for the whole clip. Nothing is saved."""
    if style not in NAME:
        raise ValueError(f"style must be one of {', '.join(NAME)}")
    if clip.photo:
        plan = _photo(clip, say, report, stop)
    else:
        s = Scene(clip, say, report, stop)
        say("Choosing the shots")
        plan = _film(s, style, seconds, planet, cut, aspect or "16:9")
    plan["aspect"] = aspect or "16:9"
    if colour:
        plan["look"] = balance(clip)
    return P.validate(plan, clip.duration)


def reach(fov, shape, distance=0.8):
    """How far a picture of this shape (width / height) reaches to each side, degrees in the world."""
    a = np.arctan(np.tan(np.radians(fov) / 2) * shape)
    return float(np.degrees(a + np.arcsin(distance * np.sin(a))))


def _film(s, style, seconds, planet, cut, aspect):
    calm, end = style == "calm", s.clip.duration
    shape = P.ASPECTS[aspect][0] / P.ASPECTS[aspect][1]
    tall = shape < 1
    quiet_least, change = (4.0, 16.0) if calm else (3.2, 8.0)
    talk = [(max(a - 0.45, 0), min(b + 0.45, end)) for a, b in s.talk(quiet_least)]
    parts, t = [], 0.0                                   # (start, end, somebody talks?)
    for a, b in talk:
        if a - t > quiet_least:
            parts.append((t, a, False))
            t = a
        parts.append((t, b, True))
        t = b
    if end - t > quiet_least or not parts:
        parts.append((t, end, False))
    else:
        parts[-1] = (parts[-1][0], end, parts[-1][2])
    for x in s.comings():                                # the holder can only be shown while they are there
        i = next(i for i, p in enumerate(parts) if x <= p[1])
        a, b, spoken = parts[i]
        x = s.gap(x, max(x - 1.0, a), min(x + 1.0, b))
        if x - a > 2.5 and b - x > 2.5:
            parts[i:i + 1] = [(a, x, spoken), (x, b, spoken)]

    shots, used, turn = [], [], 0                        # turn: which size of the holder comes next
    sizes = [(1.0, 0), (1.12, 0)] if calm else [(1.0, 0), (1.25, 0), (0.92, -1), (1.12, 0), (0.92, 1)]
    glances = [] if calm else _choose([g for g in s.glances() if g[0] > 5], 11.0)

    def me(a, b, size, side=0):
        """The holder in the picture. size: 1 shows most of them, more is closer. side: -1 or 1 leaves room next to them."""
        if not s.who:
            return dict(aim="me", yaw=0.0, pitch=0.0, fov=85.0 + 6 * tall, smooth=1.5, straight=0.5)
        fov = float(np.clip(min(88 * (s.width(a, b) / 40) ** 0.6, 96) / size, 62, 98)) + 5 * tall
        return dict(aim="track", track=s.who, yaw=round(side * fov * (0.1 if tall else 0.28), 1), pitch=0.0, fov=round(fov, 1), smooth=1.5 if calm else 1.0, straight=0.5)

    def clear(a, b, yaw, fov, pan):
        """Turns a view of the surroundings a little, so that the edge of the picture does not cut the holder, or somebody else who is close, in half."""
        k = (s.t >= a) & (s.t <= b) if s.who else np.zeros(1, bool)
        near = [(t, o[2], o[4] / 2) for t, o in s.seen if a <= t <= b and o[0] == "person" and o[4] > 55]
        if not k.any() and not near:
            return yaw
        t, at, half = (s.t[k], s.y[k], s.w[k] / 2) if k.any() else np.array(near).T
        side, moved, best = reach(fov, shape), pan * (P.ease((t - a) / max(b - a, 0.1)) - 0.5), (np.inf, yaw)
        for d in range(0, 56, 4):
            for y in (yaw + d, yaw - d):
                away = np.abs(_turn(y + moved, at))
                bad = np.mean((away > side - half - 3) & (away < side + half + 2))
                best = min(best, (d + 90 * bad, y))
        return best[1]

    def add(start, shot, quick=1.0, **more):
        """Swings take longer the further they go."""
        x = dict(shot, start=float(start), **more)
        look = x["yaw"] + (0 if x["aim"] == "world" else s.holder(start)[0] if s.who else 0)
        if shots:
            x["transition"] = round(_swing(_turn(add.last, look)) * (1.25 if calm else 1.0) * quick, 1)
        add.last = look + (x.get("to") or {}).get("yaw", x["yaw"]) - x["yaw"]
        shots.append(x)

    def look_at(g, b):
        """What the holder looks at, until about when they look back."""
        a = max(g[0] - 0.5, 0)
        back = min(max(g[1] + 0.7, a + 4.2), a + 7.0, b - 1.2)
        y, p, _ = s.best(g[0], back, near=(g[2], 42))
        away = _turn(s.holder(g[0], back)[0], y)
        if abs(away) < 48 and not tall:                  # both fit into one picture
            add(a, dict(me(a, back, 0.9), yaw=round(away / 2, 1)), 0.8, why="Together with what they look at")
        else:
            size = _size(s, g[0], back, y)
            add(a, dict(aim="world", yaw=round(clear(a, back, y, size, 0), 1), pitch=round(p, 1), fov=size, straight=1.0, to={"fov": round(size * 0.92, 1)}), 0.8, why="What they look at")
        used.append(y)
        return back

    for a, b, spoken in parts:
        shown = s.there(a, b) > 0.5
        if not spoken and (cut or b - a < 2.0) and s.words and (shown or cut or not s.who):
            add(a, me(a, b, 1.0), why="Nobody talks", **({"skip": True} if cut and b - a > 1.6 else {}))
            continue
        t = a
        if spoken and shown:
            for g in [g for g in glances if a + 1.0 < g[0] < b - 3.0] + [None]:
                until = b if g is None else g[0] - 0.5
                while until - t > 0.4:                   # change the size at the ends of sentences
                    ends = s.ends(t + change, until - 4.0)
                    size, side = sizes[turn % len(sizes)]
                    x = me(t, ends[0] if ends else until, size, side)
                    if turn % 2 and (ends[0] if ends else until) - t > 6:
                        x["to"] = {"fov": round(x["fov"] * 0.92, 1)}
                    add(t, x, why="Talking")
                    turn += 1
                    if not ends:
                        break
                    t = ends[0]
                if g is not None:
                    t = look_at(g, b)
            continue
        edges = np.linspace(a, b, max(1, round((b - a) / (12.0 if calm else 7.5))) + 1).tolist()
        with_me = 1 if shots else 0                      # surroundings and holder take turns
        for i, (x0, x1) in enumerate(zip(edges, edges[1:])):
            if i % 2 == with_me and (len(edges) > 2 or not shots) and s.there(x0, x1) > 0.5:
                g = next((g for g in glances if x0 + 2.0 < g[0] < x1 - 2.5), None)
                size, side = sizes[turn % len(sizes)]
                turn += 1
                x = me(x0, x1, min(size, 1.0), side)
                add(x0, x, why="On the way", to={"fov": round(x["fov"] * 0.93, 1)})
                if g is not None:
                    look_at(g, x1 + 1.2)
                continue
            last = getattr(add, "last", None) if shots else s.holder(x0)[0] if s.who else None
            y, p, good = s.best(x0, x1, far=[*used[-2:], *([s.holder(x0, x1)[0]] if s.there(x0, x1) > 0 else [])], last=last)
            fov = (94.0 if calm else 88.0) + 5 * tall
            pan = min((x1 - x0) * (2.4 if calm else 3.6), 34) * (1 if last is None or _turn(last, y) > 0 else -1)
            y = clear(x0, x1, y, fov, pan)
            used.append(y)
            add(x0, dict(aim="world", yaw=round(y - pan / 2, 1), pitch=round(p, 1), fov=fov, straight=1.0, to={"yaw": round(y + pan / 2, 1)}), why="Looking around")
    if style == "highlights":
        shots = _only(shots, best_parts(s, seconds or 45), end)
    if planet and end > 12:
        shots = _planet(s, shots, style == "highlights")
    plan = P.validate(dict(shots=_tidy(shots, end, 2.4 if calm else 2.0)), end)
    return _settle(s, plan, 1.25 if calm else 1.0, style == "highlights")


def _choose(glances, apart):
    """The strongest glances, not too close to each other."""
    out = []
    for g in sorted(glances, key=lambda g: -g[3]):
        if all(abs(g[0] - o[0]) > apart for o in out):
            out.append(g)
    return sorted(out)


def _size(s, a, b, yaw):
    """Field of view that shows the thing in this direction with some air around it."""
    near = [(o[1] * o[5], max(o[4], o[5])) for t, o in s.seen if a - 0.5 <= t <= b + 0.5 and abs(_turn(o[2], yaw)) < 16 and o[0] != "person"]
    return round(float(np.clip(max(near)[1] * 2.2, 60, 88)), 1) if near else 82.0


def _planet(s, shots, short):
    """Opens as a tiny planet that turns and then lands in the first shot."""
    first = next((x for x in shots if not x.get("skip")), shots[0])
    at, long = first["start"], 2.0 if short else 2.6
    yaw = s.holder(at)[0] if s.who else 0.0
    opening = dict(P.PLANET, start=at, yaw=round(yaw - 70, 1), to={"yaw": round(yaw - 10, 1)}, transition=0.0, why="Tiny planet to open")
    rest = []
    for x in shots:
        end = next((y["start"] for y in shots if y["start"] > x["start"]), s.clip.duration)
        if x["start"] < at or end <= at + long + 0.5:
            if x["start"] < at:
                rest.append(x)
            continue
        rest.append(dict(x, start=at + long, transition=2.0) if x["start"] <= at + long else x)
    return sorted([*rest, opening], key=lambda x: x["start"])


def _only(shots, keep, end):
    """Leaves everything out but the given stretches."""
    out = []
    cuts = sorted({0.0, *(x["start"] for x in shots), *(t for a, b in keep for t in (a, b))})
    for a in cuts:
        if a >= end:
            continue
        x = next(x for x in reversed(shots) if x["start"] <= a + 1e-6)
        inside = any(p <= a + 1e-6 < q for p, q in keep)
        new = {k: v for k, v in x.items() if k != "skip"}
        if a != x["start"]:
            new["start"] = a
            new["transition"] = 0.0
        if not inside:
            new["skip"] = True
        if out and not inside and out[-1].get("skip"):
            continue
        out.append(new)
    return out


def _tidy(shots, end, least):
    """Rounds, joins what is left out, and lets shots that are too short to see make way."""
    out = []
    for x in sorted(shots, key=lambda x: x["start"]):
        x = dict(x, start=round(float(x["start"]), 2))
        if x["start"] < end - 0.3 and not (out and (x["start"] <= out[-1]["start"] or x.get("skip") and out[-1].get("skip"))):
            out.append(x)
    out[0]["start"] = 0
    i = 0
    while i < len(out):
        stop = out[i + 1]["start"] if i + 1 < len(out) else end
        if out[i].get("skip") or stop - out[i]["start"] >= least:
            i += 1
        elif i and not out[i - 1].get("skip"):           # the shot before goes on
            del out[i]
        elif i + 1 < len(out) and not out[i + 1].get("skip"):
            out[i + 1] = dict(out[i + 1], start=out[i]["start"])
            del out[i]
        else:
            i += 1
    for a, b in zip(out, out[1:]):
        if a.get("skip"):
            b["transition"] = 0.0                        # the video jumps here, there is nothing to swing from
    if all(x.get("skip") for x in out):
        for x in out:
            x.pop("skip")
    return out


def _settle(s, plan, gentle, hard):
    """Looks at how the picture really moves. A swing gets the time it needs; where there is not enough, the shot lasts a little longer,
    or it becomes a cut (hard), or the shot makes way."""
    clip, follow = s.clip, P.Follow(s.clip)
    for _ in range(12):
        shots, gone, touched = [dict(x) for x in plan["shots"]], set(), False
        path = P.solve(clip, plan, follow=follow)
        aim = P.direction(path.yaw, path.pitch)
        step = np.degrees(np.arccos(np.clip((aim[1:] * aim[:-1]).sum(1), -1, 1)))
        stops, wait = [x["start"] for x in shots[1:]] + [clip.duration], 0
        for i in range(1, len(shots)):
            x, before = shots[i], shots[i - 1]
            if i <= wait or not x["transition"] or before.get("skip") or before["pitch"] < -75:
                continue
            long = stops[i] - x["start"]
            a, b = clip.frame(x["start"]), clip.frame(x["start"] + min(x["transition"], long))
            turned = float(step[max(a - 1, 0):b].sum())
            need = float(np.clip(0.8 + turned / 70, 1.4, 3.8)) * gentle
            more = need / 0.6 - long
            if more <= 0.02:
                x["transition"] = round(min(max(x["transition"], need), 0.6 * long), 1)
            elif hard:
                x["transition"] = 0.0
            else:
                after = shots[i + 1] if i + 1 < len(shots) and not shots[i + 1].get("skip") else None
                if after and more < 2.6 and stops[i + 1] - after["start"] - more > 4.4:
                    after["start"] = round(s.gap(after["start"] + more, after["start"] + more, after["start"] + more + 0.5), 2)
                else:
                    gone.add(i)
                wait, touched = i + 1, True
        plan = dict(plan, shots=[x for i, x in enumerate(shots) if i not in gone])
        if not touched:
            break
    return plan


# --- the best parts ---
def best_parts(s, seconds):
    """The liveliest stretches, in order: [(start, end)], together about `seconds` long."""
    chosen, total = [], 0.0
    for p in rate(s):
        if total >= seconds:
            break
        if all(p["end"] <= a or p["start"] >= b for a, b in chosen):
            chosen.append((p["start"], p["end"]))
            total += p["end"] - p["start"]
    out = []
    for a, b in sorted(chosen):                          # neighbours become one
        if out and a - out[-1][1] < 0.6:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def rate(s):
    """Every stretch that could stand alone, best first: [{start, end, score, why, text}]"""
    end, cand = s.clip.duration, []
    if s.text:
        i = 0
        while i < len(s.text):                           # one or more sentences that belong together
            j, a = i, s.text[i]["start"]
            while j + 1 < len(s.text) and s.text[j]["end"] - a < 3.5 and s.text[j + 1]["start"] - s.text[j]["end"] < 1.0:
                j += 1
            b = s.text[j]["end"]
            cand.append((s.gap(max(a - 0.2, 0), max(a - 0.6, 0), a), s.gap(min(b + 0.35, end), max(b - 0.1, a), min(b + 0.8, end)), " ".join(x["text"] for x in s.text[i:j + 1])))
            i = j + 1
    gaps = sound.pauses(s.text, end, 4.0) if s.text else [(0.0, end)]
    for a, b in gaps:
        n = max(1, int((b - a) // 5))
        cand += [(a + k * (b - a) / n, min(a + k * (b - a) / n + 4.5, b), "") for k in range(n)]
    base = float(np.median(s.loud)) if len(s.loud) else 0
    looks, out = s.glances(), []
    for a, b, text in cand:
        if b - a < 1.2:
            continue
        if b - a < 2.3:                                  # one short sentence: a little of what comes after belongs to it
            b = s.gap(min(a + 2.4, end), min(b, end), min(a + 3.0, end))
            a = min(a, max(b - 2.2, 0))
        long = b - a
        cut = s.loud[int(a * sound.RATE):max(int(b * sound.RATE), int(a * sound.RATE) + 1)]
        loud = float(np.clip((np.percentile(cut, 90) - base) / 0.6, 0, 1)) if len(cut) else 0.0
        pace = min(sum(a <= w[0] < b for w in s.words) / long / 3.5, 1.0)
        view = float(s.a["interest"][s.n(a):s.n(b) + 1].max(1).mean())
        moves = float(s.a["change"][s.n(a):s.n(b) + 1].mean())
        seen = min(sum(attention.WORTH.get(o[0], 0.1) * o[1] for t, o in s.seen if a <= t <= b) / long / 2, 1.0)
        points = any(a - 0.5 < g[0] < b and g[3] > 0.7 for g in looks)
        parts = {"lively": 0.34 * loud, "much is said": 0.30 * pace, "a lot to see": 0.16 * view + 0.10 * seen, "movement": 0.14 * moves, "shows something": 0.22 * points}
        if text.strip()[-1:] in ("!", "?"):
            parts["lively"] += 0.12
        out.append(dict(start=round(a, 2), end=round(b, 2), score=round(sum(parts.values()), 3), why=max(parts, key=parts.get), text=text))
    return sorted(out, key=lambda x: -x["score"])


def highlights(clip, most=12, say=lambda x: None, report=lambda x: None, stop=None):
    """The best moments of a clip, best first."""
    if clip.photo:
        return []
    return rate(Scene(clip, say, report, stop))[:most]


# --- photos ---
def _photo(clip, say, report, stop):
    s = Scene(clip, say, report, stop)
    who = s.holder(0)[0] if s.who else None
    a, p1, _ = s.best(0, 1, far=[] if who is None else [who])
    b, p2, _ = s.best(0, 1, far=[a, *([] if who is None else [who])], width=70)
    shots = [dict(start=0, aim="world", yaw=round(a - 90, 1), pitch=-90.0, fov=145.0, distance=1.0, to={"yaw": round(a - 30, 1)}, why="Tiny planet to open"),
             dict(start=3.2, aim="world", yaw=round(a - 16, 1), pitch=round(p1, 1), fov=88.0, straight=0.7, transition=1.8, to={"yaw": round(a + 14, 1), "fov": 78.0}, why="The view"),
             dict(start=8.6, aim="world", yaw=round(b - 10, 1), pitch=round(p2, 1), fov=88.0, straight=0.7, to={"yaw": round(b + 10, 1)}, why="The other side")]
    if who is not None:
        shots[2] = dict(start=9.0, aim="world", yaw=round(who, 1), pitch=round(s.holder(0)[1], 1), fov=round(float(np.clip(s.holder(0)[2] / 0.55, 65, 110)), 1), straight=0.5, to={"fov": round(float(np.clip(s.holder(0)[2] / 0.7, 55, 95)), 1)}, why="And who took it")
    shots[2]["transition"] = round(_swing(_turn(a + 14, shots[2]["yaw"])), 1)
    return dict(shots=shots)


# --- colour ---
def balance(clip):
    """Careful colour values from the clip itself: brightness, contrast, white balance. Dark scenes stay dark."""
    from . import look
    pics = []
    for t in np.linspace(0.04, 0.96, 1 if clip.photo else 9) * clip.duration:
        pics.append(np.asarray(look.band(clip, clip.frame(t), 70, -50, (360, 120)), np.float32).reshape(-1, 3) / 255)
    x = np.concatenate(pics)
    l = x @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    low, mid, high = np.percentile(l, (5, 50, 97))
    night = np.clip((0.2 - mid) / 0.12, 0, 1)             # 1 = a night or museum scene
    want = np.clip(mid, 0.36, 0.56)                       # anything in between is a matter of taste
    out = dict(ev=np.clip(np.log2(want / max(mid, 0.03)) * 1.6, -0.6, 0.8) * (1 - 0.65 * night) * (0.5 if high > 0.93 and mid < want else 1.0),
               lights=-0.18 * np.clip((high - 0.94) / 0.06, 0, 1), darks=0.28 * np.clip((0.1 - low) / 0.1, 0, 1) * (1 - 0.5 * night),
               contrast=0.35 * np.clip((0.62 - (high - low)) / 0.35, 0, 1), vibrance=0.12)
    grey = (x.max(1) - x.min(1) < 0.16) & (l > 0.15) & (l < 0.93)       # only what is nearly grey says something about the light
    if grey.mean() > 0.04:
        r, g, b = (np.median(x[grey], 0) ** 2.2)
        out["warmth"] = np.clip(-np.log(r / b) / 0.64 * 0.35, -0.14, 0.14)
        out["tint"] = np.clip(np.log(g / np.sqrt(r * b)) / 0.28 * 0.25, -0.08, 0.08) * (1 - night)
    return {k: round(float(v), 2) for k, v in out.items() if abs(v) >= 0.02}
