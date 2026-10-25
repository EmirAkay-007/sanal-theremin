"""Analysis of a recorded hand tracking run (Phase 2): camera, stage times, detection, GIL pulse.

Works on the arrays of theremin.handrec (live at the end of a run, or from
a saved .npz with hand_probe --reanalyze). Warm-up frames are left out of
every statistic. PR B adds the jitter, spectrum and loss / label analysis
of the measurement scenarios.

Definitions:
  unique frame   a frame that is not byte-identical to the previous one
  skipped        a unique frame the tracker never took, because a newer one
                 arrived while it was busy (newest-frame policy)
  frame time     when the frame arrived: t_ready on DSHOW, t_grab on V4L2 /
                 MSMF (theremin.camera, FRAME_TIME_KEY; meta["frame_time"],
                 older records: from the backend)
  stage times    retrieve = t_ready - t_grab (DSHOW: the wait for the next
                 frame + copy, not a decode; V4L2 / MSMF: the conversion),
                 wait = t_take - t_ready, prepare = t_inf0 - t_take (mirror +
                 BGR -> RGB), inference = t_inf1 - t_inf0, features = t_feat -
                 t_inf1, frame -> result = t_feat - frame time, frame -> shown
                 = t_shown - frame time
  pulse inside   a GIL pulse whose sleep window overlaps an inference
  UI stall       a gap longer than UI_STALL_S between two UI loop turns
                 (ui_t); frames processed and never shown are counted, and
                 how many of them fall inside a stall
  valid (S9)     unique fps >= VALID_MIN_FPS over the run and no camera
                 warning; scenario stages: theremin.jitter
"""

from __future__ import annotations

import math

import numpy as np

from theremin import camera, features, jitter

VALID_MIN_FPS = 28.0      # S9 (docs/kararlar.md): normal 28.8-29.9, broken 15-20 fps
UI_STALL_S = 0.1          # 3 frames; the UI loop turns every ~5 ms
# Frame interval steps: 60 Hz anti-flicker (8.33 ms multiples) 33.3 / 50 / 66.7,
# 50 Hz (10 ms) 40 / 50 (H9, docs/plan-faz2.md d).
INTERVAL_STEPS_MS = (33.3, 40.0, 50.0, 66.7, 100.0)


def pct(x, q) -> float:
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    return float(np.percentile(x, q)) if x.size else math.nan


def dist_ms(x_s) -> dict:
    """p50 / p95 / max / n of durations given in seconds, reported in ms."""
    x = np.asarray(x_s, dtype=np.float64)
    x = x[np.isfinite(x)] * 1000.0
    if not x.size:
        return {"n": 0, "p50": math.nan, "p95": math.nan, "max": math.nan}
    return {"n": int(x.size), "p50": float(np.percentile(x, 50)), "p95": float(np.percentile(x, 95)),
            "max": float(x.max())}


def frame_key(meta: dict) -> str:
    """Record column with the frame arrival time (older records: from the backend)."""
    return meta.get("frame_time") or camera.frame_time_key(meta.get("camera", {}).get("backend"))


def camera_summary(a: dict, key: str = "t_grab") -> dict:
    keep = ~a["warmup"] & np.isfinite(a[key])
    t = a[key][keep]
    dup = a["dup"][keep]
    out = {"frames": int(t.size), "duplicates": int(dup.sum())}
    if t.size >= 2:
        span = float(t[-1] - t[0])
        out["duration_s"] = span
        out["fps"] = (t.size - 1) / span if span > 0 else math.nan
        tu = t[~dup]
        du = np.diff(tu) * 1000.0
        out["unique_fps"] = (tu.size - 1) / float(tu[-1] - tu[0]) if tu.size >= 2 else math.nan
        out["unique_p50_ms"] = pct(du, 50)
        out["unique_p95_ms"] = pct(du, 95)
        out["unique_max_ms"] = float(du.max()) if du.size else math.nan
    else:
        out.update(duration_s=0.0, fps=math.nan, unique_fps=math.nan, unique_p50_ms=math.nan,
                   unique_p95_ms=math.nan, unique_max_ms=math.nan)
    b = a["brightness"][keep].astype(np.float64)
    out["brightness_mean"] = float(np.nanmean(b)) if b.size else math.nan
    out["brightness_min"] = float(np.nanmin(b)) if b.size else math.nan
    out["brightness_max"] = float(np.nanmax(b)) if b.size else math.nan
    if t.size >= 2:
        out["interval_steps"] = interval_steps(np.diff(t[~dup]) * 1000.0)
        out["brightness_spectrum"] = brightness_spectrum(t[~dup], b[~dup])
    return out


