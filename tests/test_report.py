"""Tests for theremin.audio.report: small rises (plan section 6) and event context."""

from __future__ import annotations

import unittest

import numpy as np

from theremin.audio.report import (
    DEVIATION_BLOCKS,
    PERIOD_S,
    event_context,
    events_deviation,
    format_event_context,
    format_small_rises,
    small_rises,
)
from theremin.audio.stats import LossEvent, summarize


def shifted_schedule(duration_s: float, shifts: dict[float, float], seed: int = 11) -> np.ndarray:
    """Callbacks every period with 0-1 ms jitter; at each time in shifts every
    later callback comes that many blocks later, for good (a partial loss)."""
    rng = np.random.default_rng(seed)
    n = int(duration_s / PERIOD_S)
    t = np.arange(n) * PERIOD_S
    for at, blocks in shifts.items():
        t[t >= at] += blocks * PERIOD_S
    return t + rng.uniform(0.0, 0.001, n)


def summary_of(t: np.ndarray):
    t = t - t[0]
    return summarize(t, np.full(t.size, 2e-4), np.zeros(t.size, np.uint8), np.diff(t), PERIOD_S), t


class SmallRisesTest(unittest.TestCase):
    def test_partial_losses_are_listed_when_events_miss_them(self):
        # Five 0.6-block shifts: none reaches the 0.9 event threshold, LOST ~3.
        # A 0.6-block shift alone is an 8.5 ms interval; at 30 s the callback
        # is also 16 ms late (a > 20 ms interval) and the next three catch up
        # back to back, so the lasting rise stays 0.6.
        shifts = {10.0: 0.6, 20.0: 0.6, 30.0: 0.6, 40.0: 0.6, 50.0: 0.6}
        t = shifted_schedule(60.0, shifts)
        k = int(np.searchsorted(t, 30.0))
        t[k] += 0.016
        t[k + 1:k + 4] = t[k] + np.array([1e-4, 2e-4, 3e-4])
        s, t = summary_of(t)
        self.assertEqual(s.events, [])
        self.assertGreater(events_deviation(s), DEVIATION_BLOCKS)
        rises = small_rises(t)
        self.assertEqual(len(rises), 5)
        for r, at in zip(rises, sorted(shifts)):
            self.assertAlmostEqual(r.t_s, at - float(shifted_schedule(60.0, shifts)[0]), delta=0.05)
        self.assertEqual([r.long_interval for r in rises], [False, False, True, False, False])
        text = format_small_rises(s, t)
        self.assertIn("small rises 0.3-0.9 blk: 5", text)
        self.assertIn("1 next to an interval > 20 ms", text)

    def test_nothing_listed_without_deviation(self):
        s, t = summary_of(shifted_schedule(30.0, {10.0: 0.6}))
        self.assertLessEqual(abs(events_deviation(s)), DEVIATION_BLOCKS)
        self.assertEqual(format_small_rises(s, t), "")

    def test_whole_block_losses_stay_events_not_rises(self):
        s, t = summary_of(shifted_schedule(30.0, {10.0: 2.0, 20.0: 0.5}))
        self.assertEqual(len(s.events), 1)
        self.assertEqual(len(small_rises(t)), 1)


class EventContextTest(unittest.TestCase):
    def test_marker_and_stall(self):
        markers = np.array([5.0, 60.0, 120.0])
        stalls = np.array([[63.0, 0.64], [200.0, 0.2]])
        self.assertEqual(event_context(63.5, markers, stalls), "3.5 s after marker 2; UI stalled 640 ms")
        self.assertEqual(event_context(63.8, markers, stalls), "3.8 s after marker 2; UI stalled 640 ms")
        self.assertEqual(event_context(130.0, markers, stalls), "10.0 s after marker 3")
        self.assertEqual(event_context(2.0, markers, np.empty((0, 2))), "")

    def test_format(self):
        events = [LossEvent(63.5, 1.9), LossEvent(2.0, 1.0)]
        text = format_event_context(events, np.array([5.0, 60.0]), np.array([63.0, 0.64]))
        self.assertIn("t =    63.50 s:   1.9 blk  (3.5 s after marker 2; UI stalled 640 ms)", text)
        self.assertIn("t =     2.00 s:   1.0 blk\n", text + "\n")
        self.assertEqual(format_event_context([], np.empty(0), np.empty((0, 2))), "")


if __name__ == "__main__":
    unittest.main()
