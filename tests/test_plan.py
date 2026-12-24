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


def test_the_camera_goes_through_its_keyframes():
    p = solve({"start": 0, "aim": "world", "keys": [{"t": 0, "yaw": 0}, {"t": 5, "yaw": 90, "pitch": 20}, {"t": 9, "yaw": 30}]})
    assert p.yaw[150] == pytest.approx(90, abs=0.2) and p.pitch[150] == pytest.approx(20, abs=0.2) and p.yaw[270] == pytest.approx(30, abs=0.2)


@pytest.mark.parametrize("keys", [[(0, 0), (5, 60)], [(3, 0), (5, 60)], [(0, 0), (3, 40), (5, 60), (8, 10)]])
def test_a_camera_move_starts_and_stops_gently(keys):
    yaw = solve({"start": 0, "aim": "world", "keys": [{"t": t, "yaw": y} for t, y in keys]}).yaw
    speed = np.diff(yaw) * 30
    assert np.abs(np.diff(speed)).max() < 4 and np.abs(speed[-10:]).max() < 1e-6          # degrees a second, from one picture to the next
    assert yaw.min() >= -1e-9 and yaw.max() <= 60 + 1e-9                                    # and never beyond its keyframes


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
    ([{"start": 0, "aim": "world", "keys": [{"t": 1, "yaw": 0}, {"t": 4, "yaw": -170}, {"t": 9, "yaw": 170}]}], "long way round"),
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


def test_a_cut_in_a_camera_move_does_not_change_it():
    plan = {"shots": [{"start": 0, "aim": "world", "yaw": 10, "keys": [{"t": 1, "yaw": 10}, {"t": 5, "yaw": 80, "fov": 60}, {"t": 9, "yaw": 20}]}]}
    cut = edit.split(Fake(), plan, 3.0, follow=P.Follow(Fake(), {}))
    assert len(cut["shots"]) == 2 and same_way(plan, cut) < 0.02
    assert same_way(plan, edit.remove(cut, 1)) < 1e-9                                       # and taking it out brings back what was there
    assert same_way(plan, edit.move(Fake(), cut, 1, 6)) < 0.02                              # wherever the cut goes
    waits = {"shots": [{"start": 0, "aim": "world", "yaw": 10, "keys": [{"t": 3, "yaw": 10}, {"t": 7, "yaw": 80}]}]}
    before, after = edit.split(Fake(), waits, 2.0, follow=P.Follow(Fake(), {})), edit.split(Fake(), waits, 8.0, follow=P.Follow(Fake(), {}))
    assert "keys" not in before["shots"][0] and "keys" not in after["shots"][1] and max(same_way(waits, before), same_way(waits, after)) < 0.02          # nothing moves there
    both = {"shots": [{"start": 0, "aim": "world", "keys": [{"t": 4, "yaw": 50}], "to": {"yaw": 90}}, {"start": 8}]}
    assert same_way(both, edit.split(Fake(), both, 6.0, follow=P.Follow(Fake(), {}))) < 0.02


@pytest.mark.parametrize("more", [{"aim": "world", "yaw": 10, "to": {"yaw": 60, "fov": 60}}, {"aim": "me", "pitch": 5, "to": {"yaw": -30, "straight": 1}}, {"aim": "track", "track": "person-1", "fill": 0.4, "to": {"yaw": 20}}])
def test_the_camera_does_not_stop_at_a_cut_in_a_slow_move(more):
    follow = P.Follow(Fake(), {"person-1": walker()})
    way = lambda plan: P.solve(Fake(), plan, follow=follow).values
    plan = {"shots": [{"start": 0, **more}, {"start": 8, "aim": "world", "yaw": 90, "transition": 1}]}
    cut = edit.split(Fake(), plan, 3.0, follow=follow)
    assert [s["start"] for s in cut["shots"]] == [0, 3, 8] and way(cut) == pytest.approx(way(plan), abs=0.02)
    for after in (edit.remove(cut, 1), edit.move(Fake(), cut, 1, 6), edit.skip(Fake(), plan, 2, 5, follow=follow)):
        assert way(after) == pytest.approx(way(plan), abs=0.02)                              # wherever the cut goes, and also around a part that is left out
    swing = edit.split(Fake(), plan, 4.0, {**VIEW, "yaw": 150}, follow=follow)
    assert way(swing)[:120] == pytest.approx(way(plan)[:120], abs=0.02) and "keys" not in swing["shots"][1]
    turning = np.abs(np.diff(way(swing)[110:130, 0]))                                        # it swings on to the new view without stopping first
    assert turning.min() > 0.7 * np.abs(np.diff(way(plan)[110:120, 0])).min() or more["aim"] != "world"


