"""Schedule display readbacks independently of GPU submissions."""

import time
from collections import deque
from numbers import Real


class FrameRate:
    """Rolling event rate (presents, published display frames, ...).

    Events older than ``window`` seconds are forgotten, and a stream
    whose newest event is over a second old reports 0 fps so a frozen
    or disconnected session never keeps showing its last live rate.
    """

    def __init__(self, window=2.0, clock=time.monotonic):
        self._window = window
        self._clock = clock
        self._events = deque()

    def mark(self, now=None):
        now = self._clock() if now is None else now
        self._events.append(now)
        self._prune(now)

    def reset(self):
        self._events.clear()

    def _prune(self, now):
        while self._events and now - self._events[0] > self._window:
            self._events.popleft()

    def fps(self, now=None):
        now = self._clock() if now is None else now
        self._prune(now)
        if len(self._events) < 2 or now - self._events[-1] > 1.0:
            return 0.0
        if now - self._events[0] >= 1.0:
            # Steady state: count over the last second. Avoids a
            # catch-up burst reading as a huge instantaneous rate.
            recent = sum(1 for t in self._events if now - t <= 1.0)
            return float(max(recent - 1, 0))
        span = self._events[-1] - self._events[0]
        if span <= 0:
            return 0.0
        return min((len(self._events) - 1) / span, 10000.0)


class ReadbackThrottle:
    def __init__(self, max_hz=60.0, clock=time.monotonic):
        if max_hz is not None and (isinstance(max_hz, bool) or not isinstance(max_hz, Real) or not max_hz >= 0):
            raise ValueError("max_hz must be None or a nonnegative number")
        self._clock = clock
        self._max_hz = max_hz
        self._last = None

    def due(self, now=None):
        if self._last is None or self._max_hz is None:
            return True
        if self._max_hz == 0:
            return False
        if now is None:
            now = self._clock()
        return now - self._last >= 1 / self._max_hz

    def mark(self, now=None):
        self._last = self._clock() if now is None else now
