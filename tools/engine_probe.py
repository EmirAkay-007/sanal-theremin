"""Headless audio engine probe (Phase 1 B): lost blocks and callback timing.

Runs the real AudioEngine (sounddevice OutputStream, WASAPI shared, 48000 Hz,
block 256, latency 'low') with no window, under one or more load scenarios:

  idle   nothing else running in this process except the control loop.
  cpu    one busy-loop process per logical CPU (os.cpu_count()), started
         before the stream. Separate processes: they compete for the cores,
         not for this process's GIL.
  gil    one busy pure-Python thread in this process. The audio callback
         needs the GIL to start; CPython asks the thread holding it to let go
         after sys.getswitchinterval() seconds. AudioEngine.start() sets it
         to 1 ms (5 ms is CPython's default); --switch-interval-ms overrides.

In every scenario the main thread acts as the control thread: at 30 Hz it
writes new targets (a slow triangle sweep over G3-G6 at --level-db), as the
mouse / camera loop will in Phase 1 C. A stats thread drains the callback
ring; the report is computed after the run, outside the callback.

Acceptance (docs/kararlar.md, PR #4 review, 2026-10-19):
  mandatory   lost blocks ~ 0 in every scenario (at most --max-lost-blocks,
              default 3). A skipped block is a gap in the sound. Since
              2026-10-25 (docs/kararlar.md, "LOST taban yöntemi") counted as
              the rise of the deficit floor from the 1 s after the anchor
              (first callback after --skip-start-s) to the last 1 s; the
              end-point count used before (expected from the time between
              the anchor and the last callback, minus the callbacks that
              happened) is printed next to it.
  diagnostic  loss events (when the deficit rose for good by >= 1 block, with
              time and size), intervals longer than 20 ms, interval max,
              duration max.
The underflow flag is still reported, but PortAudio's WASAPI host API did not
raise it for the blocks lost under GIL load: it is not reliable there.

Raw data per scenario (entry times, durations, underflow flags) is written to
data/faz1/engine_<scenario>_<timestamp>.npz with the summary next to it as
JSON. --reanalyze recomputes the report from those files without a sound
card (the wildcard is expanded by the tool, so it works in PowerShell too);
it also reads the engine_mouse_*.npz sessions of tools/mouse_theremin.py,
which use the same format (theremin.audio.report). When the loss events add
up to more than 2 blocks less (or more) than LOST, the report also lists the
smaller rises of 0.3-0.9 block (docs/plan-faz0-faz1.md, section 6).

--bias-check runs both LOST methods on the WASAPI-like model of
theremin.audio.callback_model (synthetic, not a measurement: 100 seeds with
and without injected losses) and prints their error side by side.

Unlike the Phase 0 tools this one imports the theremin package.

Examples (Windows PowerShell, repository root, venv active):
  python tools\\engine_probe.py --list
  python -u tools\\engine_probe.py --output-device 15 --scenario all
  python -u tools\\engine_probe.py --output-device 15 --scenario gil --switch-interval-ms 5
  python tools\\engine_probe.py --reanalyze data\\faz1\\engine_*.npz
  python tools\\engine_probe.py --bias-check
"""

from __future__ import annotations

import argparse
import glob
import json
import multiprocessing as mp
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

from theremin.audio import engine as engine_mod
from theremin.audio.callback_model import bias_runs
from theremin.audio.engine import AudioEngine
from theremin.audio.report import (  # noqa: F401  (re-exported for the tests)
    DEFAULT_MAX_LOST,
    PERIOD_S,
    format_event_context,
    format_events,
    format_report,
    format_small_rises,
    save,
    summary_table,
    verdicts,
)
from theremin.audio.stats import DEFAULT_SKIP_START_S, StatsCollector, Summary, summarize
from theremin.mapping import Params, PitchMap, db_to_gain

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "data" / "faz1"
SCENARIOS = ("idle", "cpu", "gil")


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", action="store_true", help="list output devices (WASAPI only when present) and exit")
    p.add_argument("--reanalyze", nargs="+", metavar="NPZ",
                   help="recompute the report from saved .npz files (wildcards allowed) and exit")
    p.add_argument("--bias-check", action="store_true",
                   help="both LOST methods on the synthetic WASAPI model, side by side, and exit")
    p.add_argument("--seeds", type=int, default=100, help="runs per case for --bias-check (default 100)")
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
                   help="GIL switch interval while the stream runs, in ms "
                        f"(default: AudioEngine's {engine_mod.SWITCH_INTERVAL_S * 1000:g} ms)")
    p.add_argument("--max-lost-blocks", type=float, default=DEFAULT_MAX_LOST,
                   help=f"mandatory criterion: lost blocks at most this (default {DEFAULT_MAX_LOST:g})")
    p.add_argument("--skip-start-s", type=float, default=DEFAULT_SKIP_START_S,
                   help=f"start-up left out of the block count, s (default {DEFAULT_SKIP_START_S:g})")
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
    if args.max_lost_blocks < 0 or args.skip_start_s < 0:
        p.error("--max-lost-blocks and --skip-start-s must be >= 0")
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
            print(f"    {t:6.0f} s: callbacks {c['callbacks']}, underflow flags {c['underflows']}, "
                  f"clip {c['clip_blocks']}, errors {c['errors']}", flush=True)
            next_progress += progress_every_s
        next_t += period
        time.sleep(max(0.0, next_t - time.perf_counter()))