def test_the_last_keyframe_of_a_cut_slow_move_can_be_changed():
    cut = edit.split(Fake(), {"shots": [{"start": 0, "aim": "world", "to": {"yaw": 50}}]}, 4.0, follow=P.Follow(Fake(), {}))
    after = edit.frame(Fake(), cut, 299 / 30, {**VIEW, "yaw": 80}, follow=P.Follow(Fake(), {}))        # the last picture of the clip
    assert times(after, 1) == [0, 4, 9.967] and seen(after, 299 / 30)["yaw"] == pytest.approx(80, abs=0.02)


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


# --- keyframes ---
VIEW = dict(yaw=0.0, pitch=0.0, roll=0.0, fov=80.0, distance=0.8, straight=0.0)


def key(plan, t, clip=Fake(), follow=None, **view):
    follow = follow or P.Follow(clip, {})
    whole = {**dict(zip(P.POSE, P.solve(clip, plan, follow=follow).own[clip.frame(t)].tolist())), **view}
    return edit.frame(clip, plan, t, whole, "key", follow)


def seen(plan, t, clip=Fake(), follow=None):
    return dict(zip(P.POSE, P.solve(clip, plan, follow=follow or P.Follow(clip, {})).own[clip.frame(t)].tolist()))


def times(plan, i=0):
    return [k["t"] for k in plan["shots"][i].get("keys", [])]


STILL = {"shots": [{"start": 0, "aim": "world", "yaw": 10}]}


def test_the_first_keyframe_moves_the_camera_only_if_the_view_was_changed():
    moved, marked = key(STILL, 5, yaw=60), key(STILL, 5)
    assert times(moved) == [0, 5] and seen(moved, 0)["yaw"] == pytest.approx(10) and seen(moved, 5)["yaw"] == pytest.approx(60) and seen(moved, 9)["yaw"] == pytest.approx(60)
    assert times(marked) == [5] and same_way(STILL, marked) < 1e-9
    on = key(marked, 8, yaw=60)                                                             # stands still until the first one, then moves
    assert times(on) == [5, 8] and seen(on, 5)["yaw"] == pytest.approx(10) and seen(on, 2)["yaw"] == pytest.approx(10) and seen(on, 8)["yaw"] == pytest.approx(60)


def test_a_slow_move_keeps_both_ends():
    plan = key({"shots": [{"start": 0, "aim": "world", "to": {"yaw": 50, "fov": 60}}, {"start": 8}]}, 4, pitch=20)
    assert len(times(plan)) == 3 and "to" not in plan["shots"][0]
    assert seen(plan, 0)["yaw"] == pytest.approx(0) and seen(plan, 4)["pitch"] == pytest.approx(20) and seen(plan, 7.96)["yaw"] == pytest.approx(50, abs=0.1) and seen(plan, 7.96)["fov"] == pytest.approx(60, abs=0.1)


def test_changing_one_value_on_a_keyframe_keeps_the_rest_of_it():
    plan = key(STILL, 5, yaw=90, pitch=20)
    for t in (5, 3):                                                                        # on it, and where there is none yet
        now = seen(plan, t)
        after = edit.frame(Fake(), plan, t, {"fov": 60}, follow=P.Follow(Fake(), {}))
        assert seen(after, t) == pytest.approx({**now, "fov": 60}, abs=0.02) and set(after["shots"][0]["keys"][1]) == {"t", *P.POSE}
        assert times(after) == sorted({0, 5, t})


