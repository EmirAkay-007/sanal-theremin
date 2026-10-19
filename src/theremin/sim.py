"""Camera simulation: turns a clean hand trajectory into camera-like control frames.

The mouse (Phase 1 C) or a scripted scenario gives the "true" hand position
at any time. The camera only sees it at frame times, with noise, and the
value is held until the next frame (sample-and-hold). On top of that the
simulation can add an artificial vibrato and hand-loss periods
(docs/plan-faz0-faz1.md, section 3.6; docs/kararlar.md, 2026-10-19).

Placeholder numbers until the Phase 2 measurements (docs/kararlar.md):
  - pitch noise sigma 5 cent (pessimistic scenario 15 cent),
  - volume noise sigma 0.4 dB,
  - frame intervals shaped like the Phase 0 DSHOW 640x480 measurement
    (docs/olcumler.md: 29.9 fps, p50 32 ms, p95 48 ms, max 54-61 ms),
  - vibrato 6 Hz, +-30 cent, on/off,
  - fixed seed.

Noise is added in control units (u), so it passes through the same mapping
as the real hand will: a pitch sigma in cents becomes cents / (1200 * octaves)
in u_p, a volume sigma in dB becomes dB / (dB per unit u_v) above the dead zone.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Iterator

import numpy as np

from theremin.mapping import HandGate, Params, PitchMap, VolumeMap

# A hand position (u_p, u_v), or None when the hand is not in view.
Hand = tuple[float, float] | None
HandSource = Callable[[float], Hand]


@dataclass(frozen=True)
class FrameIntervalModel:
    """Frame interval distribution, in ms.

    Most frames arrive base_ms +- jitter_ms apart; with probability long_prob
    an interval is drawn uniformly from long_ms instead. With the defaults:
    mean ~33.4 ms (29.9 fps), p50 ~32 ms, p95 ~48.5 ms, max 56 ms, close to
    the Phase 0 DSHOW 640x480 numbers. This is a fit to three statistics,
    not a model of the camera driver.
    """

    base_ms: float = 32.0
    jitter_ms: float = 1.0
    long_prob: float = 0.08
    long_ms: tuple[float, float] = (44.0, 56.0)

    def sample(self, rng: np.random.Generator) -> float:
        if rng.random() < self.long_prob:
            return float(rng.uniform(*self.long_ms))
        return max(1.0, float(rng.normal(self.base_ms, self.jitter_ms)))


@dataclass(frozen=True)
class SimConfig:
    pitch_noise_cents: float = 5.0
    volume_noise_db: float = 0.4
    vibrato: bool = False
    vibrato_hz: float = 6.0
    vibrato_cents: float = 30.0
    intervals: FrameIntervalModel = FrameIntervalModel()
    seed: int = 1


PESSIMISTIC_PITCH_NOISE_CENTS = 15.0


def _rngs(seed: int) -> tuple[np.random.Generator, np.random.Generator]:
    """Independent streams for frame intervals and noise.

    Separate streams keep the frame times independent of what the hand does
    (a lost hand draws no noise), so a scenario can be placed relative to
    the frames (see default_scenario).
    """
    frames, noise = np.random.SeedSequence(seed).spawn(2)
    return np.random.default_rng(frames), np.random.default_rng(noise)


def frame_times(config: SimConfig, duration_s: float, t0: float = 0.0) -> list[float]:
    """The frame times a CameraSim with this config produces in [t0, duration)."""
    rng, _ = _rngs(config.seed)
    times = []
    t = t0
    while t < duration_s:
        times.append(t)
        t += config.intervals.sample(rng) / 1000.0
    return times


class CameraSim:
    """Samples a hand source at simulated camera frame times.

    poll(t, hand) is meant for a UI loop: it returns (True, noisy_hand) when a
    new camera frame is due at time t, else (False, None). Between frames the
    caller keeps the previous targets (sample-and-hold).
    """

    def __init__(
        self,
        config: SimConfig = SimConfig(),
        pitch_map: PitchMap | None = None,
        volume_map: VolumeMap | None = None,
        t0: float = 0.0,
    ) -> None:
        self.config = config
        self.pitch_map = pitch_map or PitchMap()
        self.volume_map = volume_map or VolumeMap()
        self.frame_rng, self.noise_rng = _rngs(config.seed)
        self.next_frame_t = t0
        self.sigma_u_p = self.pitch_map.cents_to_u(config.pitch_noise_cents)
        self.sigma_u_v = config.volume_noise_db / self.volume_map.db_per_u()
        self.vibrato_u = self.pitch_map.cents_to_u(config.vibrato_cents)

    def observe(self, t: float, hand: Hand) -> Hand:
        """What the camera reports for the true hand at time t."""
        if hand is None:
            return None
        u_p, u_v = hand
        if self.config.vibrato:
            u_p += self.vibrato_u * math.sin(2.0 * math.pi * self.config.vibrato_hz * t)
        u_p += self.sigma_u_p * float(self.noise_rng.standard_normal())
        u_v += self.sigma_u_v * float(self.noise_rng.standard_normal())
        return (u_p, u_v)

    def poll(self, t: float, hand: Hand) -> tuple[bool, Hand]:
        if t < self.next_frame_t:
            return False, None
        frame_t = self.next_frame_t
        self.next_frame_t += self.config.intervals.sample(self.frame_rng) / 1000.0
        # The frame shows the hand at its exposure time, not at poll time.
        return True, self.observe(frame_t, hand)

    def frames(self, source: HandSource, duration_s: float) -> Iterator[tuple[float, Hand]]:
        """Offline: every frame time in [t0, duration) with its noisy hand."""
        while self.next_frame_t < duration_s:
            t = self.next_frame_t
            _, hand = self.poll(t, source(t))
            yield t, hand


def simulate_params(
    source: HandSource,
    duration_s: float,
    config: SimConfig = SimConfig(),
    gate: HandGate | None = None,
) -> list[tuple[float, Params]]:
    """Offline: the (time, Params) the control thread would publish."""
    gate = gate or HandGate()
    sim = CameraSim(config, gate.pitch_map, gate.volume_map)
    out = []
    for t, hand in sim.frames(source, duration_s):
        if hand is None:
            out.append((t, gate.update(t, None, None)))
        else:
            out.append((t, gate.update(t, *hand)))
    return out


def params_per_block(
    timeline: list[tuple[float, Params]],
    n_blocks: int,
    block_size: int,
    fs: float,
    initial: Params | None = None,
) -> list[Params]:
    """Sample-and-hold the published params at each block start.

    The callback reads the latest published tuple when it starts a block;
    this reproduces that without threads.
    """
    current = initial or (timeline[0][1]._replace(amp=0.0) if timeline else Params(0.0, 0.0, 0))
    result = []
    i = 0
    for b in range(n_blocks):
        t = b * block_size / fs
        while i < len(timeline) and timeline[i][0] <= t:
            current = timeline[i][1]
            i += 1
        result.append(current)
    return result


# --- Scripted scenario -------------------------------------------------------

@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    hand: Callable[[float], Hand]  # called with time since segment start
    label: str


def _const(u_p: float, u_v: float) -> Callable[[float], Hand]:
    return lambda _t: (u_p, u_v)


def _lost(_t: float) -> Hand:
    return None


def _jumps(a: float, b: float, period: float, u_v: float) -> Callable[[float], Hand]:
    return lambda t: (a if int(t / period) % 2 == 0 else b, u_v)


def _volume_jumps(a: float, b: float, period: float, u_p: float) -> Callable[[float], Hand]:
    return lambda t: (u_p, a if int(t / period) % 2 == 0 else b)


def release_start(frames: list[float], loss_start: float, hold_s: float) -> float:
    """Frame time at which HandGate starts the release for a loss starting at loss_start.

    The first frame at or after loss_start sees no hand; the release starts
    at the first later frame more than hold_s after it.
    """
    first_lost = next(f for f in frames if f >= loss_start)
    return next(f for f in frames if f - first_lost > hold_s)


def default_scenario(config: SimConfig = SimConfig(), hold_s: float = 0.100) -> list[Segment]:
    """Ear-test scenario: silence, sweep, steady note, hand losses, jumps, fades.

    Segments 8 and 10 end a fixed time after the release starts (20 ms and
    150 ms, in hand time); the camera sees the hand at the next frame. That
    needs the frame times, so the scenario depends on config.seed.
    """
    v = 0.8
    frames = frame_times(config, 20.0)
    back_a = release_start(frames, 10.0, hold_s) + 0.020
    back_b = release_start(frames, 11.0, hold_s) + 0.150
    return [
        Segment(0.0, 1.5, _const(0.0, 0.0), "hand down: silence (dead zone)"),
        Segment(1.5, 5.5, lambda t: (t / 4.0, v), "slow 3-octave sweep up"),
        Segment(5.5, 7.5, _const(0.5, v), "jump down to the middle, steady note (vibrato if on)"),
        Segment(7.5, 7.58, _lost, "hand lost 80 ms (within hold)"),
        Segment(7.58, 8.5, _const(0.5, v), "back, same place: no snap"),
        Segment(8.5, 9.0, _lost, "hand lost 500 ms: release"),
        Segment(9.0, 10.0, _const(0.2, v), "back elsewhere: snap + attack"),
        Segment(10.0, back_a, _lost, "hand lost, back 20 ms into the release"),
        Segment(back_a, 11.0, _const(0.8, v), "back elsewhere, gain still high: glide + attack"),
        Segment(11.0, back_b, _lost, "hand lost, back 150 ms into the release"),
        Segment(back_b, 12.0, _const(0.3, v), "back elsewhere, gain below 5 %: snap + attack"),
        Segment(12.0, 13.5, _jumps(0.2, 0.8, 0.25, v), "fast jumps (2 octaves)"),
        Segment(13.5, 15.0, lambda t: (0.5, v * (1.0 - t / 1.5)), "fade to the bottom"),
        Segment(15.0, 16.0, _volume_jumps(v, 0.0, 0.1, 0.5), "fast on/off with the volume hand"),
    ]


def tau_probe_scenario(pitch_map: PitchMap | None = None) -> list[Segment]:
    """Short scenario (7 s) for comparing glide taus by ear (Phase 1 C, A/B and ABX).

    The 6 Hz +-30 cent vibrato is part of the hand trajectory here, timed
    from the start of the scenario, so every pass of an A/B or ABX run is
    the same signal (CameraSim's own vibrato uses absolute time); run it
    with SimConfig.vibrato off. The camera simulation adds the 30 Hz
    sample-and-hold steps the glide has to smooth.
    """
    octaves = (pitch_map or PitchMap()).octaves
    vib = 30.0 / (1200.0 * octaves)
    v = 0.8
    return [
        Segment(0.0, 0.5, _const(0.5, 0.0), "hand down: silence"),
        Segment(0.5, 2.5, lambda t: (0.5 + vib * math.sin(2.0 * math.pi * 6.0 * t), v),
                "steady note, 6 Hz +-30 cent vibrato"),
        Segment(2.5, 4.5, lambda t: (0.5 + t / 2.0 / octaves, v), "glissando up one octave in 2 s"),
        Segment(4.5, 5.5, _jumps(0.4, 0.6, 0.25, v), "jumps of ~7 semitones every 0.25 s"),
        Segment(5.5, 6.0, _lost, "hand lost 500 ms: release"),
        Segment(6.0, 7.0, _const(0.3, v), "back elsewhere: snap + attack"),
    ]


def segment_at(segments: list[Segment], t: float) -> int | None:
    """Index of the segment containing t, None outside the scenario."""
    for i, seg in enumerate(segments):
        if seg.start <= t < seg.end:
            return i
    return None


def scenario_source(segments: list[Segment]) -> HandSource:
    def source(t: float) -> Hand:
        for seg in segments:
            if seg.start <= t < seg.end:
                return seg.hand(t - seg.start)
        return None
    return source