def interval_steps(intervals_ms: np.ndarray) -> dict[str, float]:
    """Share of unique-frame intervals nearest to each step of INTERVAL_STEPS_MS (H9)."""
    x = intervals_ms[np.isfinite(intervals_ms)]
    if not x.size:
        return {}
    steps = np.asarray(INTERVAL_STEPS_MS)
    nearest = np.argmin(np.abs(x[:, None] - steps[None, :]), axis=1)
    return {f"{st:.1f}": float((nearest == k).mean()) for k, st in enumerate(steps)}


def brightness_spectrum(t: np.ndarray, b: np.ndarray) -> dict:
    """Frame brightness on a 30 Hz grid: sd, rms 8-12 Hz and the peak in 2-15 Hz (H10: 100 Hz -> ~10 Hz)."""
    if t.size < 2:
        return {}
    g, _, _ = jitter.resample(t, b, float(t[0]), float(t[-1]))
    if g is None:
        return {}
    f, p = jitter.welch(g)
    if not f.size:
        return {}
    m = (f >= 2.0) & (f <= 15.0)
    peak = float(f[m][np.argmax(p[m])])
    return {"sd": jitter.sigma_detrended(g), "rms_8_12": math.sqrt(jitter.band_power(f, p, 8.0, 12.0)),
            "peak_hz": peak, "peak_rms": math.sqrt(jitter.band_power(f, p, peak - 0.5, peak + 0.5))}


def warning_seconds(events: list[dict], t_end: float) -> float:
    """Total time the camera warning was on (from the on/off events)."""
    total, on_at = 0.0, None
    for e in sorted(events, key=lambda e: e["t"]):
        if e["kind"] == "camera_warning_on" and on_at is None:
            on_at = e["t"]
        elif e["kind"] == "camera_warning_off" and on_at is not None:
            total += e["t"] - on_at
            on_at = None
    if on_at is not None:
        total += max(0.0, t_end - on_at)
    return total


def timing_summary(a: dict, key: str = "t_grab") -> dict:
    keep = ~a["warmup"] & a["processed"]
    sel = {k: a[k][keep] for k in ("t_grab", "t_ready", "t_take", "t_inf0", "t_inf1", "t_feat",
                                   "t_shown", "n_hands")}
    t_frame = a[key][keep]
    inference = sel["t_inf1"] - sel["t_inf0"]
    out = {
        "frame_time": key,
        "processed": int(keep.sum()),
        "retrieve": dist_ms(sel["t_ready"] - sel["t_grab"]),
        "wait": dist_ms(sel["t_take"] - sel["t_ready"]),
        "prepare": dist_ms(sel["t_inf0"] - sel["t_take"]),
        "inference": dist_ms(inference),
        "features": dist_ms(sel["t_feat"] - sel["t_inf1"]),
        "frame_to_result": dist_ms(sel["t_feat"] - t_frame),
        "frame_to_shown": dist_ms(sel["t_shown"] - t_frame),
        "inference_by_hands": {int(k): dist_ms(inference[sel["n_hands"] == k]) for k in (0, 1, 2)},
    }
    unique = ~a["warmup"] & ~a["dup"] & np.isfinite(a["t_grab"])
    # A frame still in flight when the run stopped is not "skipped": only
    # count unique frames older than the last processed one.
    last = np.flatnonzero(a["processed"])
    limit = last[-1] if last.size else -1
    idx = np.arange(a["t_grab"].size)
    out["skipped"] = int((unique & ~a["processed"] & (idx < limit)).sum())
    out["ts_bumps"] = int(a["ts_bumped"].sum())
    return out


def detection_summary(a: dict) -> dict:
    keep = ~a["warmup"] & a["processed"]
    n = a["n_hands"][keep]
    roles = a["roles"][keep]
    labels = a["labels"][keep]
    total = int(keep.sum())
    frac = (lambda m: float(m.sum()) / total if total else math.nan)
    has_pitch = (roles == features.ROLE_PITCH).any(axis=1)
    has_volume = (roles == features.ROLE_VOLUME).any(axis=1)
    # Label against role: the pitch hand should be labelled Right, the volume hand Left
    # (labels are the user's hands, tracking.MIRRORED_LABELS_SWAPPED).
    valid = roles != features.ROLE_NONE
    disagree = valid & (((roles == features.ROLE_PITCH) & (labels != features.LABEL_RIGHT))
                        | ((roles == features.ROLE_VOLUME) & (labels != features.LABEL_LEFT)))
    return {
        "frames": total,
        "hands_0": frac(n == 0), "hands_1": frac(n == 1), "hands_2": frac(n == 2),
        "pitch_present": frac(has_pitch), "volume_present": frac(has_volume),
        "conflict_frames": int(a["conflict"][keep].sum()),
        "label_role_disagree_hands": int(disagree.sum()),
        "hands_seen": int(valid.sum()),
    }


