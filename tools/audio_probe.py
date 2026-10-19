"""Audio probe (Phase 0): WASAPI latency, underflows and a loopback click test.

For every combination of mode (shared / exclusive) and block size (128 / 256
/ 512) the probe runs two tests:

  latency   Output-only stream that plays silence for --duration seconds.
            Prints stream.latency (what PortAudio reports) and counts
            output underflows.
  loopback  Full-duplex stream: plays --clicks short clicks through the
            speaker and records the microphone in the same callback. The
            delay of each click in the recording is found by cross-correlation
            (input sample index - output sample index), so the result is the
            round trip: output + input latency, an upper bound for the output
            latency. Each click also gets a reliability value: the correlation
            peak over the RMS of the correlation away from the peak, in dB.

  inout     Loopback with the output and input modes set separately
            (--test inout). Default combinations, output/input:
            shared/shared, exclusive/shared, shared/exclusive. The microphone
            latency is the same in the first two, so their difference is the
            output difference:
                exclusive output gain = RT(sh, sh) - RT(ex, sh)
                exclusive input diff  = RT(sh, ex) - RT(sh, sh)
            Next to each duplex result the probe prints the output latency the
            duplex stream reports and the stream.latency of an output-only
            stream in the same mode and block: if they differ by more than one
            block, the duplex stream does not use the output-only path and the
            gain above does not describe it. If PortAudio refuses a mixed-mode
            duplex stream, the error is printed; there is no fallback.

  split     Separate streams (--test split): a shared InputStream on the
            microphone and its own OutputStream on the speaker, shared or
            exclusive, the stream an application would use. The two streams
            share no sample clock, so both are put on time.perf_counter():
            every callback stores perf_counter() at its entry and the index
            of its first frame. Around each click a least-squares line
            time = a + b * frame index is fitted to the callbacks within
            --fit-window seconds; its value at a frame index is the time of
            that frame. Round trip of a click =
                time(input frame where it is found) - time(output frame it starts at)
            PortAudio's latency figures and the DAC / ADC times in time_info
            do not enter this; they are only printed next to it. The input
            and its time convention are the same in every run, so the
            absolute value carries a fixed offset and the result is the
            difference:
                exclusive output gain = RT(out sh) - RT(out ex)
            Each output mode runs --runs times, alternating (sh, ex, sh, ex,
            ...), because round trips moved by ~3 ms between sessions while
            staying within ~0.01 ms inside one run. The offset of the method is
            shown against one duplex shared/shared run per block.

The sample rate defaults to the output device's default format (decision 9),
which PortAudio reports as the WASAPI shared-mode mix format. Exclusive mode
fails when Windows does not allow exclusive control of the device; the probe
prints the error and goes on.

Usage (Windows, venv active):
    python tools\\audio_probe.py --list
    python tools\\audio_probe.py
    python tools\\audio_probe.py --test loopback --modes shared --blocks 256
    python tools\\audio_probe.py --test inout --blocks 128 256
    python tools\\audio_probe.py --test split --blocks 128 256

Standalone: no imports from src/theremin. sounddevice is imported in main()
so the analysis functions can be tested without an audio device.
"""

from __future__ import annotations

import argparse
import math
import sys
import threading
import time

import numpy as np

WASAPI_NAME = "Windows WASAPI"
MODES = ("shared", "exclusive")

