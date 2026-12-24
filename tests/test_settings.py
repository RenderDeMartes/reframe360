"""The app and the tools for Claude are separate programs that share one small file."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from reframe360 import settings

CROWD = """
import sys
from reframe360 import settings
name = sys.argv[1]
for n in range(1, 61):
    before = settings.load()
    assert before["keep"] == "me" and before.get(name, 0) == n - 1, (n, before)
    settings.update(**{name: n})
"""


@pytest.fixture
def places(tmp_path, monkeypatch):
    """The file as it is now and as it was up to version 1.1.0, both in an empty folder."""
    monkeypatch.setattr(settings, "FILE", tmp_path / "home" / ".reframe360.json")
    monkeypatch.setattr(settings, "OLD", tmp_path / "AppData" / "reframe360.json")
    settings._take_over.cache_clear()
    yield settings.FILE, settings.OLD
    settings._take_over.cache_clear()


def test_what_an_older_version_remembered_comes_along(places):
    new, old = places
    settings.write_json(old, {"folder": "clips", "token": "old", "cameras": {"a": 1}})
    settings.write_json(new, {"token": "new"})                                  # Claude's tools were there first
    assert settings.load() == {"folder": "clips", "token": "new", "cameras": {"a": 1}}
    assert not old.exists() and settings.update(folder="other")["cameras"] == {"a": 1}
    assert json.loads(new.read_text(encoding="utf-8")) == {"folder": "other", "token": "new", "cameras": {"a": 1}}


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows keeps private copies")
def test_a_private_copy_from_windows_is_not_believed(places):
    import _winapi
    new, old = places
    real = new.parent.parent / "Local" / "Packages" / "Claude_1" / "LocalCache" / "Roaming" / old.name
    settings.write_json(real, {"folder": "long ago"})
    _winapi.CreateJunction(str(real.parent), str(old.parent))                   # what a program sees that the Claude app started
    assert old.is_file() and settings.load() == {} and settings.update(token="new") == {"token": "new"} and old.is_file()


def test_several_programs_can_use_it_at_once(tmp_path):
    file = tmp_path / "settings.json"
    settings.write_json(file, {"keep": "me", "cameras": {str(n): [0.1] * 40 for n in range(20)}})
    env = {**os.environ, "REFRAME360_SETTINGS": str(file), "PYTHONPATH": str(Path(__file__).parent.parent)}
    crowd = [subprocess.Popen([sys.executable, "-c", CROWD, name], env=env, stderr=subprocess.PIPE, text=True) for name in "abcd"]
    assert [p.communicate(timeout=60)[1] for p in crowd] == [""] * 4
    left = json.loads(file.read_text(encoding="utf-8"))
    assert [left[k] for k in ("keep", "a", "b", "c", "d")] == ["me", 60, 60, 60, 60] and [f.name for f in tmp_path.iterdir()] == [file.name]


def test_a_damaged_file_is_no_reason_to_stop(places):
    new, _ = places
    new.parent.mkdir()
    new.write_text('{"folder": "cli', encoding="utf-8")
    assert settings.load() == {} and settings.update(folder="clips") == {"folder": "clips"}
