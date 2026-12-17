"""Where the tracker gets the time from.

The tracker never reads the time directly. It asks a clock, so tests can use
FakeClock and jump forward instantly instead of really waiting.
"""

import math
import time
from typing import Protocol


class Clock(Protocol):
    """Anything that can say what time it is, in seconds."""

    def now(self) -> float: ...


class SystemClock:
    """The real clock, used outside tests.

    Wall-clock seconds (Unix time), so that later, when several servers share
    runs, they all agree on what "now" means.
    """

    def now(self) -> float:
        return time.time()


class FakeClock:
    """A clock that only moves when a test tells it to."""

    def __init__(self, start: float = 0.0) -> None:
        self._now = start

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError(f"a clock can only move forward by a finite amount, got {seconds!r}")
        self._now += seconds
