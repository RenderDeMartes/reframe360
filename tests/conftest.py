import os
import shutil
import sys
import tempfile
from pathlib import Path

HOME = Path(tempfile.mkdtemp(prefix="reframe360-tests-"))        # the tests never touch the user's settings or clips
os.environ["REFRAME360_SETTINGS"] = str(HOME / "settings.json")
os.environ.pop("REFRAME360_WORK", None)
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]

import pytest

import made


def pytest_unconfigure():
    shutil.rmtree(HOME, ignore_errors=True)


@pytest.fixture(scope="session")
def gl():
    """The tests that draw need a graphics card."""
    moderngl = pytest.importorskip("moderngl")
    try:
        moderngl.create_standalone_context().release()
    except Exception as e:
        pytest.skip(f"no OpenGL here: {e}")


@pytest.fixture(scope="session")
def camera(gl):
    """A clip as an Insta360 writes it: a camera that slowly turns inside a painted ball."""
    from reframe360.clip import Clip
    folder = HOME / "camera"
    folder.mkdir(exist_ok=True)
    return Clip(made.insv(folder / "VID_20260101_120000_00_001.insv"))


@pytest.fixture(scope="session")
def flat(gl):
    """A ready-made 360 video with sound."""
    from reframe360.clip import Clip
    folder = HOME / "flat"
    folder.mkdir(exist_ok=True)
    return Clip(made.panorama(folder / "walk.mp4"))