def pulse_summary(pulse_t: np.ndarray, pulse_late: np.ndarray, a: dict, schedule) -> dict:
    """GIL pulse lateness inside / outside inference, and inference with / without the pulse."""
    out = {"mode": schedule.mode, "n": int(pulse_t.size)}
    keep = a["processed"] & ~a["warmup"]
    i0 = a["t_inf0"][keep]
    i1 = a["t_inf1"][keep]
    order = np.argsort(i0)
    i0, i1 = i0[order], i1[order]
    if pulse_t.size:
        s = pulse_t
        e = pulse_t + 0.001 + pulse_late
        k = np.searchsorted(i0, e) - 1
        inside = (k >= 0) & (i1[np.clip(k, 0, None)] > s) if i0.size else np.zeros(s.size, bool)
        out["all"] = dist_ms(pulse_late)
        out["inside"] = dist_ms(pulse_late[inside])
        out["outside"] = dist_ms(pulse_late[~inside])
        out["inside_fraction"] = float(inside.mean())
        out["tail_inside"] = late_tail(pulse_late[inside] * 1000.0)
        out["tail_outside"] = late_tail(pulse_late[~inside] * 1000.0)
        # The latest wake-ups with the inference they overlapped (frame inference time, ms).
        top = np.argsort(pulse_late)[::-1][:TOP_N]
        out["top"] = [{"t_s": float(s[j] - s[0]), "late_ms": float(pulse_late[j] * 1000.0),
                       "inference_ms": float((i1[k[j]] - i0[k[j]]) * 1000.0) if inside[j] else None}
                      for j in top]
    if schedule.mode == "ab" and i0.size:
        on = schedule.enabled_at(i0)
        out["inference_pulse_on"] = dist_ms((i1 - i0)[on])
        out["inference_pulse_off"] = dist_ms((i1 - i0)[~on])
    return out


TAIL_MS = (5.0, 10.0, 15.0, 20.0)
TOP_N = 5
AUDIO_GAP_MS = 20.0        # Phase 1 diagnostic: callback intervals > 20 ms
AUDIO_LIST_MAX = 20


def late_tail(x_ms: np.ndarray) -> dict[str, int]:
    return {f">{t:g}": int(np.sum(x_ms > t)) for t in TAIL_MS}


def _inference_windows(a: dict) -> tuple[np.ndarray, np.ndarray]:
    keep = a["processed"] & ~a["warmup"]
    i0, i1 = a["t_inf0"][keep], a["t_inf1"][keep]
    order = np.argsort(i0)
    return i0[order], i1[order]


def _longest_overlap(i0: np.ndarray, i1: np.ndarray, s: float, e: float) -> float | None:
    """Longest window [i0, i1] overlapping [s, e], in ms; None if none does."""
    k = np.flatnonzero((i0 < e) & (i1 > s))
    return float((i1[k] - i0[k]).max() * 1000.0) if k.size else None


