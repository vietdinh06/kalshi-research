"""Read-only client for Kalshi public market data. GET only, no credentials."""
import re, threading, time
import httpx
from .config import API


PUBLIC = re.compile(r"/(markets|events|series|historical|exchange|milestones|structured_targets|multivariate_event_collections)(/[A-Za-z0-9_.-]+)*")


class Limiter:
    """Shared request pacing: slows on 429, recovers gradually."""
    def __init__(self, rate=12.0, lo=2.0, hi=18.0):
        self.rate, self.lo, self.hi = rate, lo, hi
        self.next, self.lock = 0.0, threading.Lock()

    def wait(self):
        with self.lock:
            t = max(time.monotonic(), self.next)
            self.next = t + 1 / self.rate
        time.sleep(max(0, t - time.monotonic()))

    def ok(self):
        with self.lock:
            self.rate = min(self.hi, self.rate + 0.01)

    def pause(self, s):
        with self.lock:
            self.next = max(self.next, time.monotonic() + s)

    def limited(self):
        with self.lock:
            self.rate = max(self.lo, self.rate * 0.8)
            self.next = max(self.next, time.monotonic() + 1.0)


class Kalshi:
    def __init__(self, rate=12.0):
        self.http = httpx.Client(timeout=30, limits=httpx.Limits(max_connections=16))
        self.lim = Limiter(rate)

    def get(self, path, **params):
        if not PUBLIC.fullmatch(path) or ".." in path:
            raise ValueError(f"Not a public market-data path: {path!r}")
        err = None
        for k in range(20):
            self.lim.wait()
            try:
                r = self.http.get(API + path, params=params)
            except httpx.TransportError as e:
                err = e
                time.sleep(1 + k)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                err = f"HTTP {r.status_code}"
                self.lim.limited()
                time.sleep(min(5, 0.5 * (k + 1)))
                continue
            if r.status_code == 404:
                return None
            r.raise_for_status()
            left, cost = r.headers.get("x-ratelimit-remaining"), r.headers.get("x-ratelimit-cost")
            if left and cost and float(left) < 2 * float(cost):
                self.lim.pause(min(3.0, float(r.headers.get("x-ratelimit-reset", 1)) / 4))
            self.lim.ok()
            return r.json()
        raise RuntimeError(f"{path}: {err}")

    def pages(self, path, key, **params):
        cur = None
        while True:
            j = self.get(path, **params, **({"cursor": cur} if cur else {}))
            yield from j[key]
            cur = j.get("cursor")
            if not cur or not j[key]:
                return
