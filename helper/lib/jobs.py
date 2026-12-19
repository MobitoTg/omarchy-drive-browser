"""Cancellation tokens and a small priority worker pool.

A pulled card can leave a worker stuck in a read the kernel never finishes. The pool can
abandon those workers (they retire when, if ever, the read returns) and start fresh ones, so
nothing else waits behind them.
"""
import heapq
import itertools
import threading
import time


class Cancelled(Exception):
    pass


class Token:
    def __init__(self, vol=None, group=None):
        self.vol = vol
        self.group = group
        self._ev = threading.Event()

    def cancel(self):
        self._ev.set()

    @property
    def cancelled(self):
        return self._ev.is_set()

    def check(self):
        if self._ev.is_set():
            raise Cancelled()


class Registry:
    """Live tokens, so a group (one folder view) or a whole volume can be cancelled at once."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tokens = set()

    def new(self, vol, group):
        t = Token(vol, group)
        with self._lock:
            self._tokens.add(t)
        return t

    def done(self, t):
        with self._lock:
            self._tokens.discard(t)

    def cancel(self, vol=None, group=None):
        n = 0
        with self._lock:
            for t in list(self._tokens):
                if (vol is None or t.vol == vol) and (group is None or t.group == group):
                    t.cancel()
                    self._tokens.discard(t)
                    n += 1
        return n


class Pool:
    """`submit(prio, vol, token, fn)`: lower prio runs first; cancelled jobs are skipped."""

    def __init__(self, workers=2):
        self._n = workers
        self._cv = threading.Condition()
        self._heap = []
        self._seq = itertools.count()
        self._running = {}          # worker -> (vol, started)
        self._retired = set()
        self._closed = False
        for _ in range(workers):
            self._spawn()

    def _spawn(self):
        t = threading.Thread(target=self._loop, daemon=True)
        t.start()

    def submit(self, prio, vol, token, fn):
        with self._cv:
            heapq.heappush(self._heap, (prio, next(self._seq), vol, token, fn))
            self._cv.notify()

    def pending(self):
        with self._cv:
            return len(self._heap)

    def abandon(self, vol):
        """Replace workers that are inside a job for `vol`; drop its queued jobs."""
        with self._cv:
            self._heap = [e for e in self._heap if e[2] != vol]
            heapq.heapify(self._heap)
            stuck = [w for w, (v, _) in self._running.items() if v == vol]
            for w in stuck:
                self._retired.add(w)
                self._running.pop(w, None)
        for _ in stuck:
            self._spawn()
        return len(stuck)

    def busy(self, vol):
        with self._cv:
            return sum(1 for v, _ in self._running.values() if v == vol)

    def close(self):
        with self._cv:
            self._closed = True
            self._cv.notify_all()

    def _loop(self):
        me = threading.current_thread()
        while True:
            with self._cv:
                while not self._heap and not self._closed:
                    self._cv.wait()
                if self._closed:
                    return
                _, _, vol, token, fn = heapq.heappop(self._heap)
                if token is not None and token.cancelled:
                    continue
                self._running[me] = (vol, time.monotonic())
            try:
                fn()
            except Exception:       # a job must never kill its worker
                pass
            with self._cv:
                self._running.pop(me, None)
                if me in self._retired:
                    self._retired.discard(me)
                    return