def audio_summary(a: dict, meta: dict) -> dict | None:
    """Scenario f: callback lateness inside / outside inference (the split of the GIL pulse) and
    every interval > AUDIO_GAP_MS and loss event next to the inference and UI gap it overlapped.

    Callback k is late by interval - block period; it counts as inside when
    the gap [t(k-1), t(k)] overlaps an inference, as for the pulse.
    """
    at = a.get("audio_t")
    info = meta.get("audio") or {}
    if at is None or at.size < 2 or not info.get("period_s"):
        return None
    from theremin.audio import stats as audio_stats
    period = float(info["period_s"])
    s, e = at[:-1], at[1:]
    late = (e - s) - period
    i0, i1 = _inference_windows(a)
    if i0.size:
        k = np.searchsorted(i0, e) - 1
        inside = (k >= 0) & (i1[np.clip(k, 0, None)] > s)
    else:
        inside = np.zeros(s.size, bool)
    ui = np.sort(a["ui_t"][np.isfinite(a["ui_t"])]) if "ui_t" in a else np.empty(0)
    u0, u1 = (ui[:-1], ui[1:]) if ui.size > 1 else (np.empty(0), np.empty(0))

    def context(j: int, kind: str, extra: float | None = None) -> dict:
        return {"kind": kind, "t_s": float(e[j] - at[0]), "interval_ms": float((e[j] - s[j]) * 1000.0),
                "blocks": extra, "inference_ms": _longest_overlap(i0, i1, s[j], e[j]),
                "ui_gap_ms": _longest_overlap(u0, u1, s[j], e[j])}

    gap_idx = np.flatnonzero((e - s) * 1000.0 > AUDIO_GAP_MS)
    gaps = [context(j, "interval") for j in gap_idx]
    events = []
    for ev in audio_stats.loss_events(at - at[0], period):
        j = int(np.argmin(np.abs((e - at[0]) - ev.t_s)))
        events.append(context(j, "loss", float(ev.blocks)))
        if j in gap_idx:                       # the same gap: listed once, as the loss
            gaps[int(np.flatnonzero(gap_idx == j)[0])]["listed"] = False
    span = float(at[-1] - at[0])
    inf_share = float(np.clip(np.minimum(i1, at[-1]) - np.maximum(i0, at[0]), 0, None).sum() / span) if span else 0.0
    return {"n": int(at.size), "period_ms": period * 1000.0,
            "late_inside": dist_ms(late[inside]), "late_outside": dist_ms(late[~inside]),
            "tail_inside": late_tail(late[inside] * 1000.0), "tail_outside": late_tail(late[~inside] * 1000.0),
            "inside_fraction": float(inside.mean()), "inference_share": inf_share,
            "gaps": gaps, "events": events,
            "gaps_with_inference": sum(g["inference_ms"] is not None for g in gaps)}


def ui_summary(ui_t: np.ndarray, a: dict, stall_s: float = UI_STALL_S) -> dict:
    """UI loop gaps, stalls and the processed frames that were never shown."""
    t = np.sort(ui_t[np.isfinite(ui_t)])
    gaps = np.diff(t)
    stall = gaps > stall_s
    starts, ends = t[:-1][stall], t[1:][stall]
    keep = a["processed"] & ~a["warmup"]
    unshown = keep & ~np.isfinite(a["t_shown"])
    # A frame is lost to a stall if its result was ready while the UI was stuck.
    tf = a["t_feat"][unshown]
    k = np.searchsorted(starts, tf) - 1
    in_stall = (k >= 0) & (tf < ends[np.clip(k, 0, None)]) if starts.size else np.zeros(tf.size, bool)
    return {
        "turns": int(t.size), "gap": dist_ms(gaps),
        "stalls": int(stall.sum()), "stall_total_s": float((ends - starts).sum()),
        "stall_max_ms": float((ends - starts).max() * 1000.0) if starts.size else 0.0,
        "processed": int(keep.sum()), "unshown": int(unshown.sum()),
        "unshown_in_stalls": int(in_stall.sum()),
    }


def summarize(a: dict, meta: dict, pulse=None, schedule=None) -> dict:
    key = frame_key(meta)
    t_end = float(np.nanmax(a[key])) if np.isfinite(a[key]).any() else 0.0
    out = {
        "camera": camera_summary(a, key),
        "timing": timing_summary(a, key),
        "detection": detection_summary(a),
    }
    out["camera"]["warning_s"] = warning_seconds(meta.get("events", []), t_end)
    c = out["camera"]
    c["valid"] = bool(c["unique_fps"] >= VALID_MIN_FPS and c["warning_s"] == 0.0)
    if "ui_t" in a and a["ui_t"].size >= 2:
        out["ui"] = ui_summary(a["ui_t"], a)
    if meta.get("scenario"):
        sc = jitter.analyze(a, meta, key)
        if sc is not None:
            out["scenario"] = sc
    if pulse is not None and schedule is not None and schedule.mode != "off":
        out["pulse"] = pulse_summary(pulse[0], pulse[1], a, schedule)
    au = audio_summary(a, meta)
    if au is not None:
        out["audio"] = au
    return out


def _d(d: dict) -> str:
    return f"p50 {d['p50']:.2f} / p95 {d['p95']:.2f} / max {d['max']:.2f} ms (n {d['n']})"


