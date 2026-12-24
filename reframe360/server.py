"""The small web server behind the studio. It only listens on this computer, and every request needs the key."""
import json
import mimetypes
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import library
from .studio import Studio

WEB = Path(__file__).parent / "web"
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8", ".glsl": "text/plain; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2"}
CHUNK = 4_000_000


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    studio: Studio = None

    def log_message(self, *a):
        pass

    # --- answering ---
    def send(self, code, body=b"", kind="application/json", **headers):
        if not isinstance(body, (bytes, bytearray, memoryview)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        if "Cache_Control" not in headers:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, given):
        return secrets.compare_digest((given or "").encode(), self.studio.token.encode())

    def handle(self):
        try:
            super().handle()
        except (ConnectionError, TimeoutError):          # the page was closed
            pass

    # --- reading ---
    def do_GET(self):
        if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):      # keeps other web sites out
            return self.send(403, dict(error="forbidden"))
        u = urlparse(self.path)
        a = {k: v[0] for k, v in parse_qs(u.query).items()}
        parts = [unquote(x) for x in u.path.split("/") if x]
        if not parts:
            page = (WEB / "index.html").read_bytes().replace(b"__TOKEN__", self.studio.token.encode())
            return self.send(200, page, TYPES[".html"], Referrer_Policy="no-referrer", X_Frame_Options="DENY")
        if parts[0] == "web":
            f = WEB.joinpath(*parts[1:]).resolve()
            if WEB.resolve() not in f.parents or not f.is_file():
                return self.send(404, dict(error="not found"))
            return self.send(200, f.read_bytes(), TYPES.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "application/octet-stream", Cache_Control="no-cache")
        if not self.allowed(a.get("k") or self.headers.get("X-Token") or self.headers.get("Authorization", "").removeprefix("Bearer ")):
            return self.send(403, dict(error="forbidden"))
        try:
            what = getattr(self, "get_" + parts[0], None)
            return what(a, *parts[1:]) if what else self.send(404, dict(error="not found"))
        except ConnectionError:
            raise
        except Exception as e:
            self.send(400, dict(error=str(e) or type(e).__name__))

    def get_api(self, a):
        self.send(200, self.studio.help())

    def get_cams(self, a):
        self.send(200, self.studio.cams_bytes(a["path"]), "application/octet-stream")

    def get_join(self, a):
        self.send(200, self.studio.join_bytes(a["path"]), "application/octet-stream")

    def get_photo(self, a):
        self.send(200, self.studio.photo_bytes(a["path"]), "image/jpeg")

    def get_thumb(self, a, name):
        f = library.THUMBS / name
        if f.parent != library.THUMBS or f.suffix != ".jpg" or not f.is_file():
            return self.send(404, dict(error="not found"))
        self.send(200, f.read_bytes(), "image/jpeg", Cache_Control="private, max-age=31536000, immutable")

    def get_view(self, a):
        """One picture: ?path=&t= and optionally yaw, pitch, roll, fov, distance, straight (else the saved edit), w, h, full=1, type=png."""
        import io
        from . import look, plan
        c = self.studio.clip(a["path"])
        f, w, h = c.frame(float(a.get("t", 0))), int(a.get("w", 960)), int(a.get("h", 540))
        pose = {k: float(a[k]) for k in plan.POSE if k in a}
        p = plan.load_or_start(c)
        im = look.still(c, f, (min(w, 7680), min(h, 4320)), p.get("look") if not pose else None, plan.view(**pose) if pose else self.studio.solve(a["path"], p).view(f), full="full" in a)
        b, kind = io.BytesIO(), "png" if a.get("type") == "png" else "jpeg"
        im.save(b, kind.upper(), quality=88)
        self.send(200, b.getvalue(), "image/" + kind)

    def get_lut(self, a):
        """A .cube file as numbers: its size, then red, green, blue in the order of the shader's sheet."""
        import numpy as np
        from .look import read_cube
        cube = read_cube(a["path"])
        n = len(cube)
        self.send(200, np.concatenate([[n], cube.transpose(1, 0, 2, 3).ravel()]).astype("<f4").tobytes(), "application/octet-stream")

    def get_media(self, a):
        """Videos, in the pieces the browser asks for: the preview of an open clip, or something finished."""
        p = Path(a["path"])
        if library.is_made(p):
            f = p
        else:
            c = self.studio.clip(p)
            f = c.small()
        if f is None or not f.is_file():
            return self.send(404, dict(error="not found"))
        kind = {".lrv": "video/mp4", ".mp4": "video/mp4", ".jpg": "image/jpeg", ".png": "image/png", ".srt": "text/plain; charset=utf-8"}[f.suffix.lower()]
        size, asked = f.stat().st_size, self.headers.get("Range")
        first, _, last = (asked or "bytes=0-").removeprefix("bytes=").partition("-")
        try:
            start = int(first) if first else max(0, size - int(last))
            end = min(int(last) if first and last else size - 1, size - 1)
        except ValueError:
            start = size
        if start >= size:
            return self.send(416, dict(error="there is nothing there"), Content_Range=f"bytes */{size}")
        end = min(end, start + CHUNK - 1)
        with open(f, "rb") as h:
            h.seek(start)
            data = h.read(end - start + 1)
        self.send(206, data, kind, Content_Range=f"bytes {start}-{end}/{size}", Accept_Ranges="bytes")

    def get_events(self, a):
        """Everything that happens, as it happens (server-sent events)."""
        q = self.studio.listen()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(b"retry: 1000\n\n")
            quiet = 0.0
            while True:
                if q:
                    kind, data = q.popleft()
                    self.wfile.write(f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode())
                    self.wfile.flush()
                    quiet = 0.0
                else:
                    time.sleep(0.03)
                    quiet += 0.03
                    if quiet > 10:                       # notices when nobody listens any more
                        self.wfile.write(b": still here\n\n")
                        self.wfile.flush()
                        quiet = 0.0
        except (ConnectionError, OSError):
            pass
        finally:
            self.studio.listeners.remove(q)

    # --- doing ---
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        if host not in ("127.0.0.1", "localhost") or not self.allowed(self.headers.get("X-Token") or self.headers.get("Authorization", "").removeprefix("Bearer ")):
            return self.send(403, dict(error="forbidden"))
        name = urlparse(self.path).path.removeprefix("/api/").strip("/")
        try:
            a = json.loads(body or b"{}")
            if not isinstance(a, dict):
                raise ValueError("the body must be a JSON object")
            if name == "sheet":                          # many small frames of a plan on one picture, for the timeline
                return self.send(200, self.studio.sheet_bytes(**a), "image/jpeg")
            if name == "solve":
                return self.send(200, self.studio.solved_bytes(a["path"], a["plan"]), "application/octet-stream")
            self.send(200, self.studio.call(name, a))
        except ConnectionError:
            raise
        except LookupError as e:
            self.send(404, dict(error=str(e)))
        except Exception as e:
            self.send(400, dict(error=str(e) or type(e).__name__))


def start(port=8360, studio=None):
    """-> server, listening on the first free port from `port` on."""
    class Server(ThreadingHTTPServer):
        allow_reuse_address = False
        daemon_threads = True
        request_queue_size = 64

        def handle_error(self, request, address):
            pass
    handler = type("StudioHandler", (Handler,), dict(studio=studio or Studio()))
    for k in range(30):
        try:
            return Server(("127.0.0.1", port + k), handler)
        except OSError:
            continue
    raise RuntimeError("no free port")
