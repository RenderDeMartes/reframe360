"""The studio behind the page: only for this computer, only with the key, and every action answers in words when something is wrong."""
import json
import re
import threading
import urllib.error
import urllib.request
from urllib.parse import quote

import numpy as np
import pytest

from reframe360 import server, track
from reframe360.studio import Studio


class Page:
    """Talks to the server as the page does."""

    def __init__(self, s):
        self.base, self.key = f"http://127.0.0.1:{s.server_port}", s.RequestHandlerClass.studio.token

    def get(self, path, **headers):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, headers=headers), timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def do(self, action, token=None, **arguments):
        r = urllib.request.Request(f"{self.base}/api/{action}", json.dumps(arguments).encode(), {"X-Token": self.key if token is None else token})
        try:
            with urllib.request.urlopen(r, timeout=60) as a:
                data = a.read()
                return 200, data if action in ("solve", "sheet") else json.loads(data)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())["error"]


@pytest.fixture(scope="module")
def page(gl):
    s = server.start(0, Studio(watch=False))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield Page(s)
    s.shutdown()


def test_strangers_stay_out(page, flat):
    path = quote(str(flat.path))
    assert page.get("/")[0] == 200 and page.key.encode() in page.get("/")[1]
    assert page.get("/", Host="evil.example")[0] == 403                        # another web site that points its name at this computer
    assert page.do("work", token="wrong")[0] == 403 and page.get(f"/cams?path={path}")[0] == 403
    assert page.get("/web/%2e%2e/server.py")[0] == 404 and page.get("/web/app.css")[0] == 200
    assert page.get(f"/media?k={page.key}&path={quote(str(flat.path))}")[0] in (400, 404)      # nothing but previews and finished videos


def test_everything_the_page_names_is_there(page):
    kinds = {"js": "text/javascript", "css": "text/css", "glsl": "text/plain", "svg": "image/svg+xml", "woff2": "font/woff2"}
    names = {n for f in server.WEB.iterdir() if f.suffix in (".html", ".css", ".js") for n in re.findall(r"""["'](?:/web|\.)/([\w.-]+)["']""", f.read_text(encoding="utf-8"))}
    assert {"main.js", "core.js", "app.css", "sphere.glsl", "logo-line.svg"} | {f.name for f in server.WEB.glob("*.woff2")} <= names
    for n in names:
        with urllib.request.urlopen(f"{page.base}/web/{n}", timeout=30) as r:
            assert r.headers["Content-Type"].startswith(kinds[n.rsplit(".", 1)[1]]) and r.read(), n


def test_mistakes_are_explained(page, flat):
    path = str(flat.path)
    assert page.do("open", path=path + ".insv")[0] in (400, 404)
    code, text = page.do("save", path=path, plan={"shots": []})
    assert code == 400 and "shot" in text
    code, text = page.do("does_not_exist")
    assert code == 404 and "does_not_exist" in text
    assert page.do("open")[0] == 400


def test_open_change_and_save(page, flat):
    path = str(flat.path)
    code, clip = page.do("open", path=path, prepare=False)
    assert code == 200 and clip["frames"] == flat.frames
    code, new = page.do("split", path=path, plan=clip["plan"], t=1.0, pose=dict(yaw=90, pitch=0, fov=60))
    assert code == 200 and len(new["plan"]["shots"]) == 2
    code, data = page.do("solve", path=path, plan=new["plan"])
    way = np.frombuffer(data, "<f4").reshape(flat.frames, -1)
    assert code == 200 and np.isfinite(way).all()
    assert page.do("save", path=path, plan=new["plan"])[0] == 200
    assert len(page.do("plan", path=path)[1]["plan"]["shots"]) == 2