def format_summary(s: dict, meta: dict) -> str:
    c, t, d = s["camera"], s["timing"], s["detection"]
    lines = ["", "Summary (warm-up excluded)"]
    cam = meta.get("camera", {})
    if cam:
        lines.append(f"  camera        : {cam.get('backend', '?').upper()} requested {cam.get('requested')} "
                     f"-> {cam.get('actual')}")
    lines.append(f"  frames        : {c['frames']} in {c['duration_s']:.1f} s, {c['fps']:.2f} fps, "
                 f"duplicates {c['duplicates']}")
    lines.append(f"  unique        : {c['unique_fps']:.2f} fps, interval p50 {c['unique_p50_ms']:.2f} / "
                 f"p95 {c['unique_p95_ms']:.2f} / max {c['unique_max_ms']:.2f} ms")
    warn = (c["unique_fps"] < camera.WARN_MIN_FPS) or (c["unique_p50_ms"] > camera.WARN_MAX_P50_MS)
    lines.append(f"  camera warning: {c['warning_s']:.1f} s on during the run; whole run "
                 f"{'BELOW' if warn else 'within'} the thresholds (unique fps >= {camera.WARN_MIN_FPS:g}, "
                 f"p50 <= {camera.WARN_MAX_P50_MS:g} ms)")
    if "valid" in c:
        lines.append(f"  validity (S9) : {'VALID' if c['valid'] else 'INVALID'} (unique fps >= "
                     f"{VALID_MIN_FPS:g} and camera warning 0 s)")
    lines.append(f"  brightness    : mean {c['brightness_mean']:.1f}, min {c['brightness_min']:.1f}, "
                 f"max {c['brightness_max']:.1f} (0-255)")
    if c.get("interval_steps"):
        lines.append("  interval steps: " + ", ".join(f"{k} ms {v * 100:.1f} %" for k, v in c["interval_steps"].items())
                     + " (share of unique intervals nearest to each)")
    bs = c.get("brightness_spectrum")
    if bs:
        lines.append(f"  brightness sd : {bs['sd']:.2f}, 8-12 Hz rms {bs['rms_8_12']:.3f}, peak 2-15 Hz "
                     f"{bs['peak_hz']:.2f} Hz rms {bs['peak_rms']:.3f}")
    lines.append(f"  processed     : {t['processed']}, skipped (newer frame arrived) {t['skipped']}, "
                 f"timestamp bumps {t['ts_bumps']}")
    backend = cam.get("backend", "any")
    lines.append(f"  frame time    : {t['frame_time']} ({backend.upper()}); retrieve() = "
                 f"{camera.RETRIEVE_MEANING.get(backend, 'retrieve')}")
    for key, name in (("retrieve", "retrieve()"), ("wait", "wait in slot"), ("prepare", "mirror + RGB"),
                      ("inference", "inference"),
                      ("features", "features"), ("frame_to_result", "frame->result"),
                      ("frame_to_shown", "frame->shown")):
        lines.append(f"  {name:<14}: {_d(t[key])}")
    for k in (0, 1, 2):
        dk = t["inference_by_hands"][k]
        if dk["n"]:
            lines.append(f"  inference, {k} hand{'s' if k != 1 else ''}: {_d(dk)}")
    lines.append(f"  detection     : 0 hands {d['hands_0'] * 100:.1f} %, 1 hand {d['hands_1'] * 100:.1f} %, "
                 f"2 hands {d['hands_2'] * 100:.1f} %")
    lines.append(f"  roles         : PITCH present {d['pitch_present'] * 100:.1f} %, VOLUME present "
                 f"{d['volume_present'] * 100:.1f} %, same-half frames {d['conflict_frames']}, "
                 f"label != role {d['label_role_disagree_hands']} of {d['hands_seen']} hands")
    u = s.get("ui")
    if u:
        lines.append(f"  UI loop       : {u['turns']} turns, gap {_d(u['gap'])}")
        lines.append(f"  UI stalls     : {u['stalls']} > {UI_STALL_S * 1000:.0f} ms, total {u['stall_total_s']:.2f} s, "
                     f"longest {u['stall_max_ms']:.0f} ms; frames not shown {u['unshown']} of {u['processed']}, "
                     f"{u['unshown_in_stalls']} of them during a stall")
    p = s.get("pulse")
    if p:
        lines.append(f"  GIL pulse ({p['mode']}): {p['n']} wake-ups")
        if "all" in p:
            lines.append(f"    lateness all     : {_d(p['all'])}")
            lines.append(f"    inside inference : {_d(p['inside'])} ({p['inside_fraction'] * 100:.0f} % of wake-ups)")
            lines.append(f"    outside inference: {_d(p['outside'])}")
        if "tail_inside" in p:
            lines.append(f"    late > 5/10/15/20 ms: inside {_tail(p['tail_inside'])}, outside {_tail(p['tail_outside'])}")
            lines.append("    latest (s from the first wake-up): " + ", ".join(
                f"{x['late_ms']:.1f} ms at {x['t_s']:.1f} s"
                + (f" (inference {x['inference_ms']:.1f} ms)" if x["inference_ms"] is not None else " (outside)")
                for x in p["top"]))
        if "inference_pulse_on" in p:
            lines.append(f"    inference, pulse on : {_d(p['inference_pulse_on'])}")
            lines.append(f"    inference, pulse off: {_d(p['inference_pulse_off'])}")
    if s.get("audio"):
        lines.append(format_audio(s["audio"], meta.get("pulse_reference")))
    if s.get("scenario"):
        lines.append(jitter.format_scenario(s["scenario"]))
    return "\n".join(lines)