# Click: Hann-windowed linear chirp. A chirp spreads the energy over a band the
# laptop speaker and microphone both pass, so the correlation peak is narrow
# (about 1 / bandwidth = 0.2 ms) and stands out from noise better than a
# single-sample impulse of the same peak level.
CLICK_MS = 5.0
CLICK_F0 = 1000.0
CLICK_F1 = 6000.0
# Around the correlation peak this many ms are excluded from the noise estimate.
PEAK_GUARD_MS = 2.0
# Below this the click detection is reported as unreliable. With no click at
# all (noise only) the highest of the ~24000 correlation values in a 0.5 s
# window already sits about 12-13 dB above their RMS (measured on synthetic
# Gaussian noise in tests/test_tools.py). 18 dB leaves ~5 dB above that.
# Heuristic; revisit after the first real measurements.
MIN_RELIABLE_DB = 18.0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--list", action="store_true", help="list WASAPI devices and exit")
    p.add_argument("--test", choices=("latency", "loopback", "all", "inout", "split"), default="all")
    p.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES),
                   help="latency / loopback / all: modes, the same for input and output; "
                        "split: output modes (the input is always shared)")
    p.add_argument("--out-mode", choices=MODES,
                   help="inout: run only this output mode (with --in-mode) instead of the default combinations")
    p.add_argument("--in-mode", choices=MODES, help="inout: input mode, see --out-mode")
    p.add_argument("--blocks", nargs="+", type=int,
                   help="block sizes (default 128 256 512; inout and split: 128 256)")
    p.add_argument("--output-device", type=int, help="device index (default: WASAPI default output)")
    p.add_argument("--input-device", type=int, help="device index (default: WASAPI default input)")
    p.add_argument("--samplerate", type=int, help="default: the output device's default format")
    p.add_argument("--latency", default="low",
                   help="suggested latency passed to PortAudio: low, high or seconds (default low)")
    p.add_argument("--duration", type=float, default=10.0, help="seconds per latency test")
    p.add_argument("--clicks", type=int, default=10, help="clicks per loopback test")
    p.add_argument("--click-interval", type=float, default=1.0, help="seconds between clicks")
    p.add_argument("--max-delay", type=float, default=0.5,
                   help="longest round trip searched, seconds (must be < --click-interval)")
    p.add_argument("--click-level", type=float, default=-12.0, help="click peak level in dBFS")
    p.add_argument("--input-channel", type=int, default=0, help="microphone channel used for detection")
    p.add_argument("--reference-duration", type=float, default=2.0,
                   help="inout: seconds of the output-only stream opened for its stream.latency")
    p.add_argument("--runs", type=int, default=3,
                   help="split: runs per output mode, alternating the modes (default 3)")
    p.add_argument("--fit-window", type=float, default=1.0,
                   help="split: callbacks within this many seconds of a click fit its time line")
    p.add_argument("--no-duplex-check", action="store_true",
                   help="split: skip the duplex shared/shared run that shows the method's offset")
    args = p.parse_args(argv)
    if args.blocks is None:
        args.blocks = [128, 256] if args.test in ("inout", "split") else [128, 256, 512]
    if args.runs < 1:
        p.error("--runs must be at least 1")
    if args.fit_window <= 0:
        p.error("--fit-window must be positive")
    if (args.out_mode is None) != (args.in_mode is None):
        p.error("--out-mode and --in-mode go together")
    if args.max_delay >= args.click_interval:
        p.error("--max-delay must be smaller than --click-interval")
    if args.click_level > -6.0:
        p.error("--click-level above -6 dBFS is not allowed (decision: -6 dBFS ceiling)")
    if args.latency not in ("low", "high"):
        try:
            args.latency = float(args.latency)
        except ValueError:
            p.error("--latency must be low, high or a number of seconds")
    return args


# --- Signal generation and analysis (no audio device needed) -----------------

def make_click(fs: int, level_dbfs: float) -> np.ndarray:
    n = max(8, int(round(CLICK_MS * 1e-3 * fs)))
    t = np.arange(n) / fs
    duration = n / fs
    phase = 2 * np.pi * (CLICK_F0 * t + (CLICK_F1 - CLICK_F0) * t**2 / (2 * duration))
    click = np.sin(phase) * np.hanning(n)
    click *= 10 ** (level_dbfs / 20) / np.max(np.abs(click))
    return click.astype(np.float32)


