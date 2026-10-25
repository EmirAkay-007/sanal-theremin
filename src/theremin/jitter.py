"""Jitter and spectrum of the pitch hand per scenario stage (Phase 2 B, scenarios a and b).

Definitions (docs/plan-faz2.md, section 8, S6):
  series      per processed frame, the PITCH hand (role by screen half):
              palm centre x / y, single points 9, 0, 8 (x), hand size (0-9),
              in pixels of the mirrored image; time = the frame time
              (hand_analysis.frame_key). Frames without a PITCH hand are
              gaps.
  grid        linear interpolation of the series onto a uniform 30 Hz grid
              over the stage (minus its first SETTLE_S); gaps are bridged,
              the detection fraction and the longest gap are reported.
  sigma_hf    sigma of the residual after a centred 1 s moving average
              (only where the whole window fits): the part above ~1 Hz.
  sigma_raw   sigma after removing a straight line (drift).
  spectrum    Welch, Hann window, 4 s segments, 50 % overlap (0.25 Hz),
              one-sided PSD in units^2 / Hz; band rms = sqrt(band power).
  cents       sigma_px * 1200 * octaves / region_px for the two regions
              0.625 and 0.5 of the width (features.REGION_FRACTIONS).
  size cents  sigma_size_px * 1200 * octaves / (s95 - s5), s5 / s95 the 5th /
              95th percentile of the hand size in the reach stage aB.
  ratio       sigma_hf(single point x) / sigma_hf(palm centre x); for
              independent noise on the five palm points sqrt(5) = 2.24.
  tremor      sqrt(sigma_hand^2 - sigma_reference^2) (a1 / a2 against a0).
  vibrato     per round: peak of the palm x spectrum in 3-9 Hz, its band
              power P (peak +- 1 Hz), amplitude A = sqrt(2 P) in cents,
              and 10 log10(P_vibrato / P_steady) over the same band.

Hypothesis checks print the numbers and yes / no; whether a hypothesis is
supported is the owner's call (docs/olcumler.md).

NumPy only.
"""

from __future__ import annotations

import math

import numpy as np

from theremin import features, handloss, scenario
from theremin.mapping import PitchMap

GRID_HZ = 30.0
HF_WINDOW_S = 1.0
WELCH_SEG_S = 4.0
BANDS = ((1.0, 3.0), (3.0, 8.0), (8.0, 12.0), (12.0, 15.0))
TREMOR_BAND = (8.0, 12.0)
VIBRATO_SEARCH = (3.0, 9.0)
VIBRATO_HALF_BAND = 1.0
GAP_WARN_S = 0.2
DETECTION_WARN = 0.95
SQRT5 = math.sqrt(5.0)
SIGNALS = ("palm_x", "palm_y", "p9_x", "p0_x", "p8_x", "size")


def pitch_series(a: dict, size: tuple[int, int], key: str) -> dict:
    """Per processed, non-warm-up frame: time and the PITCH hand's signals (NaN = no hand)."""
    w, h = size
    keep = a["processed"] & ~a["warmup"]
    t = a[key][keep]
    roles = a["roles"][keep]
    lm = a["landmarks"][keep]
    n = t.size
    slot = np.argmax(roles == features.ROLE_PITCH, axis=1)
    present = (roles == features.ROLE_PITCH).any(axis=1)
    hand = lm[np.arange(n), slot]                       # (n, 21, 3)
    px = features.to_px(hand, w, h)
    centre = features.palm_center(px)
    out = {
        "t": t,
        "palm_x": centre[:, 0], "palm_y": centre[:, 1],
        "p9_x": px[:, features.MIDDLE_MCP, 0], "p0_x": px[:, features.WRIST, 0],
        "p8_x": px[:, features.INDEX_TIP, 0],
        "size": features.hand_size(px),
        "brightness": a["brightness"][keep].astype(np.float64),
    }
    for k in SIGNALS:
        out[k] = np.where(present, out[k], np.nan)
    out["present"] = present
    return out


def resample(t: np.ndarray, x: np.ndarray, t0: float, t1: float, hz: float = GRID_HZ):
    """Finite samples of x in [t0, t1] -> (grid values, detection, longest gap s); None if < 2."""
    inside = (t >= t0) & (t <= t1)
    ok = inside & np.isfinite(x)
    n_in = int(inside.sum())
    if ok.sum() < 2:
        return None, 0.0 if n_in else math.nan, math.nan
    ts, xs = t[ok], x[ok]
    order = np.argsort(ts)
    ts, xs = ts[order], xs[order]
    grid = np.arange(t0, t1, 1.0 / hz)
    edges = np.concatenate(([t0], ts, [t1]))
    gap = float(np.diff(edges).max())
    return np.interp(grid, ts, xs), float(ok.sum()) / n_in, gap


