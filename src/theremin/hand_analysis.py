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
    return out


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
    if schedule.mode == "ab" and i0.size:
        on = schedule.enabled_at(i0)
        out["inference_pulse_on"] = dist_ms((i1 - i0)[on])
        out["inference_pulse_off"] = dist_ms((i1 - i0)[~on])
    return out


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
        if "inference_pulse_on" in p:
            lines.append(f"    inference, pulse on : {_d(p['inference_pulse_on'])}")
            lines.append(f"    inference, pulse off: {_d(p['inference_pulse_off'])}")
    if s.get("scenario"):
        lines.append(jitter.format_scenario(s["scenario"]))
    return "\n".join(lines)
