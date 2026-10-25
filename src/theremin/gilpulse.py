"""GIL pulse (Phase 2): does hand tracking hold the GIL? Measured without a sound card.

A thread sleeps PULSE_S (1 ms) in a loop and records how late it wakes up.
Waking up needs the GIL; if inference held it, the wake-ups that fall into
an inference would be late by up to the inference time. The analysis
compares the lateness inside and outside the inference intervals
(theremin.hand_analysis.pulse_summary).

The pulse competes for the GIL itself (owner, 2026-10-25): it is off in the
silent-audio-engine run (scenario f; there the callback intervals and LOST
are the GIL indicator) and its own cost is measured once with the "ab"
schedule, which switches it on and off every `period_s`, so the inference
time with and without the pulse comes from the same run.

Recording: preallocated arrays (start time, lateness); recording stops when
they are full (counted), the thread keeps no Python lists.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Callable, NamedTuple

import numpy as np

PULSE_S = 0.001
IDLE_S = 0.050          # sleep while the schedule says "off"
MODES = ("on", "off", "ab")
AB_PERIOD_S = 10.0


class PulseSchedule(NamedTuple):
    mode: str = "on"
    t0: float = 0.0
    period_s: float = AB_PERIOD_S

    def enabled_at(self, t) -> np.ndarray | bool:
        """True while the pulse runs; "ab" starts with "on" at t0."""
        if self.mode == "on":
            return np.ones_like(t, dtype=bool) if isinstance(t, np.ndarray) else True
        if self.mode == "off":
            return np.zeros_like(t, dtype=bool) if isinstance(t, np.ndarray) else False
        k = np.floor((np.asarray(t, dtype=np.float64) - self.t0) / self.period_s)
        on = (k.astype(np.int64) % 2) == 0
        return on if isinstance(t, np.ndarray) else bool(on)


class GilPulse(threading.Thread):
    def __init__(self, schedule: PulseSchedule, capacity: int,
                 clock: Callable[[], float] = time.perf_counter,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        super().__init__(name="gil-pulse", daemon=True)
        if schedule.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.schedule = schedule
        self.clock = clock
        self.sleep = sleep
        self.t_start = np.full(capacity, math.nan)
        self.lateness = np.full(capacity, math.nan)
        self.n = 0
        self.dropped = 0
        self._halt = threading.Event()

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        if self.schedule.mode == "off":
            return
        cap = self.t_start.size
        while not self._halt.is_set():
            t0 = self.clock()
            if not self.schedule.enabled_at(t0):
                self.sleep(IDLE_S)
                continue
            self.sleep(PULSE_S)
            t1 = self.clock()
            if self.n < cap:
                self.t_start[self.n] = t0
                self.lateness[self.n] = t1 - t0 - PULSE_S
                self.n += 1
            else:
                self.dropped += 1

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        return self.t_start[:self.n].copy(), self.lateness[:self.n].copy()
