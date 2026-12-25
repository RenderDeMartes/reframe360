"""Lets Claude Code, signed in with the user's own account, look at a clip and edit it."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import NAME, ff, plan as P, settings, speech

HOME = Path(tempfile.gettempdir()) / "reframe360-claude"        # always the same folder, so that conversations can go on
STEPS = {"clip_info": "Reading about the clip", "transcript": "Reading what is said", "overview": "Looking around{at}", "panorama": "Looking closely around{at}", "view": "Trying a view{at}",
         "find_people": "Looking for people", "find_things": "Looking for things", "follow_person": "Following a person", "follow_spot": "Following something{at}", "tracks": "Checking who is followed",
         "highlights": "Looking for the best moments", "auto_edit": "Making a first version", "get_plan": "Reading the edit", "save_plan": "Saving the edit", "check_plan": "Checking the edit{at}",
         "balance_colours": "Balancing the colours", "wait": "Waiting for that"}


SIGNED_OUT = "Claude Code is signed out on this computer. Open a terminal, run \"claude auth login\" and sign in. Then ask again."
ANSWER = ("When you are done, answer in two short sentences at most, addressed to the creator, in the language they wrote in (or else the one spoken in the clip): what the edit does now, "
          "and only if it matters, what you were unsure about. No tool names, no plan values.")


def me(window=False):
    """The command that starts this program: for tools and terminals, or (window) for the app."""
    here = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return [str(here.with_name(f"{NAME}.exe" if window else "reframe360.exe"))]
    if window and here.with_name("pythonw.exe").is_file():
        here = here.with_name("pythonw.exe")
    return [str(here), "-m", "reframe360"]


def surroundings():
    """What a new process needs to find this program and its files again."""
    d = {k: v for k, v in os.environ.items() if k.startswith("REFRAME360_")}
    return d if getattr(sys, "frozen", False) else {**d, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}


def exe():
    found = shutil.which("claude") or next((str(p) for p in [Path.home() / ".local/bin/claude.exe"] if p.is_file()), None)
    if not found:
        raise RuntimeError("Claude Code is not installed. Get it at https://claude.com/claude-code and sign in once.")
    return found


def server(*more):
    """This program as a tool server, the way Claude's settings want it."""
    cmd = me()
    return {"type": "stdio", "command": cmd[0], "args": cmd[1:] + ["mcp", *more], **({"env": env} if (env := surroundings()) else {})}


