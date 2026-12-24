"""The join between the lenses, on a made-up camera inside a painted ball one metre away: near enough for a clear double picture."""
import numpy as np
import pytest

import made
from reframe360 import look, stitch
from reframe360.lens import Lens

TRUE = np.degrees(made.BASE / made.DEPTH)                 # parallax between the lenses


@pytest.fixture(scope="module")
def join(camera):
    return stitch.estimate(camera)


def both(clip, cut, move, f=20):
    """Grey values of both lenses along the cut, each moved by half the parallax. Written without the graphics card, on purpose."""
    import cv2
    lens, pictures = Lens(clip.meta, clip.size), clip.pictures(f, proxy=False)
    out, phi = [], np.radians(stitch.PHI)
    for i in (0, 1):
        e = np.radians(cut + (-0.5 if i == 0 else 0.5) * move)
        d = np.stack([np.cos(e) * np.cos(phi), np.cos(e) * np.sin(phi), np.sin(e)], -1)
        x, y = lens.project(d, i)
        grey = np.frombuffer(pictures[i][0], np.uint8).reshape(clip.size, clip.size).astype(np.float32)
        out.append(cv2.remap(cv2.GaussianBlur(grey, (3, 3), 0), (x - 0.5).astype(np.float32), (y - 0.5).astype(np.float32), cv2.INTER_LINEAR).ravel())
    return out


def test_directions_and_pictures_are_opposites():
    from reframe360 import insv
    lens = Lens(insv.fields(made.meta(1)), 832, fix=[3, -2, 0.1, -0.05, 0.08, 0.001])
    d = np.random.default_rng(1).normal(size=(500, 3))
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    for i, side in ((0, 1), (1, -1)):
        near = d[d[:, 2] * side > 0]
        assert np.abs(lens.rays(*lens.project(near, i), i) - near).max() < 1e-6


def test_the_distance_is_found(camera, join):
    sees = join.move[5:-5]
    low, high = stitch.limits()
    room = high - low > 6                                 # where the camera's own body leaves a choice
    assert abs(np.median(sees[:, room]) - TRUE) < 0.15
    assert np.mean(np.abs(sees[:, room] - TRUE) < 0.4) > 0.9