def _tail(t: dict) -> str:
    return "/".join(str(t[f">{x:g}"]) for x in TAIL_MS)


def format_audio(au: dict, ref: dict | None = None) -> str:
    """Scenario f: the audio callbacks next to inference (and the GIL pulse of a pulse-on run)."""
    lines = ["", f"Audio callbacks next to inference (scenario f; block {au['period_ms']:.3f} ms, "
             f"{au['n']} callbacks; inference runs {au['inference_share'] * 100:.0f} % of the time)",
             f"  late inside inference : {_d(au['late_inside'])} ({au['inside_fraction'] * 100:.0f} % of callbacks)",
             f"  late outside inference: {_d(au['late_outside'])}",
             f"  late > 5/10/15/20 ms  : inside {_tail(au['tail_inside'])}, outside {_tail(au['tail_outside'])}"]
    if ref:
        lines.append(f"  GIL pulse of {ref['label']} (pulse on, no audio): inside inference max "
                     f"{ref['inside_max_ms']:.2f} ms, outside max {ref['outside_max_ms']:.2f} ms; "
                     f"late > 5/10/15/20 ms inside {ref['tail_inside']}, outside {ref['tail_outside']}")
    rows = sorted(au["events"] + [g for g in au["gaps"] if g.get("listed", True)], key=lambda x: x["t_s"])
    lines.append(f"  loss events {len(au['events'])}, intervals > {AUDIO_GAP_MS:g} ms {len(au['gaps'])} "
                 f"({au['gaps_with_inference']} of them overlap an inference)")
    for x in rows[:AUDIO_LIST_MAX]:
        what = f"loss {x['blocks']:.2f} blocks" if x["kind"] == "loss" else "interval"
        inf = f"{x['inference_ms']:.1f} ms" if x["inference_ms"] is not None else "-"
        ui = f"{x['ui_gap_ms']:.0f} ms" if x["ui_gap_ms"] is not None else "-"
        lines.append(f"    {x['t_s']:8.2f} s  {what:<18} interval {x['interval_ms']:6.2f} ms  "
                     f"inference {inf:>8}  UI turn {ui:>6}")
    if len(rows) > AUDIO_LIST_MAX:
        lines.append(f"    ... {len(rows) - AUDIO_LIST_MAX} more")
    return "\n".join(lines)


def pulse_reference(s: dict, meta: dict) -> dict | None:
    """The GIL pulse numbers of a pulse-on run, for the scenario f report."""
    p = s.get("pulse")
    if not p or "inside" not in p:
        return None
    return {"label": meta.get("label", "?"), "inside_max_ms": p["inside"]["max"],
            "outside_max_ms": p["outside"]["max"], "tail_inside": _tail(p["tail_inside"]),
            "tail_outside": _tail(p["tail_outside"])}


# --- comparison of runs (scenarios c and d) ----------------------------------------------

# Rules of docs/plan-faz2.md, section 8 c / d (S12, starting proposals; revised after O2,
# docs/kararlar.md O2-2 / O2-3): the jitter part rests on a1, whose spread over repeats
# was 12 % in O2 (a2: 45 %).
C_JITTER_GAIN = 0.8       # 720p gains if a1 jitter >= 20 % lower ...
C_MAX_EXTRA_MS = 2.0      # ... and it must keep frame -> result within +2 ms (640 runs: 14.9-16.5 ms),
D_MIN_DETECTION = 0.99    # ... and detection >= 99 % (a1, a2, aB); the same floor for exposure
D_MAX_JITTER = 1.2        # fixed exposure: a1 jitter at most 1.2 x auto
SPREAD_MAX = 0.2          # S12: spread over repeats above 20 % -> the rule is not discriminative


