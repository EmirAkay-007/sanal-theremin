"""Callback diagnostics: a preallocated ring the audio callback writes, and a
collector thread that drains it.

Direction of data (docs/plan-faz0-faz1.md, section 3.2, "reverse direction"):
the callback is the only writer of the ring, the collector the only reader.
No lock: the callback first writes the entry at index count % capacity and
only then increments count, so an entry below count is complete. If the
reader falls more than one ring behind, entries are overwritten; the reader
notices it (count moved past its start by more than the capacity) and
reports them as lost instead of returning mixed data.

Per callback the ring holds:
  t_enter    time.perf_counter() at callback entry, seconds
  duration   time spent inside the callback, seconds
  underflow  1 if PortAudio flagged output_underflow for this callback

The interval between callbacks (t_enter differences) shows waiting for the
GIL, which happens before the callback body starts and does not show up in
the duration (docs/kararlar.md, addition 3 of 2026-10-19).

Lost blocks (docs/kararlar.md, PR #4 review): PortAudio's WASAPI host API did
not raise output_underflow when the GIL load made the stream skip blocks
(Windows, 2026-10-19), so the B acceptance criterion counts them from the
entry times instead: blocks expected from the elapsed time minus callbacks
that happened (count_blocks; since 2026-10-25 as the rise of the deficit
floor between the first and the last 1 s, see BlockCount). Loss events
(loss_events) say when it happened: the moments the deficit rose for good
by at least one block.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np

# 2^15 callbacks = 175 s at 48000 / 256 = 187.5 callbacks per second; the
# collector drains every 0.5 s, so it would have to stall for minutes to lose
# entries. 3 arrays x 32768 entries ~ 0.56 MB.
DEFAULT_CAPACITY = 1 << 15


class CallbackRing:
    def __init__(self, capacity: int = DEFAULT_CAPACITY) -> None:
        if capacity <= 0 or capacity & (capacity - 1):
            raise ValueError("capacity must be a power of two")
        self.capacity = capacity
        self._mask = capacity - 1
        self.t_enter = np.zeros(capacity)
        self.duration = np.zeros(capacity)
        self.underflow = np.zeros(capacity, dtype=np.uint8)
        self.count = 0

    def push(self, t_enter: float, duration: float, underflow: bool) -> None:
        """Called from the audio callback: three element stores, one increment."""
        i = self.count & self._mask
        self.t_enter[i] = t_enter
        self.duration[i] = duration
        self.underflow[i] = underflow
        self.count += 1

    def read(self, start: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, int, int]:
        """Copy the entries [start, count). Reader side, allocates.

        Returns (t_enter, duration, underflow, next_start, lost); lost counts
        entries that were overwritten before or while they were copied.
        """
        end = self.count
        lo = max(start, end - self.capacity)
        idx = np.arange(lo, end) & self._mask
        t = self.t_enter[idx]
        d = self.duration[idx]
        u = self.underflow[idx]
        # Entries the writer may have reached again during the copy.
        clobbered = min(max(0, self.count - self.capacity - lo), end - lo)
        lost = (lo - start) + clobbered
        return t[clobbered:], d[clobbered:], u[clobbered:], end, lost


# Start-up is left out of the block count: when the stream starts, PortAudio
# may call the callback several times in a row to fill the device buffer.
DEFAULT_SKIP_START_S = 1.0
# A late callback that the following ones make up for within this window is
# not a loss (loss events); LOST is counted between the floors of such
# windows at both ends of a run.
EVENT_WINDOW_S = 1.0


@dataclass
class BlockCount:
    """Callbacks expected from the elapsed time vs callbacks that happened.

    deficit[k] = (t[k] - t[a]) / period - (k - a) from an anchor callback a,
    the first one skip_start_s after the first callback. A lost block raises
    the deficit for good; a late callback raises it until the next ones catch
    up. Since 2026-10-25 (docs/kararlar.md, "LOST taban yöntemi") lost is
    counted between floors, as the loss events are:

      lost = floor of the last window - floor of the first window after
             the anchor (window = EVENT_WINDOW_S of callbacks, floor = the
             smallest deficit in it), minus unrecorded callbacks.

    Before, lost was the deficit of the last callback (expected - delivered
    with expected = (t_last - t_anchor) / period + 1): single end-point
    callbacks, whose place in WASAPI's bursts biased it (Phase 1 C, Emir:
    -1.25 on average without losses in session 1, 1.3 below the loss events
    in session 2). That count is kept as lost_endpoint, and

      lost_endpoint = lost + last_above_floor - anchor_above_floor.

    Runs too short for two windows after the anchor use the end-point count
    (method "endpoint"). A loss inside the last window is not counted by the
    floor method (as for loss events, the last window is not searched).
    A constant offset in every scenario, including idle, would be the sound
    card clock running at a different rate than perf_counter (lost_ppm shows
    its size), not a loss.
    """

    anchor_s: float
    span_s: float
    expected: float
    delivered: int
    lost: float
    period_s: float
    lost_endpoint: float = 0.0
    method: str = "endpoint"
    anchor_above_floor: float = 0.0     # blocks: how late the anchor is against its window's floor
    last_above_floor: float = 0.0       # blocks: the same for the last callback
    end_floor_drop: float = 0.0         # floor of the window before the last one minus the last one's
    end_floor_before_last_s: float = 0.0    # where the last window's floor is, before the last callback

    @property
    def lost_s(self) -> float:
        return self.lost * self.period_s

    @property
    def lost_ppm(self) -> float:
        return 1e6 * self.lost / self.expected if self.expected > 0 else float("nan")


def _anchor(t_enter: np.ndarray, skip_start_s: float) -> int:
    n = int(t_enter.size)
    a = int(np.searchsorted(t_enter, t_enter[0] + skip_start_s))
    return 0 if a >= n - 1 else a        # run shorter than the skip: count from the start


def window_callbacks(period_s: float, window_s: float) -> int:
    """Callbacks in a window of window_s (the floor window of loss events and LOST)."""
    return max(2, int(round(window_s / period_s)))


def count_blocks(t_enter: np.ndarray, period_s: float, skip_start_s: float = DEFAULT_SKIP_START_S,
                 unrecorded: int = 0, window_s: float | None = None) -> BlockCount:
    """Block accounting over callback entry times (seconds, any origin).

    unrecorded: callbacks that ran but whose ring entries were lost; they
    count as delivered. Only the windows at both ends are evaluated, so this
    is cheap enough for the live counter of the mouse theremin.
    """
    n = int(t_enter.size)
    if n < 2:
        return BlockCount(0.0, 0.0, float(n), n, 0.0, period_s, lost_endpoint=0.0)
    a = _anchor(t_enter, skip_start_s)
    span = float(t_enter[-1] - t_enter[a])
    expected = span / period_s + 1.0
    delivered = n - a + unrecorded
    endpoint = expected - delivered
    w = window_callbacks(period_s, EVENT_WINDOW_S if window_s is None else window_s)
    if n - a < 2 * w:
        return BlockCount(float(t_enter[a] - t_enter[0]), span, expected, delivered, endpoint, period_s,
                          lost_endpoint=endpoint)

    def deficit(lo: int, hi: int) -> np.ndarray:
        return (t_enter[lo:hi] - t_enter[a]) / period_s - np.arange(lo - a, hi - a)

    first = deficit(a, a + w)
    last = deficit(n - w, n)
    before = deficit(max(a, n - 2 * w), n - w)
    f_first, f_last = float(first.min()), float(last.min())
    k_min = n - w + int(np.argmin(last))
    return BlockCount(
        float(t_enter[a] - t_enter[0]), span, expected, delivered, f_last - f_first - unrecorded, period_s,
        lost_endpoint=endpoint, method="floor",
        anchor_above_floor=-f_first,                    # deficit[a] = 0
        last_above_floor=float(last[-1]) - f_last,
        end_floor_drop=float(before.min()) - f_last,
        end_floor_before_last_s=float(t_enter[-1] - t_enter[k_min]),
    )


@dataclass
class LossEvent:
    t_s: float       # entry time of the first callback after the gap, from the first callback
    blocks: float    # lasting rise of the deficit


# Rises closer together than this are one event (see loss_events).
EVENT_GROUP_S = 0.25
# One block, less 0.1 for the jitter of the floor itself: with 0-3 ms jitter
# a single lost block measured 0.99 in tests.
EVENT_MIN_BLOCKS = 0.9


def loss_events(t_enter: np.ndarray, period_s: float, skip_start_s: float = DEFAULT_SKIP_START_S,
                window_s: float = EVENT_WINDOW_S, group_s: float = EVENT_GROUP_S,
                min_blocks: float = EVENT_MIN_BLOCKS) -> list[LossEvent]:
    """Moments where the block deficit rose for good by at least min_blocks.

    deficit[k] = (t[k] - t[a]) / period - (k - a), from the anchor a as in
    count_blocks. Its floor[k] = min(deficit[k : k + window]) looks ahead:
      - a late callback raises the deficit until the next callbacks catch
        up; within the window the floor does not move: no event;
      - a lost block raises the deficit for good, so the floor steps up at
        the first callback after the gap;
      - a clock-rate difference moves the floor by ppm * 1e-6 per callback
        (2e-5 at 20 ppm): far below any step.
    Callbacks arrive in bursts (WASAPI shared hands PortAudio a device period
    at a time) and with jitter, so the floor also climbs in small steps over
    the last burst pattern before a step. Rises (> 0.1 block) within group_s
    of each other are one event; its size is the floor after the group minus
    the floor group_s before the group (not earlier than the previous
    event), its time that of the largest single rise. Needs a full window
    ahead, so the last window_s of a run is not searched.
    """
    n = int(t_enter.size)
    w = window_callbacks(period_s, window_s)
    if n < 2:
        return []
    a = _anchor(t_enter, skip_start_s)
    tt = t_enter[a:]
    if tt.size < w + 2:
        return []
    deficit = (tt - tt[0]) / period_s - np.arange(tt.size)
    floor = np.lib.stride_tricks.sliding_window_view(deficit, w).min(axis=1)
    rise = np.diff(floor)                         # rise[k] = floor[k + 1] - floor[k]
    cand = np.flatnonzero(rise > 0.1)
    events: list[LossEvent] = []
    if cand.size == 0:
        return events
    t_cand = tt[cand + 1]
    breaks = np.flatnonzero(np.diff(t_cand) > group_s) + 1
    prev_end = 0
    for group in np.split(cand, breaks):
        first, last = int(group[0]), int(group[-1])
        before = max(prev_end, int(np.searchsorted(tt, tt[first] - group_s)))
        size = float(floor[last + 1] - floor[min(before, first)])
        prev_end = last + 1
        if size >= min_blocks:
            k = int(group[np.argmax(rise[group])]) + 1
            events.append(LossEvent(float(tt[k] - t_enter[0]), size))
    return events


@dataclass
class Percentiles:
    p50: float
    p99: float
    max: float

    @classmethod
    def of(cls, x: np.ndarray) -> "Percentiles":
        if x.size == 0:
            return cls(float("nan"), float("nan"), float("nan"))
        p50, p99 = np.percentile(x, [50, 99])
        return cls(float(p50), float(p99), float(x.max()))


# WASAPI shared hands PortAudio a device period (10 ms) at a time and the
# callbacks for it follow each other at once; the share of such intervals
# shows the burst pattern (to compare runs and tools, e.g. with and without
# timeBeginPeriod(1)).
BURST_INTERVAL_MS = 1.0


@dataclass
class Summary:
    """Statistics over all callbacks collected so far; times in milliseconds."""

    callbacks: int
    lost: int
    elapsed_s: float
    duration_ms: Percentiles
    interval_ms: Percentiles
    intervals_over_ms: dict[float, int]
    underflows: int
    underflow_times_s: list[float]
    blocks: BlockCount
    events: list[LossEvent]
    burst_share: float = 0.0        # intervals < BURST_INTERVAL_MS: callbacks back to back in a burst


def summarize(t: np.ndarray, d: np.ndarray, u: np.ndarray, i: np.ndarray, period_s: float,
              lost_entries: int = 0, skip_start_s: float = DEFAULT_SKIP_START_S,
              over_ms: tuple[float, ...] = (10.667, 20.0)) -> Summary:
    """Statistics of one run; t relative to the first callback, all in seconds."""
    i_ms = i * 1e3
    return Summary(
        callbacks=int(t.size),
        lost=lost_entries,
        elapsed_s=float(t[-1] - t[0]) if t.size else 0.0,
        duration_ms=Percentiles.of(d * 1e3),
        interval_ms=Percentiles.of(i_ms),
        intervals_over_ms={th: int(np.count_nonzero(i_ms > th)) for th in over_ms},
        underflows=int(np.count_nonzero(u)),
        underflow_times_s=[float(x) for x in t[u.astype(bool)]],
        blocks=count_blocks(t, period_s, skip_start_s, lost_entries),
        events=loss_events(t, period_s, skip_start_s),
        burst_share=float(np.count_nonzero(i_ms < BURST_INTERVAL_MS) / i_ms.size) if i_ms.size else 0.0,
    )


class StatsCollector:
    """Drains a CallbackRing on its own thread and keeps the full history.

    All NumPy work (copies, percentiles) runs here or in the caller of
    summary(), never in the audio callback.
    """

    def __init__(self, ring: CallbackRing, period_s: float = 0.5) -> None:
        self.ring = ring
        self.period_s = period_s
        self._start = ring.count
        self._t_chunks: list[np.ndarray] = []
        self._d_chunks: list[np.ndarray] = []
        self._u_chunks: list[np.ndarray] = []
        self._i_chunks: list[np.ndarray] = []
        self._last_t: float | None = None
        self._t0: float | None = None
        self.lost = 0
        self._lock = threading.Lock()   # between this thread and summary(), never the callback
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="stats-collector", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        self.drain()

    def _run(self) -> None:
        while not self._stop.wait(self.period_s):
            self.drain()

    def drain(self) -> None:
        with self._lock:
            t, d, u, self._start, lost = self.ring.read(self._start)
            self.lost += lost
            if t.size == 0:
                return
            if self._t0 is None:
                self._t0 = float(t[0])
            # An interval across lost entries would not be one callback period.
            if self._last_t is not None and lost == 0:
                self._i_chunks.append(np.diff(t, prepend=self._last_t))
            else:
                self._i_chunks.append(np.diff(t))
            self._last_t = float(t[-1])
            self._t_chunks.append(t)
            self._d_chunks.append(d)
            self._u_chunks.append(u)

    @property
    def origin(self) -> float | None:
        """perf_counter time of the first callback (the zero of arrays()); None before it."""
        return self._t0

    def arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """(t_enter relative to the first callback, duration, underflow, interval), seconds."""
        with self._lock:
            cat = lambda chunks, dt: np.concatenate(chunks) if chunks else np.empty(0, dt)  # noqa: E731
            t = cat(self._t_chunks, np.float64)
            d = cat(self._d_chunks, np.float64)
            u = cat(self._u_chunks, np.uint8)
            i = cat(self._i_chunks, np.float64)
            t0 = self._t0
        if t0 is not None:
            t = t - t0
        return t, d, u, i

    def summary(self, period_s: float, skip_start_s: float = DEFAULT_SKIP_START_S) -> Summary:
        t, d, u, i = self.arrays()
        return summarize(t, d, u, i, period_s, self.lost, skip_start_s)
