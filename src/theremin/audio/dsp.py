"""Pure DSP core: one block of sine from the current targets.

No audio device, no threads: render() is called by the sounddevice callback
(Phase 1 B) and by the offline tools and tests in the same way.

Per block of N samples, with targets constant over the block
(docs/plan-faz0-faz1.md, section 3.4; docs/kararlar.md, correction 1):

  1. snap:   if params.snap_id differs from the last one seen, the pitch
             state jumps to the target (once per new id).
  2. pitch:  log2f[n] = h + (y0 - h) * d[n],  d[n] = exp(-n / (tau * fs)),
             n = 1..N. This is the per-sample one-pole filter
             y[n] = y[n-1] + a*(h - y[n-1]), a = 1 - exp(-1/(tau*fs)),
             in closed form, not an approximation.
  3. phase:  phase[n] = phase0 + cumsum(2^log2f[n] / fs), in cycles,
             float64; phase0 = phase[N] mod 1 for the next block.
  4. amp:    same closed form on the linear gain; the attack tau when the
             target is above the current gain, the release tau otherwise.
             The direction cannot change inside a block, so choosing the
             tau once per block is exact.
  5. out:    sin(2*pi*phase) * amp.
  6. limit:  fixed -6 dBFS ceiling. A non-finite sample silences the block
             and resets the state; values above the ceiling are clipped.
             Both are counted; in normal playing both counters stay 0.
             Invalid targets (NaN, inf, pitch at or above fs/2) are caught
             before step 1 and also give a silent, counted block.

The decay tables d[n] are computed when tau changes (set_taus), outside the
callback. render() allocates no arrays: every array op writes into buffers
allocated in __init__ (out=...).
"""

from __future__ import annotations

import math

import numpy as np

from theremin.mapping import (
    ATTACK_TAU_S,
    GLIDE_TAU_S,
    LIMITER_CEILING_DBFS,
    RELEASE_TAU_S,
    Params,
    db_to_gain,
)

SAMPLE_RATE = 48000
BLOCK_SIZE = 256

# Below this distance the state is set equal to the target. Without it the
# gain decays towards 0 forever and reaches subnormal floats after long
# silences (~30 s with a 40 ms release), which are slow on x86.
SETTLE_EPS = 1e-12

TWO_PI = 2.0 * math.pi


def decay_table(tau_s: float, n: int, fs: float) -> np.ndarray:
    """d[k] = exp(-(k+1) / (tau * fs)) for k = 0..n-1. tau = 0 -> all zeros."""
    if tau_s < 0.0:
        raise ValueError("tau must be >= 0")
    if tau_s == 0.0:
        return np.zeros(n)
    return np.exp(-np.arange(1, n + 1, dtype=np.float64) / (tau_s * fs))


