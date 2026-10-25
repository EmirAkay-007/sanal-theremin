"""Per-block record of what the renderer rendered, for an exact replay.

Why (docs/plan-faz0-faz1.md, 3.10): the control thread logs every Params it
publishes with a timestamp, but which block picks a new target up depends on
thread timing. A callback that starts while the control thread sits between
its timestamp and the assignment (waiting for the GIL, for example after a
ctypes call such as GetCursorPos) still renders the old target. One block is
inaudible, but from there on a replay driven by the timestamps runs with a
different phase. RecordingRenderer therefore records, inside render(), the
targets and the time constants each block was rendered with, and the replay
(tools/render_offline.py replay) renders exactly the same samples.

Time constants: Renderer.set_taus replaces three tables one after the other,
so a callback running at the same time could use a mix of old and new tables.
RecordingRenderer.set_taus builds all three and hands them over as one tuple;
render() switches to the newest tuple at the start of a block, so a block
uses one set of tables from start to end and the record says which.

Same rules as the callback ring (theremin.audio.stats): the callback is the
only writer, the control thread the only reader (ControlLoop.drain_record),
no lock; an entry is written before count is incremented, so entries below
count are complete; entries overwritten before they were read are reported
as lost. render() stores into preallocated arrays only (tracemalloc test).

Per block:
  t        time.perf_counter() at the start of render(), seconds
  log2f, amp, snap_id   the Params the block was rendered with
  glide, attack, release   the time constants in use, seconds
"""

from __future__ import annotations

import time
from typing import Callable

import numpy as np

from theremin.audio.dsp import Renderer, decay_table
from theremin.mapping import Params

# 2^15 blocks = 175 s; the control thread drains at 100 Hz (or at the
# simulated camera frames), so it would have to stall for minutes to lose
# entries. 7 arrays x 32768 x 8 bytes ~ 1.8 MB.
DEFAULT_CAPACITY = 1 << 15
COLUMNS = ("t", "log2f", "amp", "snap_id", "glide", "attack", "release")


class BlockRecord:
    def __init__(self, capacity: int = DEFAULT_CAPACITY) -> None:
        if capacity <= 0 or capacity & (capacity - 1):
            raise ValueError("capacity must be a power of two")
        self.capacity = capacity
        self._mask = capacity - 1
        self.t = np.zeros(capacity)
        self.log2f = np.zeros(capacity)
        self.amp = np.zeros(capacity)
        self.snap_id = np.zeros(capacity)
        self.glide = np.zeros(capacity)
        self.attack = np.zeros(capacity)
        self.release = np.zeros(capacity)
        self.count = 0

    def push(self, t: float, params: Params, taus: tuple) -> None:
        """Called from render(): seven element stores, one increment."""
        i = self.count & self._mask
        self.t[i] = t
        self.log2f[i] = params[0]
        self.amp[i] = params[1]
        self.snap_id[i] = params[2]
        self.glide[i] = taus[0]
        self.attack[i] = taus[1]
        self.release[i] = taus[2]
        self.count += 1

    def read(self, start: int) -> tuple[np.ndarray, int, int]:
        """Copy the entries [start, count) as a (k, 7) array in COLUMNS order.

        Returns (rows, next_start, lost); reader side, allocates.
        """
        end = self.count
        lo = max(start, end - self.capacity)
        idx = np.arange(lo, end) & self._mask
        rows = np.column_stack([self.t[idx], self.log2f[idx], self.amp[idx], self.snap_id[idx],
                                self.glide[idx], self.attack[idx], self.release[idx]])
        # Entries the writer may have reached again during the copy.
        clobbered = min(max(0, self.count - self.capacity - lo), end - lo)
        lost = (lo - start) + clobbered
        return rows[clobbered:], end, lost


class RecordingRenderer(Renderer):
    """Renderer that records every block it renders (see the module docstring)."""

    def __init__(self, *args, capacity: int = DEFAULT_CAPACITY,
                 clock: Callable[[], float] = time.perf_counter, **kwargs) -> None:
        self.record = BlockRecord(capacity)
        self._clock = clock
        self._pending: tuple | None = None
        self._applied: tuple | None = None
        super().__init__(*args, **kwargs)

    def set_taus(self, glide_tau_s: float, attack_tau_s: float, release_tau_s: float) -> None:
        """Build the three tables, hand them over as one tuple; render() switches at a block start."""
        n, fs = self.block_size, self.fs
        tables = (glide_tau_s, attack_tau_s, release_tau_s,
                  decay_table(glide_tau_s, n, fs), decay_table(attack_tau_s, n, fs),
                  decay_table(release_tau_s, n, fs))
        self.glide_tau_s = glide_tau_s
        self.attack_tau_s = attack_tau_s
        self.release_tau_s = release_tau_s
        self._pending = tables
        if self._applied is None:           # from __init__: tables needed before the first block
            self._use(tables)

    def _use(self, tables: tuple) -> None:
        self._applied = tables
        self._d_glide = tables[3]
        self._d_attack = tables[4]
        self._d_release = tables[5]

    def render(self, params: Params) -> np.ndarray:
        tables = self._pending
        if tables is not self._applied:
            self._use(tables)
        self.record.push(self._clock(), params, tables)
        return Renderer.render(self, params)        # not super(): no proxy object per block
