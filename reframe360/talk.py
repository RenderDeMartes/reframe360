"""Finding the app when it is running already, and asking it to do something."""
import json
import urllib.error
import urllib.request

from . import settings


def ask(base, action, patience=180, /, **arguments):
    """Runs an action of the running app. base: what `find` returned. patience: seconds."""
    r = urllib.request.Request(base + "api/" + action, json.dumps(arguments).encode(), {"X-Token": settings.load().get("token", ""), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=patience) as a:
            return json.loads(a.read())
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read())["error"]
        except (ValueError, KeyError):
            why = str(e)
        raise ValueError(why) from None


def find():
    """The address of the running app, or None."""
    port = (settings.load().get("running") or {}).get("port")
    if port:
        base = f"http://127.0.0.1:{int(port)}/"
        try:
            ask(base, "here", 3)
            return base
        except (OSError, ValueError):
            pass
    return None
