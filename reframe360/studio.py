"""What the app can do. The page, the HTTP API and Claude's tools all end up here.

Every method marked `@action` is available as POST /api/<name> with its arguments as JSON.
"""
import base64
import inspect
import json
import os
import secrets
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path

import numpy as np

from . import calibrate, edit, library, look, plan as P, render, settings, sound, speech, stitch, track
from .clip import ROWS, Clip
from .jobs import Jobs

ACTIONS = {}
FILES = {"plan": "plan.json", "people": "people.json", "transcript": "transcript.json", "join": "join.npz", "sound": "sound.json", "tracks": "tracks", "chat": "chat.json", "preview": "preview.mp4"}


def action(fn):
    ACTIONS[fn.__name__] = fn
    return fn


class Studio:
    def __init__(self, watch=True):
        self.lock, self.clips, self.follows = threading.RLock(), OrderedDict(), {}
        self.listeners, self.here_now, self.asking = [], {}, threading.Lock()
        self.jobs = Jobs(self.tell)
        self.raise_window = self.chooser = None          # the app sets these when it has a window of its own
        self.token = settings.load().get("token") or settings.update(token=secrets.token_urlsafe(24))["token"]
        if watch:
            threading.Thread(target=self._watch, daemon=True, name="watch").start()

    # --- telling the pages that are open ---
    def tell(self, kind, **data):
        for q in list(self.listeners):
            q.append((kind, data))

    def listen(self):
        q = deque(maxlen=2000)
        self.listeners.append(q)
        return q

    def _watch(self):
        """Notices when files of an open clip change, no matter who changed them: this app, Claude, or somebody by hand."""
        seen = {}
        while True:
            time.sleep(0.4)
            with self.lock:
                clips = list(self.clips.values())
            for c in clips:
                now = {}
                for what, name in FILES.items():
                    p = c.work / name
                    try:
                        now[what] = tuple(sorted((x.name, x.stat().st_mtime_ns) for x in p.glob("*.json"))) if what == "tracks" else p.stat().st_mtime_ns
                    except OSError:
                        now[what] = None
                old = seen.get(str(c.path))
                if old is not None and old != now:
                    self.tell("clip", path=str(c.path), what=[k for k in FILES if old[k] != now[k]])
                seen[str(c.path)] = now
            for k in set(seen) - {str(c.path) for c in clips}:
                del seen[k]

    # --- clips ---
    def clip(self, path):
        """Clips stay open for a while, reading their motion data again would take a moment each time."""
        key = str(Path(path).resolve())
        with self.lock:
            if key not in self.clips:
                self.clips[key] = Clip(key)
                while len(self.clips) > 4:
                    old = self.clips.popitem(last=False)[0]
                    self.follows.pop(old, None)
            self.clips.move_to_end(key)
            return self.clips[key]

    def follow(self, clip):
        """The directions shots can follow, kept until something else is tracked."""
        folder = track.folder(clip)
        mark = tuple(sorted((p.name, p.stat().st_mtime_ns) for p in folder.glob("*.json"))) if folder.is_dir() else ()
        with self.lock:
            old = self.follows.get(str(clip.path))
            if old is None or old[0] != mark:
                old = self.follows[str(clip.path)] = mark, P.Follow(clip, track.load_all(clip))
            return old[1]

    def solve(self, path, plan):
        """-> Path of the virtual camera."""
        c = self.clip(path)
        return P.solve(c, plan, follow=self.follow(c))

    def solved_bytes(self, path, plan):
        """For the viewer: the six camera values of every frame, then the same without the swings between shots."""
        r = self.solve(path, plan)
        return np.concatenate([r.values, r.own]).astype("<f4").tobytes()

    def cams_bytes(self, path):
        """For the viewer: camera <- world as ROWS quaternions (x y z w) per frame."""
        c = self.clip(path)
        if c.flat:
            return np.tile(np.array([0, 0, 0, 1], "<f4"), (c.frames, ROWS, 1)).tobytes()
        t = c.mid[:, None] + c.readout * (np.arange(ROWS) / (ROWS - 1) - 0.5)
        return (c.level * c._raw(t.ravel())).inv().as_quat().astype("<f4").tobytes()

    def join_bytes(self, path):
        """For the viewer, in 16 bit numbers: a head of six (moments, frames between them, angles, colour angles, reach * 100, measured?),
        then cut, move and soft in 1/100 degree, tone and hue in 1/2000, haze in 1/20000."""
        c = self.clip(path)
        j = None if c.flat else stitch.ready(c)
        known = j is not None
        j = j or stitch.default_join(c.fix)
        small = lambda x, k: np.clip(np.round(np.asarray(x) * k), -32767, 32767).astype("<i2").tobytes()
        head = np.array([len(j), j.every, stitch.NP, stitch.HUES, stitch.REACH * 100, known], "<i2").tobytes()
        return head + small(j.cut, 100) + small(j.move, 100) + small(j.soft, 100) + small(j.tone, 2000) + small(j.hue, 2000) + small(j.haze, 20000)

    def lens(self, clip):
        """The calibration, in the form the shader wants."""
        if clip.flat:
            return dict(flat=True)
        if clip.fix is None and stitch.ready(clip) is None:
            clip.fix = calibrate.known(clip)
        n = clip.lens(proxy=not clip.photo)
        return dict(flat=False, L0=n.numbers(0), L1=n.numbers(1), M0=n.l[0]["M"].tolist(), M1=n.l[1]["M"].tolist(), px=n.px)

    def photo_bytes(self, path):
        """A 360 photo for the viewer, both lenses side by side."""
        import io
        from PIL import Image
        c = self.clip(path)
        im = Image.fromarray(c._image)
        im.thumbnail((4096, 2048), Image.LANCZOS)
        b = io.BytesIO()
        im.save(b, "JPEG", quality=92, subsampling=0)
        return b.getvalue()

    def sheet_bytes(self, path, plan, times, height=90):
        """Small frames of a plan next to each other, for the timeline."""
        import io
        c = self.clip(path)
        r, (w, h) = self.solve(path, plan), P.picture_size(plan.get("aspect", "16:9"), int(height))
        from PIL import Image
        out = Image.new("RGB", (w * len(times), h))
        for i, t in enumerate(times[:200]):
            f = c.frame(float(t))
            out.paste(look.still(c, f, (w, h), plan.get("look"), r.view(f), full=False), (i * w, 0))
        b = io.BytesIO()
        out.save(b, "JPEG", quality=82)
        return b.getvalue()

    # --- library ---
    @action
    def library(self, folder=None):
        """The 360 clips in a folder and what was made of them. Without a folder: the one used last."""
        s = settings.load()
        folder = (folder or s.get("folder") or "").strip().strip('"')
        if not folder:
            return dict(folder="", clips=[], folders=[], recent=[])
        if not Path(folder).is_dir():
            raise ValueError(f"There is no folder {folder}")
        folder = str(Path(folder).resolve())
        recent = [folder] + [x for x in s.get("recent", []) if x != folder and Path(x).is_dir()]
        if folder != s.get("folder") or recent[:8] != s.get("recent"):
            settings.update(folder=folder, recent=recent[:8])
        return dict(folder=folder, clips=library.listing(folder), folders=library.folders(folder), up=str(Path(folder).parent), recent=recent[:8])

    @action
    def pick(self, what="folder"):
        """Shows the Windows chooser for a folder of clips, or for a colour table (what: 'cube'). -> {folder} or {path}"""
        if not self.asking.acquire(blocking=False):
            return dict(folder="", path="")
        try:
            s = settings.load()
            start = s.get("cubes" if what == "cube" else "folder") or None
            if self.chooser:
                p = self.chooser(what, start)
            else:
                import tkinter
                from tkinter import filedialog
                w = tkinter.Tk()
                w.withdraw()
                w.attributes("-topmost", True)
                try:
                    if what == "cube":
                        p = filedialog.askopenfilename(parent=w, initialdir=start, title="Colour table", filetypes=[("Colour tables", "*.cube")])
                    else:
                        p = filedialog.askdirectory(parent=w, initialdir=start, mustexist=True, title="Folder with your 360 clips")
                finally:
                    w.destroy()
            p = os.path.normpath(p) if p else ""
            if what == "cube" and p:
                settings.update(cubes=str(Path(p).parent))
            return dict(path=p) if what == "cube" else dict(folder=p)
        finally:
            self.asking.release()

    @action
    def thumb(self, path):
        """A small picture of a clip or a finished video. -> {id, seconds, yaw}; the picture is at GET /thumb/<id>.jpg"""
        d = library.thumb(path)
        return dict(id=Path(d.pop("file")).stem, **d)

    @action
    def reveal(self, path):
        """Shows a finished video in the Explorer."""
        p = Path(path)
        if not library.is_made(p) or not p.exists():
            raise ValueError("that is not a finished video")
        import subprocess
        subprocess.Popen(["explorer", "/select,", str(p)])
        return {}

    # --- one clip ---
    @action
    def open(self, path, prepare=True):
        """Everything known about a clip: length, lenses, edit plan, people, tracks, transcript, finished videos. Also starts to
        prepare what is missing (join of the lenses, people, transcript), unless prepare is false."""
        c = self.clip(path)
        if prepare:
            self.prepare(c)
        heard = speech.saved(c)
        peaks = sound.loudness(c) if (c.work / "sound.json").is_file() else None
        return dict(path=str(c.path), name=c.name, when=library.when(c.path.name), seconds=c.duration, fps=c.fps, frames=c.frames, photo=c.photo, flat=c.flat, model=c.model, audio=c.audio,
                    preview=c.photo or c.small() is not None, lens=self.lens(c), joined=c.flat or stitch.ready(c) is not None, plan=P.load_or_start(c), saved=P.path(c).is_file(),
                    tracks=self.tracks(path), people=track.found_people(c), transcript=heard, sound=None if peaks is None else base64.b64encode(peaks.tobytes()).decode(), sound_rate=sound.RATE,
                    chat=self._chat(c), made=[str(x) for x in library.exports(c.path)])

    def prepare(self, clip, listen=None):
        path = str(clip.path)
        listen = settings.load().get("listen", True) if listen is None else listen
        missing = [clip.small() is None and not clip.photo, not clip.flat and stitch.ready(clip) is None, track.found_people(clip) is None, clip.audio and not (clip.work / "sound.json").is_file()]
        self.jobs.drop(lambda j: j.kind == "prepare" and j.path != path)
        if any(missing):
            self.jobs.add("prepare", path, lambda j: self._prepare(j, clip), key="prepare " + path, title="Getting the clip ready", first=True)
        if listen and clip.audio and speech.saved(clip) is None:
            self._listen(clip, "prepare")

    def _listen(self, clip, kind, language=None, again=False):
        """Speech has a lane of its own: it needs the processor, everything else the graphics card."""
        return self.jobs.add(kind, clip.path, lambda j: len(speech.transcript(clip, language or settings.load().get("language"), j.say, j.report, j.stop, again)),
                             lane="listen", key=f"transcript {clip.path}", title="Listening", first=True)

    def _prepare(self, job, clip):
        steps = []
        if clip.small() is None and not clip.photo:
            steps.append((3, "Making a preview video", lambda p: clip.make_small(p)))
        if clip.audio:
            steps.append((0.2, "Reading the sound", lambda p: sound.loudness(clip)))
        if not clip.flat:
            steps.append((3, "Lining up both lenses", lambda p: stitch.estimate(clip, p, job.stop)))
        steps.append((3, "Looking for people", lambda p: track.find_people(clip, p, job.stop)))
        if not clip.photo:
            steps.append((2, "Following the camera holder", lambda p: track.follow_holder(clip, p, job.stop)))
        done, total = 0.0, sum(s[0] for s in steps)
        for weight, text, work in steps:
            job.say(text)
            work(lambda x: job.report((done + weight * x) / total))
            done += weight
            job.report(done / total)

    @action
    def plan(self, path):
        """The edit plan of a clip (see `format` for what it can hold), or a simple start if there is none yet."""
        c = self.clip(path)
        return dict(plan=P.load_or_start(c), saved=P.path(c).is_file(), format=P.FORMAT)

    @action
    def save(self, path, plan, mend=False):
        """Checks an edit plan and saves it. An open studio shows it at once. mend: shots that follow a deleted subject are no reason to refuse it, they look ahead."""
        c = self.clip(path)
        tracks = track.load_all(c)
        return dict(plan=P.save(c, edit.mended(c, P.validate(plan, c.duration), tracks) if mend else plan, tracks))

    @action
    def earlier(self, path):
        """Plans that an auto edit or Claude replaced, newest first. Use one by saving its plan again. -> {plans: [{id, at, before, shots, plan}]}"""
        return dict(plans=P.earlier(self.clip(path)))

    @action
    def frame(self, path, plan, t, pose, where="auto"):
        """Changes a plan so that at second t the picture is `pose`: {yaw, pitch, roll, fov, distance, straight} in the levelled world.
        where: 'all', 'start', 'end', 'key' or 'auto'. -> {plan}, not saved"""
        c = self.clip(path)
        return dict(plan=edit.frame(c, plan, float(t), pose, where, self.follow(c)))

    @action
    def split(self, path, plan, t, pose=None, aim=None, track=None):
        """Starts a new shot at second t, with the same picture or with `pose`. -> {plan}, not saved"""
        c = self.clip(path)
        return dict(plan=edit.split(c, plan, float(t), pose, aim, track, self.follow(c)))

    @action
    def aim(self, path, plan, shot, t, to, track=None):
        """Makes shot number `shot` follow 'me', 'world' or 'track' without changing the picture at second t. -> {plan}, not saved"""
        c = self.clip(path)
        return dict(plan=edit.aim(c, plan, int(shot), float(t), to, track, self.follow(c)))

    @action
    def move(self, path, plan, shot, start):
        """Moves the beginning of a shot. -> {plan}, not saved"""
        return dict(plan=edit.move(self.clip(path), plan, int(shot), float(start)))

    @action
    def skip(self, path, plan, a, b, out=True):
        """Leaves seconds a to b out of the finished video (or, with out false, takes them back in). -> {plan}, not saved"""
        c = self.clip(path)
        return dict(plan=edit.skip(c, plan, float(a), float(b), out, self.follow(c)))

    @action
    def remove(self, path, plan, shot):
        """Removes a shot; the one before goes on. -> {plan}, not saved"""
        return dict(plan=edit.remove(plan, int(shot)))

    @action
    def drop_key(self, path, plan, shot, key):
        """Takes keyframe number `key` out of a shot. -> {plan}, not saved"""
        c = self.clip(path)
        return dict(plan=edit.drop_key(c, plan, int(shot), int(key), self.follow(c)))

    @action
    def move_key(self, path, plan, shot, key, t):
        """Moves keyframe number `key` of a shot to second t, as far as those next to it leave room. -> {plan, t}, not saved"""
        c = self.clip(path)
        plan, t = edit.move_key(c, plan, int(shot), int(key), float(t), self.follow(c))
        return dict(plan=plan, t=t)

    # --- people and things ---
    @action
    def people(self, path, again=False):
        """Everybody in the clip, most important first, with a small picture each. Starts looking if that was not done yet. -> {people} or {job}"""
        c = self.clip(path)
        found = None if again else track.found_people(c)
        if found is not None:
            return dict(people=found)
        return dict(job=self.jobs.add("people", path, lambda j: len(track.find_people(c, j.report, j.stop, again=again)), key=f"people {c.path}", title="Looking for people", first=True).id)

    @action
    def things(self, path):
        """What was recognised, about once a second: {every (seconds), moments: [[second, [[name, sure, yaw, pitch, width, height], ...]], ...]}. Empty until people were looked for."""
        c = self.clip(path)
        if not (c.work / "scan.json").is_file():
            return dict(every=1, moments=[])
        every, moments = track.scan(c)
        return dict(every=every / c.fps, moments=[[round(f / c.fps, 3), [x[:6] for x in found]] for f, found in moments])

    @action
    def follow_subject(self, path, person=None, t=None, yaw=None, pitch=None, size=None, name=None):
        """Follows somebody through the whole clip: a person by id (see `people`), or whatever is at a spot (yaw, pitch) at second t. -> {job}; its result is the id for "track" in a plan"""
        c = self.clip(path)
        if person:
            who = next((p for p in track.found_people(c) or [] if p["id"] == person), None)
            if who is None:
                raise ValueError(f"nobody here has the id '{person}'")
            j = self.jobs.add("track", path, lambda j: track.follow_person(c, person, j.report, j.stop).id, key=f"track {c.path} {person}", title="Following " + who["name"], first=True)
        else:
            if None in (t, yaw, pitch):
                raise ValueError("give either a person, or t, yaw and pitch")
            j = self.jobs.add("track", path, lambda j: track.follow_at(c, float(t), float(yaw), float(pitch), size, name, j.report, j.stop).id, title="Following " + (name or "a subject"), first=True)
        return dict(job=j.id)

    @action
    def tracks(self, path):
        """Followed subjects with their way through the clip: points are [second, yaw, pitch, height], or nulls where they were lost."""
        c = self.clip(path)
        pic = lambda id: base64.b64encode(track.picture(c, id) or b"").decode()
        return [{**t.info(c, points=True), "picture": pic(t.id)} for t in track.load_all(c).values()]

    @action
    def seen(self, path):
        """Kinds of things that appear in the clip and the clearest view of each: {name: {seconds, best_s, yaw, pitch, size}}."""
        c = self.clip(path)
        return track.things_seen(c) if (c.work / "scan.json").is_file() else {}

    @action
    def rename(self, path, id, name):
        """Gives a followed subject another name."""
        track.rename(self.clip(path), id, name)
        return {}

    @action
    def forget(self, path, id, plan=None):
        """Deletes the track of a subject. Shots that use it look ahead from then on. plan: an edit in which they keep their view instead. -> {plan}, not saved"""
        c = self.clip(path)
        if plan:
            plan = edit.without(c, plan, id, self.follow(c))
        track.remove(c, id)
        return dict(plan=plan)

    # --- automatic things ---
    @action
    def transcript(self, path, language=None, again=False):
        """What is said and when. Starts listening if that was not done yet. -> {transcript} or {job}"""
        c = self.clip(path)
        found = None if again else speech.saved(c)
        if found is not None or not c.audio:
            return dict(transcript=found or [])
        j = self._listen(c, "transcript", language, again)
        j.kind = "transcript"                            # asked for: no longer only a preparation that may be dropped
        return dict(job=j.id)

    @action
    def auto(self, path, style="vlog", seconds=None, planet=False, cut=False, aspect=None, colour=False, export=False):
        """Edits a clip without Claude: follows the camera holder while they talk, shows what they look at, looks around when nobody talks.
        style: 'vlog', 'calm' or 'highlights' (then `seconds` is the length to aim for). planet: open with a tiny planet. cut: leave out long pauses.
        aspect: '16:9', '9:16', ... colour: also balance the colours. export: make the video right after. -> {job}"""
        from . import auto
        c = self.clip(path)

        def work(j):
            made = auto.edit(c, style, seconds, planet, cut, aspect, colour, j.say, j.report, j.stop)
            P.keep(c, "Auto edit")
            P.save(c, made)
            if export:
                self.export(path)
            return dict(shots=len(made["shots"]))
        return dict(job=self.jobs.add("auto", path, work, key=f"auto {c.path}", title="Auto edit", first=True).id)

    @action
    def highlights(self, path, most=12):
        """The best moments of a clip, best first: lively, much said, a lot to see. -> {job}; its result is [{start, end, score, why, text}]"""
        from . import auto
        c = self.clip(path)
        return dict(job=self.jobs.add("highlights", path, lambda j: auto.highlights(c, int(most), j.say, j.report, j.stop), key=f"highlights {c.path}", title="Looking for the best moments", first=True).id)

    @action
    def colour(self, path):
        """Colour values that balance this clip, for "look" in a plan. -> {look}"""
        from . import auto
        return dict(look=auto.balance(self.clip(path)))

    def _chat(self, clip):
        try:
            return json.loads((clip.work / "chat.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    @action
    def ask(self, path, text="", language=None, export=False, fresh=False):
        """Lets Claude Code work on a clip with your own Claude plan: a whole edit when text is empty, or whatever text asks for.
        Goes on with the last conversation about the clip unless fresh. export: make the video right after. -> {job}"""
        from . import claude
        c = self.clip(path)

        def work(j):
            old = [] if fresh else self._chat(c)
            session = next((m["session"] for m in reversed(old) if m.get("session")), None)
            chat = old + [dict(who="you", text=text.strip() or "Edit this clip.", at=time.time())]
            settings.write_json(c.work / "chat.json", chat)
            P.keep(c, "Claude")
            answer, session, changed = claude.edit(c, text, session, language or settings.load().get("language"), j.say, j.report, j.stop)
            settings.write_json(c.work / "chat.json", chat + [dict(who="claude", text=answer, session=session, changed=changed, at=time.time())])
            if export and changed:
                self.export(path)
            return dict(answer=answer, changed=changed)
        return dict(job=self.jobs.add("claude", path, work, lane="claude", key=f"claude {c.path}", title="Claude is editing").id)

    @action
    def forget_chat(self, path):
        """Starts a new conversation with Claude about a clip. The edit stays."""
        (self.clip(path).work / "chat.json").unlink(missing_ok=True)
        return {}

    @action
    def claude(self):
        """Is Claude Code installed, does it know this app, and how to connect other Claude programs to it."""
        from . import claude
        return claude.status()

    @action
    def connect(self, on=True):
        """Tells Claude Code on this computer about this app, so that Claude can use it in every new conversation. on: false takes it out again."""
        from . import claude
        claude.connect(on)
        return claude.status()

    # --- results ---
    @action
    def export(self, path, kind="video", height=1080, codec="h264", fps=None, mbps=None, aspect=None, start=0, end=None):
        """Makes a finished file next to the clip, in the folder "reframe360". kind: 'video' (the edit), or '360' (stitched and levelled panorama for
        YouTube and other programs; height 1920, 2880 ...). aspect: another shape than the plan's. -> {job, out}"""
        c = self.clip(path)
        plan = P.load_or_start(c)
        height = int(height)
        if kind == "360":
            height = height if height >= 1440 else 1920
            w, h, tag = height * 2, height, "_360"
        elif kind == "video":
            if aspect:
                plan = P.validate({**plan, "aspect": aspect}, c.duration)
            shape = plan.get("aspect", "16:9")
            (w, h), tag = P.picture_size(shape, height), "" if shape == "16:9" else "_" + shape.replace(":", "x")
        else:
            raise ValueError("kind must be 'video' or '360'")

        def work(j):
            out = render.next_output(c, tag=tag)
            render.render(c, plan, out, w, h, mbps, float(start or 0), end, j.report, codec, fps, kind="flat" if kind == "video" else "360", stop=j.stop, note=j.say)
            return dict(out=str(out))
        return dict(job=self.jobs.add("export", path, work, lane="export", title="360 video" if kind == "360" else "Video").id)

    @action
    def still(self, path, t, pose=None, height=2160, aspect=None):
        """Saves one picture in full quality: the edit at second t, or `pose`. -> {out}"""
        c = self.clip(path)
        plan = P.load_or_start(c)
        shape = aspect or plan.get("aspect", "16:9")
        f = c.frame(float(t))
        view = P.view(**{k: float(v) for k, v in pose.items() if k in P.POSE}) if pose else self.solve(path, plan).view(f)
        im = look.still(c, f, P.picture_size(shape, int(height)), plan.get("look"), view)
        i = 1
        while (out := c.home / f"{c.name}_still{i}.jpg").exists():
            i += 1
        out.parent.mkdir(parents=True, exist_ok=True)
        im.save(out, "JPEG", quality=95, subsampling=0)
        return dict(out=str(out))

    @action
    def captions(self, path):
        """Writes subtitles (.srt) that fit the finished video. -> {out, lines}"""
        c = self.clip(path)
        heard = speech.saved(c)
        if not heard:
            raise ValueError("nothing is said in this clip" if heard == [] else "listen to the clip first")
        lines = sound.captions(heard, P.pieces(c, P.load_or_start(c)))
        videos = [x for x in library.exports(c.path) if x.suffix.lower() == ".mp4" and "_360" not in x.stem]
        out = (videos[-1] if videos else c.home / c.name).with_suffix(".srt")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(sound.srt(lines), encoding="utf-8")
        return dict(out=str(out), lines=len(lines))

    # --- jobs ---
    @action
    def work(self):
        """All jobs, running, waiting and finished."""
        return dict(jobs=self.jobs.list())

    @action
    def stop(self, id):
        """Stops a job."""
        return self.jobs.halt(id).info()

    @action
    def clear(self, ids=None):
        """Forgets finished jobs."""
        self.jobs.forget(None if ids is None else {int(i) for i in ids})
        return {}

    # --- what is on the screen ---
    @action
    def here(self, **state):
        """What the person in the studio is looking at. The page reports it; without arguments this only tells."""
        if state:
            self.here_now = {**state, "at": time.time()}
        return self.here_now

    @action
    def show(self, path, t=None, note=None):
        """Opens a clip in the studio window, at second t."""
        self.clip(path)
        self.tell("show", path=str(Path(path).resolve()), t=t, note=note)
        return dict(windows=len(self.listeners))

    @action
    def front(self):
        """Brings the window of the app to the front. -> {window: is there one?}"""
        return dict(window=bool(self.raise_window and self.raise_window()))

    @action
    def setup(self, **changes):
        """Reads or changes settings: language (of the speech, '' = detect), listen (transcribe every opened clip)."""
        allowed = {"language", "listen"}
        if set(changes) - allowed:
            raise ValueError(f"settings are {', '.join(sorted(allowed))}")
        s = settings.update(**changes) if changes else settings.load()
        return {k: s.get(k, True if k == "listen" else "") for k in sorted(allowed)}

    @action
    def help(self):
        """This list."""
        return {n: dict(what=" ".join(inspect.getdoc(f).split()), arguments={k: "required" if p.default is p.empty and p.kind != p.VAR_KEYWORD else (None if p.kind == p.VAR_KEYWORD else p.default)
                for k, p in list(inspect.signature(f).parameters.items())[1:]}) for n, f in ACTIONS.items()}

    def call(self, name, arguments):
        """Runs an action by name."""
        fn = ACTIONS.get(name)
        if fn is None:
            raise LookupError(f"there is no action '{name}'")
        try:
            inspect.signature(fn).bind(self, **arguments)
        except TypeError as e:
            raise ValueError(f"{name}: {e}") from None
        return fn(self, **arguments)