# --- Re-analysis ----------------------------------------------------------------

def expand_paths(patterns: list[str]) -> list[Path]:
    """Expand wildcards here: PowerShell passes them to Python unexpanded."""
    paths: list[Path] = []
    for pat in patterns:
        hits = sorted(glob.glob(pat)) if glob.has_magic(pat) else [pat]
        paths += [Path(h) for h in hits]
    return paths


def analyze_file(path: Path, skip_start_s: float = DEFAULT_SKIP_START_S) -> tuple[str, dict, dict, Summary]:
    with np.load(path) as data:
        t = np.asarray(data["t_enter_s"], dtype=np.float64)
        d = np.asarray(data["duration_s"], dtype=np.float64)
        u = np.asarray(data["underflow"], dtype=np.uint8)
        extra_arrays = {k: np.asarray(data[k]) for k in ("marker_t_s", "ui_stalls") if k in data}
    meta_path = path.with_suffix(".json")
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    parts = path.stem.split("_")          # engine_<scenario>_<timestamp>
    scenario = meta.get("scenario") or (parts[1] if len(parts) > 2 else path.stem)
    info = dict(meta.get("info", {}))
    counters = meta.get("counters", {})
    lost_entries = int(meta.get("summary", {}).get("lost", 0))
    summary = summarize(t, d, u, np.diff(t), PERIOD_S, lost_entries, skip_start_s)
    # Extra lines for the report, not saved: small rises (plan section 6) and,
    # for mouse_theremin sessions, the markers and UI stalls around each event.
    extras = [format_small_rises(summary, t, PERIOD_S, skip_start_s)]
    if extra_arrays.get("marker_t_s") is not None or extra_arrays.get("ui_stalls") is not None:
        extras.append(format_event_context(summary.events, extra_arrays.get("marker_t_s", np.empty(0)),
                                           extra_arrays.get("ui_stalls", np.empty((0, 2)))))
    info["report_extras"] = "\n".join(x for x in extras if x)
    return scenario, info, counters, summary


def reanalyze(patterns: list[str], max_lost: float, skip_start_s: float) -> int:
    paths = expand_paths(patterns)
    missing = [p for p in paths if not p.exists()]
    if not paths or missing:
        print("No such file: " + ", ".join(str(p) for p in (missing or patterns)))
        return 2
    results = [(path, *analyze_file(path, skip_start_s)) for path in paths]
    # idle, cpu, gil (then other tools' runs, e.g. mouse); within a scenario
    # the longest switch interval first
    order = {sc: k for k, sc in enumerate(SCENARIOS)}
    results.sort(key=lambda r: (order.get(r[1], len(order)), -(r[2].get("switch_interval_ms") or 0.0)))
    rows = []
    for path, scenario, info, counters, s in results:
        print(f"{path}")
        print(format_report(scenario, s, counters, info, max_lost), flush=True)
        if info.get("report_extras"):
            print(info["report_extras"], flush=True)
        rows.append((scenario, info, s))
    print()
    print(summary_table(rows, max_lost))
    return 0 if all(verdicts(s, max_lost)["mandatory_lost_blocks"] for _, _, s in rows) else 1


BIAS_CASES = (
    # label, losses, wake jitter (s), ppm
    ("no losses, wake-up jitter 0-0.5 ms", False, 0.0005, 0.0),
    ("no losses, wake-up jitter 0-3 ms", False, 0.003, 0.0),
    ("1-3 losses (12-80 ms stalls), jitter 0-0.5 ms", True, 0.0005, 0.0),
    ("1-3 losses, jitter 0-3 ms, clock +20 ppm", True, 0.003, 20.0),
)


