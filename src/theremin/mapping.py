"""Control signal -> audio targets, and the hand-loss gate.

Pure Python, no NumPy: this runs on the control (UI / camera) thread at
frame rate, and the audio callback only ever sees the resulting targets.

Units:
  u_p, u_v   control values in [0, 1] (pitch hand, volume hand); clamped.
  log2f      pitch target as log2 of the frequency in Hz. Smoothing happens
             in this space, so a glide covers equal musical intervals in
             equal time (docs/plan-faz0-faz1.md, section 3.1).
  amp        linear gain of the sine, 0 = silence.

Defaults are the 2026-10-19 decisions in docs/kararlar.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import NamedTuple

# G3 in 12-TET with A4 = 440 Hz: 440 * 2^(-14/12) = 195.998 Hz.
G3_HZ = 440.0 * 2.0 ** (-14 / 12)

# Fixed safety ceiling of the limiter, -6 dBFS (docs/kararlar.md, correction 5).
LIMITER_CEILING_DBFS = -6.0


def db_to_gain(db: float) -> float:
    return 10.0 ** (db / 20.0)


def _clamp01(u: float) -> float:
    # NaN compares false on both sides and would pass through min/max
    # unchanged; treat it as 0 so a bad control value means silence/low pitch.
    if not u >= 0.0:
        return 0.0
    return u if u <= 1.0 else 1.0


class Params(NamedTuple):
    """Targets shared with the audio callback.

    Immutable: the control thread builds a new tuple and replaces the shared
    reference in one assignment; the callback reads the reference once per
    block (docs/plan-faz0-faz1.md, section 3.2). The gate of the plan is
    folded into amp (amp = 0 while the hand is gone).
    """

    log2f: float
    amp: float
    snap_id: int


@dataclass(frozen=True)
class PitchMap:
    """u_p -> log2 f, exponential: equal hand distance = equal interval.

    log2f = log2(f_min) + octaves * u_p. Default G3-G6 (196-1568 Hz).
    """

    f_min: float = G3_HZ
    octaves: float = 3.0

    def __post_init__(self) -> None:
        if not (self.f_min > 0.0 and self.octaves > 0.0):
            raise ValueError("f_min and octaves must be positive")

    @property
    def f_max(self) -> float:
        return self.f_min * 2.0 ** self.octaves

    def log2f(self, u_p: float) -> float:
        return math.log2(self.f_min) + self.octaves * _clamp01(u_p)

    def cents_to_u(self, cents: float) -> float:
        """Width of an interval in cents, expressed in u_p units."""
        return cents / (1200.0 * self.octaves)


@dataclass(frozen=True)
class VolumeMap:
    """u_v -> linear gain, linear in dB above a dead zone.

    u_v <= dead_zone          -> 0 (silence)
    u_v in (dead_zone, 1]     -> peak_dbfs - range_db * (1 - w),
                                 w = (u_v - dead_zone) / (1 - dead_zone)

    So u_v = 1 gives peak_dbfs (-12 dBFS, 6 dB below the limiter) and the
    quietest audible level is peak_dbfs - range_db (-52 dBFS).
    The dead zone keeps camera noise around u_v = 0 from toggling between
    silence and -52 dBFS (addition 1 of 2026-10-19).
    """

    peak_dbfs: float = -12.0
    range_db: float = 40.0
    dead_zone: float = 0.03

    def __post_init__(self) -> None:
        if not 0.0 <= self.dead_zone < 1.0:
            raise ValueError("dead_zone must be in [0, 1)")
        if self.peak_dbfs >= LIMITER_CEILING_DBFS:
            raise ValueError("peak level must stay below the -6 dBFS limiter ceiling")
        if self.range_db <= 0.0:
            raise ValueError("range_db must be positive")

    def db_per_u(self) -> float:
        """Slope of the curve above the dead zone, in dB per unit u_v."""
        return self.range_db / (1.0 - self.dead_zone)

    def gain(self, u_v: float) -> float:
        u = _clamp01(u_v)
        if u <= self.dead_zone:
            return 0.0
        w = (u - self.dead_zone) / (1.0 - self.dead_zone)
        return db_to_gain(self.peak_dbfs - self.range_db * (1.0 - w))


class HandGate:
    """Hand-loss logic on the control side (docs/plan-faz0-faz1.md, 1e).

    Called once per control frame with the hand state:
      - hand present: targets follow the hand.
      - hand lost for up to hold_s: the last targets are held.
      - lost longer: amp target 0, the engine releases; pitch target held.
      - hand back after the release started: snap_id += 1 (pitch jumps
        without glide) and amp attacks from where the release left it.
        Back within the hold: no snap, pitch glides as usual (a snap at
        full volume would be an audible pitch jump).
    Only this object writes snap_id; the callback only compares it.
    """

    def __init__(
        self,
        pitch_map: PitchMap | None = None,
        volume_map: VolumeMap | None = None,
        hold_s: float = 0.100,
    ) -> None:
        self.pitch_map = pitch_map or PitchMap()
        self.volume_map = volume_map or VolumeMap()
        self.hold_s = hold_s
        self._snap_id = 0
        self._lost_since: float | None = None
        self._released = False
        self._last = Params(self.pitch_map.log2f(0.0), 0.0, 0)
        self._first = True

    @property
    def params(self) -> Params:
        return self._last

    def update(self, t: float, u_p: float | None, u_v: float | None) -> Params:
        """t in seconds; u_p/u_v None means the hand is not detected."""
        if u_p is None or u_v is None:
            if self._lost_since is None:
                self._lost_since = t
            if not self._released and t - self._lost_since > self.hold_s:
                self._released = True
            if self._released and self._last.amp != 0.0:
                self._last = self._last._replace(amp=0.0)
            return self._last

        if self._first or self._released:
            # First sighting starts from silence too: no glide from the
            # initial pitch.
            self._snap_id += 1
        self._first = False
        self._lost_since = None
        self._released = False
        self._last = Params(
            self.pitch_map.log2f(u_p), self.volume_map.gain(u_v), self._snap_id
        )
        return self._last
