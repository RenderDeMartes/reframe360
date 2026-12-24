import numpy as np
import pytest

from made import Blank as Fake
from reframe360 import track


COLOURS = len(track._colours(np.zeros((40, 20, 3), np.float32)))


def person(yaw, h=60, w=25, pitch=-10, sure=0.9, clothes=0.3):
    return "person", sure, float(yaw), float(pitch), float(w), float(h), [clothes] * COLOURS


def rows(yaw):
    t = np.arange(0, 300, 5.0)
    return np.stack([t, np.broadcast_to(yaw, t.shape), 0 * t, 0 * t + 20, 0 * t + 60, 0 * t + 1], 1)


def test_directions_and_boxes_agree():
    b = track.Box.at(120, -20, 30, 50)
    yaw, pitch, w, h = b.angles()
    assert (yaw, pitch) == pytest.approx((120, -20), abs=0.01) and (w, h) == pytest.approx((30, 50), abs=0.5)


def test_the_way_of_a_subject_is_smooth_across_the_back():
    t = np.arange(0, 300, 5.0)
    way, size = track.Track("a", "A", "person", rows((170 + t / 10 + 180) % 360 - 180)).path(Fake(), 0.3)
    assert way.shape == (300, 3) and np.degrees(np.arccos(np.clip((way[1:] * way[:-1]).sum(1), -1, 1))).max() < 0.4


def test_two_people_who_are_seen_all_the_time_become_two():
    moments = [(f, [person(-60 + f / 30), person(80, h=30, w=12, clothes=0.6)]) for f in range(0, 300, 15)]
    found = track.link(Fake(), 15, moments)
    assert len([p for p in found if len(p.rows) > 15]) == 2


def test_nobody_is_lost_where_the_picture_ends():
    moments = [(f, [person((175 + f / 15 + 180) % 360 - 180)]) for f in range(0, 300, 15)]
    assert len([p for p in track.link(Fake(), 15, moments) if len(p.rows) > 15]) == 1


def test_somebody_who_fills_the_whole_band_does_not_break_the_search():
    wide = ("person", 0.8, 0.0, 10.0, float(track.STRIP_W + 4), 90.0)
    out = track._closed([wide, ("person", 0.6, 1.0, 12.0, 40.0, 88.0)])
    assert len(out) == 1 and out[0][1] == 0.8


def carries(moments):
    clip = Fake()
    return track._holder(clip, moments, track.link(clip, 10, moments))


def test_the_holder_stays_the_same_person_when_the_light_changes():
    moments = [(f, [person(5, h=95, w=80, pitch=-45, clothes=0.15 if f < 150 else 0.5), person(120, h=60, w=30)]) for f in range(0, 300, 10)]
    assert len([p for p in track.link(Fake(), 10, moments) if len(p.rows) == 15]) == 2       # two pieces, as far as `link` can tell
    who = carries(moments)
    assert len(who.rows) >= 29 and np.allclose(who.rows[:, 2], 5)     # the moment of the change itself may be missing


def test_the_holder_is_the_one_near_the_stick():
    """In a packed lift everybody is close and stands still."""
    who = carries([(f, [person(0, h=30, w=60, pitch=-58), person(-130, h=40, w=62, pitch=-28, clothes=0.6)]) for f in range(0, 300, 10)])
    assert np.allclose(who.rows[:, 2], 0)


def test_the_closest_one_counts_when_the_camera_stands_on_a_table():
    me, others = person(10, h=55, w=68, pitch=-8), [person(65, h=38, w=57, pitch=-14, clothes=0.1), person(112, h=34, w=40, pitch=-24, clothes=0.7)]
    who = carries([(f, [(*me[:2], 10 + 8 * np.sin(f), *me[3:]), *others]) for f in range(0, 300, 10)])
    assert abs(who.rows[:, 2] - 10).max() < 9


def test_somebody_who_walks_round_the_camera_all_the_time_is_the_holder_too():
    who = carries([(f, [person((f / 1.5 + 180) % 360 - 180, h=90, w=60, pitch=-5)]) for f in range(0, 300, 10)])
    assert len(who.rows) == 30


def test_somebody_who_only_passes_by_is_not_the_holder():
    assert carries([(f, [person(f, h=80, w=50)] if f < 50 else []) for f in range(0, 300, 10)]) is None
