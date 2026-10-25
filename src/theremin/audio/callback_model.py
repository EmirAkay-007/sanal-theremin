"""Synthetic callback entry times as WASAPI shared mode + PortAudio produce them.

Not a measurement: a model for testing the block accounting of
theremin.audio.stats (lost blocks, loss events) where the truth is known,
and for the bias check of the two LOST methods (tools/engine_probe.py
--bias-check; docs/kararlar.md, "LOST taban yöntemi").

Model: the Windows audio engine takes 480 frames (10 ms) per device period,
with 0 to wake_jitter_s of wake-up jitter; at each period PortAudio calls the
callback back to back (30 us apart) until `target` frames are buffered, so
callbacks come in bursts of one or two (1.875 blocks of 256 frames per
period on average). The first callback after any given moment is then
usually the first of a burst, which is late against the nominal 5.333 ms
grid, and the last callback of a run is the last of a burst, which is early
(Emir's hypothesis H4, 2026-10-25). stalls = {period index: seconds the
callback thread is blocked} (GIL wait): periods during the stall still
consume, and if the buffer runs dry the engine plays silence for the missing
frames; they are the lost frames the accounting must find. ppm: the sound
card clock against perf_counter.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from theremin.audio.dsp import BLOCK_SIZE, SAMPLE_RATE

DEVICE_PERIOD_FRAMES = 480
TARGET_FRAMES = 960


def wasapi_schedule(duration_s: float, stalls: dict[int, float] | None = None, ppm: float = 0.0,
                    seed: int = 5, target: int = TARGET_FRAMES,
                    wake_jitter_s: float = 0.0005) -> tuple[np.ndarray, int]:
    """(callback entry times in seconds, lost frames) for one run of duration_s."""
    stalls = stalls or {}
    rng = np.random.default_rng(seed)
    tick = DEVICE_PERIOD_FRAMES / SAMPLE_RATE * (1.0 + ppm * 1e-6)
    times: list[float] = []
    state = {"buffered": 0, "lost": 0}

    def refill(at: float) -> None:
        while state["buffered"] < target:
            times.append(at)
            at += 30e-6
            state["buffered"] += BLOCK_SIZE

    refill(0.0)
    free_at, pending = 0.0, False
    for i in range(1, int(duration_s / tick)):
        t = i * tick + rng.uniform(0.0, wake_jitter_s)
        if pending and free_at <= t:
            refill(free_at)
            pending = False
        state["buffered"] -= DEVICE_PERIOD_FRAMES
        if state["buffered"] < 0:
            state["lost"] += -state["buffered"]
            state["buffered"] = 0
        if i in stalls:
            free_at, pending = t + stalls[i], True
        elif not pending:
            refill(t)
    return np.array(times), state["lost"]


@dataclass
class BiasRow:
    seed: int
    duration_s: float
    truth: float            # lost blocks the model produced
    floor: float            # LOST, floor method
    endpoint: float         # LOST, end-point count (before 2026-10-25)


def bias_runs(seeds: int = 100, losses: bool = False, first_seed: int = 0,
              wake_jitter_s: float = 0.0005, ppm: float = 0.0) -> list[BiasRow]:
    """One run per seed, 15-240 s; with losses, 1-3 stalls of 12-80 ms away from both ends."""
    from theremin.audio.stats import count_blocks

    period = BLOCK_SIZE / SAMPLE_RATE
    rows = []
    for seed in range(first_seed, first_seed + seeds):
        r = np.random.default_rng(10_000 + seed)
        duration = float(r.uniform(15.0, 240.0))
        stalls = {}
        if losses:
            n_periods = int(duration * SAMPLE_RATE / DEVICE_PERIOD_FRAMES)
            for i in r.integers(300, n_periods - 300, size=int(r.integers(1, 4))):
                stalls[int(i)] = float(r.uniform(0.012, 0.080))
        t, lost_frames = wasapi_schedule(duration, stalls, ppm=ppm, seed=seed, wake_jitter_s=wake_jitter_s)
        b = count_blocks(t, period)
        drift = ppm * 1e-6 * b.expected          # a clock-rate difference is counted, by both methods
        rows.append(BiasRow(seed, duration, lost_frames / BLOCK_SIZE + drift, b.lost, b.lost_endpoint))
    return rows
