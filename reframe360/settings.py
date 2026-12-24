"""What the app remembers between runs, in one small file of the user. The app and the tools for Claude are separate programs that share it."""
import contextlib
import functools
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

# In the home folder, not in AppData: Windows gives all programs that the Claude app starts a private copy of AppData, so they would never see what the app writes there.
FILE = Path(os.environ.get("REFRAME360_SETTINGS") or Path.home() / ".reframe360.json")
OLD = None if os.environ.get("REFRAME360_SETTINGS") else Path(os.environ.get("APPDATA") or Path.home()) / "reframe360.json"      # up to version 1.1.0
_lock = threading.Lock()


def _patiently(do, seconds=2.0):
    """Windows refuses to open or replace a file that another program has in its hands. That is over in a moment, so it is tried again."""
    end = time.monotonic() + seconds
    while True:
        try:
            return do()
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.005)


@contextlib.contextmanager
def _alone():
    """Changes to the file are made one after the other, also those of several programs."""
    with _lock, open(Path(tempfile.gettempdir()) / "reframe360.lock", "ab") as f:
        if sys.platform != "win32":
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)                # ends with the file
            yield
            return
        import msvcrt
        here = lambda how: (f.seek(0), msvcrt.locking(f.fileno(), how, 1))
        with contextlib.suppress(PermissionError):       # somebody who hangs must not stop everybody else
            _patiently(lambda: here(msvcrt.LK_NBLCK))
        try:
            yield
        finally:
            with contextlib.suppress(PermissionError):
                here(msvcrt.LK_UNLCK)


def _packaged():
    """Does this program see a private copy of AppData? So does everything that was started by an app that came to Windows as a package."""
    if sys.platform != "win32":
        return False
    import ctypes
    return ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(ctypes.c_uint32(0)), None) != 15700       # 15700: it does not belong to a package


def _read(path):
    try:
        d = json.loads(_patiently(lambda: path.read_text(encoding="utf-8")))
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


@functools.cache
def _take_over():
    """Brings along what a version up to 1.1.0 remembered. A private copy stays where it is: it may be out of date."""
    if OLD and OLD.is_file() and not _packaged():
        with contextlib.suppress(OSError), _alone():
            write_json(FILE, {**_read(OLD), **_read(FILE)})
            OLD.unlink()


def load():
    _take_over()
    try:
        return _read(FILE)
    except OSError:
        return {}


def write_json(path, data, indent=None):
    """Never leaves half a file behind, even if the computer stops in the middle."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent), encoding="utf-8")
    try:
        _patiently(lambda: os.replace(tmp, path))
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def update(**changes):
    _take_over()
    with _alone():
        d = {**_read(FILE), **changes}
        write_json(FILE, d)
        return d
