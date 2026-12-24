import numpy as np
import pytest

from made import Blank as Fake
from reframe360 import edit, plan as P, track


def walker():
    """Somebody who walks once round the camera and is hidden for the last three seconds."""
    t = np.arange(0, 300, 5.0)
    return track.Track("person-1", "Person 1", "person", np.stack([t, t * 1.2 - 180, 0 * t, 0 * t + 20, 0 * t + 60, (t < 210) * 1.0], 1))


def solve(*shots, **more):
    return P.solve(Fake(), {"shots": list(shots), **more}, follow=P.Follow(Fake(), {}))


# --- the camera's way ---
def test_a_swing_takes_the_short_way_and_lands():
    p = solve({"start": 0, "aim": "world", "yaw": 170}, {"start": 4, "aim": "world", "yaw": -170, "fov": 60, "transition": 1})
    assert p.yaw[0] == pytest.approx(170) and p.yaw[-1] % 360 == pytest.approx(190) and p.fov[-1] == pytest.approx(60)
    assert np.abs(np.diff(p.yaw)).max() < 2


def test_a_swing_away_from_somebody_who_runs_takes_the_calmer_way():
    """They go to the right, 36 degrees a second. What comes next is 130 degrees to the left, or 230 degrees to the right."""
    follow = P.Follow(Fake(), {"person-1": walker()})
    p = P.solve(Fake(), {"shots": [{"start": 0, "aim": "track", "track": "person-1"}, {"start": 4, "aim": "world", "yaw": -166, "transition": 3}]}, follow=follow)
    assert p.yaw[-1] - p.yaw[119] == pytest.approx(-130, abs=3) and np.abs(np.diff(p.yaw[119:])).max() * 30 < 90


def test_a_cut_is_instant():
    p = solve({"start": 0}, {"start": 5, "aim": "world", "yaw": 90, "transition": 0})
    assert p.yaw[149] == pytest.approx(0) and p.yaw[150] == pytest.approx(90)


def test_straight_is_off_by_default_and_eases_in():
    p = solve({"start": 0}, {"start": 5, "aim": "world", "straight": 1, "transition": 2})
    s = p.straight
    assert s[0] == 0 and s[-1] == 1 and np.all(np.diff(s) >= 0) and np.diff(s).max() < 0.05


def test_a_slow_move_reaches_its_end():
    p = solve({"start": 0, "aim": "world", "yaw": 10, "to": {"yaw": 50, "fov": 60}})
    assert p.yaw[0] == pytest.approx(10) and p.yaw[-1] == pytest.approx(50, abs=0.3) and p.fov[-1] == pytest.approx(60, abs=0.2)


def test_a_free_move_goes_through_its_points():
    p = solve({"start": 0, "aim": "world", "keys": [{"t": 0, "yaw": 0}, {"t": 5, "yaw": 90, "pitch": 20}, {"t": 9, "yaw": 30}]})
    assert p.yaw[150] == pytest.approx(90, abs=0.2) and p.pitch[150] == pytest.approx(20, abs=0.2) and p.yaw[270] == pytest.approx(30, abs=0.2)


@pytest.mark.parametrize("bad", [
    {}, {"shots": []}, {"shots": [{"start": 1}]}, {"shots": [{"start": 0, "fov": 500}]}, {"shots": [{"start": 0}, {"start": 99}]}, {"shots": [{"start": 0, "x": 1}]},
    {"shots": [{"start": 0, "straight": 2}]}, {"shots": [{"start": 0, "aim": "track"}]}, {"shots": [{"start": 0, "yaw": float("nan")}]}, {"shots": [{"start": 0}], "aspect": "7:3"},
    {"shots": [{"start": 0}, {"start": 3}, {"start": 2}]}])
def test_bad_plans_are_refused(bad):
    with pytest.raises(ValueError):
        P.validate(bad, 10)


def test_brief_leaves_out_defaults_and_means_the_same():
    plan = {"shots": [{"start": 0, "aim": "world", "yaw": 20, "fov": 80, "why": "here"}, {"start": 4, "aim": "me", "transition": 2.5, "speed": 2}], "aspect": "9:16"}
    full = P.validate(plan, 10)
    assert P.validate(P.brief(full), 10) == full and len(str(P.brief(full))) < len(str(full)) / 2


def test_pieces_join_up_and_know_the_speed():
    plan = {"shots": [{"start": 0}, {"start": 2}, {"start": 4, "skip": True}, {"start": 6, "speed": 2}]}
    parts = P.pieces(Fake(), plan)
    assert parts == [(0, 4, 1.0), (6, 10, 2.0)] and P.length(parts) == 6


def test_sizes_are_what_players_like():
    assert P.picture_size("16:9") == (1920, 1080) and P.picture_size("9:16") == (1080, 1920) and P.picture_size("1:1", 720) == (720, 720)


# --- second thoughts ---
def doubts(*shots, heard=None, tracks=None):
    return P.doubts(Fake(), {"shots": list(shots)}, P.Follow(Fake(), tracks or {}), heard)


