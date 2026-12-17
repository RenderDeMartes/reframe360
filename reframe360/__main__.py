import argparse, json, shutil, sys
from pathlib import Path

def main():
    for s in (sys.stdout, sys.stderr):
        if s and hasattr(s, "reconfigure"): s.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="reframe360", description="Let Claude reframe 360 video into flat video. Run without arguments to open the app.")
    sub = p.add_subparsers(dest="cmd")
    a = sub.add_parser("app", help="open the app (default)"); a.add_argument("--port", type=int, default=8360); a.add_argument("--no-browser", action="store_true")
    a = sub.add_parser("auto", help="Claude plans and exports a clip"); a.add_argument("clips", nargs="+"); a.add_argument("--notes", default=""); a.add_argument("--language"); a.add_argument("--model"); a.add_argument("--plan-only", action="store_true")
    a = sub.add_parser("export", help="export a saved plan"); a.add_argument("clip"); a.add_argument("--plan"); a.add_argument("--out"); a.add_argument("--size", default="1920x1080"); a.add_argument("--mbps", type=int, default=30); a.add_argument("--codec", choices=["h264", "hevc"], default="h264"); a.add_argument("--fps", help="output frame rate, e.g. 30 (default: same as the clip)"); a.add_argument("--start", type=float, default=0); a.add_argument("--end", type=float)
    a = sub.add_parser("mcp", help="MCP server, for Claude Code or Claude Desktop"); a.add_argument("--no-export", action="store_true")
    o = p.parse_args()
    for t in ("ffmpeg", "ffprobe"):
        if not shutil.which(t): sys.exit(f"{t} was not found. Install it with: winget install Gyan.FFmpeg")
    if o.cmd == "mcp":
        from . import mcp_server; return mcp_server.main(not o.no_export)
    if o.cmd == "auto":
        from . import auto
        for c in o.clips:
            if o.plan_only: print(auto.edit(c, o.notes, o.language, o.model)[1])
            else: out, s = auto.edit_and_export(c, o.notes, o.language, o.model); print(s, f"\nsaved {out}", sep="\n")
        return
    if o.cmd == "export":
        from . import plan, render; from .clip import Clip
        c = Clip(o.clip); w, h = map(int, o.size.split("x")); pl = json.loads(Path(o.plan).read_text(encoding="utf-8")) if o.plan else plan.load(c)
        print("saved", render.render(c, pl, Path(o.out).resolve() if o.out else render.next_output(c), w, h, o.mbps, o.start, o.end, lambda x: print(f"\r{x:4.0%}", end="", file=sys.stderr), o.codec, o.fps)); return
    from . import app
    app.main(getattr(o, "port", 8360), not getattr(o, "no_browser", False))

if __name__ == "__main__": main()
