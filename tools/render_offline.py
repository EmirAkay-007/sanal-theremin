"""Offline renderer for the Phase 1 DSP core: no sound card needed.

Modes:
  scenario   Render the scripted camera-simulation scenario
             (theremin.sim.default_scenario) to a WAV file and a spectrogram
             PNG, and print the counters (limiter, snaps) and the segment
             timeline, so the WAV can be listened to with the timeline.
  tau-table  For glide tau 10/15/20/30 ms: kept share of a 6 Hz vibrato and
             of 30 Hz frame steps, measured vs the fc = 1/(2 pi tau) formula,
             and the zipper reduction of a 30 Hz stepped vibrato.
  dead-zone  Hand resting at the bottom for 60 s with camera noise: how
             often the volume target toggles for several dead-zone sizes.

Unlike the Phase 0 tools this one imports the theremin package
(pip install -e . via scripts/setup_venv.*).

Examples (repository root, venv active):
  python tools/render_offline.py scenario
  python tools/render_offline.py scenario --glide-ms 30 --no-vibrato --name tau30
  python tools/render_offline.py scenario --pessimistic
  python tools/render_offline.py tau-table
  python tools/render_offline.py dead-zone
"""

from __future__ import annotations

import argparse
import math
import sys
import time
import wave
from pathlib import Path

import numpy as np

from theremin import sim
from theremin.audio import analysis
from theremin.audio.dsp import BLOCK_SIZE, SAMPLE_RATE, Renderer
from theremin.mapping import HandGate, PitchMap, VolumeMap

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "data" / "faz1"


