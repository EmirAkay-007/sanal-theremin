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
            gain above does not describe it. If PortAudio refuses a mixed-mode duplex stream,
            the error is printed; there is no fallback.

The sample rate defaults to the output device's default format (decision 9),
which PortAudio reports as the WASAPI shared-mode mix format. Exclusive mode
fails when Windows does not allow exclusive control of the device; the probe
prints the error and goes on.

Usage (Windows, venv active):
    python tools\\audio_probe.py --list
    python tools\\audio_probe.py
    python tools\\audio_probe.py --test loopback --modes shared --blocks 256
    python tools\\audio_probe.py --test inout --blocks 128 256

Standalone: no imports from src/theremin. sounddevice is imported in main()
so the analysis functions can be tested without an audio device.
"""

from __future__ import annotations

import argparse
import math
import sys
import threading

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
    p.add_argument("--test", choices=("latency", "loopback", "all", "inout"), default="all")
    p.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES),
                   help="latency / loopback / all: modes, the same for input and output")
    p.add_argument("--out-mode", choices=MODES,
                   help="inout: run only this output mode (with --in-mode) instead of the default combinations")
    p.add_argument("--in-mode", choices=MODES, help="inout: input mode, see --out-mode")
    p.add_argument("--blocks", nargs="+", type=int,
                   help="block sizes (default 128 256 512; inout: 128 256)")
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
    args = p.parse_args(argv)
    if args.blocks is None:
        args.blocks = [128, 256] if args.test == "inout" else [128, 256, 512]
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
    if args.test in ("loopback", "all", "inout"):
        in_info = sd.query_devices(in_dev)
        print(f"Input  [{in_dev}] {in_info['name']}, default rate {in_info['default_samplerate']:.0f} Hz")
        if int(in_info["default_samplerate"]) != fs:
            print("WARNING: input and output default rates differ; the duplex stream will not "
                  "open in shared mode. Set both devices to the same default format.")
    print(f"Sample rate {fs} Hz, suggested latency '{args.latency}'\n")

    if args.test == "inout":
        return run_inout(sd, in_dev, out_dev, fs, args)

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