def moving_average_residual(x: np.ndarray, n: int) -> np.ndarray:
    """x minus its centred n-point moving average, where the whole window fits."""
    if n % 2 == 0:
        n += 1
    if x.size < n:
        return np.empty(0)
    c = np.cumsum(np.concatenate(([0.0], x)))
    avg = (c[n:] - c[:-n]) / n
    half = n // 2
    return x[half:x.size - half] - avg


def sigma_hf(x: np.ndarray, hz: float = GRID_HZ, window_s: float = HF_WINDOW_S) -> float:
    r = moving_average_residual(x, int(round(window_s * hz)))
    return float(r.std()) if r.size >= 2 else math.nan


def sigma_detrended(x: np.ndarray) -> float:
    if x.size < 3:
        return math.nan
    k = np.arange(x.size, dtype=np.float64)
    coef = np.polyfit(k, x, 1)
    return float((x - np.polyval(coef, k)).std())


def welch(x: np.ndarray, hz: float = GRID_HZ, seg_s: float = WELCH_SEG_S):
    """(f, PSD) one-sided, units^2 / Hz; Hann, 50 % overlap, mean removed per segment."""
    n = int(round(seg_s * hz))
    if x.size < n:
        n = x.size
    if n < 8:
        return np.empty(0), np.empty(0)
    step = n // 2
    win = np.hanning(n)
    scale = 1.0 / (hz * (win ** 2).sum())
    acc = np.zeros(n // 2 + 1)
    count = 0
    for s in range(0, x.size - n + 1, step):
        seg = x[s:s + n] - x[s:s + n].mean()
        acc += np.abs(np.fft.rfft(seg * win)) ** 2
        count += 1
    p = acc / count * scale
    if n % 2 == 0:
        p[1:-1] *= 2.0          # one-sided: every bin but DC and Nyquist
    else:
        p[1:] *= 2.0
    return np.fft.rfftfreq(n, 1.0 / hz), p


def band_power(f: np.ndarray, p: np.ndarray, lo: float, hi: float) -> float:
    if f.size < 2:
        return math.nan
    df = f[1] - f[0]
    m = (f >= lo) & (f < hi)
    return float(p[m].sum() * df)


def signal_stats(x: np.ndarray) -> dict:
    f, p = welch(x)
    out = {"sigma_hf": sigma_hf(x), "sigma_raw": sigma_detrended(x), "mean": float(np.mean(x))}
    for lo, hi in BANDS:
        out[f"rms_{lo:g}_{hi:g}"] = math.sqrt(band_power(f, p, lo, hi)) if f.size else math.nan
    return out


def stage_stats(series: dict, t0: float, t1: float, settle_s: float = scenario.SETTLE_S) -> dict:
    """Statistics of one stage (its first settle_s left out)."""
    a, b = t0 + settle_s, t1
    t = series["t"]
    inside = (t >= a) & (t <= b)
    out = {"t0": t0, "t1": t1, "frames": int(inside.sum())}
    if inside.sum() >= 2:
        tu = np.sort(t[inside])
        out["fps"] = (tu.size - 1) / float(tu[-1] - tu[0]) if tu[-1] > tu[0] else math.nan
    else:
        out["fps"] = math.nan
    first = True
    for k in SIGNALS:
        xg, det, gap = resample(t, series[k], a, b)
        if first:
            out["detection"], out["max_gap_s"] = det, gap
            first = False
        out[k] = signal_stats(xg) if xg is not None else None
    bg, _, _ = resample(t, series["brightness"], a, b)
    out["brightness"] = signal_stats(bg) if bg is not None else None
    return out


def cents(px_sigma: float, width: int, fraction: float, octaves: float = PitchMap().octaves) -> float:
    return px_sigma * features.cents_per_px(fraction * width, octaves)


def _sig(stats: dict | None, k: str, field: str = "sigma_hf") -> float:
    if not stats or stats.get(k) is None:
        return math.nan
    return stats[k][field]


def group(values: list[float]) -> dict:
    v = np.asarray([x for x in values if np.isfinite(x)], dtype=np.float64)
    if not v.size:
        return {"n": 0, "mean": math.nan, "min": math.nan, "max": math.nan, "spread": math.nan}
    mean = float(v.mean())
    return {"n": int(v.size), "mean": mean, "min": float(v.min()), "max": float(v.max()),
            "spread": float((v.max() - v.min()) / mean) if mean else math.nan}


def still_summary(stages: list[dict], width: int) -> dict:
    """Scenario a: per kind (a0, a1, a2) the groups, ratios, cents; aB size range; checks."""
    by_kind: dict[str, list[dict]] = {}
    for st in stages:
        by_kind.setdefault(st["kind"], []).append(st)
    out = {"kinds": {}}
    size_range = None
    if "aB" in by_kind:
        st = by_kind["aB"][0]
        s5, s95 = st.get("size_p5", math.nan), st.get("size_p95", math.nan)
        size_range = s95 - s5 if np.isfinite(s95 - s5) and s95 > s5 else None
        out["size_range"] = {"p5": s5, "p95": s95}
    for kind in ("a0", "a1", "a2"):
        reps = by_kind.get(kind, [])
        if not reps:
            continue
        k = {}
        for sig in SIGNALS:
            k[sig] = group([_sig(r["stats"], sig) for r in reps])
            k[sig + "_raw"] = group([_sig(r["stats"], sig, "sigma_raw") for r in reps])
            k[sig + "_tremor_rms"] = group([_sig(r["stats"], sig, f"rms_{TREMOR_BAND[0]:g}_{TREMOR_BAND[1]:g}")
                                            for r in reps])
        for p in ("p9_x", "p0_x", "p8_x"):
            k["ratio_" + p] = group([_sig(r["stats"], p) / _sig(r["stats"], "palm_x") for r in reps])
        palm = k["palm_x"]["mean"]
        k["palm_x_cents"] = {f: cents(palm, width, f) for f in features.REGION_FRACTIONS}
        k["p9_x_cents"] = {f: cents(k["p9_x"]["mean"], width, f) for f in features.REGION_FRACTIONS}
        size_mean = group([_sig(r["stats"], "size", "mean") for r in reps])["mean"]
        k["size_relative"] = k["size"]["mean"] / size_mean if size_mean else math.nan
        k["size_cents"] = (k["size"]["mean"] * features.cents_per_px(size_range)
                           if size_range else math.nan)
        k["detection_min"] = min(r["stats"]["detection"] for r in reps)
        k["max_gap_s"] = max(r["stats"]["max_gap_s"] for r in reps)
        out["kinds"][kind] = k
    ref = out["kinds"].get("a0")
    for kind in ("a1", "a2"):
        k = out["kinds"].get(kind)
        if k and ref:
            for sig in ("palm_x", "p9_x"):
                d = k[sig]["mean"] ** 2 - ref[sig]["mean"] ** 2
                k[sig + "_tremor"] = math.sqrt(d) if d > 0 else 0.0
    out["checks"] = still_checks(out)
    return out


def still_checks(s: dict) -> list[tuple[str, str, bool | None]]:
    """(hypothesis, numbers, yes / no / None = not measurable)."""
    k = s["kinds"]
    checks = []
    for kind in ("a1", "a2"):
        if kind in k:
            r = k[kind]["ratio_p9_x"]["mean"]
            checks.append(("H1", f"{kind}: sigma_hf(9) / sigma_hf(palm) = {r:.2f} < {SQRT5:.2f}",
                           bool(r < SQRT5) if np.isfinite(r) else None))
    if "a0" in k:
        v = k["a0"]["palm_x"]["mean"]
        checks.append(("H2", f"a0: palm centre sigma_hf x = {v:.2f} px in 0.5 ... 2",
                       bool(0.5 <= v <= 2.0) if np.isfinite(v) else None))
    else:
        checks.append(("H2", "a0 not measured (no reference)", None))
    if "a2" in k:
        sc, xc = k["a2"]["size_cents"], k["a2"]["palm_x_cents"][0.625]
        checks.append(("H3", f"a2: hand size {sc:.1f} cent vs palm x {xc:.1f} cent (400 px region)",
                       bool(sc > xc) if np.isfinite(sc) and np.isfinite(xc) else None))
        checks.append(("H4", f"a2: palm x {xc:.1f} cent < 10 (400 px region)",
                       bool(xc < 10.0) if np.isfinite(xc) else None))
    return checks


def vibrato_round(vib: np.ndarray, steady: np.ndarray, cents_per_px: float) -> dict:
    """One round of scenario b on grid series (px); results in cents."""
    fv, pv = welch(vib * cents_per_px)
    fs, ps = welch(steady * cents_per_px)
    if not fv.size or not fs.size:
        return {"peak_hz": math.nan, "amplitude_cents": math.nan, "db_over_steady": math.nan}
    m = (fv >= VIBRATO_SEARCH[0]) & (fv <= VIBRATO_SEARCH[1])
    peak = float(fv[m][np.argmax(pv[m])])
    lo, hi = peak - VIBRATO_HALF_BAND, peak + VIBRATO_HALF_BAND
    p_vib = band_power(fv, pv, lo, hi)
    p_steady = band_power(fs, ps, lo, hi)
    db = 10.0 * math.log10(p_vib / p_steady) if p_steady > 0 and p_vib > 0 else math.nan
    return {"peak_hz": peak, "amplitude_cents": math.sqrt(2.0 * p_vib), "band_power": p_vib,
            "db_over_steady": db}


def vibrato_summary(rounds: list[dict]) -> dict:
    checks = []
    for r in rounds:
        pk, db = r["palm"]["peak_hz"], r["palm"]["db_over_steady"]
        ok = (4.0 <= pk <= 7.0 and db >= 10.0) if np.isfinite(pk) and np.isfinite(db) else None
        checks.append(("H5", f"{r['round']}: peak {pk:.2f} Hz in 4 ... 7, {db:+.1f} dB >= +10 over steady", ok))
    return {"rounds": rounds, "checks": checks}


def analyze(a: dict, meta: dict, key: str) -> dict | None:
    """Scenario analysis of a record, or None when it has no completed stages."""
    stages_def = [scenario.Stage(*s) for s in meta.get("scenario", {}).get("stages", [])]
    intervals = scenario.stage_intervals(meta.get("events", []), stages_def)
    if not intervals:
        return None
    w, h = meta.get("size", (640, 480))
    series = pitch_series(a, (w, h), key)
    stages = []
    for name, kind, t0, t1 in intervals:
        if kind.startswith("e"):
            continue                    # scenario e: theremin.handloss
        st = {"name": name, "kind": kind, "stats": stage_stats(series, t0, t1)}
        if kind == "aB":
            t = series["t"]
            m = (t >= t0) & (t <= t1) & np.isfinite(series["size"])
            sz = series["size"][m]
            st["size_p5"] = float(np.percentile(sz, 5)) if sz.size else math.nan
            st["size_p95"] = float(np.percentile(sz, 95)) if sz.size else math.nan
        stages.append(st)
    out = {"stages": stages, "width": w}
    if any(k.startswith("e") for _, k, _, _ in intervals):
        out["loss"] = handloss.analyze(a, meta, key, intervals, w, h)
    kinds = {s["kind"] for s in stages}
    if kinds & {"a0", "a1", "a2", "aB"}:
        out["still"] = still_summary(stages, w)
    if "vib" in kinds:
        out["vibrato"] = vibrato_summary(_vibrato_rounds(series, intervals, w))
    return out


def _vibrato_rounds(series: dict, intervals, width: int) -> list[dict]:
    by_round: dict[str, dict] = {}
    for name, kind, t0, t1 in intervals:
        if kind in ("vib", "steady"):
            by_round.setdefault(name.split(".")[0], {})[kind] = (t0 + scenario.SETTLE_S, t1)
    cpp = features.cents_per_px(features.REGION_FRACTIONS[0] * width)
    rounds = []
    for rnd, parts in sorted(by_round.items()):
        if "vib" not in parts or "steady" not in parts:
            continue
        res = {"round": rnd}
        for sig, name in (("palm_x", "palm"), ("p9_x", "p9"), ("size", "size")):
            v, _, _ = resample(series["t"], series[sig], *parts["vib"])
            s, _, _ = resample(series["t"], series[sig], *parts["steady"])
            res[name] = (vibrato_round(v, s, cpp) if v is not None and s is not None
                         else vibrato_round(np.empty(0), np.empty(0), cpp))
        rounds.append(res)
    return rounds


# --- text --------------------------------------------------------------------------------

def _f(x: float, nd: int = 2) -> str:
    return f"{x:.{nd}f}" if x is not None and np.isfinite(x) else "-"


def format_scenario(s: dict) -> str:
    lines = []
    if s.get("loss"):
        lines.append(handloss.format_loss(s["loss"]))
    if not s["stages"]:
        return "\n".join(lines)
    lines += ["", "Scenario stages (first 1 s of each left out; px = mirrored image)"]
    lines.append("  stage      frames   fps  detect  gap ms   palm x hf  palm y hf  9 x hf  size hf  "
                 "8-12 Hz palm x  bright sd")
    for st in s["stages"]:
        x = st["stats"]
        pal, pay, p9, sz, br = (x.get(k) for k in ("palm_x", "palm_y", "p9_x", "size", "brightness"))
        g = lambda d, f="sigma_hf": _f(d[f]) if d else "-"
        lines.append(f"  {st['name']:<10} {x['frames']:6d} {_f(x['fps'], 1):>5} {_f(x['detection'] * 100, 1):>6}% "
                     f"{_f(x['max_gap_s'] * 1000, 0):>7} {g(pal):>10} {g(pay):>10} {g(p9):>7} {g(sz):>8} "
                     f"{g(pal, 'rms_8_12'):>15} {g(br, 'sigma_raw'):>10}")
        if x["detection"] < DETECTION_WARN or x["max_gap_s"] > GAP_WARN_S:
            lines.append(f"    NOTE: detection {x['detection'] * 100:.1f} %, longest gap "
                         f"{x['max_gap_s'] * 1000:.0f} ms: gaps are bridged by interpolation")
    st = s.get("still")
    if st:
        lines.append("")
        lines.append("Scenario a (mean of the repetitions, min ... max, spread = (max - min) / mean)")
        for kind, k in st["kinds"].items():
            px = k["palm_x"]
            lines.append(f"  {kind}: palm centre x sigma_hf {_f(px['mean'])} px ({_f(px['min'])} ... "
                         f"{_f(px['max'])}, spread {_f(px['spread'] * 100, 0)} %), raw {_f(k['palm_x_raw']['mean'])} px, "
                         f"y {_f(k['palm_y']['mean'])} px")
            lines.append(f"      cents: palm x {_f(k['palm_x_cents'][0.625], 1)} (400 px) / "
                         f"{_f(k['palm_x_cents'][0.5], 1)} (320 px); point 9 x "
                         f"{_f(k['p9_x_cents'][0.625], 1)} / {_f(k['p9_x_cents'][0.5], 1)}")
            lines.append(f"      single / palm: 9 {_f(k['ratio_p9_x']['mean'])}, 0 {_f(k['ratio_p0_x']['mean'])}, "
                         f"8 {_f(k['ratio_p8_x']['mean'])} (sqrt 5 = {SQRT5:.2f})")
            lines.append(f"      hand size sigma_hf {_f(k['size']['mean'])} px = {_f(k['size_relative'] * 100)} % "
                         f"= {_f(k['size_cents'], 1)} cent; 8-12 Hz rms palm x {_f(k['palm_x_tremor_rms']['mean'])} px")
            if "palm_x_tremor" in k:
                lines.append(f"      hand tremor sqrt(sigma^2 - sigma_a0^2): palm x {_f(k['palm_x_tremor'])} px, "
                             f"9 x {_f(k['p9_x_tremor'])} px")
        if "size_range" in st:
            r = st["size_range"]
            lines.append(f"  aB: hand size p5 {_f(r['p5'], 1)} / p95 {_f(r['p95'], 1)} px")
        for h, text, ok in st["checks"]:
            lines.append(f"  {h}: {text} -> {'-' if ok is None else ('yes' if ok else 'no')}")
    vb = s.get("vibrato")
    if vb:
        lines.append("")
        lines.append("Scenario b (cents in the 400 px region; band = peak +- 1 Hz)")
        for r in vb["rounds"]:
            p, q, z = r["palm"], r["p9"], r["size"]
            lines.append(f"  {r['round']}: palm x peak {_f(p['peak_hz'])} Hz, A {_f(p['amplitude_cents'], 1)} cent, "
                         f"{_f(p['db_over_steady'], 1)} dB over steady; point 9 A {_f(q['amplitude_cents'], 1)} cent "
                         f"(ratio {_f(q['amplitude_cents'] / p['amplitude_cents'] if p['amplitude_cents'] else math.nan)}); "
                         f"size {_f(z['db_over_steady'], 1)} dB over steady")
        for h, text, ok in vb["checks"]:
            lines.append(f"  {h}: {text} -> {'-' if ok is None else ('yes' if ok else 'no')}")
    return "\n".join(lines)