def run_metrics(s: dict, meta: dict) -> dict:
    """Key numbers of one run for the side-by-side comparison."""
    c, t = s["camera"], s["timing"]
    cam = meta.get("camera", {})
    w, h = meta.get("size", (math.nan, math.nan))
    m = {
        "label": meta.get("label", "?"), "size": f"{w}x{h}",
        "exposure": (cam.get("exposure_set") or {}).get("requested", "driver"),
        "unique_fps": c["unique_fps"], "valid": c.get("valid"),
        "inference_p50": t["inference"]["p50"], "retrieve_p50": t["retrieve"]["p50"],
        "frame_to_result_p50": t["frame_to_result"]["p50"],
        "pitch_present": s["detection"]["pitch_present"],
        "bright_rms_8_12": (c.get("brightness_spectrum") or {}).get("rms_8_12", math.nan),
    }
    steps = c.get("interval_steps") or {}
    for st in INTERVAL_STEPS_MS:
        m[f"step_{st:.1f}"] = steps.get(f"{st:.1f}", math.nan)        # H9: which fps steps
    st = (s.get("scenario") or {}).get("still", {}).get("kinds", {})
    for kind in ("a0", "a1", "a2"):
        k = st.get(kind)
        m[f"{kind}_px"] = k["palm_x"]["mean"] if k else math.nan
        m[f"{kind}_spread"] = k["palm_x"]["spread"] if k else math.nan
        m[f"{kind}_cents"] = k["palm_x_cents"][0.625] if k else math.nan
        m[f"{kind}_width_permille"] = k["palm_x"]["mean"] / w * 1000.0 if k and w else math.nan
        m[f"{kind}_detection"] = k["detection_min"] if k else math.nan
        m[f"{kind}_size_rel"] = k["size_relative"] if k else math.nan
    stages = (s.get("scenario") or {}).get("stages", [])
    sizes = [x["stats"]["size"]["mean"] for x in stages if x["kind"] == "a2" and x["stats"].get("size")]
    m["a2_size_width"] = float(np.mean(sizes)) / w if sizes and w else math.nan
    ab = [x["stats"]["detection"] for x in stages if x["kind"] == "aB" and x.get("stats")]
    m["aB_detection"] = float(min(ab)) if ab else math.nan
    vb = (s.get("scenario") or {}).get("vibrato", {}).get("rounds", [])
    m["b_amp_cents"] = vb[0]["palm"]["amplitude_cents"] if vb else math.nan
    return m


def _num(v, fmt: str) -> str:
    return fmt.format(v) if v is not None and np.isfinite(v) else "-"


def _detection(m: dict) -> float:
    v = [m[k] for k in ("a1_detection", "a2_detection", "aB_detection") if np.isfinite(m[k])]
    return min(v) if v else math.nan


