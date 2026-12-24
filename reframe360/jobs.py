"""Work that takes a while: one queue ("lane") for each kind, so that a long export never holds up the analysis of the next clip."""
import itertools
import threading
import time
import traceback

LANES = ("analyse", "listen", "export", "claude")
KEEP = 60                    # finished jobs to remember


class Job:
    def __init__(self, id, kind, path, lane, work, title, key, tell):
        self.id, self.kind, self.path, self.lane, self.work, self.title, self.key = id, kind, path, lane, work, title, key
        self.state, self.progress, self.note, self.log, self.result, self.error = "queued", 0.0, "", [], None, ""
        self.stop, self.made, self.ended = threading.Event(), time.time(), None
        self._tell, self._last = tell, 0.0

    def report(self, x):
        """How far it is, 0..1. Also the place where a job notices that it should stop."""
        if self.stop.is_set():
            raise RuntimeError("stopped")
        self.progress = float(x)
        if time.time() - self._last > 0.15:
            self._last = time.time()
            self._tell("job", job=self.info())

    def say(self, text):
        self.note = text
        self.log.append(time.strftime("%H:%M:%S ") + text)
        self._tell("job", job=self.info())

    def info(self):
        return dict(id=self.id, kind=self.kind, path=self.path, title=self.title, state=self.state, progress=round(self.progress, 4), note=self.note,
                    log=self.log[-40:], result=self.result, error=self.error, made=self.made, ended=self.ended)


class Jobs:
    def __init__(self, tell=lambda kind, **data: None):
        self.tell, self.all, self.count = tell, {}, itertools.count(1)
        self.waiting = {lane: [] for lane in LANES}
        self.change = threading.Condition()
        for lane in LANES:
            threading.Thread(target=self._run, args=(lane,), daemon=True, name=f"lane {lane}").start()

    def add(self, kind, path, work, lane="analyse", title="", key=None, first=False):
        """work: called with the Job, returns something JSON can hold. key: a job with the same key that is not finished yet is
        returned instead of starting it twice. first: ahead of everything that is still waiting."""
        with self.change:
            if key:
                for j in self.all.values():
                    if j.key == key and j.state in ("queued", "working"):
                        return j
            j = Job(next(self.count), kind, str(path or ""), lane, work, title, key, self.tell)
            self.all[j.id] = j
            self.waiting[lane].insert(0, j) if first else self.waiting[lane].append(j)
            for old in [k for k, v in self.all.items() if v.ended][:-KEEP]:
                del self.all[old]
            self.change.notify_all()
        self.tell("job", job=j.info())
        return j

    def _run(self, lane):
        while True:
            with self.change:
                while not self.waiting[lane]:
                    self.change.wait()
                j = self.waiting[lane].pop(0)
                j.state = "working"
            self.tell("job", job=j.info())
            try:
                j.result = j.work(j)
                j.state, j.progress = "done", 1.0
            except Exception as e:
                j.state = "stopped" if j.stop.is_set() else "failed"
                j.error = "" if j.stop.is_set() else str(e) or type(e).__name__
                if j.state == "failed":
                    j.log.append("".join(traceback.format_exception(e))[-1500:])
            j.ended = time.time()
            self.tell("job", job=j.info())

    def halt(self, id):
        with self.change:
            j = self.all.get(int(id))
            if j is None:
                raise ValueError("there is no such job")
            j.stop.set()
            if j in self.waiting[j.lane]:
                self.waiting[j.lane].remove(j)
                j.state, j.ended = "stopped", time.time()
        self.tell("job", job=j.info())
        return j

    def drop(self, test):
        """Forgets waiting jobs nobody needs any more."""
        with self.change:
            for lane in LANES:
                for j in [j for j in self.waiting[lane] if test(j)]:
                    self.waiting[lane].remove(j)
                    j.state, j.ended = "stopped", time.time()
                    self.all.pop(j.id, None)
                    self.tell("job", job={**j.info(), "gone": True})

    def forget(self, ids=None):
        with self.change:
            for k in [k for k, v in self.all.items() if v.ended and (ids is None or k in ids)]:
                del self.all[k]

    def list(self):
        with self.change:
            return [j.info() for j in self.all.values()]

    def wait(self, id, seconds=None):
        """Until the job is over, or some seconds have passed."""
        j, end = self.all[int(id)], None if seconds is None else time.time() + seconds
        while j.ended is None and (end is None or time.time() < end):
            time.sleep(0.05)
        return j
