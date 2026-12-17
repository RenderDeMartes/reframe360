"""Tools Claude uses to see and edit 360 clips (MCP over stdio)."""
import io, threading
from pathlib import Path
from mcp.server.mcpserver import MCPServer, Image
from . import look, plan as P, render as R, speech
from .clip import Clip
from .guide import GUIDE

_clips, _jobs, _lock = {}, {}, threading.Lock()
def clip(path):
    with _lock:
        k = str(Path(path).resolve())
        if k not in _clips: _clips.clear(); _clips[k] = Clip(k)
        return _clips[k]
def jpg(im):
    b = io.BytesIO(); im.save(b, "JPEG", quality=85); return Image(data=b.getvalue(), format="jpeg")
def times(c, ts, n):
    if not 1 <= len(ts) <= n: raise ValueError(f"give 1 to {n} times")
    return [min(max(0.0, float(t)), c.duration - 1 / c.fps) for t in ts]

def build(allow_render=True):
    s = MCPServer("reframe360", instructions=GUIDE)

    @s.tool()
    def list_clips(folder: str) -> list[str]:
        """List the 360 videos (.insv) and photos (.insp, filmed as a 15 s clip) in a folder."""
        return sorted(str(p) for p in Path(folder).iterdir() if p.suffix.lower() in (".insv", ".insp"))

    @s.tool()
    def clip_info(path: str) -> dict:
        """Length, frame rate and whether an edit plan exists. Also returns the plan format."""
        c = clip(path)
        return {"name": c.name, "seconds": round(c.duration, 2), "fps": round(c.fps, 3), "has_plan": P.path(c).is_file(), "plan_format": P.FORMAT}

    @s.tool()
    def transcript(path: str, language: str | None = None) -> str:
        """What is said, with times in seconds. First call on a clip takes a while. language: e.g. 'es', 'en' (default: detect)."""
        return speech.as_text(speech.transcript(clip(path), language, log=lambda m: None))

    @s.tool()
    def overview(path: str, times_s: list[float]) -> Image:
        """Up to 8 small stabilized panoramas with a yaw/pitch degree grid, in reading order."""
        c = clip(path); return jpg(look.overview(c, times(c, times_s, 8)))

    @s.tool()
    def panorama(path: str, time_s: float) -> Image:
        """One large stabilized panorama with a yaw/pitch degree grid, to locate things precisely."""
        c = clip(path); return jpg(look.panorama(c, times(c, [time_s], 1)[0]))

    @s.tool()
    def view(path: str, time_s: float, yaw: float, pitch: float, fov: float = 80, distance: float = 0.8, aim: str = "world") -> Image:
        """Test one framing: exactly what the exported video would show. aim 'me' = offsets from the front lens."""
        c = clip(path); return jpg(look.view(c, times(c, [time_s], 1)[0], yaw, pitch, fov, distance, aim, 960, 540))

    @s.tool()
    def save_plan(path: str, plan: dict) -> str:
        """Check and save the edit plan for a clip (see clip_info for the format)."""
        c = clip(path); n = len(P.save(c, plan)["shots"]); return f"saved, {n} shots"

    @s.tool()
    def get_plan(path: str) -> dict:
        """Read the saved plan."""
        return P.load(clip(path))

    @s.tool()
    def check_plan(path: str, times_s: list[float]) -> Image:
        """Up to 16 frames of the edit as planned, in reading order."""
        c = clip(path); return jpg(look.sheet(c, P.load(c), times(c, times_s, 16)))

    if allow_render:
        @s.tool()
        def export(path: str) -> str:
            """Export the saved plan as a 1080p MP4 into the 'reframe360' folder next to the clip. Runs in the background; poll export_status."""
            c = clip(path); out = R.next_output(c); plan = P.load(c); job = _jobs[str(c.path)] = {"out": str(out), "state": "running", "done": 0.0}
            def go():
                try: R.render(c, plan, out, progress=lambda x: job.update(done=round(x, 2))); job["state"] = "finished"
                except Exception as e: job["state"] = f"failed: {e}"
            threading.Thread(target=go).start(); return f"exporting to {out}"

        @s.tool()
        def export_status(path: str) -> dict:
            """Progress of the export."""
            return _jobs.get(str(Path(path).resolve()), {"state": "no export started"})
    return s

def main(allow_render=True): build(allow_render).run("stdio")