def compare_rules(base: dict, other: dict) -> list[tuple[str, str, bool | None]]:
    """Rules c and d (plan section 8); None when a number is missing or the call is the owner's."""
    out = []
    j0, j1 = base["a1_cents"], other["a1_cents"]
    ratio = j1 / j0 if j0 and np.isfinite(j0) and np.isfinite(j1) else math.nan
    spread = max(base["a1_spread"], other["a1_spread"]) if np.isfinite(ratio) else math.nan
    extra = other["frame_to_result_p50"] - base["frame_to_result_p50"]
    det = _detection(other)
    # c: conditions first (fps, time, detection), then the gain.
    cond = None
    if np.isfinite(det):
        cond = (other["unique_fps"] >= VALID_MIN_FPS and extra <= C_MAX_EXTRA_MS and det >= D_MIN_DETECTION)
    out.append(("rule c conditions", f"unique fps {_num(other['unique_fps'], '{:.1f}')} (>= {VALID_MIN_FPS:g}), "
                f"frame->result {_num(extra, '{:+.1f}')} ms (<= +{C_MAX_EXTRA_MS:g}), detection min a1/a2/aB "
                f"{_num(det * 100, '{:.1f}')} % (>= {D_MIN_DETECTION * 100:g})", cond))
    gain = ratio <= C_JITTER_GAIN if np.isfinite(ratio) else None
    out.append(("rule c gain", f"a1 jitter x{_num(ratio, '{:.2f}')} (<= {C_JITTER_GAIN:g}; spread over repeats "
                f"{_num(spread * 100, '{:.0f}')} %, <= {SPREAD_MAX * 100:g} % to count); aB detection "
                f"{_num(base['aB_detection'] * 100, '{:.1f}')} -> {_num(other['aB_detection'] * 100, '{:.1f}')} % "
                f"(no threshold: discussed with the numbers)", gain))
    if cond is None or gain is None or (np.isfinite(spread) and spread > SPREAD_MAX):
        c_ok = None
    elif not cond:
        c_ok = False
    else:
        # Conditions met: a jitter gain decides; without it a detection gain is the owner's call.
        c_ok = True if gain else (None if other["aB_detection"] > base["aB_detection"] else False)
    out.append(("rule c (resolution)", "conditions and gain", c_ok))
    d_ok = None
    if np.isfinite(ratio) and np.isfinite(det) and not spread > SPREAD_MAX:
        d_ok = det >= D_MIN_DETECTION and ratio <= D_MAX_JITTER
    out.append(("rule d (exposure)", f"detection min a1/a2/aB {_num(det * 100, '{:.1f}')} % "
                f"(>= {D_MIN_DETECTION * 100:g}), a1 jitter x{_num(ratio, '{:.2f}')} (<= {D_MAX_JITTER:g})", d_ok))
    return out


COMPARE_ROWS = (
    ("size", "resolution", "{}"), ("exposure", "exposure", "{}"),
    ("unique_fps", "unique fps", "{:.2f}"), ("valid", "valid (S9)", "{}"),
    ("inference_p50", "inference p50 ms", "{:.2f}"), ("retrieve_p50", "retrieve() p50 ms", "{:.2f}"),
    ("frame_to_result_p50", "frame->result p50 ms", "{:.2f}"),
    ("pitch_present", "PITCH present", "{:.3f}"),
    ("a0_px", "a0 palm x hf px", "{:.2f}"), ("a0_cents", "a0 palm x cent (0.625)", "{:.1f}"),
    ("a1_px", "a1 palm x hf px", "{:.2f}"), ("a1_spread", "a1 spread over repeats", "{:.2f}"),
    ("a1_width_permille", "a1 palm x / width (1/1000)", "{:.2f}"),
    ("a1_cents", "a1 palm x cent (0.625)", "{:.1f}"), ("a1_detection", "a1 detection (min)", "{:.3f}"),
    ("a2_px", "a2 palm x hf px", "{:.2f}"), ("a2_spread", "a2 spread over repeats", "{:.2f}"),
    ("a2_cents", "a2 palm x cent (0.625)", "{:.1f}"), ("a2_detection", "a2 detection (min)", "{:.3f}"),
    ("aB_detection", "aB detection (reach)", "{:.3f}"),
    ("a2_size_rel", "a2 size sigma rel.", "{:.4f}"), ("a2_size_width", "a2 hand size / width", "{:.3f}"),
    ("b_amp_cents", "b vibrato A cent", "{:.1f}"), ("bright_rms_8_12", "brightness 8-12 Hz rms", "{:.3f}"),
) + tuple((f"step_{st:.1f}", f"intervals ~{st:g} ms share", "{:.3f}") for st in INTERVAL_STEPS_MS)


def format_compare(rows: list[dict]) -> str:
    def cell(v, fmt):
        if isinstance(v, str) or isinstance(v, bool) or v is None:
            return "-" if v is None else str(v)
        return _num(v, fmt)
    width = max(14, *(len(r["label"]) for r in rows))
    lines = ["Comparison (first run = reference; cents in the 0.625 region, so 640 and 1280 compare)",
             "  " + " " * 26 + "".join(f"{r['label']:>{width + 2}}" for r in rows)]
    for key, name, fmt in COMPARE_ROWS:
        lines.append(f"  {name:<26}" + "".join(f"{cell(r[key], fmt):>{width + 2}}" for r in rows))
    for r in rows[1:]:
        for rule, text, ok in compare_rules(rows[0], r):
            lines.append(f"  {r['label']} vs {rows[0]['label']}: {rule}: {text} -> "
                         f"{'-' if ok is None else ('yes' if ok else 'no')}")
    return "\n".join(lines)
