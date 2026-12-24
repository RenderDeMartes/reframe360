"""The tools Claude uses to see, edit and export 360 clips (MCP, over standard input and output).

If the app is open, it does the long work and shows everything as it happens; otherwise this program does it by itself.
"""
import base64
import functools
import io
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio.from_thread
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import Icon, ToolAnnotations
from PIL import Image as Picture, ImageDraw
from pydantic import Field

from . import NAME, __version__, ff, library, look, plan as P, settings, speech, talk, track
from .guide import GUIDE
from .studio import Studio

LOGO = Path(__file__).parent / "web" / "logo.svg"
WAIT = 50                    # seconds a tool waits for long work before it answers "not finished yet"; some programs give up after 60
Shape = Literal["16:9", "9:16", "1:1", "4:5", "4:3", "21:9"]
Clip = Annotated[str, Field(description="Full path of the clip")]
Second = Annotated[float, Field(description="Second of the clip")]
Track = Annotated[str | None, Field(description='Id of a followed subject, for aim "track"')]


class Desk:
    """The app if it is open, or else a studio of our own. Both can do exactly the same."""

    def __init__(self):
        self.own, self.lock, self.found, self.asked = None, threading.Lock(), None, 0.0

    def app(self, fresh=False):
        """The address of the running app, or None."""
        if fresh or time.time() - self.asked > 5:
            self.found, self.asked = talk.find(), time.time()
        return self.found

    def studio(self):
        """Our own studio, for looking things up here."""
        with self.lock:
            if self.own is None:
                self.own = Studio(watch=False)
            return self.own

    def call(self, action, /, **arguments):
        base = self.app()
        return talk.ask(base, action, **arguments) if base else self.studio().call(action, arguments)

    def clip(self, path):
        p = Path(path.strip().strip('"'))
        if not p.is_file():
            raise ValueError(f"There is no file {path}")
        return self.studio().clip(p)

    def job(self, id):
        return next((j for j in self.call("work")["jobs"] if j["id"] == id), None)

    def start_app(self, path):
        """Opens the window of the app and waits until its page is there."""
        from .claude import me, surroundings
        # its own process group, so that it stays open when this conversation ends
        flags = {"creationflags": 0x00000008 | 0x00000200} if ff.NOWIN else {"start_new_session": True}
        subprocess.Popen([*me(window=True), "app", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, **surroundings()}, **flags)
        for _ in range(60):
            time.sleep(0.5)
            if self.app(fresh=True):
                return True
        raise ValueError("The app did not start.")


desk = Desk()


def jpg(im, quality=85):
    b = io.BytesIO()
    im.save(b, "JPEG", quality=quality)
    return Image(data=b.getvalue(), format="jpeg")


def times(c, ts, most):
    if not 1 <= len(ts) <= most:
        raise ValueError(f"give 1 to {most} times")
    return [min(max(0.0, float(t)), c.duration - 1 / c.fps) for t in ts]


def short(x):
    """JSON without the spaces nobody needs."""
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def finish(ctx, id, seconds=WAIT):
    """Waits for a job. -> what came out, in words (and pictures)"""
    end, told = time.time() + seconds, None
    while True:
        j = desk.job(id)
        if j is None:
            raise ValueError("That work is not known any more. If the app was closed, start it again.")
        if j["state"] == "failed":
            raise ValueError(j["error"])
        if j["state"] == "stopped":
            return "It was stopped before it was finished."
        if j["state"] == "done":
            return DONE[j["kind"]](j["path"], j["result"])
        now = round(j["progress"], 2), j["note"]
        if now != told:
            told = now
            try:
                anyio.from_thread.run(ctx.report_progress, now[0], 1.0, now[1] or None)
            except Exception:                            # nobody has to listen
                pass
        if time.time() > end:
            return f"Not finished yet: {j['note'] or j['title']} ({j['progress']:.0%}). Call wait with job {id} to go on waiting."
        time.sleep(0.25)


