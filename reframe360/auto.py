"""Run Claude Code on one clip, using the user's own Claude sign-in, then export."""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
from .clip import Clip, NOWIN
from . import plan as P, render as R, speech

def me(): return [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "reframe360"]

def claude_exe():
    c = shutil.which("claude") or next((str(p) for p in [Path.home() / ".local/bin/claude.exe"] if p.is_file()), None)
    if not c: raise RuntimeError("Claude Code is not installed. Get it at https://claude.com/claude-code and sign in once.")
    return c

def edit(path, notes="", language=None, model=None, log=print, stop=None):
    """Claude watches the clip and saves a plan."""
    clip = Clip(path); speech.transcript(clip, language, log=log)
    f = P.path(clip); before = f.stat().st_mtime_ns if f.is_file() else 0
    cmd = me(); cfg = {"mcpServers": {"reframe360": {"type": "stdio", "command": cmd[0], "args": cmd[1:] + ["mcp", "--no-export"]}}}
    if not getattr(sys, "frozen", False): cfg["mcpServers"]["reframe360"]["env"] = {"PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
    prompt = (f"Reframe this 360 clip: {clip.path}\nFollow the reframe360 server instructions. Finish when the plan is saved and you have checked it with check_plan. "
              "Then answer with a one-paragraph summary of the edit.")
    if notes.strip(): prompt += f"\n\nNotes from the creator of the video:\n{notes.strip()}"
    from .guide import GUIDE
    with tempfile.TemporaryDirectory() as d:
        c = Path(d) / "mcp.json"; c.write_text(json.dumps(cfg), encoding="utf-8")
        args = [claude_exe(), "-p", "--restricted", "--strict-mcp-config", "--mcp-config", str(c), "--allowedTools", "mcp__reframe360",
                "--append-system-prompt", GUIDE, "--output-format", "stream-json", "--verbose"] + (["--model", model] if model else [])
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=d, env=env, **NOWIN)
        p.stdin.write(prompt.encode("utf-8")); p.stdin.close(); summary = ""; tail = ""
        for raw in p.stdout:
            if stop and stop.is_set(): p.kill(); raise RuntimeError("stopped")
            line = raw.decode("utf-8", "replace"); tail = (tail + line)[-600:]
            try: m = json.loads(line)
            except ValueError: continue
            if m.get("type") == "assistant":
                for b in m["message"].get("content", []):
                    if b.get("type") == "tool_use":
                        a = b.get("input", {}); log("Claude: " + b["name"].replace("mcp__reframe360__", "") + " " + str(a.get("times_s", a.get("time_s", ""))))
            elif m.get("type") == "result":
                summary = m.get("result") or ""
                if m.get("is_error"): raise RuntimeError("Claude stopped: " + summary[:400])
        p.wait()
    if not f.is_file() or f.stat().st_mtime_ns == before: raise RuntimeError("Claude did not save a plan. " + (summary or tail)[-400:])
    return clip, summary

def edit_and_export(path, notes="", language=None, model=None, log=print, progress=None, stop=None):
    clip, summary = edit(path, notes, language, model, log, stop); out = R.next_output(clip); log("exporting")
    R.render(clip, P.load(clip), out, progress=progress); return out, summary