def test_keyframes_take_the_short_way_round():
    plan = key(key({"shots": [{"start": 0, "yaw": 170}]}, 4, yaw=-170), 8, yaw=-100)
    yaw = P.solve(Fake(), plan, follow=P.Follow(Fake(), {})).yaw
    assert np.ptp(yaw) == pytest.approx(90, abs=0.1) and np.abs(np.diff(yaw)).sum() == pytest.approx(90, abs=0.1)
    plan = key(plan, 2, yaw=20)                                                             # one more in between: from there it is shorter the other way
    yaw = P.solve(Fake(), plan, follow=P.Follow(Fake(), {})).yaw
    assert np.abs(np.diff(yaw)).sum() == pytest.approx(150 + 170 + 70, abs=0.5) and seen(plan, 8)["yaw"] % 360 == pytest.approx(260)
    spin = {"shots": [{"start": 0, "aim": "world", "keys": [{"t": 0, "yaw": 0}, {"t": 4, "yaw": 30}, {"t": 9, "yaw": 390}]}]}
    for t, yaw, most in ((4, 40, 400), (9, 20, 400), (6.5, 225, 400), (6.5, 60, 100)):       # a spin that was meant stays, unless the new view is somewhere else
        assert np.ptp(P.solve(Fake(), key(spin, t, yaw=yaw), follow=P.Follow(Fake(), {})).yaw) == pytest.approx(most - 20 if most == 400 else 60, abs=21)


@pytest.mark.parametrize("t, shot, new", [(8, {"yaw": 170, "to": {"yaw": 60, "fov": 60}}, -160), (1, {"yaw": 0, "to": {"yaw": -160, "fov": 60}}, 170)])
def test_a_slow_move_takes_the_short_way_round(t, shot, new):
    """Behind the camera, 170 and -160 degrees are neighbours. Here the end of the move is set by hand, then its start."""
    after = edit.frame(Fake(), {"shots": [{"start": 0, **shot}]}, t, {**VIEW, "yaw": new}, follow=P.Follow(Fake(), {}))
    assert np.ptp(P.solve(Fake(), after, follow=P.Follow(Fake(), {})).yaw) == pytest.approx(30, abs=0.1)
    assert abs((seen(after, 0 if t == 1 else 9.96)["yaw"] - new + 180) % 360 - 180) < 0.1


def test_the_end_of_a_slow_move_can_go_back_to_where_it_starts():
    after = edit.frame(Fake(), {"shots": [{"start": 0, "aim": "world", "to": {"yaw": 50, "fov": 60}}]}, 8, {**VIEW, "fov": 60}, follow=P.Follow(Fake(), {}))
    assert after["shots"][0]["to"] == {"fov": 60}


def test_a_keyframe_can_be_taken_out_again():
    plan = key(key(STILL, 5, yaw=60), 8, yaw=100)
    assert times(edit.drop_key(Fake(), plan, 0, 1)) == [0, 8]
    late = edit.drop_key(Fake(), plan, 0, 0)                                                # without the first one the shot waits for the second
    assert times(late) == [5, 8] and seen(late, 0)["yaw"] == pytest.approx(60) and seen(late, 8)["yaw"] == pytest.approx(100)
    last = edit.drop_key(Fake(), edit.drop_key(Fake(), late, 0, 1), 0, 0)
    assert "keys" not in last["shots"][0] and seen(last, 9)["yaw"] == pytest.approx(60)
    with pytest.raises(ValueError):
        edit.drop_key(Fake(), last, 0, 0)
    assert times(plan) == [0, 5, 8]


def test_a_keyframe_can_be_moved_in_time():
    move = lambda plan, k, t, i=0: edit.move_key(Fake(), plan, i, k, t)
    plan = key(STILL, 5, yaw=60)
    late, t = move(plan, 0, 3.01)
    assert t == 3 and times(late) == [3, 5] and seen(late, 2.9)["yaw"] == pytest.approx(10)  # on a whole picture, and the shot waits for its first keyframe
    assert [move(plan, 1, -4)[1], move(plan, 0, 99)[1], move(plan, 1, 99)[1]] == [0.067, 4.933, 9.967]      # as far as there is room, always on a whole picture
    assert times(plan) == [0, 5]
    with pytest.raises(ValueError):
        move(plan, 2, 4)


CUT_MOVES = [{"aim": "world", "yaw": 10, "to": {"yaw": 70, "fov": 60}}, {"aim": "me", "lean": 0.5, "keys": [{"t": 0, **VIEW}, {"t": 6, **VIEW, "yaw": 50}, {"t": 9.5, **VIEW, "yaw": 20, "pitch": 30}]},
             {"aim": "world", "yaw": 10, "keys": [{"t": 8, "yaw": 60}]}]


