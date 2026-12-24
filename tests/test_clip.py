"""Opening clips and finding the folder that belongs to them."""
import tempfile

import numpy as np
import pytest

import made
from reframe360 import clip as C


def test_what_the_camera_wrote_is_understood(camera):
    assert (camera.frames, camera.fps, camera.size) == (made.FPS * made.SECONDS, made.FPS, made.SIZE)
    ahead = np.unwrap(np.arctan2(*camera.att.apply([0, 0, 1]).T[[0, 2]]))
    assert np.degrees(ahead[-1] - ahead[0]) == pytest.approx(made.SPIN * (camera.frames - 1) / camera.fps, abs=0.1)
    assert np.abs(camera.att.apply([0, 1, 0]) - [0, 1, 0]).max() < 0.01                # level


def test_directions_there_and_back():
    yaw, pitch = np.array([-170.0, 0, 45, 179]), np.array([-80.0, 0, 30, 60])
    assert np.allclose(C.yaw_pitch(C.direction(yaw, pitch)), (yaw, pitch))


def test_a_locked_card_does_not_stop_anybody(tmp_path, monkeypatch):
    C._home.cache_clear()
    assert C.home_of(tmp_path / "a.insv") == tmp_path / "reframe360" and not list(tmp_path.iterdir())

    def locked(*a, **k):
        raise PermissionError("write-protected")
    monkeypatch.setattr(tempfile, "TemporaryFile", locked)
    C._home.cache_clear()
    home = C.home_of(tmp_path / "a.insv")
    C._home.cache_clear()
    assert home.name == "reframe360" and "360 Reframer" in home.parts and tmp_path not in home.parents


def test_what_is_no_clip_is_refused(tmp_path):
    f = tmp_path / "a.insv"
    with pytest.raises(FileNotFoundError):
        C.Clip(f)
    f.write_bytes(b"nothing" * 100)
    with pytest.raises((ValueError, OSError)):
        C.Clip(f)
