"""What the app remembers between runs, in one small file of the user."""
import json
import os
import threading
from pathlib import Path

FILE = Path(os.environ.get("REFRAME360_SETTINGS") or Path(os.environ.get("APPDATA") or Path.home()) / "reframe360.json")
_lock = threading.Lock()


def load():
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(path, data, indent=None):
    """Never leaves half a file behind, even if the computer stops in the middle."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent), encoding="utf-8")
    os.replace(tmp, path)


def update(**changes):
    with _lock:
        d = {**load(), **changes}
        write_json(FILE, d)
        return d