@pytest.mark.parametrize("more", CUT_MOVES)
def test_what_changes_on_one_side_of_a_cut_leaves_the_picture_at_the_cut_alone(more):
    own = lambda plan: P.solve(Fake(), plan, follow=P.Follow(Fake(), {})).own
    cut = edit.split(Fake(), {"shots": [{"start": 0, **more}]}, 4.0, follow=P.Follow(Fake(), {}))
    was, end, n = own(cut), times(cut, 1)[-1], len(times(cut, 1)) - 1
    changed = [key(cut, 0, yaw=-40), key(cut, 2, yaw=-40, fov=100), key(cut, 7, pitch=30), key(cut, end - 0.034, yaw=-40), edit.frame(Fake(), cut, 7, {"fov": 40}),
               edit.move_key(Fake(), cut, 1, n, 5.5)[0], edit.drop_key(Fake(), cut, 1, n), edit.aim(Fake(), cut, 1, 7, "world" if cut["shots"][1]["aim"] == "me" else "me")]
    if times(cut)[0] == 0:
        changed += [edit.move_key(Fake(), cut, 0, 0, 2)[0], edit.drop_key(Fake(), cut, 0, 0)]
    for after in changed:
        assert own(after)[119:121] == pytest.approx(was[119:121], abs=0.02)
    speed = lambda way: np.abs(np.diff(way[115:125, 0])).min()
    assert speed(own(key(cut, 9.9, yaw=90))) > 0.5 * speed(was) > 0.02                       # and the camera still does not stop there


def test_a_part_without_keyframes_left_stands_still_and_shows_the_same_at_the_cut():
    cut = edit.split(Fake(), {"shots": [{"start": 0, "aim": "world", "to": {"yaw": 60}}]}, 4.0, follow=P.Follow(Fake(), {}))
    first, second = edit.drop_key(Fake(), cut, 0, 0), edit.drop_key(Fake(), cut, 1, 1)
    assert "keys" not in first["shots"][0] and [seen(first, t)["yaw"] for t in (0, 3.9)] == pytest.approx([seen(cut, 119 / 30)["yaw"]] * 2, abs=0.02)
    assert "keys" not in second["shots"][1] and [seen(second, t)["yaw"] for t in (4, 9.9)] == pytest.approx([seen(cut, 4)["yaw"]] * 2, abs=0.02)


def test_a_part_the_camera_only_passes_through_goes_on_without_its_keyframe():
    follow = P.Follow(Fake(), {})
    cut = edit.split(Fake(), edit.split(Fake(), {"shots": [{"start": 0, "aim": "world", "to": {"yaw": 60}}]}, 6.0, follow=follow), 3.0, follow=follow)
    for t in (3, 4.5, 5.967):
        turned = key(cut, t, yaw=-20)
        after = edit.drop_key(Fake(), turned, 1, next(n for n, k in enumerate(turned["shots"][1]["keys"]) if abs(k["t"] - t) < 0.01))
        assert seen(turned, t)["yaw"] == pytest.approx(-20, abs=0.02) and same_way(cut, after) < 3


def test_a_keyframe_leaves_a_cut_and_comes_back():
    whole = {"shots": [{"start": 0, "aim": "world", "keys": [{"t": 0, **VIEW}, {"t": 4, **VIEW, "yaw": 50}, {"t": 9, **VIEW, "yaw": 90}]}]}
    cut = edit.split(Fake(), whole, 4.0, follow=P.Follow(Fake(), {}))
    early, late = edit.move_key(Fake(), cut, 0, 1, 2)[0], edit.move_key(Fake(), cut, 1, 1, 6)[0]
    assert times(early) == [0, 2, 3.967, 9] and [seen(early, t)["yaw"] for t in (2, 3, 3.9)] == pytest.approx([50] * 3, abs=0.02)      # it is there earlier and stays
    assert times(late, 1) == [0, 4, 6, 9] and [seen(late, t)["yaw"] for t in (4, 5, 6)] == pytest.approx([50] * 3, abs=0.02)
    assert times(edit.move_key(Fake(), cut, 0, 1, 99)[0]) == [0, 3.967, 9] and times(edit.move_key(Fake(), cut, 1, 1, 0)[0], 1) == [0, 4, 9]