def test_keyframes_are_added_and_taken_out(page, flat):
    """What a right-click in the picture does: a view here, another one there, and the camera moves in between."""
    path, plan = str(flat.path), {"shots": [{"start": 0, "aim": "world"}]}
    look = dict(pitch=0, roll=0, fov=80, distance=0.8, straight=0)
    plan = page.do("frame", path=path, plan=plan, t=1.0, pose=dict(look, yaw=60), where="key")[1]["plan"]
    keys = plan["shots"][0]["keys"]
    assert [(k["t"], k["yaw"]) for k in keys] == [(0, 0), (1, 60)]
    way = np.frombuffer(page.do("solve", path=path, plan=plan)[1], "<f4").reshape(2, flat.frames, -1)[1][:, 0]
    assert way[0] == 0 and 25 < way[flat.frame(0.5)] < 35 and abs(way[-1] - 60) < 0.1
    late = page.do("move_key", path=path, plan=plan, shot=0, key=0, t=0.5)[1]
    assert late["t"] == pytest.approx(0.5, abs=0.02) and [k["t"] for k in late["plan"]["shots"][0]["keys"]] == [late["t"], 1]
    left = page.do("drop_key", path=path, plan=plan, shot=0, key=0)[1]["plan"]["shots"][0]
    assert [k["yaw"] for k in left["keys"]] == [60] and left["yaw"] == 60
    assert "keys" not in page.do("drop_key", path=path, plan={"shots": [left]}, shot=0, key=0)[1]["plan"]["shots"][0]
    assert page.do("drop_key", path=path, plan=plan, shot=0, key=7) == (400, "there is no such keyframe")


def test_an_edit_can_be_saved_when_its_subject_is_gone(page, flat):
    """Shots of a deleted subject keep their view. Undo may bring them back as they were, and that must not stop the edit from being saved."""
    path, t = str(flat.path), np.arange(0, flat.frames, 5.0)
    track.save(flat, track.Track("dog-1", "Dog", "dog", np.stack([t, 0 * t + 70, 0 * t - 10, 0 * t + 20, 0 * t + 20, 0 * t + 1], 1)))
    old = {"shots": [{"start": 0, "aim": "world"}, {"start": 1, "aim": "track", "track": "dog-1", "fov": 60}]}
    view = lambda plan: np.frombuffer(page.do("solve", path=path, plan=plan)[1], "<f4").reshape(2, flat.frames, -1)[1][flat.frame(1)]
    before = view(old)
    assert before[:2] == pytest.approx([70, -10], abs=1)
    new = page.do("forget", path=path, id="dog-1", plan=old)[1]["plan"]
    assert new["shots"][1]["aim"] != "track" and "track" not in new["shots"][1] and view(new) == pytest.approx(before, abs=0.1)
    assert page.do("save", path=path, plan=new)[0] == 200
    code, text = page.do("save", path=path, plan=old)
    assert code == 400 and "dog-1" in text                                     # a program that names a wrong subject is told so
    code, saved = page.do("save", path=path, plan=old, mend=True)
    assert code == 200 and saved["plan"]["shots"][1]["aim"] != "track" and view(saved["plan"]) == pytest.approx(view(old), abs=0.01)


def test_a_folder_is_listed_with_its_clips(page, flat, camera):
    code, found = page.do("library", folder=str(camera.path.parent))
    assert code == 200 and [c["name"] for c in found["clips"]] == [camera.name]
    code, found = page.do("library", folder=str(flat.path.parent))
    assert code == 200 and [c["name"] for c in found["clips"]] == [flat.name]


def test_export_as_a_job(page, flat):
    import time
    code, r = page.do("export", path=str(flat.path), height=360, start=0, end=1)
    assert code == 200
    for _ in range(300):
        job = next(j for j in page.do("work")[1]["jobs"] if j["id"] == r["job"])
        if job["ended"]:
            break
        time.sleep(0.1)
    assert job["state"] == "done", job["error"]
    size = page.get(f"/media?k={page.key}&path={quote(job['result']['out'])}", Range="bytes=0-9")
    assert size[0] == 206 and len(size[1]) == 10


def test_every_action_is_described(page):
    actions = page.do("help")[1]
    assert len(actions) > 30 and json.dumps(actions).count('""') < 5
