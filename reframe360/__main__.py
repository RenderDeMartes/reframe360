"""The command line. Without arguments it opens the app."""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path


def size(text):
    """1080 or 1920x1080 -> its numbers."""
    out = [int(x) for x in text.lower().rstrip("p").split("x")]
    if len(out) > 2 or not all(200 <= x <= 8192 and x % 2 == 0 for x in out):
        raise ValueError
    return out


def parser():
    p = argparse.ArgumentParser(prog="reframe360", description="360 Reframe: turns 360 footage into flat video. Without a command it opens the app.")
    from . import __version__
    p.add_argument("--version", action="version", version=f"360 Reframe {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="command")

    a = sub.add_parser("app", help="open the app (default)")
    a.add_argument("clip", nargs="?", help="a clip or a folder to open")
    a.add_argument("--port", type=int, default=8360)
    a.add_argument("--browser", action="store_true", help="in the browser, without a window of its own")
    a.add_argument("--no-browser", action="store_true", help="only the server, nothing is opened")

    a = sub.add_parser("auto", help="edit clips by rules, without Claude, and export them")
    a.add_argument("clips", nargs="+")
    a.add_argument("--style", choices=["vlog", "calm", "highlights"], default="vlog")
    a.add_argument("--seconds", type=float, help="length to aim for, with --style highlights")
    a.add_argument("--planet", action="store_true", help="open with a tiny planet")
    a.add_argument("--cut", action="store_true", help="leave out long pauses")
    a.add_argument("--colour", action="store_true", help="balance the colours")
    a.add_argument("--aspect", choices=["16:9", "9:16", "1:1", "4:5", "4:3", "21:9"])
    a.add_argument("--notes", help="hands the clip to Claude, with these wishes (the same as: claude)")
    a.add_argument("--language")
    a.add_argument("--model", help=argparse.SUPPRESS)
    a.add_argument("--plan-only", action="store_true", help="do not export")

    a = sub.add_parser("claude", help="Claude edits clips, with your own Claude plan")
    a.add_argument("clips", nargs="+")
    a.add_argument("--notes", default="", help="what you want, in your own words")
    a.add_argument("--language", help="language spoken in the clip, like es or en")
    a.add_argument("--model")
    a.add_argument("--plan-only", action="store_true", help="do not export")

    a = sub.add_parser("export", help="export a saved plan")
    a.add_argument("clip")
    a.add_argument("--plan", help="another plan file than the saved one")
    a.add_argument("--out")
    a.add_argument("--360", dest="sphere", action="store_true", help="the whole sphere, stitched and level, instead of the edit")
    a.add_argument("--size", type=size, help="1440 (the short side, in the shape of the plan) or 3840x2160 (default: 1080)")
    a.add_argument("--mbps", type=int)
    a.add_argument("--codec", choices=["h264", "hevc"], default="h264")
    a.add_argument("--fps", help="like 30 (default: the same as the clip)")
    a.add_argument("--start", type=float, default=0)
    a.add_argument("--end", type=float)
    a.add_argument("--frames", type=int, help="exact number of pictures")

    a = sub.add_parser("mcp", help="tool server for Claude Code and the Claude app")
    a.add_argument("--no-export", action="store_true")
    return p


class Line:
    """Progress on one line of the terminal."""

    def __init__(self):
        self.text, self.shown = "", None

    def say(self, text):
        self.text = text
        self.report(None)

    def report(self, x):
        now = self.text + ("" if x is None else f" {x:4.0%}")
        if now != self.shown and sys.stderr:
            print(f"\r{now:<60}", end="", file=sys.stderr, flush=True)
            self.shown = now

    def done(self):
        if sys.stderr:
            print("\r" + " " * 60 + "\r", end="", file=sys.stderr, flush=True)


def edit(o):
    from . import plan as P, render
    from .clip import Clip
    by_claude = o.cmd == "claude" or o.notes is not None
    for path in o.clips:
        c, line = Clip(path), Line()
        print(c.name)
        if by_claude:
            from . import claude
            P.keep(c, "Claude")
            answer, _, changed = claude.edit(c, o.notes or "", None, o.language, line.say, lambda x: None, None, o.model)
            line.done()
            print(answer)
            if not changed:
                continue
        else:
            from . import auto, speech
            if o.language and c.audio:
                speech.transcript(c, o.language, line.say, line.report)
            made = auto.edit(c, o.style, o.seconds, o.planet, o.cut, o.aspect, o.colour, line.say, line.report)
            P.keep(c, "Auto edit")
            P.save(c, made)
            line.done()
            print(f"{len(made['shots'])} shots, {P.length(P.pieces(c, made)):.1f} s: {P.path(c)}")
        if not o.plan_only:
            plan = P.load(c)
            shape = plan.get("aspect", "16:9")
            out = render.render(c, plan, render.next_output(c, tag="" if shape == "16:9" else "_" + shape.replace(":", "x")), progress=line.report, note=line.say)
            line.done()
            print("saved", out)


def export(o):
    from . import plan as P, render
    from .clip import Clip
    c, line = Clip(o.clip), Line()
    plan = json.loads(Path(o.plan).read_text(encoding="utf-8")) if o.plan else P.load_or_start(c) if o.sphere else P.load(c)
    w, h = o.size if o.size and len(o.size) == 2 else (None, None)
    if o.size and not w:
        w, h = (2 * o.size[0], o.size[0]) if o.sphere else P.picture_size(plan.get("aspect", "16:9"), o.size[0])
    out = Path(o.out).resolve() if o.out else render.next_output(c, tag="_360" if o.sphere else "")
    render.render(c, plan, out, w, h, o.mbps, o.start, o.end, line.report, o.codec, o.fps, o.frames, "360" if o.sphere else "flat", note=line.say)
    line.done()
    print("saved", out)


def main():
    if sys.stdout is None or sys.stderr is None:         # the app without a terminal: what would be printed goes to a file
        log = open(Path(tempfile.gettempdir()) / "360-reframe.log", "w", encoding="utf-8", buffering=1)
        sys.stdout, sys.stderr = sys.stdout or log, sys.stderr or log
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    words = sys.argv[1:]
    if words and not words[0].startswith("-") and words[0] not in ("app", "auto", "claude", "export", "mcp") and os.path.exists(words[0]):
        words = ["app", *words]                          # a clip dropped on the program
    o = parser().parse_args(words)
    if o.cmd in ("auto", "claude", "export"):
        from . import ff
        try:
            ff.exe("ffmpeg")
            return export(o) if o.cmd == "export" else edit(o)
        except (OSError, ValueError, RuntimeError) as e:
            sys.exit(f"\n{e}")
    if o.cmd == "mcp":
        from . import mcp_server
        return mcp_server.main(not o.no_export)
    from . import app
    get = lambda k, d=None: getattr(o, k, d)
    app.main(get("port", 8360), "none" if get("no_browser") else "browser" if get("browser") else "window", get("clip"))


if __name__ == "__main__":
    main()