def make_playback(click: np.ndarray, fs: int, n_clicks: int, interval_s: float,
                  lead_in_s: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Mono playback signal and the start index of every click in it."""
    step = int(round(interval_s * fs))
    first = int(round(lead_in_s * fs))
    starts = first + step * np.arange(n_clicks)
    total = starts[-1] + step  # one full interval after the last click for its echo
    play = np.zeros(total, dtype=np.float32)
    for s in starts:
        play[s:s + click.size] = click
    return play, starts


def detect_click(recording: np.ndarray, click: np.ndarray, start: int, fs: int,
                 max_delay_s: float) -> tuple[int, float]:
    """Delay (samples) of one click in the recording and its peak-to-noise ratio (dB).

    Searches recording[start : start + max_delay + len(click)] with a valid-mode
    cross-correlation. Absolute value, because the speaker or microphone may
    invert polarity.
    """
    max_lag = int(round(max_delay_s * fs))
    seg = np.asarray(recording[start:start + max_lag + click.size], dtype=np.float64)
    if seg.size < click.size + 1:
        return -1, float("-inf")
    corr = np.abs(np.correlate(seg, click.astype(np.float64), mode="valid"))
    lag = int(np.argmax(corr))
    guard = int(round(PEAK_GUARD_MS * 1e-3 * fs))
    mask = np.ones(corr.size, dtype=bool)
    mask[max(0, lag - guard):lag + guard + 1] = False
    rest = corr[mask]
    noise = float(np.sqrt(np.mean(rest**2))) if rest.size else 0.0
    peak = float(corr[lag])
    if noise <= 0.0:
        pnr_db = float("inf") if peak > 0 else float("-inf")
    else:
        pnr_db = 20 * math.log10(peak / noise) if peak > 0 else float("-inf")
    return lag, pnr_db


def summarize_delays(delays_ms: list[float], pnrs_db: list[float]) -> dict[str, float]:
    """Statistics over the clicks whose detection is reliable."""
    good = [d for d, q in zip(delays_ms, pnrs_db) if q >= MIN_RELIABLE_DB]
    out = {"n_total": len(delays_ms), "n_reliable": len(good),
           "min_pnr_db": min(pnrs_db) if pnrs_db else float("nan")}
    if good:
        arr = np.asarray(good)
        out.update(mean_ms=float(arr.mean()), min_ms=float(arr.min()),
                   max_ms=float(arr.max()), std_ms=float(arr.std()))
    else:
        out.update(mean_ms=float("nan"), min_ms=float("nan"), max_ms=float("nan"), std_ms=float("nan"))
    return out


# Output / input combinations of --test inout.
INOUT_COMBOS = (("shared", "shared"), ("exclusive", "shared"), ("shared", "exclusive"))


def mode_differences(rt: dict) -> dict:
    """Per block: exclusive output gain and exclusive input difference.

    rt maps (out_mode, in_mode, block) to {"mean_ms", "std_ms"} of the round
    trip. A difference is None when one of its two runs is missing; its
    uncertainty is the two standard deviations added in quadrature.
    """
    def diff(a, b):
        if a is None or b is None or math.isnan(a["mean_ms"]) or math.isnan(b["mean_ms"]):
            return None
        return {"ms": a["mean_ms"] - b["mean_ms"], "std_ms": math.hypot(a["std_ms"], b["std_ms"])}

    out = {}
    for block in sorted({k[2] for k in rt}):
        sh_sh = rt.get(("shared", "shared", block))
        out[block] = {
            "out_gain": diff(sh_sh, rt.get(("exclusive", "shared", block))),
            "in_diff": diff(rt.get(("shared", "exclusive", block)), sh_sh),
        }
    return out


# --- Separate-stream timing (--test split) -------------------------------------

# Callbacks of the first SPLIT_SETTLE_S seconds of a stream are left out of the
# time fits: PortAudio fills the host buffer at start with a quick burst of
# callbacks that do not follow the steady pace. The first click comes after
# SPLIT_LEAD_IN_S, so its fit window (--fit-window, 1 s) lies after the burst.
SPLIT_SETTLE_S = 0.5
SPLIT_LEAD_IN_S = 1.5
# Input recorded before the output stream opens, and after it finishes.
SPLIT_PRE_S = 0.3
SPLIT_POST_S = 0.5
# The click is searched from this long before the time-predicted input frame.
SPLIT_SEARCH_BEFORE_S = 0.02
# Fewer callbacks than this in a fit window: no time for that frame.
MIN_FIT_POINTS = 20


def fit_line(index: np.ndarray, times: np.ndarray) -> dict:
    """Least-squares line times = a + b * index. Also the scatter of the
    callback times around it (callback jitter) and the clock rate."""
    index = np.asarray(index, dtype=np.float64)
    times = np.asarray(times, dtype=np.float64)
    if index.size < 2:
        return {"a": float("nan"), "b": float("nan"), "resid_std_ms": float("nan"),
                "resid_max_ms": float("nan")}
    x0 = index.mean()
    b, a0 = np.polyfit(index - x0, times, 1)
    resid = times - (a0 + b * (index - x0))
    return {"a": float(a0 - b * x0), "b": float(b), "resid_std_ms": float(resid.std() * 1000),
            "resid_max_ms": float(np.abs(resid).max() * 1000)}


def time_at(frame: float, index: np.ndarray, times: np.ndarray, window_frames: float) -> float:
    """perf_counter time of a stream frame: value at `frame` of the line fitted
    to the callbacks whose first frame lies within window_frames of it."""
    sel = np.abs(index - frame) <= window_frames
    if np.count_nonzero(sel) < MIN_FIT_POINTS:
        return float("nan")
    b, a = np.polyfit(np.asarray(index[sel], dtype=np.float64) - frame,
                      np.asarray(times[sel], dtype=np.float64), 1)
    return float(a)


def split_round_trips(recording: np.ndarray, click: np.ndarray, starts, fs: int,
                      out_log: dict, in_log: dict, max_delay_s: float,
                      window_s: float) -> tuple[list[float], list[float]]:
    """Round trip (ms) and peak-to-noise (dB) of every click.

    out_log / in_log: "index" (first frame of each callback) and "time"
    (perf_counter at callback entry), settled callbacks only. The input
    frame where a click is searched for comes from the time of its output
    frame; the round trip is time(input frame found) - time(output frame).
    """
    window = window_s * fs
    in_fit = fit_line(in_log["index"], in_log["time"])
    before = int(round(SPLIT_SEARCH_BEFORE_S * fs))
    rts, pnrs = [], []
    for c in starts:
        t_out = time_at(float(c), out_log["index"], out_log["time"], window)
        if math.isnan(t_out) or math.isnan(in_fit["b"]):
            rts.append(float("nan"))
            pnrs.append(float("-inf"))
            continue
        predicted = int(round((t_out - in_fit["a"]) / in_fit["b"]))
        start = max(0, predicted - before)
        lag, pnr = detect_click(recording, click, start, fs, max_delay_s + SPLIT_SEARCH_BEFORE_S)
        if lag < 0:
            rts.append(float("nan"))
            pnrs.append(float("-inf"))
            continue
        t_in = time_at(float(start + lag), in_log["index"], in_log["time"], window)
        rts.append((t_in - t_out) * 1000.0)
        pnrs.append(pnr if not math.isnan(t_in) else float("-inf"))
    return rts, pnrs


def split_mode_stats(run_means: list[float]) -> dict:
    """Mean of the run means of one output mode, and their spread."""
    vals = [m for m in run_means if not math.isnan(m)]
    n = len(vals)
    mean = float(np.mean(vals)) if n else float("nan")
    std = float(np.std(vals, ddof=1)) if n > 1 else float("nan")
    return {"n": n, "mean_ms": mean, "std_ms": std, "runs_ms": list(run_means)}


def split_gain(sh: dict, ex: dict) -> dict | None:
    """Exclusive output gain RT(out sh) - RT(out ex), with the standard error
    of a difference of means: sqrt(s_sh^2 / n_sh + s_ex^2 / n_ex), s = std of
    the run means. NaN uncertainty when a mode has fewer than two runs."""
    if sh is None or ex is None or not sh["n"] or not ex["n"]:
        return None
    se = math.sqrt(sh["std_ms"] ** 2 / sh["n"] + ex["std_ms"] ** 2 / ex["n"])
    return {"ms": sh["mean_ms"] - ex["mean_ms"], "se_ms": se}


# --- Device handling ----------------------------------------------------------

def find_wasapi(sd) -> tuple[int, dict]:
    for i, api in enumerate(sd.query_hostapis()):
        if api["name"] == WASAPI_NAME:
            return i, api
    raise RuntimeError(f"Host API '{WASAPI_NAME}' not found. This probe is for Windows; "
                       "run `python -m sounddevice` to see the available host APIs.")


def list_devices(sd, api_index: int) -> None:
    print(f"{WASAPI_NAME} devices:")
    for i, dev in enumerate(sd.query_devices()):
        if dev["hostapi"] != api_index:
            continue
        print(f"  [{i:2d}] {dev['name']}  in={dev['max_input_channels']} "
              f"out={dev['max_output_channels']}  default rate={dev['default_samplerate']:.0f} Hz")


def wasapi_settings(sd, mode: str):
    return sd.WasapiSettings(exclusive=(mode == "exclusive"))


def fmt_ms(seconds) -> str:
    if isinstance(seconds, (tuple, list)):
        return " / ".join(f"{s * 1000:.2f}" for s in seconds)
    return f"{seconds * 1000:.2f}"


# --- Tests --------------------------------------------------------------------

def run_latency_test(sd, out_dev: int, fs: int, block: int, mode: str, args,
                     duration: float | None = None) -> dict:
    channels = sd.query_devices(out_dev)["max_output_channels"]
    counts = {"underflow": 0, "callbacks": 0}

    def callback(outdata, frames, time_info, status):
        outdata.fill(0)
        counts["callbacks"] += 1
        if status.output_underflow:
            counts["underflow"] += 1

    with sd.OutputStream(device=out_dev, samplerate=fs, blocksize=block, channels=channels,
                         dtype="float32", latency=args.latency,
                         extra_settings=wasapi_settings(sd, mode), callback=callback) as stream:
        latency = stream.latency
        sd.sleep(int((args.duration if duration is None else duration) * 1000))
    return {"latency": latency, **counts}


def run_loopback_test(sd, in_dev: int, out_dev: int, fs: int, block: int, mode: str, args,
                      in_mode: str | None = None) -> dict:
    """Duplex click test. `mode` is the output mode; the input uses `in_mode`
    (default: the same as the output)."""
    out_ch = sd.query_devices(out_dev)["max_output_channels"]
    in_ch = sd.query_devices(in_dev)["max_input_channels"]
    if args.input_channel >= in_ch:
        raise ValueError(f"--input-channel {args.input_channel} but the device has {in_ch} channels")

    click = make_click(fs, args.click_level)
    play, starts = make_playback(click, fs, args.clicks, args.click_interval)
    recording = np.zeros(play.size, dtype=np.float32)
    state = {"pos": 0, "underflow": 0, "overflow": 0}
    done = threading.Event()
    ch = args.input_channel

    def callback(indata, outdata, frames, time_info, status):
        if status.output_underflow:
            state["underflow"] += 1
        if status.input_overflow:
            state["overflow"] += 1
        pos = state["pos"]
        n = min(frames, play.size - pos)
        outdata[:n] = play[pos:pos + n, None]
        outdata[n:] = 0
        recording[pos:pos + n] = indata[:n, ch]
        state["pos"] = pos + n
        if pos + n >= play.size:
            raise sd.CallbackStop

    out_settings = wasapi_settings(sd, mode)
    in_settings = wasapi_settings(sd, in_mode or mode)
    with sd.Stream(device=(in_dev, out_dev), samplerate=fs, blocksize=block,
                   channels=(in_ch, out_ch), dtype="float32", latency=args.latency,
                   extra_settings=(in_settings, out_settings), callback=callback,
                   finished_callback=done.set) as stream:
        latency = stream.latency
        done.wait(timeout=play.size / fs + 5.0)

    delays_ms, pnrs = [], []
    for s in starts:
        lag, pnr = detect_click(recording, click, int(s), fs, args.max_delay)
        delays_ms.append(lag * 1000.0 / fs)
        pnrs.append(pnr)
    return {"latency": latency, "delays_ms": delays_ms, "pnrs_db": pnrs,
            "summary": summarize_delays(delays_ms, pnrs),
            "underflow": state["underflow"], "overflow": state["overflow"]}


def print_clicks(r: dict) -> None:
    s = r["summary"]
    for k, (d, q) in enumerate(zip(r["delays_ms"], r["pnrs_db"]), 1):
        flag = "" if q >= MIN_RELIABLE_DB else "  <- unreliable"
        print(f"           click {k:2d}: {d:7.2f} ms   peak/noise {q:5.1f} dB{flag}")
    print(f"           reliable {s['n_reliable']}/{s['n_total']}: mean {s['mean_ms']:.2f} ms, "
          f"min {s['min_ms']:.2f}, max {s['max_ms']:.2f}, std {s['std_ms']:.2f}, "
          f"lowest peak/noise {s['min_pnr_db']:.1f} dB")


def run_inout(sd, in_dev: int, out_dev: int, fs: int, args) -> int:
    combos = [(args.out_mode, args.in_mode)] if args.out_mode else list(INOUT_COMBOS)
    reference: dict[tuple[str, int], float | None] = {}   # (out mode, block) -> output-only latency
    rt: dict[tuple[str, str, int], dict] = {}
    rows = []
    for block in args.blocks:
        for out_mode in sorted({c[0] for c in combos}):
            try:
                ref = run_latency_test(sd, out_dev, fs, block, out_mode, args, args.reference_duration)
                reference[(out_mode, block)] = ref["latency"]
            except Exception as exc:
                reference[(out_mode, block)] = None
                print(f"[out-only] {out_mode:9s} block {block:3d}: FAILED: {exc}")
        for out_mode, in_mode in combos:
            label = f"out {out_mode:9s} in {in_mode:9s} block {block:3d} ({block * 1000 / fs:.2f} ms)"
            row = {"out": out_mode, "in": in_mode, "block": block}
            try:
                r = run_loopback_test(sd, in_dev, out_dev, fs, block, out_mode, args, in_mode=in_mode)
            except Exception as exc:
                row["error"] = f"{type(exc).__name__}: {exc}"
                print(f"[inout   ] {label}: FAILED: {row['error']}")
                rows.append(row)
                continue
            ref = reference.get((out_mode, block))
            row.update(r=r, ref=ref)
            rt[(out_mode, in_mode, block)] = r["summary"]
            ref_txt = fmt_ms(ref) if ref is not None else "failed"
            print(f"[inout   ] {label}: duplex reports in/out {fmt_ms(r['latency'])} ms; "
                  f"output-only stream.latency {ref_txt} ms; underflow {r['underflow']}, "
                  f"overflow {r['overflow']}")
            if ref is not None:
                # Shared duplex reported exactly one block more than output-only
                # in session 3; more than that means a different output buffer.
                extra = r["latency"][1] - ref
                print(f"           duplex output - output-only = {extra * 1000:+.2f} ms "
                      f"(one block = {block * 1000 / fs:.2f} ms)")
                if abs(extra) > block / fs + 0.001:
                    print("           NOTE: the duplex output latency differs from the output-only one by more "
                          "than one block; the duplex output path is not the output-only path.")
            print_clicks(r)
            rows.append(row)

    diffs = mode_differences(rt)
    print("\nMode differences (round trip, ms; +- = std of the two runs in quadrature)")
    for block, d in diffs.items():
        def txt(x):
            return "n/a" if x is None else f"{x['ms']:+.2f} +- {x['std_ms']:.2f}"
        print(f"  block {block:3d}: exclusive output gain = RT(sh,sh) - RT(ex,sh) = {txt(d['out_gain'])}; "
              f"exclusive input diff = RT(sh,ex) - RT(sh,sh) = {txt(d['in_diff'])}")

    print("\nRows for docs/olcumler.md (round trips):")
    for row in rows:
        head = f"| {row['out']} | {row['in']} | {fs} | {row['block']} |"
        if "error" in row:
            print(f"{head} failed | - | - | - | {row['error']} |")
            continue
        s = row["r"]["summary"]
        ref_txt = fmt_ms(row["ref"]) if row["ref"] is not None else "failed"
        print(f"{head} {s['mean_ms']:.2f} ({s['min_ms']:.2f}-{s['max_ms']:.2f}) | "
              f"{fmt_ms(row['r']['latency'])} | {ref_txt} | "
              f"{s['n_reliable']}/{s['n_total']}, min {s['min_pnr_db']:.1f} dB | |")
    print("Rows for docs/olcumler.md (differences):")
    for block, d in diffs.items():
        def cell(x):
            return "-" if x is None else f"{x['ms']:+.2f} +- {x['std_ms']:.2f}"
        print(f"| {block} | {cell(d['out_gain'])} | {cell(d['in_diff'])} | |")
    return 0


def run_split_once(sd, in_dev: int, out_dev: int, fs: int, block: int, out_mode: str, args) -> dict:
    """One separate-stream run: shared input stream, output stream in out_mode."""
    out_ch = sd.query_devices(out_dev)["max_output_channels"]
    in_ch = sd.query_devices(in_dev)["max_input_channels"]
    if args.input_channel >= in_ch:
        raise ValueError(f"--input-channel {args.input_channel} but the device has {in_ch} channels")

    click = make_click(fs, args.click_level)
    play, starts = make_playback(click, fs, args.clicks, args.click_interval, lead_in_s=SPLIT_LEAD_IN_S)
    # After the last click: its round trip plus a full fit window of callbacks.
    tail = int(round((args.max_delay + args.fit_window + 0.25) * fs))
    if play.size - starts[-1] < tail:
        play = np.concatenate([play, np.zeros(tail - (play.size - starts[-1]), dtype=np.float32)])
    recording = np.zeros(play.size + int(round((SPLIT_PRE_S + SPLIT_POST_S + 5.0) * fs)), dtype=np.float32)
    # Preallocated logs: the callbacks only store into them.
    n_out = play.size // block + 64
    n_in = recording.size // block + 64
    o_time, o_index, o_dac, o_cur = (np.zeros(n_out) for _ in range(4))
    i_time, i_index, i_adc, i_cur = (np.zeros(n_in) for _ in range(4))
    ost = {"n": 0, "pos": 0, "underflow": 0}
    ist = {"n": 0, "pos": 0, "overflow": 0}
    done = threading.Event()
    ch = args.input_channel

    def in_callback(indata, frames, time_info, status):
        t = time.perf_counter()
        k, pos = ist["n"], ist["pos"]
        if k < n_in:
            i_time[k] = t
            i_index[k] = pos
            i_adc[k] = time_info.inputBufferAdcTime
            i_cur[k] = time_info.currentTime
            ist["n"] = k + 1
        if status.input_overflow:
            ist["overflow"] += 1
        n = min(frames, recording.size - pos)
        recording[pos:pos + n] = indata[:n, ch]
        ist["pos"] = pos + frames
        if pos + frames >= recording.size:
            raise sd.CallbackStop

    def out_callback(outdata, frames, time_info, status):
        t = time.perf_counter()
        k, pos = ost["n"], ost["pos"]
        if k < n_out:
            o_time[k] = t
            o_index[k] = pos
            o_dac[k] = time_info.outputBufferDacTime
            o_cur[k] = time_info.currentTime
            ost["n"] = k + 1
        if status.output_underflow:
            ost["underflow"] += 1
        n = min(frames, play.size - pos)
        outdata[:n] = play[pos:pos + n, None]
        outdata[n:] = 0
        ost["pos"] = pos + frames
        if pos + frames >= play.size:
            raise sd.CallbackStop

    with sd.InputStream(device=in_dev, samplerate=fs, blocksize=block, channels=in_ch,
                        dtype="float32", latency=args.latency,
                        extra_settings=wasapi_settings(sd, "shared"), callback=in_callback) as istream:
        in_latency = istream.latency
        sd.sleep(int(SPLIT_PRE_S * 1000))
        with sd.OutputStream(device=out_dev, samplerate=fs, blocksize=block, channels=out_ch,
                             dtype="float32", latency=args.latency,
                             extra_settings=wasapi_settings(sd, out_mode), callback=out_callback,
                             finished_callback=done.set) as ostream:
            out_latency = ostream.latency
            finished = done.wait(timeout=play.size / fs + 5.0)
        sd.sleep(int(SPLIT_POST_S * 1000))
    if not finished:
        raise RuntimeError("the output stream did not finish in time")

    settle = SPLIT_SETTLE_S * fs
    no, ni = ost["n"], ist["n"]
    o_ok = o_index[:no] >= settle
    i_ok = i_index[:ni] >= settle
    out_log = {"index": o_index[:no][o_ok], "time": o_time[:no][o_ok]}
    in_log = {"index": i_index[:ni][i_ok], "time": i_time[:ni][i_ok]}
    rts, pnrs = split_round_trips(recording, click, starts, fs, out_log, in_log,
                                  args.max_delay, args.fit_window)
    out_fit = fit_line(out_log["index"], out_log["time"])
    in_fit = fit_line(in_log["index"], in_log["time"])

    def pa_estimate(later, earlier, ok):
        d = (later - earlier)[ok]
        return float(d.mean()) if d.size and np.any(later[ok] != 0) else float("nan")

    return {"rts_ms": rts, "pnrs_db": pnrs, "summary": summarize_delays(rts, pnrs),
            "underflow": ost["underflow"], "overflow": ist["overflow"],
            "out_latency": out_latency, "in_latency": in_latency,
            # PortAudio's own view, printed only: DAC time - current time per
            # output callback, current time - ADC time per input callback.
            "pa_out": pa_estimate(o_dac[:no], o_cur[:no], o_ok),
            "pa_in": pa_estimate(i_cur[:ni], i_adc[:ni], i_ok),
            "out_fit": out_fit, "in_fit": in_fit,
            # Output clock against input clock, both measured on perf_counter.
            "drift_ppm": (in_fit["b"] / out_fit["b"] - 1.0) * 1e6}


def split_order(modes: list[str], runs: int) -> list[str]:
    """Run order: the modes alternate, e.g. sh, ex, sh, ex, sh, ex."""
    return [m for _ in range(runs) for m in modes]


def run_split(sd, in_dev: int, out_dev: int, fs: int, args) -> int:
    modes = list(dict.fromkeys(args.modes))
    order = split_order(modes, args.runs)
    results = {}   # block -> {"runs": [...], "duplex": ...}
    for block in args.blocks:
        runs = []
        for k, mode in enumerate(order, 1):
            label = f"block {block:3d} run {k}/{len(order)} out {mode:9s} in shared"
            try:
                r = run_split_once(sd, in_dev, out_dev, fs, block, mode, args)
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
                print(f"[split   ] {label}: FAILED: {err}")
                runs.append({"mode": mode, "error": err})
                continue
            runs.append({"mode": mode, **r})
            print(f"[split   ] {label}: underflow {r['underflow']}, overflow {r['overflow']}")
            print(f"           stream.latency out {fmt_ms(r['out_latency'])} ms, in {fmt_ms(r['in_latency'])} ms; "
                  f"PortAudio DAC/ADC estimate out {r['pa_out'] * 1000:.2f} ms, in {r['pa_in'] * 1000:.2f} ms "
                  "(printed only, not used)")
            print(f"           callback jitter around the time line: out std {r['out_fit']['resid_std_ms']:.2f} "
                  f"max {r['out_fit']['resid_max_ms']:.2f} ms, in std {r['in_fit']['resid_std_ms']:.2f} "
                  f"max {r['in_fit']['resid_max_ms']:.2f} ms; output vs input clock {r['drift_ppm']:+.0f} ppm")
            print_clicks({"delays_ms": r["rts_ms"], "pnrs_db": r["pnrs_db"], "summary": r["summary"]})
        duplex = None
        if not args.no_duplex_check:
            try:
                duplex = run_loopback_test(sd, in_dev, out_dev, fs, block, "shared", args, in_mode="shared")
                s = duplex["summary"]
                print(f"[duplex  ] block {block:3d} out shared    in shared   : round trip {s['mean_ms']:.2f} ms "
                      f"(std {s['std_ms']:.2f}, reliable {s['n_reliable']}/{s['n_total']})")
            except Exception as exc:
                duplex = {"error": f"{type(exc).__name__}: {exc}"}
                print(f"[duplex  ] block {block:3d}: FAILED: {duplex['error']}")
        results[block] = {"runs": runs, "duplex": duplex}

    print("\nSeparate streams, per block (ms; mode: mean of run means +- their std, n runs)")
    summary = {}
    for block, res in results.items():
        stats = {}
        for mode in modes:
            means = [r["summary"]["mean_ms"] for r in res["runs"] if r["mode"] == mode and "error" not in r]
            stats[mode] = split_mode_stats(means)
            st = stats[mode]
            runs_txt = ", ".join(f"{m:.2f}" for m in st["runs_ms"]) or "-"
            print(f"  block {block:3d} out {mode:9s}: {st['mean_ms']:.2f} +- {st['std_ms']:.2f} "
                  f"(n {st['n']}; runs {runs_txt})")
        gain = split_gain(stats.get("shared"), stats.get("exclusive"))
        if gain is not None:
            print(f"  block {block:3d}: exclusive output gain = RT(out sh) - RT(out ex) = "
                  f"{gain['ms']:+.2f} +- {gain['se_ms']:.2f} (standard error)")
        dup = res["duplex"]
        offset = None
        if dup and "summary" in dup and "shared" in stats and stats["shared"]["n"]:
            offset = stats["shared"]["mean_ms"] - dup["summary"]["mean_ms"]
            print(f"  block {block:3d}: method check: split RT(out sh) {stats['shared']['mean_ms']:.2f} - "
                  f"duplex RT(sh,sh) {dup['summary']['mean_ms']:.2f} = {offset:+.2f} (offset of the method)")
        summary[block] = {"stats": stats, "gain": gain, "offset": offset}

    print("\nRows for docs/olcumler.md (runs):")
    for block, res in results.items():
        for k, r in enumerate(res["runs"], 1):
            head = f"| {block} | {k} | {r['mode']} |"
            if "error" in r:
                print(f"{head} failed | - | - | - | - | - | {r['error']} |")
                continue
            s = r["summary"]
            print(f"{head} {s['mean_ms']:.2f} ({s['min_ms']:.2f}-{s['max_ms']:.2f}) | {s['std_ms']:.2f} | "
                  f"{s['n_reliable']}/{s['n_total']}, min {s['min_pnr_db']:.1f} dB | "
                  f"{r['underflow']} / {r['overflow']} | "
                  f"{fmt_ms(r['out_latency'])} / {r['pa_out'] * 1000:.2f} | "
                  f"{fmt_ms(r['in_latency'])} / {r['pa_in'] * 1000:.2f} | |")
    print("Rows for docs/olcumler.md (per block):")
    for block, sm in summary.items():
        def cell(st):
            return "-" if st is None or not st["n"] else f"{st['mean_ms']:.2f} +- {st['std_ms']:.2f} (n {st['n']})"
        g = sm["gain"]
        gain_txt = "-" if g is None else f"{g['ms']:+.2f} +- {g['se_ms']:.2f}"
        dup = results[block]["duplex"]
        dup_txt = f"{dup['summary']['mean_ms']:.2f}" if dup and "summary" in dup else "-"
        off_txt = "-" if sm["offset"] is None else f"{sm['offset']:+.2f}"
        print(f"| {block} | {cell(sm['stats'].get('shared'))} | {cell(sm['stats'].get('exclusive'))} | "
              f"{gain_txt} | {dup_txt} | {off_txt} | |")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    import sounddevice as sd

    try:
        api_index, api = find_wasapi(sd)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if args.list:
        list_devices(sd, api_index)
        return 0

    out_dev = args.output_device if args.output_device is not None else api["default_output_device"]
    in_dev = args.input_device if args.input_device is not None else api["default_input_device"]
    out_info = sd.query_devices(out_dev)
    fs = args.samplerate or int(out_info["default_samplerate"])
    print(f"sounddevice {sd.__version__}, {sd.get_portaudio_version()[1]}")
    print(f"Output [{out_dev}] {out_info['name']}, default rate {out_info['default_samplerate']:.0f} Hz")
    if args.test in ("loopback", "all", "inout", "split"):
        in_info = sd.query_devices(in_dev)
        print(f"Input  [{in_dev}] {in_info['name']}, default rate {in_info['default_samplerate']:.0f} Hz")
        if int(in_info["default_samplerate"]) != fs:
            print("WARNING: input and output default rates differ; the duplex stream will not "
                  "open in shared mode. Set both devices to the same default format.")
    print(f"Sample rate {fs} Hz, suggested latency '{args.latency}'\n")

    if args.test == "inout":
        return run_inout(sd, in_dev, out_dev, fs, args)
    if args.test == "split":
        return run_split(sd, in_dev, out_dev, fs, args)

    rows = []
    for mode in args.modes:
        for block in args.blocks:
            label = f"{mode:9s} block {block:3d} ({block * 1000 / fs:.2f} ms)"
            row = {"mode": mode, "block": block}
            if args.test in ("latency", "all"):
                try:
                    r = run_latency_test(sd, out_dev, fs, block, mode, args)
                    row["latency"] = r
                    print(f"[latency ] {label}: stream.latency {fmt_ms(r['latency'])} ms, "
                          f"underflows {r['underflow']} in {r['callbacks']} callbacks "
                          f"({args.duration:g} s)")
                except Exception as exc:  # PortAudioError, invalid format, ...
                    row["latency_error"] = str(exc)
                    print(f"[latency ] {label}: FAILED: {exc}")
            if args.test in ("loopback", "all"):
                try:
                    r = run_loopback_test(sd, in_dev, out_dev, fs, block, mode, args)
                    row["loopback"] = r
                    s = r["summary"]
                    print(f"[loopback] {label}: stream.latency in/out {fmt_ms(r['latency'])} ms, "
                          f"underflow {r['underflow']}, overflow {r['overflow']}")
                    for k, (d, q) in enumerate(zip(r["delays_ms"], r["pnrs_db"]), 1):
                        flag = "" if q >= MIN_RELIABLE_DB else "  <- unreliable"
                        print(f"           click {k:2d}: {d:7.2f} ms   peak/noise {q:5.1f} dB{flag}")
                    print(f"           reliable {s['n_reliable']}/{s['n_total']}: mean {s['mean_ms']:.2f} ms, "
                          f"min {s['min_ms']:.2f}, max {s['max_ms']:.2f}, std {s['std_ms']:.2f}, "
                          f"lowest peak/noise {s['min_pnr_db']:.1f} dB")
                except Exception as exc:
                    row["loopback_error"] = str(exc)
                    print(f"[loopback] {label}: FAILED: {exc}")
            rows.append(row)

    print("\nRows for docs/olcumler.md:")
    for row in rows:
        lat = row.get("latency")
        lb = row.get("loopback")
        lat_txt = fmt_ms(lat["latency"]) if lat else "failed"
        und_txt = f"{lat['underflow']} / {args.duration:g} s" if lat else "-"
        if lb:
            s = lb["summary"]
            lb_txt = f"{s['mean_ms']:.2f} ({s['min_ms']:.2f}-{s['max_ms']:.2f})"
            q_txt = f"{s['n_reliable']}/{s['n_total']}, min {s['min_pnr_db']:.1f} dB"
        else:
            lb_txt, q_txt = ("failed" if "loopback_error" in row else "-"), "-"
        print(f"| {row['mode']} | {fs} | {row['block']} | {lat_txt} | {und_txt} | {lb_txt} | {q_txt} | |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
