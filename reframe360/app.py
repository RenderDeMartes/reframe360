"""The app: the studio in a window of its own, or in the browser."""
import os
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import quote

from . import NAME, server, settings, talk
from .studio import Studio

ID = "RenderDeMartes.360Reframer"
ICON = Path(__file__).parent / "web" / "icon.ico"
BACK, BAR, INK = "#0b0c0e", "#141518", "#ffffff"         # --room, --panel and --ink of the page, so that nothing flashes white
LEAVE = 90                       # seconds without any page before an app without a window ends by itself


def address(base, clip=None):
    return base + (f"#clip={quote(str(Path(clip).resolve()), safe='')}" if clip else "")


def main(port=8360, view="window", clip=None):
    """view: 'window', 'browser', or 'none' (only the server)."""
    if clip and Path(clip).is_dir():
        settings.update(folder=str(Path(clip).resolve()))
        clip = None
    elif clip and not Path(clip).is_file():
        raise SystemExit(f"There is no file {clip}")
    base = talk.find()
    if base:                                             # one is enough: bring it to the front
        if clip:
            talk.ask(base, "show", path=str(Path(clip).resolve()))
        if not talk.ask(base, "front")["window"] and view != "none":
            webbrowser.open(address(base, clip))
        print(f"{NAME} is running already at {base}")
        return
    _announce()
    studio = Studio()
    web = server.start(port, studio)
    base = f"http://127.0.0.1:{web.server_port}/"
    settings.update(running=dict(port=web.server_port, pid=os.getpid()), token=studio.token)
    threading.Thread(target=web.serve_forever, daemon=True, name="web").start()
    print(f"{NAME} is running at {base}", flush=True)
    try:
        if view == "window" and _window(studio, address(base, clip)):
            return
        if view != "none":
            webbrowser.open(address(base, clip))
            print("Close this window, or press Ctrl + C, to end it.", flush=True)
        _stay(studio, forever=view == "none" or bool(sys.stdout and sys.stdout.isatty()))
    except KeyboardInterrupt:
        pass
    finally:
        for j in studio.jobs.list():
            if not j["ended"]:
                studio.jobs.halt(j["id"])
        now = settings.load().get("running") or {}
        if now.get("pid") == os.getpid():
            settings.update(running=None)
        end = time.time() + 4                            # a moment to tidy up half-made files
        while time.time() < end and any(j["state"] == "working" for j in studio.jobs.list()):
            time.sleep(0.1)


def _announce():
    """A sign that the installer looks for, so that it does not replace or remove the app while it runs."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, "360Reframer")


def _stay(studio, forever):
    """Until Ctrl + C, or, without a terminal to press it in, until nobody has had the page open for a while."""
    last = time.time()
    while forever or time.time() - last < LEAVE:
        time.sleep(1)
        if studio.listeners or any(not j["ended"] for j in studio.jobs.list()):
            last = time.time()


def _window(studio, url):
    """Shows the window until it is closed. -> False if this computer cannot"""
    try:
        import webview
    except ImportError:
        return False
    if sys.platform == "win32":
        import ctypes
        try:                                             # its own place in the taskbar, not one shared with Python
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ID)
        except (AttributeError, OSError):
            pass
        from webview.platforms import winforms
        if winforms.renderer != "edgechromium":          # the old Internet Explorer engine cannot draw a sphere
            return False
    place = settings.load().get("window") or {}
    screens = webview.screens
    seen = any(s.x - 8 <= place.get("x", -1e9) < s.x + s.width - 200 and s.y - 8 <= place.get("y", -1e9) < s.y + s.height - 200 for s in screens)
    big = max(screens, key=lambda s: s.width * s.height)
    size = dict(width=min(place.get("width", 1500), big.width), height=min(place.get("height", 900), big.height - 40))
    w = webview.create_window(NAME, url, min_size=(980, 620), background_color=BACK, text_select=True, maximized=place.get("maximized", big.width < 1700), **size, **({"x": place["x"], "y": place["y"]} if seen else {}))
    now = dict(place, maximized=place.get("maximized", big.width < 1700))

    def remember(**k):
        now.update(k)

    def shown():
        _dark(w)

    def front():
        if now.get("minimized"):
            w.restore()
        w.show()
        w.on_top = True
        w.on_top = False
        return True

    def closing():
        live = [j for j in studio.jobs.list() if not j["ended"] and j["kind"] in ("export", "claude", "auto")]
        what = {"export": "An export", "claude": "Claude's edit", "auto": "An automatic edit"}
        if live and not _sure(w, f"{what[live[0]['kind']]} is still running ({live[0]['progress']:.0%}). Close anyway and stop it?"):
            return False
        settings.update(window={k: v for k, v in now.items() if k != "minimized"})
        return True

    def choose(what, start):
        kind, more = (webview.FileDialog.OPEN, {"file_types": ("Colour tables (*.cube)",)}) if what == "cube" else (webview.FileDialog.FOLDER, {})
        got = w.create_file_dialog(kind, directory=start or "", **more)
        return got[0] if got else ""

    w.events.shown += shown
    w.events.closing += closing
    w.events.maximized += lambda: remember(maximized=True, minimized=False)
    w.events.minimized += lambda: remember(minimized=True)
    w.events.restored += lambda: remember(maximized=False, minimized=False)
    w.events.resized += lambda width, height: None if now.get("maximized") or now.get("minimized") else remember(width=int(width), height=int(height))
    w.events.moved += lambda x, y: None if now.get("maximized") or now.get("minimized") or x < -30000 else remember(x=int(x), y=int(y))
    studio.raise_window, studio.chooser = front, choose
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.start(private_mode=False, storage_path=str(Path(tempfile.gettempdir()) / "reframe360-window"), icon=str(ICON) if ICON.is_file() else None)
    return True


def _dark(w):
    """Colours the title bar like the page."""
    try:
        import ctypes
        handle = w.native.Handle.ToInt32()
        number = lambda c: int(c[5:7] + c[3:5] + c[1:3], 16)
        for what, value in ((20, 1), (35, number(BAR)), (36, number(INK))):       # dark buttons, bar, text
            ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, what, ctypes.byref(ctypes.c_int(value)), 4)
    except Exception:                                    # only looks
        pass


def _sure(w, text):
    import ctypes
    return ctypes.windll.user32.MessageBoxW(w.native.Handle.ToInt32(), text, NAME, 0x4 | 0x30 | 0x100) == 6       # yes and no, warning sign, "no" is the default
