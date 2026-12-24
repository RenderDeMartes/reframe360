"""The automatic edit: whatever the clip, the result is a plan that rests, swings calmly and never cuts a word in two."""
import numpy as np
import pytest

from made import Blank
from reframe360 import auto, plan as P, track


def test_short_shots_make_way():
    shots = [dict(start=t, aim="world", yaw=0.0, pitch=0.0, fov=80.0, transition=1.0) for t in (0, 4, 4.8, 9.6)]
    assert [x["start"] for x in auto._tidy(shots, 10.0, 2.0)] == [0, 4.8]        # the one before goes on until the next that is long enough
    skipped = [dict(shots[0]), dict(shots[1], skip=True), dict(shots[2], skip=True), dict(shots[0], start=6.0)]
    out = auto._tidy(skipped, 10.0, 2.0)
    assert [x["start"] for x in out] == [0, 4, 6.0] and out[2]["transition"] == 0


def scene(words):
    s = auto.Scene.__new__(auto.Scene)
    s.clip, s.words = Blank(), words
    return s


def settled(*shots, words=(), hard=False):
    s = scene(list(words))
    return auto._settle(s, P.validate({"shots": list(shots)}, 10.0), 1.0, hard)["shots"]


A, B = dict(start=0, aim="world", yaw=0), dict(aim="world", yaw=170)


def test_a_wide_swing_gets_its_time():
    out = settled(A, dict(B, start=3, transition=0.5))
    assert out[1]["transition"] > 2.5


def test_a_shot_lasts_longer_when_its_swing_needs_it():
    out = settled(A, dict(B, yaw=100, start=1.5, transition=1), dict(A, start=4, transition=1))
    assert len(out) == 3 and out[2]["start"] > 5 and P.doubts(Blank(), {"shots": out}, P.Follow(Blank(), {})) == []


def test_no_room_at_all_means_a_cut_or_no_shot():
    assert len(settled(A, dict(B, start=8, transition=1))) == 1
    out = settled(A, dict(B, start=8, transition=1), hard=True)
    assert len(out) == 2 and out[1]["transition"] == 0


def test_cuts_go_between_words():
    s = scene([(1.0, 1.4, "one"), (1.5, 2.0, "two"), (3.0, 3.6, "three")])
    assert s.gap(1.6, 1.0, 3.0) == pytest.approx(1.52, abs=0.05) or s.gap(1.6, 1.0, 3.0) >= 1.93
    t = s.gap(3.2, 2.0, 3.4)
    assert t <= 3.06 or t >= 3.43
    assert s.gap(2.5, 2.0, 3.0) == 2.5


@pytest.mark.parametrize("style, aspect", [("vlog", None), ("calm", "9:16"), ("highlights", "1:1")])
def test_a_clip_without_anybody_gets_a_sound_plan(camera, style, aspect):
    plan = auto.edit(camera, style, seconds=1.5, aspect=aspect)
    assert P.validate(plan, camera.duration) and plan["aspect"] == (aspect or "16:9")
    assert P.doubts(camera, plan, P.Follow(camera)) == []


@pytest.mark.parametrize("talks", [False, True])
def test_the_holder_is_only_shown_while_they_are_there(monkeypatch, talks):
    t = np.arange(0, 5, 1 / 15)                          # five seconds of ten
    rows = np.stack([t * 30, 0 * t + 20, 0 * t - 10, 0 * t + 40, 0 * t + 80, 0 * t + 1], 1)
    follow, whole = P.Follow, track.Track("person-1", "Camera holder", "person", rows)
    monkeypatch.setattr(auto.P, "Follow", lambda clip: follow(clip, {"person-1": whole}))
    s = scene([(x / 2, x / 2 + 0.4, "word") for x in range(1, 19)] if talks else [])
    s.text = [dict(start=0.5, end=9.4, text="Words, words.")] if talks else []
    s.who, s.t, s.y, s.p, s.w, s.h, s.pace = "person-1", t, rows[:, 1], rows[:, 2], rows[:, 3], rows[:, 4], 1 / 15
    s.a = dict(every=15, interest=np.tile(np.sin(np.linspace(0, 6, 72)) ** 2, (20, 1)), tilt=np.zeros((20, 72)), turn=np.full(20, np.nan), change=np.zeros(20))
    s.step, s.seen, s.loud = 0.5, [], np.zeros(100)
    assert s.there(0, 4.5) > 0.95 and s.there(5.5, 9) == 0 and s.comings() == [pytest.approx(5, abs=0.1)]
    shots = auto._film(s, "vlog", None, False, False, "16:9")["shots"]
    assert {x["aim"] for x in shots} == {"track", "world"}
    assert all(x["start"] < 4 and end < 6.2 for x, end in zip(shots, [x["start"] for x in shots[1:]] + [10]) if x["aim"] == "track")


def colours(monkeypatch, *rgb, spread=0.12):
    """What the balance says about a scene in these colours (0-1)."""
    from reframe360 import look
    r = np.random.default_rng(2)
    scene = np.clip(np.array(rgb) + r.normal(0, spread, (120, 360, 1)), 0, 1) * 255
    monkeypatch.setattr(look, "band", lambda *a: scene)
    return auto.balance(Blank())


def test_balance_helps_what_is_too_dark_and_leaves_night_alone(monkeypatch):
    assert colours(monkeypatch, 0.28, 0.28, 0.28)["ev"] > 0.3
    assert abs(colours(monkeypatch, 0.45, 0.45, 0.45).get("ev", 0)) < 0.05
    assert colours(monkeypatch, 0.05, 0.05, 0.05, spread=0.02).get("ev", 0) < 0.35


def test_balance_takes_a_cast_out(monkeypatch):
    assert colours(monkeypatch, 0.50, 0.45, 0.40)["warmth"] < -0.03           # yellow light: cooler
    assert colours(monkeypatch, 0.40, 0.45, 0.50)["warmth"] > 0.03
    assert colours(monkeypatch, 0.45, 0.50, 0.45)["tint"] > 0.02               # green light: towards magenta


@pytest.mark.parametrize("apart", [70, 125, 180, -140])
def test_a_photo_swings_calmly_to_its_other_side(monkeypatch, apart):
    class Seen:
        who, sides = None, iter([(20, 3.0, 1.0), (20 + apart, -2.0, 1.0)])
        best = lambda self, a, b, **k: next(self.sides)
    monkeypatch.setattr(auto, "Scene", lambda *a: Seen())
    still = Blank()
    still.duration, still.frames = 15.0, 450
    still.att = still.att[[0] * 450]
    plan = P.validate(auto._photo(still, None, None, None), 15.0)
    assert len(plan["shots"]) == 3 and P.doubts(still, plan, P.Follow(still, {})) == []