class Renderer:
    """Holds the synthesis state and the preallocated buffers for one block size."""

    def __init__(
        self,
        block_size: int = BLOCK_SIZE,
        fs: float = SAMPLE_RATE,
        glide_tau_s: float = GLIDE_TAU_S,
        attack_tau_s: float = ATTACK_TAU_S,
        release_tau_s: float = RELEASE_TAU_S,
        initial_log2f: float = math.log2(440.0),
        ceiling_dbfs: float = LIMITER_CEILING_DBFS,
    ) -> None:
        if block_size <= 0:
            raise ValueError("block_size must be positive")
        self.block_size = block_size
        self.fs = float(fs)
        self.ceiling = db_to_gain(ceiling_dbfs)
        self._initial_log2f = initial_log2f
        self._max_log2f = math.log2(self.fs / 2.0)

        # State carried between blocks.
        self.log2f = initial_log2f
        self.amp = 0.0
        self.phase = 0.0
        self.last_snap_id = 0

        # Counters read by the diagnostics (written only here).
        self.blocks = 0
        self.clip_blocks = 0
        self.nonfinite_blocks = 0
        self.snaps = 0

        # Preallocated work buffers. lf and gain hold the per-sample
        # trajectories of the last block (handy for analysis).
        n = block_size
        self.lf = np.empty(n)
        self.gain = np.empty(n)
        self._tmp = np.empty(n)
        self.out = np.empty(n)

        self.set_taus(glide_tau_s, attack_tau_s, release_tau_s)

    def set_taus(self, glide_tau_s: float, attack_tau_s: float, release_tau_s: float) -> None:
        """Recompute the decay tables. Call from the control thread, not the callback.

        Each table is replaced by assigning a new array, so a callback running
        at the same time uses either the old or the new table, never a mix.
        """
        n, fs = self.block_size, self.fs
        self.glide_tau_s = glide_tau_s
        self.attack_tau_s = attack_tau_s
        self.release_tau_s = release_tau_s
        self._d_glide = decay_table(glide_tau_s, n, fs)
        self._d_attack = decay_table(attack_tau_s, n, fs)
        self._d_release = decay_table(release_tau_s, n, fs)

    def reset(self) -> None:
        self.log2f = self._initial_log2f
        self.amp = 0.0
        self.phase = 0.0

    def render(self, params: Params) -> np.ndarray:
        """Render one block for the given targets; returns the internal out buffer.

        The returned array is overwritten by the next call; copy it if it must
        be kept.
        """
        h_lf, h_amp, snap_id = params
        lf, gain, tmp, out = self.lf, self.gain, self._tmp, self.out
        self.blocks += 1

        # 0. invalid targets (NaN, inf, pitch above Nyquist): silent block.
        # Checked here so NumPy never computes with them (its warnings would
        # go through the warnings module, i.e. I/O).
        if not (math.isfinite(h_amp) and math.isfinite(h_lf) and h_lf < self._max_log2f):
            out.fill(0.0)
            self.nonfinite_blocks += 1
            self.amp = 0.0
            return out

        # 1. snap
        if snap_id != self.last_snap_id:
            self.last_snap_id = snap_id
            self.log2f = h_lf
            self.snaps += 1

        # 2. pitch trajectory in log2 f
        y0 = self.log2f
        if abs(y0 - h_lf) < SETTLE_EPS:
            y0 = h_lf
        np.multiply(self._d_glide, y0 - h_lf, out=lf)
        lf += h_lf
        self.log2f = float(lf[-1])

        # 3. phase accumulator (cycles)
        np.exp2(lf, out=tmp)
        tmp *= 1.0 / self.fs
        np.cumsum(tmp, out=tmp)
        tmp += self.phase
        self.phase = float(tmp[-1]) % 1.0

        # 4. gain trajectory
        a0 = self.amp
        if abs(a0 - h_amp) < SETTLE_EPS:
            a0 = h_amp
        d_amp = self._d_attack if h_amp > a0 else self._d_release
        np.multiply(d_amp, a0 - h_amp, out=gain)
        gain += h_amp
        self.amp = float(gain[-1])

        # 5. sine
        np.multiply(tmp, TWO_PI, out=out)
        np.sin(out, out=out)
        out *= gain

        # 6. limiter
        np.abs(out, out=tmp)
        peak = tmp.max()
        if not math.isfinite(peak):
            out.fill(0.0)
            self.nonfinite_blocks += 1
            self.amp = 0.0
            self.phase = 0.0
            if not math.isfinite(self.log2f):
                self.log2f = self._initial_log2f
        elif peak > self.ceiling:
            np.clip(out, -self.ceiling, self.ceiling, out=out)
            self.clip_blocks += 1
        return out


def render_sequence(renderer: Renderer, params_per_block) -> np.ndarray:
    """Offline helper: render one block per Params and concatenate (allocates)."""
    blocks = [renderer.render(p).copy() for p in params_per_block]
    return np.concatenate(blocks) if blocks else np.empty(0)