# --- results in words ---
def people_text(path, found):
    if not found:
        return "Nobody was found in this clip."
    side, cols = 150, min(len(found), 6)
    sheet = Picture.new("RGB", (side * cols, (side + 24) * -(-len(found) // cols)))
    d, lines = ImageDraw.Draw(sheet), []
    for n, p in enumerate(found):
        x, y = n % cols * side, n // cols * (side + 24)
        sheet.paste(Picture.open(io.BytesIO(base64.b64decode(p["picture"]))).resize((side, side)), (x, y))
        look.label(d, (x + 4, y + side), p["id"], 15)
        at = min(p["seeds"], key=lambda s: abs(s[0] - p["best_s"])) if p["seeds"] else None
        lines.append(f"{p['id']} \"{p['name']}\"{' (holds the camera)' if p['holder'] else ''}: seen {p['first_s']}-{p['last_s']} s, {p['share']:.0%} of the clip, about {p['size']:.0f} degrees tall"
                     + (f", clearest at {p['best_s']} s: yaw {at[1]:.0f}, pitch {at[2]:.0f}" if at else ""))
    return [jpg(sheet), "\n".join(lines)]


def track_line(t):
    return f"{t['id']} \"{t['name']}\" ({t['kind']}): followed {t['first_s']}-{t['last_s']} s, visible {t['seen']:.0%} of that time"


def track_text(path, id):
    t = track.load(desk.clip(path), id)
    return f"Followed. Use \"aim\": \"track\", \"track\": \"{id}\" in the plan.\n" + (track_line(t.info(desk.clip(path))) if t else "")


def plan_text(path, _=None):
    c = desk.clip(path)
    plan = P.load(c)
    return f"Saved, {len(plan['shots'])} shots. {tell(c, plan, said=False)}\n{short(P.brief(plan))}"


def best_text(path, found):
    return "\n".join(f"{x['start']:.1f}-{x['end']:.1f} s ({x['score']:.2f}, {x['why']})" + (f": {x['text']}" if x["text"] else "") for x in found) or "Nothing stands out."


DONE = {
    "people": lambda path, _: people_text(path, track.found_people(desk.clip(path)) or []),
    "track": track_text,
    "transcript": lambda path, _: speech.as_text(speech.saved(desk.clip(path)) or []),
    "auto": plan_text,
    "highlights": best_text,
    "export": lambda path, r: f"Finished: {r['out']}",
    "claude": lambda path, r: r["answer"],
    "prepare": lambda path, _: "The clip is ready.",
}


def tell(c, plan, said=True):
    """How long the video gets, and what may be wrong with the plan. said=False: speech was left out on purpose."""
    notes = P.doubts(c, plan, desk.studio().follow(c), speech.saved(c) if said else None)
    return f"The video will be {P.length(P.pieces(c, plan)):.1f} s long." + ("\nWorth a look:\n- " + "\n- ".join(notes) if notes else "")


def build(allow_export=True):
    s = MCPServer("reframe360", title=NAME, version=__version__, instructions=GUIDE, website_url="https://github.com/RenderDeMartes/reframe360",
                  icons=[Icon(src="data:image/svg+xml;base64," + base64.b64encode(LOGO.read_bytes()).decode(), mimeType="image/svg+xml", sizes=["any"])])

    def tool(title, reads=True):
        """Registers a tool. What goes wrong is told to Claude in words."""
        def add(fn):
            @functools.wraps(fn)
            def run(*a, **kw):
                try:
                    return fn(*a, **kw)
                except ToolError:
                    raise
                except Exception as e:
                    raise ToolError(str(e) or type(e).__name__) from e
            s.tool(title=title, structured_output=False, annotations=ToolAnnotations(title=title, read_only_hint=reads, destructive_hint=False, open_world_hint=False))(run)
            return fn
        return add

    # --- finding out ---
    @tool("List clips")
    def list_clips(folder: Annotated[str | None, Field(description="Folder with .insv or .insp files; default: the one the app opened last")] = None) -> str:
        """The 360 clips in a folder, with size, time of filming, and whether they are edited or exported."""
        folder = (folder or settings.load().get("folder") or "").strip().strip('"')
        if not folder or not Path(folder).is_dir():
            raise ValueError(f"There is no folder {folder}" if folder else "Say which folder holds the clips.")
        rows = [f"{Path(c['path']).name}  {(c['when'] or '').replace('T', ' ')}  {c['mb']} MB" + ("  photo" if c["photo"] else "") + ("  edited" if c["plan"] else "") + (f"  {len(c['videos'])} exported" if c["videos"] else "")
                for c in library.listing(folder)]
        more = [f"{f['path']}  ({f['clips']} clips)" for f in library.folders(folder)]
        return "\n".join([f"{folder}: {len(rows)} clips", *rows] + (["Folders inside:", *more] if more else []))

    @tool("About a clip")
    def clip_info(path: Clip) -> str:
        """Length, frame rate, what is known about the clip already, and the format of an edit plan. Start here. Also gets the clip ready in the background (joins the lenses, finds people, transcribes)."""
        c = desk.clip(path)
        desk.call("open", path=str(c.path))
        tracks, found = track.load_all(c), track.found_people(c)
        heard = speech.saved(c)
        return short(dict(name=c.name, kind="360 photo, shown as a 15 s clip" if c.photo else "finished panorama video" if c.flat else "video", seconds=round(c.duration, 2), fps=round(c.fps, 3), filmed=library.when(c.path.name), has_sound=c.audio,
                          has_plan=P.path(c).is_file(), people="not looked for yet" if found is None else [p["id"] + (" (holds the camera)" if p["holder"] else "") for p in found],
                          followed=list(tracks), transcript="ready" if heard is not None else "not made yet" if c.audio else "no sound",
                          exported=[Path(x).name for x in library.exports(c.path) if x.suffix.lower() == ".mp4"])) + "\n\nPlan format:\n" + P.FORMAT

    @tool("Transcript")
    def transcript(path: Clip, ctx: Context, language: Annotated[str | None, Field(description="Like 'es' or 'en'; default: found out by itself")] = None) -> str:
        """What is said, with times in seconds. The first time takes a while."""
        r = desk.call("transcript", path=str(desk.clip(path).path), language=language)
        return finish(ctx, r["job"]) if "job" in r else speech.as_text(r["transcript"])

    @tool("Look all round")
    def overview(path: Clip, times_s: Annotated[list[float], Field(description="1 to 8 seconds of the clip")]) -> Image:
        """Up to 8 small level panoramas with a yaw/pitch grid in degrees, in reading order. The blue mark is where the front lens points."""
        c = desk.clip(path)
        return jpg(look.overview(c, times(c, times_s, 8)))

    @tool("Look closely all round")
    def panorama(path: Clip, time_s: Second) -> Image:
        """One large level panorama with a yaw/pitch grid, to find out where exactly something is. The front lens is marked in blue, followed subjects in pink."""
        c = desk.clip(path)
        t = times(c, [time_s], 1)[0]
        marks = []
        for id, tr in track.load_all(c).items():
            near = min(range(len(tr.rows)), key=lambda i: abs(tr.rows[i, 0] - t * c.fps))
            if tr.rows[near, 5] > 0 and abs(tr.rows[near, 0] - t * c.fps) < c.fps:
                yaw, pitch = tr.anchor()
                marks.append((float(yaw[near]), float(pitch[near]), id))
        return jpg(look.panorama(c, t, marks=marks))

    @tool("Try a view")
    def view(path: Clip, time_s: Second, yaw: float, pitch: float, fov: float = 85, distance: float = 0.8, straight: float = 0.5, roll: float = 0, aim: Literal["world", "me", "track"] = "world",
             track_id: Track = None, aspect: Shape = "16:9") -> Image:
        """Exactly what the video would show with these values of a shot. With aim "me" or "track", yaw and pitch are offsets from what is followed."""
        c = desk.clip(path)
        t = times(c, [time_s], 1)[0]
        if aim == "track":
            if track.load(c, track_id or "") is None:
                raise ValueError(f"There is no followed subject '{track_id}'. There are: {', '.join(track.load_all(c)) or 'none yet'}")
            y, p, _ = desk.studio().follow(c).base(dict(aim="track", track=track_id, smooth=0.5))
            yaw, pitch, aim = yaw + float(y[c.frame(t)]), pitch + float(p[c.frame(t)]), "world"
        w, h = P.picture_size(aspect, 540)
        return jpg(look.view(c, t, yaw, pitch, fov, distance, aim, w, h, straight, roll))

    @tool("Find people")
    def find_people(path: Clip, ctx: Context) -> Any:
        """Everybody in the clip, most important first, with a picture of each, when they are seen, and who holds the camera."""
        r = desk.call("people", path=str(desk.clip(path).path))
        return finish(ctx, r["job"]) if "job" in r else people_text(path, r["people"])

    @tool("Find things")
    def find_things(path: Clip, ctx: Context, name: Annotated[str | None, Field(description="One kind of thing, to get every place where it was seen")] = None) -> str:
        """What else was recognised (cars, boats, animals, screens, food ...), for how long, and where it is seen best."""
        c = desk.clip(path)
        if track.found_people(c) is None:
            r = desk.call("people", path=str(c.path))
            if "job" in r and str(said := finish(ctx, r["job"])).startswith("Not finished"):
                return said
        if name:
            every, moments = track.scan(c)
            rows = [f"{f / c.fps:.1f} s: yaw {x[2]:.0f}, pitch {x[3]:.0f}, {x[4]:.0f} x {x[5]:.0f} degrees" for f, found in moments for x in found if x[0] == name]
            return "\n".join(rows[::max(1, -(-len(rows) // 60))]) or f"No '{name}' was seen. Seen were: {', '.join(track.things_seen(c)) or 'nothing'}"
        return "\n".join(f"{k}: {o['seconds']} s in total, best at {o['best_s']} s: yaw {o['yaw']:.0f}, pitch {o['pitch']:.0f}, {o['size']:.0f} degrees large" for k, o in track.things_seen(c).items() if k != "person") or "Nothing was recognised."

    # --- following ---
    @tool("Follow a person", reads=False)
    def follow_person(path: Clip, person: Annotated[str, Field(description="Id from find_people")], ctx: Context) -> str:
        """Follows somebody through the whole clip, so that shots can stay on them. The result is the track id for the plan."""
        return finish(ctx, desk.call("follow_subject", path=str(desk.clip(path).path), person=person)["job"])

    @tool("Follow something", reads=False)
    def follow_spot(path: Clip, time_s: Second, yaw: float, pitch: float, ctx: Context, size: Annotated[float | None, Field(description="Roughly how large it is, in degrees")] = None, name: str | None = None) -> str:
        """Follows whatever is at this direction at this moment (a person, an animal, a car, a sign), forwards and backwards through the clip. The result is the track id for the plan."""
        return finish(ctx, desk.call("follow_subject", path=str(desk.clip(path).path), t=time_s, yaw=yaw, pitch=pitch, size=size, name=name)["job"])

    @tool("Followed subjects")
    def tracks(path: Clip, id: Annotated[str | None, Field(description="One of them, to get where it is every second")] = None) -> str:
        """Who and what is followed in this clip already, with the ids for the plan."""
        c = desk.clip(path)
        if id:
            t = track.load(c, id)
            if t is None:
                raise ValueError(f"There is no followed subject '{id}'.")
            d = t.info(c, points=True)
            seen, last = [], -9.0
            for p in d["points"]:
                if p[0] - last >= max(1.0, c.duration / 90):
                    seen.append(f"{p[0]:.0f} s: " + ("lost" if p[1] is None else f"yaw {p[1]:.0f}, pitch {p[2]:.0f}, {p[3]:.0f} degrees tall"))
                    last = p[0]
            return track_line(d) + "\n" + "\n".join(seen)
        return "\n".join(track_line(t.info(c)) for t in track.load_all(c).values()) or "Nobody yet. Use follow_person or follow_spot."

    # --- editing ---
    @tool("Best moments")
    def highlights(path: Clip, ctx: Context, most: int = 12) -> str:
        """The stretches worth keeping, best first, with what is said in them."""
        return finish(ctx, desk.call("highlights", path=str(desk.clip(path).path), most=most)["job"])

    @tool("Automatic edit", reads=False)
    def auto_edit(path: Clip, ctx: Context, style: Annotated[Literal["vlog", "calm", "highlights"], Field(description="vlog: stays with the speaker and shows what they look at. calm: fewer, slower moves. highlights: only the best parts")] = "vlog",
                  seconds: Annotated[float | None, Field(description="Length to aim for, with highlights")] = None, open_with_planet: bool = False, cut_pauses: bool = False, aspect: Shape | None = None) -> str:
        """Edits the whole clip by rules, saves the plan and shows it to you. A good start to improve on. The plan before is kept (get_plan with earlier)."""
        return finish(ctx, desk.call("auto", path=str(desk.clip(path).path), style=style, seconds=seconds, planet=open_with_planet, cut=cut_pauses, aspect=aspect)["job"])

    @tool("Read the plan")
    def get_plan(path: Clip, earlier: Annotated[int, Field(description="1 = the plan before the last change by Claude or the automatic edit, 2 = the one before that ...")] = 0) -> str:
        """The saved edit plan of a clip."""
        c = desk.clip(path)
        if earlier:
            old = P.earlier(c)
            if len(old) < earlier:
                raise ValueError(f"There are only {len(old)} earlier plans.")
            return f"Replaced by {old[earlier - 1]['before'] or 'somebody'}. Save it to use it again.\n{short(P.brief(old[earlier - 1]['plan']))}"
        if not P.path(c).is_file():
            return "There is no plan yet. This is what the studio would start with:\n" + short(P.brief(P.load_or_start(c)))
        plan = P.load(c)
        return f"{tell(c, plan)}\n{short(P.brief(plan))}"

    @tool("Save the plan", reads=False)
    def save_plan(path: Clip, plan: Annotated[dict, Field(description="See clip_info for the format")]) -> str:
        """Checks and saves the edit plan of a clip. Says how long the video gets and what may be wrong. The plan before is kept."""
        c = desk.clip(path)
        P.validate(plan, c.duration, track.load_all(c))
        P.keep(c, "Claude")
        plan = P.save(c, plan, track.load_all(c))
        return f"Saved, {len(plan['shots'])} shots. {tell(c, plan)}"

    @tool("Look at the edit")
    def check_plan(path: Clip, times_s: Annotated[list[float] | None, Field(description="1 to 16 seconds of the clip. Without it: where every shot has arrived, and the last ones also at their end")] = None) -> Image:
        """What the saved plan shows at up to 16 moments, in reading order."""
        c = desk.clip(path)
        plan = P.load_or_start(c)
        return jpg(look.sheet(c, plan, times(c, times_s or P.moments(c, plan), 16)))

    @tool("Balance the colours")
    def balance_colours(path: Clip) -> str:
        """Values for "look" in the plan that even out brightness and white balance of this clip. Only use them when asked for."""
        return short(desk.call("colour", path=str(desk.clip(path).path))["look"])

    # --- the studio and results ---
    if allow_export:
        @tool("What is on the screen")
        def studio() -> str:
            """What the person has open in the app right now: which clip, which second, which shot, and what is being worked on."""
            if not desk.app(fresh=True):
                return "The app is not open. show_in_studio opens it."
            now, jobs = desk.call("here"), [j for j in desk.call("work")["jobs"] if j["state"] in ("queued", "working")]
            old = now.pop("at", None)
            return short(dict(screen=now or "the list of clips", seconds_ago=None if old is None else round(time.time() - old), working_on=[f"job {j['id']}: {j['title']} ({Path(j['path']).name}), {j['progress']:.0%}" for j in jobs]))

        @tool("Show in the studio", reads=False)
        def show_in_studio(path: Clip, time_s: Second = 0, note: Annotated[str | None, Field(description="A few words shown to the person")] = None) -> str:
            """Opens a clip in the app at this second, so that the person can see it. Starts the app if it is not open."""
            c = desk.clip(path)
            started = not desk.app(fresh=True) and desk.start_app(c.path)
            for _ in range(40):
                if desk.call("show", path=str(c.path), t=time_s, note=note)["windows"]:
                    break
                time.sleep(0.5)
            else:
                return "The app is running, but no window of it is open."
            if not started:
                desk.call("front")
            for _ in range(40):                          # until the page has opened it
                if desk.call("here").get("path") == str(c.path):
                    break
                time.sleep(0.25)
            return "The app was started and shows it." if started else "It is on the screen."

        @tool("Export", reads=False)
        def export(path: Clip, ctx: Context, kind: Annotated[Literal["video", "360"], Field(description="video: the edit. 360: the whole sphere, stitched and level, for YouTube 360 and other programs")] = "video",
                   height: Annotated[int, Field(description="Short side: 720, 1080, 1440 or 2160. For 360: 1920 or 2880")] = 1080, aspect: Annotated[Shape | None, Field(description="Another shape than the plan's")] = None,
                   codec: Literal["h264", "hevc"] = "h264", fps: Annotated[str | None, Field(description="Like '30'; default: the clip's own")] = None,
                   start: Annotated[float, Field(description="Only from this second of the clip")] = 0, end: Annotated[float | None, Field(description="Only up to this second")] = None) -> str:
            """Makes the finished file, in the folder "reframe360" next to the clip. Never overwrites anything."""
            return finish(ctx, desk.call("export", path=str(desk.clip(path).path), kind=kind, height=height, aspect=aspect, codec=codec, fps=fps, start=start, end=end)["job"])

        @tool("Save a picture", reads=False)
        def save_picture(path: Clip, time_s: Second, height: int = 2160, aspect: Shape | None = None) -> str:
            """Saves the edit at this moment as a picture in full quality, for a thumbnail for example."""
            return desk.call("still", path=str(desk.clip(path).path), t=time_s, height=height, aspect=aspect)["out"]

        @tool("Write subtitles", reads=False)
        def write_subtitles(path: Clip) -> str:
            """Writes an .srt file that fits the finished video, next to it. The clip needs a transcript."""
            r = desk.call("captions", path=str(desk.clip(path).path))
            return f"{r['lines']} lines: {r['out']}"

    @tool("Go on waiting")
    def wait(job: int, ctx: Context) -> Any:
        """Waits for work that was not finished, and gives its result."""
        return finish(ctx, job)

    return s


def main(allow_export=True):
    build(allow_export).run("stdio")