def bias_check(seeds: int) -> str:
    """Error (LOST - true lost blocks) of both methods on the synthetic model, per case."""
    lines = [f"LOST bias check: WASAPI-like model (theremin.audio.callback_model), synthetic, not a measurement; "
             f"{seeds} runs of 15-240 s per case",
             f"  {'case':48s} {'method':9s} {'mean':>7s} {'sd':>6s} {'min':>7s} {'max':>7s}   "
             f"(LOST - true lost blocks)"]
    for k, (label, losses, jitter, ppm) in enumerate(BIAS_CASES):
        rows = bias_runs(seeds, losses=losses, first_seed=1000 * k, wake_jitter_s=jitter, ppm=ppm)
        truth = np.array([r.truth for r in rows])
        for method, values in (("floor", [r.floor for r in rows]), ("end-point", [r.endpoint for r in rows])):
            err = np.asarray(values) - truth
            lines.append(f"  {label if method == 'floor' else '':48s} {method:9s} {err.mean():+7.3f} {err.std():6.3f} "
                         f"{err.min():+7.3f} {err.max():+7.3f}")
        if losses:
            lines.append(f"  {'':48s} true lost blocks per run: {truth.min():.1f}-{truth.max():.1f}")
    return "\n".join(lines)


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


def engine_switch_interval_s(args) -> float:
    if args.switch_interval_ms is None:
        return engine_mod.SWITCH_INTERVAL_S
    return args.switch_interval_ms / 1000.0


def run_scenario(args, scenario: str, stamp: str) -> tuple[str, dict, Summary]:
    load = Load(scenario, args.cpu_workers)
    eng = AudioEngine(device=args.output_device, latency=args.latency,
                      switch_interval_s=engine_switch_interval_s(args))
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
        switch_ms = sys.getswitchinterval() * 1000   # as set by the engine for this run
        try:
            control_loop(eng, args.duration, args.control_hz, args.sweep_s, amp)
        finally:
            stop_reached = eng.stop()
            collector.stop()
    finally:
        load.stop()
    summary = collector.summary(PERIOD_S, args.skip_start_s)
    counters = eng.counters()
    info = {
        "load": load.describe(),
        "duration_s": args.duration,
        "device": args.output_device,
        "latency_arg": args.latency,
        "stream_latency_ms": None if latency is None else round(latency * 1000, 2),
        "switch_interval_ms": switch_ms,
        "level_db": args.level_db,
        "control_hz": args.control_hz,
        "cpu_workers": args.cpu_workers if scenario == "cpu" else 0,
        "gil_loops": load.gil_loops[0],
        "stop_reached": stop_reached,
    }
    print(format_report(scenario, summary, counters, info, args.max_lost_blocks), flush=True)
    rises = format_small_rises(summary, collector.arrays()[0], PERIOD_S, args.skip_start_s)
    if rises:
        print(rises, flush=True)
    if not args.no_save:
        base = save(args.out, scenario, stamp, collector, summary, counters, info, args.max_lost_blocks)
        print(f"  raw data: {base}.npz / .json", flush=True)
    return scenario, info, summary


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.reanalyze:
        return reanalyze(args.reanalyze, args.max_lost_blocks, args.skip_start_s)
    if args.bias_check:
        print(bias_check(args.seeds))
        return 0
    sd = engine_mod.import_sounddevice()
    if args.list:
        list_devices(sd)
        return 0
    dev = sd.query_devices(args.output_device, "output")
    api = engine_mod.hostapi_name(sd, args.output_device)
    print(f"Python {sys.version.split()[0]}, sounddevice {sd.__version__}, {sd.get_portaudio_version()[1]}")
    print(f"Output: [{args.output_device}] {dev['name']} ({api}), {dev['max_output_channels']} ch, "
          f"48000 Hz, block 256, latency {args.latency}, level {args.level_db:g} dBFS, "
          f"switchinterval {engine_switch_interval_s(args) * 1000:g} ms")
    if sys.platform == "win32" and api != engine_mod.WASAPI_NAME:
        print(f"WARNING: the device is not a {engine_mod.WASAPI_NAME} device; pick one from --list")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    scenarios = SCENARIOS if args.scenario == "all" else (args.scenario,)
    rows = [run_scenario(args, sc, stamp) for sc in scenarios]
    print()
    print(summary_table(rows, args.max_lost_blocks))
    return 0 if all(verdicts(s, args.max_lost_blocks)["mandatory_lost_blocks"] for _, _, s in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