def test_both_lenses_show_the_same_at_the_cut(camera, join):
    """This is what bleeding is: two pictures of one thing where the lenses meet."""
    at = join.at(20)
    a, b = both(camera, at["cut"], join.move[20 // join.every])
    c, d = both(camera, at["cut"], 0 * at["cut"])
    joined, plain = np.abs(a - b).mean(), np.abs(c - d).mean()
    assert joined < 0.35 * plain and joined < 6


def test_the_world_stays_put_and_has_no_seam(camera, join):
    """The camera turns, the picture of the ball does not. Straight across the join it matches the ball as well as elsewhere."""
    first = camera.att[0].apply([0, 0, 1])
    turn = np.degrees(np.arctan2(first[0], first[2]))
    for t in (0.3, 1.5):
        for yaw in (0.0, 92.0):                           # the middle of the front lens, and across the join
            im = np.asarray(look.view(camera, t, yaw, 5, fov=50, distance=0, w=640, h=360, proxy=False)).astype(np.float32).mean(-1)
            half = np.tan(np.radians(25))
            y, x = np.mgrid[0:360, 0:640]
            ray = np.stack([(x + 0.5 - 320) / 180 * half, (y + 0.5 - 180) / 180 * half, np.ones_like(x, float)], -1)
            p, q = np.radians(5), np.radians(yaw - turn)
            ray = ray @ np.array([[1, 0, 0], [0, np.cos(p), -np.sin(p)], [0, np.sin(p), np.cos(p)]]).T
            ray = ray @ np.array([[np.cos(q), 0, np.sin(q)], [0, 1, 0], [-np.sin(q), 0, np.cos(q)]]).T
            truth = made.seen(ray)
            off = np.abs(im - truth)
            assert np.median(off) < 7, (t, yaw)


AT = np.arange(stitch.PLACES) * 360 / stitch.PLACES


def stray(front, back, beside=None, where=None, n=30, lamps=1.0):
    """What the join takes for stray light when the lenses show these colours (0..255) at the cut, `where`: only at these angles.
    `beside`: the back lens a few degrees away from the cut. `lamps`: how bright the things are that both lenses see elsewhere.
    -> by angle, more in the front lens in linear light"""
    light = np.ones((n, 3, stitch.PLACES, 8), np.float32)
    light[..., :3] = light[..., 3:6] = 0.02
    where = slice(None) if where is None else where
    light[:, :, where, :3] = (np.array(front) / 255) ** 2
    light[:, :, where, 3:6] = (np.array(back) / 255) ** 2
    if beside is not None:
        light[:, 1:, where, 3:6] = (np.array(beside) / 255) ** 2
    flat = np.zeros((n, stitch.NP), np.float32)
    unknown = np.zeros((n, stitch.PLACES, 7), np.float32)
    lamps = np.full((n, 2, stitch.PLACES, 3), lamps, np.float16)
    return stitch._finish(flat, flat + 0.5, flat + 1, flat + 3, unknown, light, lamps, 10.0)[-1][n // 2]


@pytest.mark.parametrize("n", [1, 30, 2050])               # long clips are worked through in slices
def test_stray_light_in_one_lens_is_found(n):
    found = stray([20, 20, 20], [40, 50, 120], n=n)
    assert np.allclose(found, [(20 ** 2 - b ** 2) / 255 ** 2 for b in (40, 50, 120)], atol=0.006)


def test_stray_light_comes_from_something_bright():
    """A sleeve close to one lens looks lighter than the dark coat that the other lens sees. Without a lamp or a window there is no stray light."""
    assert np.abs(stray([20, 20, 20], [120, 110, 100], lamps=0.0)).max() < 0.005


def test_an_outline_is_not_taken_for_stray_light():
    """A hand in one lens and the floor in the other: right at the cut only, or wider, but only over a few degrees round the ring,
    or an arm all along where the stick is."""
    assert np.abs(stray([200, 150, 130], [80, 75, 80], beside=[200, 150, 130])).max() < 0.01
    for middle in (120, 200, 330):
        assert np.abs(stray([200, 150, 130], [80, 75, 80], where=np.abs(AT - middle) < 6)).max() < 0.03, middle
    assert np.abs(stray([200, 150, 130], [20, 20, 20], where=np.abs(AT - 90) < 34)).max() < 0.01


def test_the_glass_differs_a_little_and_always_alike():
    """A lens that shows all things 6 % darker is made to match, one that sees a different thing somewhere is not."""
    n = 30
    colour = np.ones((n, stitch.PLACES, 7), np.float32)
    colour[..., :3] = 0.5 + 0.2 * np.sin(np.radians(AT))[:, None]
    colour[..., 3:6] = colour[..., :3] / 1.06
    colour[:, np.abs(AT - 90) < 30, 3:6] = 0.9                                    # a hand
    tone, hue = stitch._glass(colour, np.zeros((n, stitch.NP), np.float32), 10.0)
    assert np.allclose(tone, np.log(1.06), atol=0.005) and np.abs(hue).max() < 0.04
    assert np.abs(hue[np.abs(np.arange(stitch.HUES) * 360 / stitch.HUES - 90) > 60]).max() < 0.01


def test_white_stays_white_and_dark_walls_meet(camera, join):
    """Light in the back lens: a burnt-out sky must not turn grey where it is taken away, and a dark wall must look the same in both."""
    low, high = (16, 235) if camera.limited else (0, 255)
    chroma = np.full((camera.size // 2, camera.size), 128, np.uint8)
    at = dict(join.at(20), tone=np.zeros(3), hue=np.zeros((stitch.HUES, 3)), haze=np.full((stitch.HUES, 3), -0.2))
    with camera.stage(proxy=False) as st:
        st.set_join(at)

        def shown(front, back):
            st.load(*[(np.full((camera.size, camera.size), round(low + v * (high - low)), np.uint8), chroma) for v in (front, back)])
            return np.frombuffer(st.draw(np.tile(np.eye(3), (9, 1, 1)), size=(512, 256), pano=True), np.uint8).reshape(256, 512, 3).astype(int)
        assert shown(1.0, 1.0).min() >= 254
        wall = shown(0.2, (0.2 ** 2 + 0.2) ** 0.5)
    row, middle = wall[128, :, 1], (np.arange(512) + 0.5) / 512 * 360 - 180       # along the horizon the lenses meet left and right
    edge = np.abs(np.abs(middle) - 90) < 4
    assert np.abs(np.diff(row)).max() <= 4 and 80 < row[edge].min() and row[edge].max() < 95
    assert abs(row[np.abs(middle) < 40].mean() - 51) < 2                          # far from the edge nothing changes


def test_no_edge_is_left_by_stray_light(camera):
    """The back lens sees a glow, as when a lamp shines into it. The place where the lenses meet must not show."""
    def lit(luma, first=0, black=0, white=255):
        """first: the column of the picture where the back lens starts."""
        luma = np.array(luma, float)
        n = len(luma)
        y, x = (np.mgrid[0:n, 0:n] + 0.5) / n - 0.5
        luma[:, first:] += 70 * (white - black) / 255 * np.exp(-((x - 0.42) ** 2 + (y + 0.1) ** 2) / 0.12)
        luma[:, first:][(x - 0.2) ** 2 + (y + 0.05) ** 2 < 0.06 ** 2] = white                     # the lamp itself
        return np.clip(luma, 0, white).astype(np.uint8)

    every, (w, h) = stitch.spacing(camera), (1024, 512)
    with camera.stage() as st:
        frames = ((f, [(lit(luma, len(luma)), chroma)]) for f, [(luma, chroma)] in camera.proxy_frames(every))
        raw = stitch.measure_frames(st, camera, frames)
    front, back = raw[-1].astype(float).max((0, 2, 3))
    assert back > front + 0.1                                                      # only the back lens sees the lamp
    out = stitch._finish(*raw, camera.fps / every)
    plain, evened = stitch.Join(every, *out[:3], *(0 * x for x in out[3:])), stitch.Join(every, *out)

    a, b = np.meshgrid((np.arange(w) + 0.5) / w * 360 - 180, (np.arange(h) + 0.5) / h * 180 - 90)
    a, b = np.radians(a), np.radians(b)
    up, phi = np.degrees(np.arcsin(np.cos(a) * np.cos(b))), np.degrees(np.arctan2(np.sin(b), np.sin(a) * np.cos(b))) % 360
    cut = np.interp(phi, stitch.PHI, plain.at(20)["cut"], period=360)
    sides = [(up > cut + 0.8) & (up < cut + 2.5), (up < cut - 0.8) & (up > cut - 2.5)]
    front, (luma, chroma) = camera.pictures(20, False)
    glowing = front, (lit(np.frombuffer(luma, np.uint8).reshape(camera.size, camera.size), 0, *((16, 235) if camera.limited else ())), chroma)
    with camera.stage(proxy=False) as st:
        def shown(pictures, join):
            st.load(*pictures)
            st.set_join(join.at(20))
            return np.frombuffer(st.draw(np.tile(np.eye(3), (9, 1, 1)), size=(w, h), pano=True), np.uint8).reshape(h, w, 3).mean(-1)

        def edge(join):
            """How much the picture jumps from one side of the cut to the other, by angle, apart from what is really there."""
            more = shown(glowing, join) - truth
            return np.array([np.abs(np.subtract(*(more[s & (np.abs(phi - p) < 5)].mean() for s in sides))) for p in (*range(5, 40, 10), *range(145, 360, 10))])
        truth = shown((front, (luma, chroma)), plain)
        before, after = edge(plain), edge(evened)
    assert before.max() > 40 and after.max() < 0.3 * before.max() and after.mean() < 4


def test_the_way_from_the_cut_to_the_rest_is_smooth():
    move = 2 + np.sin(np.arange(stitch.NP) * 0.2)
    m = stitch.melt(move)
    assert np.allclose(m[0], move / 2, atol=1e-6) and np.allclose(m[-1], 0, atol=1e-6)
    assert np.all(np.abs(np.diff(m, axis=0)).max(1) < 0.25)


def test_a_join_can_be_kept(tmp_path, join):
    join.save(tmp_path / "join.npz")
    again = stitch.Join.load(tmp_path / "join.npz")
    assert len(again) == len(join) and np.abs(again.cut - join.cut).max() < 0.006 and np.abs(again.move - join.move).max() < 0.006
