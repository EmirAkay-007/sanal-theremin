"""Headless audio engine probe (Phase 1 B): underflows and callback timing.

Runs the real AudioEngine (sounddevice OutputStream, WASAPI shared, 48000 Hz,
block 256, latency 'low') with no window, under one or more load scenarios:

  idle   nothing else running in this process except the control loop.
  cpu    one busy-loop process per logical CPU (os.cpu_count()), started
         before the stream. Separate processes: they compete for the cores,
         not for this process's GIL.
  gil    one busy pure-Python thread in this process. The audio callback
         needs the GIL to start; CPython hands the GIL over every
         sys.getswitchinterval() seconds (5 ms by default, about one block).

In every scenario the main thread acts as the control thread: at 30 Hz it
writes new targets (a slow triangle sweep over G3-G6 at --level-db), as the
mouse / camera loop will in Phase 1 C. A stats thread drains the callback
ring; the report is computed after the run, outside the callback.

Report per scenario: callback duration p50 / p99 / max, callback interval
(differences of the perf_counter entry times) p50 / p99 / max against the
nominal 5.333 ms, intervals above 2 blocks (10.67 ms) and 20 ms, underflows
(with their times), limiter counters (clip / non-finite blocks), callback
errors. Acceptance (docs/kararlar.md, addition 3 of 2026-10-19):
  mandatory  0 underflows in 10 minutes, in every scenario
  diagnostic idle: callback duration p99 < 1 ms

Raw data per scenario (entry times, durations, underflow flags) is written to
data/faz1/engine_<scenario>_<timestamp>.npz with the summary next to it as
JSON, for your own analysis.

Unlike the Phase 0 tools this one imports the theremin package.

Examples (Windows PowerShell, repository root, venv active):
  python tools\\engine_probe.py --list
  python -u tools\\engine_probe.py --output-device 15 --scenario all
  python -u tools\\engine_probe.py --output-device 15 --scenario gil --switch-interval-ms 1
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np

from theremin.audio import engine as engine_mod
from theremin.audio.engine import AudioEngine
from theremin.audio.stats import StatsCollector, Summary
from theremin.mapping import Params, PitchMap, db_to_gain

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "data" / "faz1"
SCENARIOS = ("idle", "cpu", "gil")
NOMINAL_INTERVAL_MS = 1000.0 * 256 / 48000
DIAG_P99_MS = 1.0


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", action="store_true", help="list output devices (WASAPI only when present) and exit")
    p.add_argument("--output-device", type=int, default=None, help="output device index from --list")
    p.add_argument("--scenario", choices=SCENARIOS + ("all",), default="all")
    p.add_argument("--duration", type=float, default=600.0, help="seconds per scenario (default 600 = 10 min)")
    p.add_argument("--latency", default=engine_mod.DEFAULT_LATENCY,
                   help="suggested latency passed to PortAudio: low, high or seconds (default low)")
    p.add_argument("--level-db", type=float, default=-30.0,
                   help="level of the test tone in dBFS (default -30; at most -12, the u_v = 1 level)")
    p.add_argument("--sweep-s", type=float, default=8.0, help="period of the G3-G6 triangle sweep, seconds")
    p.add_argument("--control-hz", type=float, default=30.0, help="rate of target updates (default 30)")
    p.add_argument("--cpu-workers", type=int, default=os.cpu_count() or 1,
                   help="busy processes in the cpu scenario (default: os.cpu_count())")
    p.add_argument("--switch-interval-ms", type=float, default=None,
                   help="sys.setswitchinterval for the whole run, in ms (default: unchanged, 5 ms)")
    p.add_argument("--settle", type=float, default=1.0, help="seconds between starting the load and the stream")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="directory for the .npz / .json files")
    p.add_argument("--no-save", action="store_true", help="do not write raw data")
    args = p.parse_args(argv)
    if args.latency not in ("low", "high"):
        try:
            args.latency = float(args.latency)
        except ValueError:
            p.error("--latency must be low, high or a number of seconds")
    if args.level_db > -12.0:
        p.error("--level-db must be <= -12 (the u_v = 1 level)")
    if args.duration <= 0 or args.control_hz <= 0 or args.sweep_s <= 0:
        p.error("--duration, --control-hz and --sweep-s must be positive")
    if args.switch_interval_ms is not None and args.switch_interval_ms <= 0:
        p.error("--switch-interval-ms must be positive")
    return args


# --- Load generators ------------------------------------------------------------

def cpu_burn(stop) -> None:
    """Busy loop until stop (a multiprocessing.Event) is set. Runs in a child process."""
    x = 0
    while not stop.is_set():
        for i in range(200_000):
            x += i * i


def gil_burn(stop: threading.Event, counter: list[int]) -> None:
    """Pure-Python busy loop in this process: holds the GIL except at switch points."""
    x = 0
    while not stop.is_set():
        for i in range(10_000):
            x += i * i
        counter[0] += 1


class Load:
    """Starts and stops the load of one scenario."""

    def __init__(self, scenario: str, cpu_workers: int) -> None:
        self.scenario = scenario
        self.cpu_workers = cpu_workers
        self._procs: list = []
        self._mp_stop = None
        self._thread_stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.gil_loops = [0]

    def describe(self) -> str:
        if self.scenario == "cpu":
            return f"{self.cpu_workers} busy processes"
        if self.scenario == "gil":
            return "1 busy Python thread in this process"
        return "no load"

    def start(self) -> None:
        if self.scenario == "cpu":
            self._mp_stop = mp.Event()
            for _ in range(self.cpu_workers):
                proc = mp.Process(target=cpu_burn, args=(self._mp_stop,), daemon=True)
                proc.start()
                self._procs.append(proc)
        elif self.scenario == "gil":
            self._thread = threading.Thread(target=gil_burn, args=(self._thread_stop, self.gil_loops),
                                            name="gil-load", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        if self._mp_stop is not None:
            self._mp_stop.set()
            for proc in self._procs:
                proc.join(timeout=5)
                if proc.is_alive():
                    proc.terminate()
        self._thread_stop.set()
        if self._thread is not None:
            self._thread.join()


# --- Control loop ---------------------------------------------------------------

def sweep_params(t: float, period_s: float, amp: float, pitch_map: PitchMap) -> Params:
    """Triangle sweep u_p 0 -> 1 -> 0 over period_s, constant gain."""
    phase = (t / period_s) % 1.0
    u_p = 2.0 * phase if phase < 0.5 else 2.0 - 2.0 * phase
    return Params(pitch_map.log2f(u_p), amp, 1)


def control_loop(engine: AudioEngine, duration: float, rate_hz: float, sweep_s: float,
                 amp: float, progress_every_s: float = 60.0) -> None:
    pitch_map = PitchMap()
    period = 1.0 / rate_hz
    t0 = time.perf_counter()
    next_t = t0
    next_progress = t0 + progress_every_s
    while True:
        now = time.perf_counter()
        t = now - t0
        if t >= duration:
            break
        engine.set_params(sweep_params(t, sweep_s, amp, pitch_map))
        if now >= next_progress:
            c = engine.counters()
            print(f"    {t:6.0f} s: callbacks {c['callbacks']}, underflows {c['underflows']}, "
                  f"clip {c['clip_blocks']}, errors {c['errors']}", flush=True)
            next_progress += progress_every_s
        next_t += period
        time.sleep(max(0.0, next_t - time.perf_counter()))


# --- Report ---------------------------------------------------------------------

def verdicts(scenario: str, s: Summary, counters: dict[str, int]) -> dict[str, bool | None]:
    v: dict[str, bool | None] = {"mandatory_0_underflow": s.underflows == 0 and counters["underflows"] == 0}
    v["diag_p99_lt_1ms"] = (s.duration_ms.p99 < DIAG_P99_MS) if scenario == "idle" else None
    return v


def format_report(scenario: str, s: Summary, counters: dict[str, int], info: dict) -> str:
    v = verdicts(scenario, s, counters)
    expected = info["duration_s"] * 48000 / 256
    over = ", ".join(f"> {th:g} ms: {n}" for th, n in s.intervals_over_ms.items())
    uf_times = ", ".join(f"{x:.2f}" for x in s.underflow_times_s[:20])
    if len(s.underflow_times_s) > 20:
        uf_times += ", ..."
    lines = [
        f"[{scenario}] {info['load']}; switchinterval {info['switch_interval_ms']:.1f} ms; "
        f"stream.latency {info['stream_latency_ms']} ms",
        f"  callbacks {s.callbacks} (expected ~{expected:.0f}), lost ring entries {s.lost}",
        f"  callback duration ms: p50 {s.duration_ms.p50:.3f}  p99 {s.duration_ms.p99:.3f}  "
        f"max {s.duration_ms.max:.3f}",
        f"  callback interval ms: p50 {s.interval_ms.p50:.3f}  p99 {s.interval_ms.p99:.3f}  "
        f"max {s.interval_ms.max:.3f}  (nominal {NOMINAL_INTERVAL_MS:.3f}); {over}",
        f"  underflows {counters['underflows']}" + (f" at t = {uf_times} s" if uf_times else ""),
        f"  limiter: clip blocks {counters['clip_blocks']}, non-finite blocks {counters['nonfinite_blocks']}; "
        f"callback errors {counters['errors']}, bad frame counts {counters['bad_frames']}",
        f"  stop: release reached the floor = {info['stop_reached']}",
        f"  MANDATORY 0 underflows: {'PASS' if v['mandatory_0_underflow'] else 'FAIL'}",
    ]
    if v["diag_p99_lt_1ms"] is not None:
        lines.append(f"  DIAGNOSTIC duration p99 < {DIAG_P99_MS:g} ms: "
                     f"{'PASS' if v['diag_p99_lt_1ms'] else 'FAIL'}")
    if scenario == "gil":
        lines.append(f"  gil thread loops: {info.get('gil_loops', 0)}")
    return "\n".join(lines)


def save(out_dir: Path, scenario: str, stamp: str, collector: StatsCollector, summary: Summary,
         counters: dict[str, int], info: dict) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    t, d, u, _ = collector.arrays()
    base = out_dir / f"engine_{scenario}_{stamp}"
    np.savez_compressed(base.with_suffix(".npz"), t_enter_s=t, duration_s=d, underflow=u)
    doc = {"scenario": scenario, "info": info, "counters": counters, "summary": asdict(summary),
           "verdicts": verdicts(scenario, summary, counters)}
    doc["summary"]["intervals_over_ms"] = {str(k): n for k, n in summary.intervals_over_ms.items()}
    base.with_suffix(".json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return base


# --- Main -----------------------------------------------------------------------

def list_devices(sd) -> None:
    apis = sd.query_hostapis()
    wasapi = [i for i, a in enumerate(apis) if a["name"] == engine_mod.WASAPI_NAME]
    print("Output devices" + (" (Windows WASAPI):" if wasapi else ":"))
    for i, dev in enumerate(sd.query_devices()):
        if dev["max_output_channels"] < 1 or (wasapi and dev["hostapi"] not in wasapi):
            continue
        print(f"  [{i:2d}] {dev['name']}  out={dev['max_output_channels']}  "
              f"default rate={dev['default_samplerate']:.0f} Hz  ({apis[dev['hostapi']]['name']})")


def run_scenario(args, scenario: str, stamp: str) -> dict:
    load = Load(scenario, args.cpu_workers)
    eng = AudioEngine(device=args.output_device, latency=args.latency)
    collector = StatsCollector(eng.ring)
    amp = db_to_gain(args.level_db)
    print(f"[{scenario}] starting: {load.describe()}, {args.duration:.0f} s", flush=True)
    load.start()
    try:
        time.sleep(args.settle)
        collector.start()
        eng.set_params(sweep_params(0.0, args.sweep_s, amp, PitchMap()))
        eng.start()
        latency = eng.stream_latency
        try:
            control_loop(eng, args.duration, args.control_hz, args.sweep_s, amp)
        finally:
            stop_reached = eng.stop()
            collector.stop()
    finally:
        load.stop()
    summary = collector.summary()
    counters = eng.counters()
    info = {
        "load": load.describe(),
        "duration_s": args.duration,
        "device": args.output_device,
        "latency_arg": args.latency,
        "stream_latency_ms": None if latency is None else round(latency * 1000, 2),
        "switch_interval_ms": sys.getswitchinterval() * 1000,
        "level_db": args.level_db,
        "control_hz": args.control_hz,
        "cpu_workers": args.cpu_workers if scenario == "cpu" else 0,
        "gil_loops": load.gil_loops[0],
        "stop_reached": stop_reached,
    }
    print(format_report(scenario, summary, counters, info), flush=True)
    if not args.no_save:
        base = save(args.out, scenario, stamp, collector, summary, counters, info)
        print(f"  raw data: {base}.npz / .json", flush=True)
    return {"scenario": scenario, "summary": summary, "counters": counters, "info": info}


def main(argv=None) -> int:
    args = parse_args(argv)
    sd = engine_mod.import_sounddevice()
    if args.list:
        list_devices(sd)
        return 0
    if args.switch_interval_ms is not None:
        sys.setswitchinterval(args.switch_interval_ms / 1000.0)
    dev = sd.query_devices(args.output_device, "output")
    api = engine_mod.hostapi_name(sd, args.output_device)
    print(f"Python {sys.version.split()[0]}, sounddevice {sd.__version__}, {sd.get_portaudio_version()[1]}")
    print(f"Output: [{args.output_device}] {dev['name']} ({api}), {dev['max_output_channels']} ch, "
          f"48000 Hz, block 256, latency {args.latency}, level {args.level_db:g} dBFS")
    if sys.platform == "win32" and api != engine_mod.WASAPI_NAME:
        print(f"WARNING: the device is not a {engine_mod.WASAPI_NAME} device; pick one from --list")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    scenarios = SCENARIOS if args.scenario == "all" else (args.scenario,)
    results = [run_scenario(args, sc, stamp) for sc in scenarios]
    print("\nSummary")
    print(f"  {'scenario':8s} {'underflow':>9s} {'dur p99':>8s} {'dur max':>8s} "
          f"{'int p99':>8s} {'int max':>8s}  mandatory")
    ok = True
    for r in results:
        s, c = r["summary"], r["counters"]
        passed = verdicts(r["scenario"], s, c)["mandatory_0_underflow"]
        ok &= passed
        print(f"  {r['scenario']:8s} {c['underflows']:9d} {s.duration_ms.p99:8.3f} {s.duration_ms.max:8.3f} "
              f"{s.interval_ms.p99:8.3f} {s.interval_ms.max:8.3f}  {'PASS' if passed else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