def test_an_old_view_never_comes_back():
    """The shot was set to look straight down, and its first keyframe says otherwise: nobody has seen that view since."""
    plan = {"shots": [{"start": 0, "aim": "world", "pitch": -90, "keys": [{"t": 0, **VIEW}, {"t": 6, **VIEW, "yaw": 50}]}]}
    for after in (edit.drop_key(Fake(), plan, 0, 0), edit.drop_key(Fake(), edit.drop_key(Fake(), plan, 0, 1), 0, 0), key(plan, 3, yaw=70)):
        assert min(seen(after, t)["pitch"] for t in range(10)) > -1


class Turning(Fake):
    """The camera turns to the right, 20 degrees a second."""
    def cam_track(self, yaw, pitch, smooth=0.5):
        a = np.radians(np.arange(self.frames) / self.fps * 20)
        return np.stack([np.sin(a), 0 * a, np.cos(a)], 1)


@pytest.mark.parametrize("a, b", [("me", "world"), ("world", "me")])
def test_keyframes_stay_when_the_shot_follows_something_else(a, b):
    clip = Turning()
    follow = P.Follow(clip, {})
    plan = key(key({"shots": [{"start": 0, "aim": a}]}, 3, clip, follow, yaw=30, pitch=10), 9, clip, follow, yaw=200)
    after = edit.aim(clip, plan, 0, 5, b, follow=follow)
    assert after["shots"][0]["aim"] == b and times(after) == times(plan) == [0, 3, 9]
    for t in (0, 3, 9):
        x, y = seen(plan, t, clip, follow), seen(after, t, clip, follow)
        assert (x["yaw"] - y["yaw"] + 180) % 360 - 180 == pytest.approx(0, abs=0.1) and x["pitch"] == pytest.approx(y["pitch"], abs=0.1)
    slow = edit.aim(clip, {"shots": [{"start": 0, "aim": a, "to": {"yaw": 40, "fov": 60}}]}, 0, 5, b, follow=follow)
    assert slow["shots"][0]["to"]["fov"] == 60 and "keys" not in slow["shots"][0]


@pytest.mark.parametrize("a, b", [("me", "world"), ("world", "me")])
def test_a_cut_move_looks_the_same_at_the_cut_when_it_follows_something_else(a, b):
    """The keyframes on the other side of the cut are not to be seen, so they must not turn what is seen."""
    clip = Turning()
    follow = P.Follow(clip, {})
    whole = {"shots": [{"start": 0, "aim": a, "yaw": 10, "keys": [{"t": 1, "yaw": 10, "fov": 80}, {"t": 5, "yaw": 60, "fov": 50}, {"t": 9, "yaw": -40, "fov": 90}]}]}
    plan = edit.split(clip, edit.split(clip, whole, 3, follow=follow), 7, follow=follow)
    for i, at in ((0, (1, 2.96)), (1, (3, 5, 6.96)), (2, (7, 9))):
        after = edit.aim(clip, plan, i, at[0], b, follow=follow)
        for t in at:
            x, y = seen(plan, t, clip, follow), seen(after, t, clip, follow)
            assert (x["yaw"] - y["yaw"] + 180) % 360 - 180 == pytest.approx(0, abs=0.1) and x["fov"] == pytest.approx(y["fov"], abs=0.1), (i, t)


# --- cuts while the camera swings from one shot to the next ---
SWINGS = {"shots": [{"start": 0, "aim": "me", "yaw": 20}, {"start": 2, "aim": "world", "yaw": 150, "fov": 60, "to": {"yaw": 170}, "transition": 4}, {"start": 8, "aim": "me", "yaw": 10, "transition": 1.5}]}


def way(plan, clip=Turning()):
    return P.solve(clip, plan, follow=P.Follow(clip, {})).values


@pytest.mark.parametrize("t", [2.2, 3.5, 5.9, 6.5])
def test_a_cut_during_a_swing_changes_nothing_you_can_see(t):
    clip, follow = Turning(), P.Follow(Turning(), {})
    cut = edit.split(clip, SWINGS, t, follow=follow)
    twice = edit.split(clip, cut, 5.0, follow=follow)
    some = [cut, twice, edit.move(clip, cut, 2, 4.3), edit.move(clip, cut, 2, 7.5), edit.skip(clip, SWINGS, t, 7, follow=follow), edit.remove(cut, 2), edit.remove(twice, 2)]
    for plan in [*some, P.brief(P.validate(cut, 10))]:
        assert way(plan) == pytest.approx(way(SWINGS), abs=0.05)