def clean():
    """The environment for Claude Code, without what another Claude that started this program left in it."""
    return {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") or k == "CLAUDE_CONFIG_DIR"}


def connected():
    """Does Claude Code know this program, at the place where it is now?"""
    s = server()
    try:
        known = json.loads((Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home()) / ".claude.json").read_text(encoding="utf-8"))["mcpServers"]["reframe360"]
        return [known["command"], *known.get("args", [])] == [s["command"], *s["args"]]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def connect(on=True):
    """Tells Claude Code about this program, for every new conversation, or takes it out again."""
    env = {**clean(), "CLAUDE_CODE_SIMPLE": "1"}         # keeps away from the sign-in: so short a command can renew it and end before that is saved, which signs the user out
    def run(*args):
        return subprocess.run([exe(), "mcp", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=HOME, env=env, timeout=60, **ff.NOWIN)
    HOME.mkdir(exist_ok=True)
    s = server()
    run("remove", "--scope", "user", "reframe360")       # it may have been somewhere else before
    if on:
        r = run("add", "--scope", "user", "reframe360", *(x for k, v in s.get("env", {}).items() for x in ("-e", f"{k}={v}")), "--", s["command"], *s["args"])
        if r.returncode:
            raise RuntimeError("Claude Code did not accept it: " + r.stdout.decode("utf-8", "replace").strip()[-300:])


def status():
    """Is Claude Code here, does it know this program, and what to paste where to connect Claude by hand: [(title, note, text)]"""
    try:
        exe()
        installed = True
    except RuntimeError:
        installed = False
    s = server()
    quoted = " ".join(f'"{x}"' if " " in x or "\\" in x else x for x in [s["command"], *s["args"]])
    env = "".join(f' -e {k}="{v}"' for k, v in s.get("env", {}).items())
    desk = {k: v for k, v in s.items() if k != "type"}
    port = (settings.load().get("running") or {}).get("port", 8360)
    return dict(installed=installed, connected=installed and connected(), connect=[
        ("Claude Code", "Run this once in a terminal.", f"claude mcp add --scope user reframe360{env} -- {quoted}"),
        ("Claude app on this computer", "Settings, Developer, Edit config. Add this, then restart Claude.", json.dumps({"mcpServers": {"reframe360": desk}}, indent=2)),
        ("Your own programs", f"Everything the app does is also an HTTP API. The key is \"token\" in {settings.FILE}", f"curl -H \"Authorization: Bearer KEY\" http://127.0.0.1:{port}/api")])


def _step(name, a):
    text = STEPS.get(name, name.replace("_", " ").capitalize())
    t = a.get("times_s", a.get("time_s"))
    t = t[0] if isinstance(t, list) and t else t
    return text.format(at=f" at {int(t) // 60}:{int(t) % 60:02d}" if isinstance(t, (int, float)) else "")


def edit(clip, text="", session=None, language=None, say=print, report=lambda x: None, stop=None, model=None):
    """Claude works on a clip and saves the edit. session: goes on with that conversation. -> (what Claude said, session, was the edit changed?)"""
    if clip.audio and speech.saved(clip) is None:
        say("Listening to what is said")
        speech.transcript(clip, language, progress=report, stop=stop)
    file = P.path(clip)
    before = file.stat().st_mtime_ns if file.is_file() else 0
    if session:
        prompt = text + "\n\n(" + ANSWER + ")"
    else:
        prompt = f"The 360 clip: {clip.path}\nFollow the reframe360 server instructions. "
        if text.strip():
            prompt += "Finish when the plan is saved and you have checked it with check_plan. What the creator of the video wants:\n\n" + text.strip()
        else:
            prompt += "Edit the whole clip. Finish when the plan is saved and you have checked it with check_plan."
        prompt += "\n\n" + ANSWER
    from .guide import GUIDE
    HOME.mkdir(exist_ok=True)
    config = HOME / f"tools-{os.getpid()}.json"
    config.write_text(json.dumps({"mcpServers": {"reframe360": server("--no-export")}}), encoding="utf-8")
    args = [exe(), "-p", "--restricted", "--strict-mcp-config", "--mcp-config", str(config), "--allowedTools", "mcp__reframe360", "--append-system-prompt", GUIDE,
            "--output-format", "stream-json", "--verbose", *(["--resume", session] if session else []), *(["--model", model] if model else [])]
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=HOME, env=clean(), **ff.NOWIN)
    answer, tail, steps = "", "", 0
    try:
        say("Claude is starting")
        p.stdin.write(prompt.encode("utf-8"))
        p.stdin.close()
        for raw in p.stdout:
            report(steps / (steps + 12))
            line = raw.decode("utf-8", "replace")
            tail = (tail + line)[-800:]
            try:
                m = json.loads(line)
            except ValueError:
                continue
            session = m.get("session_id") or session
            if m.get("type") == "assistant":
                for b in m["message"].get("content", []):
                    if b.get("type") == "tool_use" and b["name"].startswith("mcp__reframe360__"):
                        steps += 1
                        say(_step(b["name"].removeprefix("mcp__reframe360__"), b.get("input") or {}))
            elif m.get("type") == "result":
                answer = m.get("result") or ""
                if m.get("is_error"):
                    raise RuntimeError(_why(answer))
        p.wait()
    finally:
        if p.poll() is None:
            _end(p)
    changed = file.is_file() and file.stat().st_mtime_ns != before
    if not answer and not changed:
        raise RuntimeError("Claude did not answer. " + tail[-300:])
    return answer, session, changed


def _why(answer):
    """What to tell the user when Claude Code gave up."""
    return SIGNED_OUT if re.search(r"/login|authenticat", answer) else "Claude stopped: " + answer[:400]


def _end(p):
    """Stops Claude together with the tools it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, **ff.NOWIN)
    p.kill()
    p.wait()
