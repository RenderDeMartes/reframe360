"""Claude's connection, used the way Claude uses it: as a program that talks over its input and output."""
import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def talk(work, *options):
    async def go():
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).parent.parent)}
        async with stdio_client(StdioServerParameters(command=sys.executable, args=["-m", "reframe360", "mcp", *options], env=env)) as (r, w):
            async with ClientSession(r, w) as s:
                return await work(s, await s.initialize())
    return asyncio.run(asyncio.wait_for(go(), 60))


def words(r):
    return " ".join(c.text for c in r.content if c.type == "text")


def test_claude_can_edit_a_clip(camera):
    path = str(camera.path)

    async def work(s, hello):
        names = [t.name for t in (await s.list_tools()).tools]
        info = await s.call_tool("clip_info", {"path": path})
        plan = {"shots": [{"start": 0, "aim": "world", "yaw": 0, "fov": 80, "to": {"yaw": 20}}]}
        saved = await s.call_tool("save_plan", {"path": path, "plan": plan})
        wrong = await s.call_tool("save_plan", {"path": path, "plan": {"shots": [{"start": 0, "aim": "track", "track": "nobody"}]}})
        seen = await s.call_tool("check_plan", {"path": path})
        view = await s.call_tool("view", {"path": path, "time_s": 1, "yaw": 30, "pitch": 0, "fov": 70})
        return hello, names, info, saved, wrong, seen, view

    hello, names, info, saved, wrong, seen, view = talk(work)
    assert "360" in hello.instructions and {"panorama", "save_plan", "follow_person", "export", "show_in_studio"} <= set(names)
    assert not info.is_error and '"kind":"video"' in words(info)
    assert not saved.is_error and "2.0 s long" in words(saved)
    assert wrong.is_error and "nobody" in words(wrong)
    assert seen.content[0].type == "image" and view.content[0].type == "image"
    assert json.loads((camera.work / "plan.json").read_text(encoding="utf-8"))["shots"][0]["to"] == {"yaw": 20}


def test_a_connection_that_may_only_look_and_plan():
    async def work(s, hello):
        return {t.name for t in (await s.list_tools()).tools}
    assert not talk(work, "--no-export") & {"export", "save_picture", "write_subtitles", "show_in_studio"}


def test_one_click_tells_claude_code_about_the_app(monkeypatch, tmp_path):
    from reframe360 import claude
    said = []

    def stand_in(args, **more):
        """Does what `claude mcp add` and `remove` do to its settings."""
        said.append(args[2:])
        assert more["env"]["CLAUDE_CODE_SIMPLE"] == "1"       # without it, connecting can sign the user out of Claude Code
        what, rest = args[2], args[args.index("--") + 1:] if "--" in args else []
        servers = {"reframe360": {"type": "stdio", "command": rest[0], "args": rest[1:]}} if what == "add" else {}
        (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
        return claude.subprocess.CompletedProcess(args, 0, b"")

    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(claude, "exe", lambda: "claude")
    monkeypatch.setattr(claude.subprocess, "run", stand_in)
    assert not claude.status()["connected"]
    claude.connect()
    assert claude.status()["connected"] and said[-1][:4] == ["add", "--scope", "user", "reframe360"] and said[-1][-1] == "mcp"
    monkeypatch.setattr(claude, "me", lambda window=False: ["C:/moved/reframe360.exe"])
    assert not claude.status()["connected"]                 # the program is somewhere else now: offer to connect again
    claude.connect()
    assert claude.status()["connected"]
    claude.connect(False)
    assert not claude.status()["connected"]


def test_a_signed_out_claude_code_says_what_to_do():
    from reframe360 import claude
    for answer in ("Not logged in \u00b7 Please run /login", "Failed to authenticate: OAuth session expired and could not be refreshed"):
        assert "claude auth login" in claude._why(answer)
    assert claude._why("Something else") == "Claude stopped: Something else"