def test_a_new_shot_during_a_swing_turns_off_on_the_way():
    clip, follow = Turning(), P.Follow(Turning(), {})
    plan = edit.split(clip, SWINGS, 4.0, {**VIEW, "yaw": -40}, follow=follow)
    now, was = way(plan), way(SWINGS)
    step = np.abs(np.diff(now[:, 0]))
    assert now[:120] == pytest.approx(was[:120], abs=0.05)                                   # nothing hurries before the cut
    assert abs(step[119] - step[118]) < 0.5 and step[118] > 1                                # it neither jumps nor stops
    assert now[156:240, 0] % 360 == pytest.approx(320, abs=0.05)
    hard = {"shots": [{**x, "transition": 0} if x["start"] == 4 else x for x in plan["shots"]]}
    assert way(hard)[:120] == pytest.approx(was[:120], abs=0.05) and way(hard)[120, 0] % 360 == pytest.approx(320, abs=0.05)


def test_a_swing_whose_beginning_was_removed_goes_into_the_rest():
    clip, follow = Turning(), P.Follow(Turning(), {})
    rest = edit.remove(edit.split(clip, SWINGS, 4.0, follow=follow), 1)
    assert [x["start"] for x in rest["shots"]] == [0, 4, 8] and rest["shots"][1]["transition"] == 4 and "goes_on" not in rest["shots"][1]
    first = edit.remove(edit.remove(edit.split(clip, SWINGS, 4.0, follow=follow), 0), 0)
    assert "goes_on" not in first["shots"][0] and P.validate(first, 10)
    turned = edit.split(clip, SWINGS, 4.0, {**VIEW, "yaw": -40}, follow=follow)
    assert way(edit.remove(turned, 2)) == pytest.approx(way(SWINGS), abs=0.05)               # as if the new shot had never been there
    assert "goes_on" not in edit.remove(turned, 1)["shots"][1]


def test_a_swing_that_had_to_hurry_keeps_its_pace_when_it_is_cut():
    clip, follow = Turning(), P.Follow(Turning(), {})
    for late, much in ((2, {"transition": 9}), (7.4, {"transition": 1.2}), (7.4, {})):       # nine seconds in a shot of six, and the usual time in one of 0.6
        shot = {k: v for k, v in SWINGS["shots"][1].items() if k != "transition"}
        short, t = {"shots": [SWINGS["shots"][0], {**shot, **much, "start": late}, SWINGS["shots"][2]]}, late + 0.3
        for pose in (None, {**VIEW, "yaw": -40}):
            until = 300 if pose is None else round(t * 30)
            assert way(edit.split(clip, short, t, pose, follow=follow))[:until] == pytest.approx(way(short)[:until], abs=0.05)


def test_the_mark_of_such_a_cut_is_checked():
    with pytest.raises(ValueError, match="goes_on"):
        P.validate({"shots": [{"start": 0}, {"start": 2, "goes_on": "yes"}]}, 10)
    assert "goes_on" not in P.validate({"shots": [{"start": 0, "goes_on": True}]}, 10)["shots"][0]
    clip, follow = Turning(), P.Follow(Turning(), {})
    cut = edit.split(clip, SWINGS, 5.0, follow=follow)
    assert not [x for x in P.doubts(clip, cut, follow) if "never rests" in x] and P.moments(clip, cut)[2] == pytest.approx(6.3, abs=0.01)      # arrives at 6, four seconds after the swing began


def test_a_fast_swing_is_reported_once_however_often_it_is_cut():
    clip, follow = Turning(), P.Follow(Turning(), {})
    fast = {"shots": [SWINGS["shots"][0], {**SWINGS["shots"][1], "transition": 0.8}, SWINGS["shots"][2]]}
    cut = edit.split(clip, edit.split(clip, fast, 2.3, follow=follow), 2.6, follow=follow)
    said = [x for x in P.doubts(clip, fast, follow) if "swing at" in x]
    assert len(said) == 1 and "calmer" in said[0] and [x for x in P.doubts(clip, cut, follow) if "swing at" in x] == said


def test_following_starts_with_the_subject_in_the_middle():
    follow = P.Follow(Fake(), {"person-1": walker()})
    new = edit.aim(Fake(), MOVING, 0, 2.0, "track", "person-1", follow)
    p = P.solve(Fake(), new, follow=follow)
    assert (p.yaw[60] - (60 * 1.2 - 180) + 180) % 360 - 180 == pytest.approx(0, abs=1)