def test_a_calm_plan_raises_no_doubts():
    assert doubts({"start": 0, "aim": "world", "yaw": 0, "to": {"yaw": 20}}, {"start": 5, "aim": "world", "yaw": 60, "transition": 2}) == []


@pytest.mark.parametrize("shots, word", [
    ([{"start": 0}, {"start": 5, "aim": "world", "yaw": 170, "transition": 0.6}], "calmer"),
    ([{"start": 0}, {"start": 5}, {"start": 6}], "lasts only"),
    ([{"start": 0}, {"start": 7, "aim": "world", "yaw": 60, "transition": 3}], "never rests"),
    ([{"start": 0, "aim": "world", "yaw": -170, "to": {"yaw": 170}}], "long way round"),
    ([{"start": 0, "aim": "world", "pitch": -75, "fov": 80}], "straight down")])
def test_what_looks_wrong_is_named(shots, word):
    assert any(word in d for d in doubts(*shots))


def test_cut_words_and_lost_speech_are_named():
    heard = [{"start": 2.0, "end": 6.0, "text": "one two", "words": [[2.0, "one"], [3.0, "two"]]}]
    found = doubts({"start": 0}, {"start": 3.2, "skip": True}, {"start": 8}, heard=heard)
    assert any("goes through" in d for d in found)
    found = doubts({"start": 0}, {"start": 1.5, "skip": True}, {"start": 8}, heard=heard)
    assert any("although something is said" in d and "one two" in d for d in found)


def test_a_hidden_subject_is_named():
    assert any("only visible" in d for d in doubts({"start": 0}, {"start": 6, "aim": "track", "track": "person-1"}, tracks={"person-1": walker()}))


def test_moments_are_where_the_shots_have_arrived():
    plan = {"shots": [{"start": 0}, {"start": 4, "transition": 2, "aim": "world", "to": {"yaw": 5}}, {"start": 8, "skip": True}]}
    m = P.moments(Fake(), plan)
    assert len(m) == 3 and m[1] == pytest.approx(6.3) and 7 < m[2] < 8
    assert len(P.moments(Fake(), {"shots": [{"start": i / 4} for i in range(40)]})) == 16


# --- changing a plan ---
def same_way(a, b, but=()):
    x, y = (P.solve(Fake(), p, follow=P.Follow(Fake(), {})).own for p in (a, b))
    keep = [i for i in range(300) if not any(u <= i / 30 < v for u, v in but)]
    d = np.abs(x[keep] - y[keep])
    d[:, 0] = np.minimum(d[:, 0] % 360, 360 - d[:, 0] % 360)
    return d.max()


MOVING = {"shots": [{"start": 0, "aim": "world", "yaw": 0, "to": {"yaw": 40}}, {"start": 6, "aim": "world", "yaw": 90, "transition": 1}]}


def test_a_split_changes_nothing_you_can_see():
    after = edit.split(Fake(), MOVING, 8.0, follow=P.Follow(Fake(), {}))
    assert [s["start"] for s in after["shots"]] == [0, 6, 8] and same_way(MOVING, after) < 0.05
    with pytest.raises(ValueError):
        edit.split(Fake(), after, 8.0)


def test_remove_and_move():
    assert [s["start"] for s in edit.remove(MOVING, 0)["shots"]] == [0]
    assert edit.move(Fake(), MOVING, 1, 3)["shots"][1]["start"] == 3
    assert edit.move(Fake(), MOVING, 1, -5)["shots"][1]["start"] > 0
    assert len(MOVING["shots"]) == 2 and MOVING["shots"][1]["start"] == 6          # the old plan stays as it was


def test_skip_and_back_again():
    follow = P.Follow(Fake(), {})
    out = edit.skip(Fake(), MOVING, 7.5, 9, follow=follow)
    assert P.pieces(Fake(), out) == [(0, 7.5, 1.0), (9, 10, 1.0)] and same_way(MOVING, out) < 0.05
    assert P.pieces(Fake(), edit.skip(Fake(), out, 7.5, 9, False, follow)) == [(0, 10, 1.0)]


def test_a_view_can_be_set_by_hand():
    follow = P.Follow(Fake(), {})
    new = edit.frame(Fake(), MOVING, 9, dict(yaw=-120, pitch=10, fov=55), follow=follow)
    p = P.solve(Fake(), new, follow=follow)
    assert p.yaw[270] % 360 == pytest.approx(240, abs=0.1) and p.pitch[270] == pytest.approx(10, abs=0.1) and p.fov[270] == pytest.approx(55, abs=0.1)
    assert same_way(MOVING, new, but=[(6, 10)]) < 0.05


def test_following_starts_with_the_subject_in_the_middle():
    follow = P.Follow(Fake(), {"person-1": walker()})
    new = edit.aim(Fake(), MOVING, 0, 2.0, "track", "person-1", follow)
    p = P.solve(Fake(), new, follow=follow)
    assert (p.yaw[60] - (60 * 1.2 - 180) + 180) % 360 - 180 == pytest.approx(0, abs=1)