def write_wav(path: Path, x: np.ndarray, fs: int) -> None:
    """Mono 16-bit PCM. The DSP output never exceeds the -6 dBFS ceiling."""
    pcm = np.round(np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(fs)
        w.writeframes(pcm.tobytes())


def spectrogram_png(
    path: Path,
    x: np.ndarray,
    fs: int,
    segments: list[sim.Segment],
    f_max_hz: float = 2000.0,
    range_db: float = 60.0,
) -> None:
    """Spectrogram 0..f_max_hz (top, with a dB colour legend) and output level (bottom strip).

    The colour scale spans range_db below the loudest bin (rounded up to
    10 dB); quieter content is black. A wider range makes onsets ~50 dB
    below the tone show up as vertical lines that are not audible.
    """
    import cv2  # only needed for the PNG

    hop = 256
    times, freqs, s_db = analysis.stft_db(x, fs, n_fft=4096, hop=hop)
    keep = freqs <= f_max_hz
    s = s_db[keep][::-1]  # low frequencies at the bottom
    top_db = math.ceil(float(s.max()) / 10.0) * 10.0
    floor_db = top_db - range_db
    norm = np.clip((s - floor_db) / range_db, 0.0, 1.0)
    spec_h = 600
    width = s.shape[1]
    img8 = (norm * 255).astype(np.uint8)
    img8 = cv2.resize(img8, (width, spec_h), interpolation=cv2.INTER_AREA)
    spec = cv2.applyColorMap(img8, cv2.COLORMAP_INFERNO)

    # Level strip: RMS per hop in dBFS, -80..0.
    level_h = 160
    n = len(times)
    rms = np.array([
        math.sqrt(float(np.mean(x[i * hop:i * hop + 4096] ** 2)) + 1e-20) for i in range(n)
    ])
    level_db = 20 * np.log10(rms * math.sqrt(2))  # dBFS of a sine with that RMS
    level = np.full((level_h, width, 3), 24, np.uint8)
    for ref_db in (-6, -12, -52):
        y = int((-ref_db) / 80 * (level_h - 1))
        cv2.line(level, (0, y), (width - 1, y), (70, 70, 70), 1)
        cv2.putText(level, f"{ref_db} dBFS", (4, max(y - 3, 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (150, 150, 150), 1)
    pts = np.stack([
        np.arange(n),
        np.clip((-level_db) / 80 * (level_h - 1), 0, level_h - 1),
    ], axis=1).astype(np.int32)
    cv2.polylines(level, [pts], False, (80, 220, 80), 1)

    for kHz_line in range(500, int(f_max_hz), 500):
        y = int(spec_h * (1 - kHz_line / f_max_hz))
        cv2.putText(spec, f"{kHz_line} Hz", (4, y), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (200, 200, 200), 1)
    px_per_s = width / (len(x) / fs)
    for i, seg in enumerate(segments):
        xpix = int(seg.start * px_per_s)
        for panel in (spec, level):
            cv2.line(panel, (xpix, 0), (xpix, panel.shape[0] - 1), (255, 255, 255), 1)
        cv2.putText(spec, str(i + 1), (xpix + 3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)

    # Colour legend right of the spectrogram: dBFS of a sine in one bin.
    legend_w, bar_w, margin = 110, 18, 12
    legend = np.full((spec_h, legend_w, 3), 24, np.uint8)
    bar_top, bar_bottom = margin + 14, spec_h - margin
    ramp = np.linspace(255, 0, bar_bottom - bar_top).astype(np.uint8)[:, None]
    bar = cv2.applyColorMap(np.repeat(ramp, bar_w, axis=1), cv2.COLORMAP_INFERNO)
    legend[bar_top:bar_bottom, margin:margin + bar_w] = bar
    cv2.putText(legend, "dBFS", (margin, margin + 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1)
    for k in range(int(range_db // 10) + 1):
        db = top_db - 10 * k
        y = bar_top + int(round((top_db - db) / range_db * (bar_bottom - bar_top - 1)))
        cv2.line(legend, (margin + bar_w, y), (margin + bar_w + 4, y), (200, 200, 200), 1)
        cv2.putText(legend, f"{db:.0f}", (margin + bar_w + 8, y + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (200, 200, 200), 1)
    level_pad = np.full((level_h, legend_w, 3), 24, np.uint8)

    img = np.vstack([np.hstack([spec, legend]), np.hstack([level, level_pad])])
    cv2.imwrite(str(path), img)


def cmd_scenario(args: argparse.Namespace) -> int:
    pitch_map = PitchMap(octaves=args.octaves)
    volume_map = VolumeMap(dead_zone=args.dead_zone)
    gate = HandGate(
        pitch_map,
        volume_map,
        hold_s=args.hold_ms / 1000,
        release_tau_s=args.release_ms / 1000,
        snap_level=args.snap_level,
    )
    config = sim.SimConfig(
        pitch_noise_cents=sim.PESSIMISTIC_PITCH_NOISE_CENTS if args.pessimistic else args.pitch_noise_cents,
        volume_noise_db=args.volume_noise_db,
        vibrato=args.vibrato,
        seed=args.seed,
    )
    segments = sim.default_scenario(config, hold_s=args.hold_ms / 1000)
    duration = segments[-1].end
    timeline = sim.simulate_params(sim.scenario_source(segments), duration, config, gate)
    n_blocks = int(duration * SAMPLE_RATE / BLOCK_SIZE)
    blocks = sim.params_per_block(timeline, n_blocks, BLOCK_SIZE, SAMPLE_RATE)

    r = Renderer(
        glide_tau_s=args.glide_ms / 1000,
        attack_tau_s=args.attack_ms / 1000,
        release_tau_s=args.release_ms / 1000,
        initial_log2f=pitch_map.log2f(0.0),
    )
    x = np.empty(n_blocks * BLOCK_SIZE)
    durations = np.empty(n_blocks)
    for b, p in enumerate(blocks):
        t0 = time.perf_counter()
        out = r.render(p)
        durations[b] = time.perf_counter() - t0
        x[b * BLOCK_SIZE:(b + 1) * BLOCK_SIZE] = out

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    wav_path = out_dir / f"{args.name}.wav"
    png_path = out_dir / f"{args.name}.png"
    write_wav(wav_path, x, SAMPLE_RATE)
    spectrogram_png(png_path, x, SAMPLE_RATE, segments, range_db=args.spec_range_db)

    peak = float(np.max(np.abs(x)))
    print(f"Settings: glide {args.glide_ms} ms, attack {args.attack_ms} ms, release {args.release_ms} ms, "
          f"hold {args.hold_ms} ms, snap below {args.snap_level:.0%}, dead zone {args.dead_zone:.3f}")
    print(f"Pitch {2 ** pitch_map.log2f(0):.1f}-{pitch_map.f_max:.1f} Hz, peak level {volume_map.peak_dbfs} dBFS")
    print(f"Simulation: pitch noise {config.pitch_noise_cents} cent, volume noise {config.volume_noise_db} dB, "
          f"vibrato {'on' if config.vibrato else 'off'}, seed {config.seed}, {len(timeline)} camera frames")
    print(f"Output peak {20 * math.log10(peak):.2f} dBFS; limiter clip blocks {r.clip_blocks}, "
          f"non-finite blocks {r.nonfinite_blocks}, snaps {r.snaps}")
    print(f"render() on this machine: p50 {np.percentile(durations, 50) * 1e6:.0f} us, "
          f"p99 {np.percentile(durations, 99) * 1e6:.0f} us, max {durations.max() * 1e6:.0f} us "
          f"(offline loop, not the audio callback)")
    print("Segments (numbers match the PNG):")
    for i, seg in enumerate(segments):
        print(f"  {i + 1:2d}  {seg.start:6.3f}-{seg.end:6.3f} s  {seg.label}")
    print(f"Wrote {wav_path}")
    print(f"Wrote {png_path}")
    return 0


def cmd_tau_table(args: argparse.Namespace) -> int:
    print("tau  fc      6 Hz kept           30 Hz kept          zipper (>=20 Hz)")
    print("(ms) (Hz)    formula  measured   formula  measured   reduction (dB)")
    for tau_ms in args.taus:
        tau = tau_ms / 1000
        fc = 1 / (2 * math.pi * tau)
        p6, m6 = analysis.predicted_ratio(6, tau), analysis.measured_ratio(6, tau)
        p30, m30 = analysis.predicted_ratio(30, tau), analysis.measured_ratio(30, tau)
        z = analysis.zipper_reduction_db(tau)
        print(f"{tau_ms:4.0f} {fc:6.2f}  {p6:6.1%}   {m6:6.1%}     {p30:6.1%}   {m30:6.1%}     {z:5.1f}")
    return 0


def cmd_dead_zone(args: argparse.Namespace) -> int:
    print(f"Hand resting at u_v = 0 for {args.seconds:.0f} s, volume noise {args.volume_noise_db} dB, seed {args.seed}")
    print("dead zone  sigma(u_v)  frames  sounding  silent->sound toggles")
    for dz in args.zones:
        gate = HandGate(volume_map=VolumeMap(dead_zone=dz))
        config = sim.SimConfig(volume_noise_db=args.volume_noise_db, seed=args.seed)
        timeline = sim.simulate_params(lambda t: (0.5, 0.0), args.seconds, config, gate)
        sounding = toggles = 0
        prev = 0.0
        for _, p in timeline:
            if p.amp > 0.0:
                sounding += 1
                toggles += prev == 0.0
            prev = p.amp
        sigma = args.volume_noise_db / gate.volume_map.db_per_u()
        print(f"  {dz:5.3f}    {sigma:7.4f}   {len(timeline):6d}  {sounding:8d}  {toggles:6d}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scenario", help="render the simulation scenario to WAV + PNG")
    s.add_argument("--glide-ms", type=float, default=15.0)
    s.add_argument("--attack-ms", type=float, default=10.0)
    s.add_argument("--release-ms", type=float, default=40.0)
    s.add_argument("--hold-ms", type=float, default=100.0)
    s.add_argument("--snap-level", type=float, default=0.05,
                   help="snap on return only below this share of the released level")
    s.add_argument("--octaves", type=float, default=3.0)
    s.add_argument("--dead-zone", type=float, default=VolumeMap().dead_zone)
    s.add_argument("--pitch-noise-cents", type=float, default=5.0)
    s.add_argument("--pessimistic", action="store_true", help="pitch noise 15 cent")
    s.add_argument("--volume-noise-db", type=float, default=0.4)
    s.add_argument("--vibrato", action=argparse.BooleanOptionalAction, default=True)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--out-dir", default=str(DEFAULT_OUT))
    s.add_argument("--name", default="scenario")
    s.add_argument("--spec-range-db", type=float, default=60.0, help="spectrogram colour range")
    s.set_defaults(func=cmd_scenario)

    t = sub.add_parser("tau-table", help="glide tau vs vibrato and 30 Hz steps")
    t.add_argument("--taus", type=float, nargs="+", default=[10, 15, 20, 30], help="ms")
    t.set_defaults(func=cmd_tau_table)

    d = sub.add_parser("dead-zone", help="resting-hand toggles for several dead zones")
    d.add_argument("--zones", type=float, nargs="+", default=[0.0, 0.02, 0.03])
    d.add_argument("--seconds", type=float, default=60.0)
    d.add_argument("--volume-noise-db", type=float, default=0.4)
    d.add_argument("--seed", type=int, default=7)
    d.set_defaults(func=cmd_dead_zone)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
