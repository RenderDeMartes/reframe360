"""Small local window (in the browser): pick clips, let Claude reframe them, watch the result."""
import base64, hashlib, io, json, os, queue, secrets, tempfile, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from . import auto, plan as P, render as R
from .clip import Clip, run

PAGE = (Path(__file__).parent / "app.html")
STATE = Path(os.environ.get("APPDATA", Path.home())) / "reframe360.json"
THUMBS = Path(tempfile.gettempdir()) / "reframe360-thumbs"; drawing, asking = threading.Lock(), threading.Lock()
jobs, order, q, stops = {}, [], queue.Queue(), {}
TOKEN = secrets.token_urlsafe(24)

def settings():
    try: return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError): return {}

def listing(folder):
    out = []
    for p in sorted(x for x in Path(folder).iterdir() if x.suffix.lower() in (".insv", ".insp") and not x.name.startswith("._")):
        o = p.parent / "reframe360"
        out.append({"path": str(p), "name": p.stem, "mb": round(p.stat().st_size / 1e6), "plan": (o / p.stem / "plan.json").is_file(),
                    "exports": [str(x) for x in sorted([*o.glob(p.stem + ".mp4"), *o.glob(p.stem + "_v*.mp4")], key=lambda x: x.stat().st_mtime) if ".part" not in x.name]})
    return out

def thumb(path):
    """Small picture of a clip or finished video and its length, kept in the temp folder."""
    p = Path(path); st = p.stat(); f = THUMBS / (hashlib.sha1(f"{p}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest() + ".json")
    if f.is_file(): return json.loads(f.read_text())
    from . import look
    with drawing:
        if p.suffix == ".mp4":
            secs = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]))
            pic = run(["ffmpeg", "-v", "error", "-ss", f"{secs / 4:.2f}", "-i", str(p), "-frames:v", "1", "-vf", "scale=800:-2", "-q:v", "4", "-f", "mjpeg", "-"])
        else:
            c = Clip(p); secs = c.duration; b = io.BytesIO(); look.view(c, secs / 4, 0, 0, 85, aim="me", w=480, h=270).save(b, "JPEG", quality=82); pic = b.getvalue()
    d = {"img": "data:image/jpeg;base64," + base64.b64encode(pic).decode(), "seconds": round(secs)}
    THUMBS.mkdir(exist_ok=True); f.write_text(json.dumps(d)); return d

def pick(start):
    """The Windows folder chooser."""
    import tkinter; from tkinter import filedialog
    if not asking.acquire(blocking=False): return ""
    try:
        w = tkinter.Tk(); w.withdraw(); w.attributes("-topmost", True)
        try: return os.path.normpath(p) if (p := filedialog.askdirectory(parent=w, initialdir=start or None, mustexist=True, title="Folder with your 360 clips")) else ""
        finally: w.destroy()
    finally: asking.release()

def worker():
    while True:
        path, kind, notes, lang = q.get(); j = jobs[path]
        if j["state"] != "queued": continue
        stop = stops[path] = threading.Event(); j["state"] = "working"
        log = lambda m: j["log"].append(time.strftime("%H:%M:%S ") + m)
        def prog(x):
            j["progress"] = x
            if stop.is_set(): raise RuntimeError("stopped")
        try:
            if kind == "edit": out, j["summary"] = auto.edit_and_export(path, notes, lang or None, log=log, progress=prog, stop=stop)
            else:
                c = Clip(path); out = R.next_output(c); log("exporting"); R.render(c, P.load(c), out, progress=prog)
            j.update(state="done", out=str(out)); log("saved " + Path(out).name)
        except Exception as e: j["state"] = "failed"; log(str(e))

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def ok_host(self): return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")
    def send(self, code, body, ctype="application/json", extra=()):
        if not isinstance(body, bytes): body = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        for k, v in extra: self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        u = urlparse(self.path); a = {k: v[0] for k, v in parse_qs(u.query).items()}
        if not self.ok_host(): return self.send(403, {"error": "forbidden"})
        if u.path == "/": return self.send(200, PAGE.read_bytes().replace(b"__TOKEN__", TOKEN.encode()), "text/html; charset=utf-8")
        if u.path == "/video" and a.get("k") == TOKEN: return self.video(Path(a.get("path", "")))
        self.send(404, {"error": "not found"})
    def video(self, p):
        if p.suffix != ".mp4" or p.parent.name != "reframe360" or not p.is_file(): return self.send(404, {"error": "not found"})
        n = p.stat().st_size; r = self.headers.get("Range", "bytes=0-").replace("bytes=", "").split("-")
        try: a = int(r[0] or 0); b = min(int(r[1]) if len(r) > 1 and r[1] else n - 1, n - 1, a + 8_000_000)
        except ValueError: return self.send(416, {})
        if a >= n: return self.send(416, {})
        with open(p, "rb") as f: f.seek(a); d = f.read(b - a + 1)
        try: self.send(206, d, "video/mp4", [("Content-Range", f"bytes {a}-{b}/{n}"), ("Accept-Ranges", "bytes")])
        except ConnectionError: pass
    def do_POST(self):
        if not self.ok_host() or not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN): return self.send(403, {"error": "forbidden"})
        try:
            a = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            self.send(200, getattr(self, "api_" + self.path.rsplit("/", 1)[-1])(a))
        except Exception as e: self.send(400, {"error": str(e)})
    def api_state(self, a):
        s = settings(); folder = a.get("folder") or s.get("folder", "")
        if folder:
            folder = folder.strip().strip('"')
            if not Path(folder).is_dir(): raise ValueError("That folder does not exist: " + folder)
            if folder != s.get("folder"): STATE.write_text(json.dumps({**s, "folder": folder}), encoding="utf-8")
        return {"folder": folder, "clips": listing(folder) if folder else [], "jobs": {k: {**v, "log": v["log"][-8:]} for k, v in jobs.items()}}
    def api_start(self, a):
        n = 0
        for p in a["paths"]:
            if jobs.get(p, {}).get("state") in ("queued", "working") or not Path(p).is_file(): continue
            jobs[p] = {"state": "queued", "log": [], "progress": 0, "summary": "", "out": "", "kind": a.get("kind", "edit"), "notes": a.get("notes", ""), "language": a.get("language", "")}
            q.put((p, a.get("kind", "edit"), a.get("notes", ""), a.get("language", ""))); n += 1
        return {"queued": n}
    def api_pick(self, a): return {"folder": pick(settings().get("folder"))}
    def api_thumb(self, a): return thumb(a["path"])
    def api_stop(self, a):
        j = jobs.get(a["path"])
        if j and j["state"] == "queued": j["state"] = "stopped"
        elif a["path"] in stops: stops[a["path"]].set()
        return {}
    def api_reveal(self, a):
        p = Path(a["path"])
        if p.parent.name == "reframe360" and p.is_file() and os.name == "nt": os.startfile(p.parent)
        return {}

def main(port=8360, open_browser=True):
    class S(ThreadingHTTPServer): allow_reuse_address = False
    for k in range(20):
        try: srv = S(("127.0.0.1", port + k), H); break
        except OSError: continue
    else: raise SystemExit("no free port")
    threading.Thread(target=worker, daemon=True).start(); url = f"http://127.0.0.1:{srv.server_port}/"
    print(f"reframe360 is running at {url}\nKeep this window open while it works. Close it to quit.", flush=True)
    if open_browser: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
