"""Finished videos: the right pictures, for the right time, with the right sound."""
import av
import numpy as np
import pytest

import made
from reframe360 import look, plan as P, render


def film(path):
    """-> pictures as grey values, frames a second, sound as (seconds, loudness)"""
    with av.open(str(path)) as f:
        v = f.streams.video[0]
        pictures = [p.to_ndarray(format="gray").astype(np.float32) for p in f.decode(v)]
        rate = float(v.average_rate)
    sound = []
    with av.open(str(path)) as f:
        if f.streams.audio:
            for p in f.decode(f.streams.audio[0]):
                x = p.to_ndarray().astype(np.float32)
                sound.append((float(p.pts * p.time_base), float(np.sqrt((x ** 2).mean()))))
    return pictures, rate, sound


def number(picture):
    """The made-up panorama counts its frames in its lowest rows: 20, 22, 24 ..."""
    return (np.median(picture[-6:]) - 20) / 2


DOWN = {"start": 0, "aim": "world", "yaw": 0, "pitch": -80, "fov": 60, "distance": 0}


@pytest.fixture(scope="module", autouse=True)
def ffmpeg():
    from reframe360 import ff
    try:
        ff.exe("ffmpeg")
    except RuntimeError as e:
        pytest.skip(str(e))


def test_every_frame_is_there_once(flat, tmp_path):
    out = tmp_path / "a.mp4"
    render.render(flat, {"shots": [DOWN]}, out, 320, 180)
    pictures, rate, sound = film(out)
    seen = np.array([number(p) for p in pictures])
    assert len(pictures) == flat.frames and rate == pytest.approx(30)
    assert np.abs(seen - np.arange(len(seen))).max() < 1.1
    assert sound[-1][0] == pytest.approx(len(pictures) / 30, abs=0.1)


def test_what_is_left_out_is_gone_and_speed_is_kept(flat, tmp_path):
    out = tmp_path / "b.mp4"
    plan = {"shots": [DOWN, {**DOWN, "start": 1, "skip": True}, {**DOWN, "start": 2, "speed": 2, "transition": 0}]}
    render.render(flat, plan, out, 320, 180)
    pictures, _, sound = film(out)
    seen = np.array([number(p) for p in pictures])
    assert len(pictures) == 45                            # one second, then one second in half the time
    assert np.abs(seen[:30] - np.arange(30)).max() < 1.1 and np.abs(seen[30:] - (60 + 2 * np.arange(15))).max() < 1.6
    assert sound[-1][0] == pytest.approx(1.5, abs=0.1)


def test_the_sound_stays_with_the_picture(flat, tmp_path):
    """The made-up beep is on for a quarter of a second, off for a quarter."""
    out = tmp_path / "c.mp4"
    render.render(flat, {"shots": [DOWN]}, out, 320, 180, start=0.5, end=2.5)
    pictures, _, sound = film(out)
    t, loud = np.array(sound).T
    on = loud > loud.max() / 2
    assert len(pictures) == 60 and number(pictures[0]) == pytest.approx(15, abs=1.1)
    assert on[(t > 0.06) & (t < 0.2)].all() and not on[(t > 0.31) & (t < 0.45)].any() and on[(t > 0.56) & (t < 0.7)].all()


def test_other_frame_rates_and_shapes(flat, tmp_path):
    out = tmp_path / "d.mp4"
    render.render(flat, {"shots": [DOWN], "aspect": "9:16"}, out, *P.picture_size("9:16", 360), fps="24")
    pictures, rate, _ = film(out)
    assert pictures[0].shape == (640, 360) and rate == pytest.approx(24) and len(pictures) == 72


def test_a_360_video_says_that_it_is_one(camera, tmp_path):
    from reframe360.clip import Clip
    out = tmp_path / "e.mp4"
    render.render(camera, {"shots": [{"start": 0}]}, out, 1024, 512, kind="360")
    data = out.read_bytes()
    assert b"GSpherical:Spherical" in data and b"equirectangular" in data
    again = Clip(out)
    assert again.flat and again.frames == camera.frames
    pictures, _, _ = film(out)
    import cv2
    truth = cv2.resize(made.paint(), (1024, 512), interpolation=cv2.INTER_AREA)
    off = np.abs(pictures[40][100:380] - truth[100:380])      # the ball, upright and still, although the camera turned
    assert np.median(off) < 9


def test_stopping_leaves_nothing_behind(flat, tmp_path):
    import threading
    stop, out = threading.Event(), tmp_path / "f.mp4"
    stop.set()
    with pytest.raises(RuntimeError):
        render.render(flat, {"shots": [DOWN]}, out, 320, 180, stop=stop)
    assert not list(tmp_path.iterdir())


def test_preview_and_export_look_the_same(flat, tmp_path):
    out, plan = tmp_path / "g.mp4", {"shots": [{"start": 0, "aim": "world", "yaw": 40, "pitch": 10, "fov": 90, "straight": 0.5}]}
    render.render(flat, plan, out, 640, 360, mbps=20)
    p = film(out)[0][30]
    q = np.asarray(look.shot(flat, plan, 1.0, height=360, proxy=False)).astype(np.float32).mean(-1)
    assert p.shape == q.shape and np.abs(p - q).mean() < 3


def test_names_never_overwrite(flat):
    a = render.next_output(flat)
    a.parent.mkdir(parents=True, exist_ok=True)
    a.write_bytes(b"x")
    b = render.next_output(flat)
    a.unlink()
    assert a != b and a.parent == b.parent
