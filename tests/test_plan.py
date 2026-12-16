import numpy as np
import pytest
from scipy.spatial.transform import Rotation as Rot
from reframe360 import plan

class Fake:
    fps, duration, frames = 30.0, 10.0, 300
    def frame(self, t): return int(np.clip(round(t * self.fps), 0, self.frames - 1))
    def cam_track(self, yaw, pitch, smooth=0.5): return np.tile([0, 0, 1.0], (self.frames, 1))

def test_transition_takes_the_short_way_and_lands():
    _, fov, _, o = plan.solve(Fake(), {"shots": [{"start": 0, "aim": "world", "yaw": 170}, {"start": 4, "aim": "world", "yaw": -170, "fov": 60, "transition": 1}]})
    assert abs(o[0, 0] - 170) < 1e-6 and abs(o[-1, 0] - 190) < 1e-6 and fov[-1] == 60
    assert np.abs(np.diff(o[:, 0])).max() < 2

def test_cut_is_instant():
    o = plan.solve(Fake(), {"shots": [{"start": 0}, {"start": 5, "aim": "world", "yaw": 90, "transition": 0}]})[3]
    assert o[149, 0] == 0 and o[150, 0] == 90

@pytest.mark.parametrize("bad", [{}, {"shots": []}, {"shots": [{"start": 1}]}, {"shots": [{"start": 0, "fov": 500}]}, {"shots": [{"start": 0}, {"start": 99}]}, {"shots": [{"start": 0, "x": 1}]}])
def test_bad_plans_are_refused(bad):
    with pytest.raises(ValueError): plan.validate(bad, 10)
