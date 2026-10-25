"""Hand loss, label and role events per scenario stage (Phase 2 B, scenario e).

Definitions (docs/plan-faz2.md, section 8 e):
  present     a processed frame has a hand with that role (PITCH = right
              half, VOLUME = left half; features.assign_roles)
  loss        a run of processed frames without the role; its duration is
              from the first frame without the hand to the first frame
              with it again. Phase 1's HandGate holds the last value for
              100 ms (mapping.HandGate, hold_s), so losses <= HOLD_S are listed apart
              from the longer ones (those release the note)
  mismatch    a hand whose label (the user's hand, tracking.py) disagrees
              with its half: PITCH not Right or VOLUME not Left; counted in
              frames and in events (runs)
  continuity  consecutive processed frames' hands are matched by palm
              centre (both pairings tried with two hands, at most
              MATCH_FRACTION of the width apart); a matched hand whose role
              changes is a role switch, one whose label changes a label flip
  IN delay    e4: from each IN cue to the first frame with a PITCH hand,
              if there was none at the cue; includes the user's reaction

NumPy only.
"""

from __future__ import annotations

import math

import numpy as np

from theremin import features

HOLD_S = 0.1            # Phase 1 HandGate hold (docs/kararlar.md: el kaybı 100 ms tut)
MATCH_FRACTION = 0.2    # of the image width per frame (~128 px at 640; a fast sweep is ~45 px)


def hands_per_frame(a: dict, size: tuple[int, int], key: str) -> dict:
    w, h = size
    keep = a["processed"] & ~a["warmup"]
    lm = a["landmarks"][keep]
    centre = features.palm_center(features.to_px(lm, w, h))       # (n, 2, 2), NaN in empty slots
    return {"t": a[key][keep], "n": a["n_hands"][keep].astype(int), "roles": a["roles"][keep],
            "labels": a["labels"][keep], "centre": centre}


def losses(t: np.ndarray, present: np.ndarray) -> list[tuple[float, float]]:
    """[(t_start, duration_s)] of runs without the hand; a run still open at the end is left out."""
    out = []
    start = None
    for k in range(t.size):
        if not present[k] and start is None and k > 0 and present[k - 1]:
            start = t[k]
        elif present[k] and start is not None:
            out.append((float(start), float(t[k] - start)))
            start = None
    return out


def _match(prev_c: np.ndarray, cur_c: np.ndarray, limit: float) -> list[tuple[int, int]]:
    """Pairs (i_prev, j_cur) of the same hand by palm centre."""
    pi = [i for i in range(2) if np.isfinite(prev_c[i]).all()]
    cj = [j for j in range(2) if np.isfinite(cur_c[j]).all()]
    if not pi or not cj:
        return []
    best, best_cost = [], math.inf
    if len(pi) == 2 and len(cj) == 2:
        options = [[(0, 0), (1, 1)], [(0, 1), (1, 0)]]
    else:
        options = [[(i, j)] for i in pi for j in cj]
    for pairs in options:
        cost = sum(float(np.linalg.norm(prev_c[i] - cur_c[j])) for i, j in pairs)
        if cost < best_cost:
            best, best_cost = pairs, cost
    return [(i, j) for i, j in best if np.linalg.norm(prev_c[i] - cur_c[j]) <= limit]


def stage_stats(hf: dict, t0: float, t1: float, width: int) -> dict:
    t = hf["t"]
    m = (t >= t0) & (t <= t1)
    idx = np.flatnonzero(m)
    out = {"t0": t0, "t1": t1, "frames": int(idx.size)}
    minutes = (t1 - t0) / 60.0
    for role, name in ((features.ROLE_PITCH, "pitch"), (features.ROLE_VOLUME, "volume")):
        present = (hf["roles"][idx] == role).any(axis=1)
        ls = losses(t[idx], present)
        short = [d for _, d in ls if d <= HOLD_S]
        long_ = [d for _, d in ls if d > HOLD_S]
        out[name] = {
            "detection": float(present.mean()) if idx.size else math.nan,
            "losses": len(ls), "short": len(short), "long": len(long_),
            "long_per_min": len(long_) / minutes if minutes > 0 else math.nan,
            "long_max_s": max(long_) if long_ else 0.0,
            "long_total_s": float(sum(long_)),
            "list": ls,
        }
    roles, labels = hf["roles"][idx], hf["labels"][idx]
    mism = (((roles == features.ROLE_PITCH) & (labels != features.LABEL_RIGHT))
            | ((roles == features.ROLE_VOLUME) & (labels != features.LABEL_LEFT)))
    frame_mism = mism.any(axis=1)
    out["mismatch_frames"] = int(frame_mism.sum())
    out["mismatch_events"] = int(np.sum(frame_mism[1:] & ~frame_mism[:-1]) + (frame_mism[:1].sum()))
    limit = MATCH_FRACTION * width
    switches = flips = 0
    for a_, b_ in zip(idx[:-1], idx[1:]):
        for i, j in _match(hf["centre"][a_], hf["centre"][b_], limit):
            if hf["roles"][a_, i] != hf["roles"][b_, j]:
                switches += 1
            if hf["labels"][a_, i] != hf["labels"][b_, j]:
                flips += 1
    out["role_switches"] = switches
    out["label_flips"] = flips
    return out


def in_delays(hf: dict, cues: list[tuple[float, str]]) -> list[float]:
    """e4: IN cue -> first frame with a PITCH hand, for cues where it was absent."""
    t = hf["t"]
    present = (hf["roles"] == features.ROLE_PITCH).any(axis=1)
    out = []
    for tc, cue in cues:
        if cue != "IN":
            continue
        before = np.flatnonzero(t <= tc)
        if before.size and present[before[-1]]:
            continue                                  # hand was already back
        after = np.flatnonzero((t > tc) & present)
        if after.size:
            out.append(float(t[after[0]] - tc))
    return out


def analyze(a: dict, meta: dict, key: str, intervals, width: int, height: int) -> dict:
    hf = hands_per_frame(a, (width, height), key)
    cues: dict[str, list[tuple[float, str]]] = {}
    for e in meta.get("events", []):
        if e["kind"] == "cue" and ":" in e.get("text", ""):
            name, cue = e["text"].split(":", 1)
            cues.setdefault(name, []).append((e["t"], cue))
    stages = []
    for name, kind, t0, t1 in intervals:
        if not kind.startswith("e"):
            continue
        st = stage_stats(hf, t0, t1, width)
        st.update(name=name, kind=kind)
        if kind == "e4":
            st["in_delays"] = in_delays(hf, [c for c in cues.get(name, []) if t0 <= c[0] <= t1])
        stages.append(st)
    by = {s["kind"]: s for s in stages}
    checks = []
    for kind in ("e1", "e2"):
        if kind in by:
            n = by[kind]["label_flips"]
            checks.append(("H7", f"{kind}: label flips {n} >= 1", n >= 1))
    if "e1" in by:
        n = by["e1"]["role_switches"]
        checks.append(("H7", f"e1: role (screen half) switches {n} == 0", n == 0))
    return {"stages": stages, "checks": checks}


def _f(x, nd=1):
    return f"{x:.{nd}f}" if x is not None and np.isfinite(x) else "-"


def format_loss(s: dict) -> str:
    lines = ["", f"Scenario e (losses <= {HOLD_S * 1000:.0f} ms are held by HandGate; longer ones release)"]
    lines.append("  stage  frames  PITCH det  loss <=100/>100  >100/min  >100 max ms  VOLUME det  loss <=100/>100  "
                 "mismatch fr/ev  role sw  label flips")
    for st in s["stages"]:
        p, v = st["pitch"], st["volume"]
        lines.append(f"  {st['name']:<6} {st['frames']:6d} {_f(p['detection'] * 100):>9}% {p['short']:>7d}/{p['long']:<7d} "
                     f"{_f(p['long_per_min']):>8} {_f(p['long_max_s'] * 1000, 0):>12} {_f(v['detection'] * 100):>10}% "
                     f"{v['short']:>7d}/{v['long']:<7d} {st['mismatch_frames']:>8d}/{st['mismatch_events']:<5d} "
                     f"{st['role_switches']:>7d} {st['label_flips']:>12d}")
        if "in_delays" in st:
            d = st["in_delays"]
            lines.append(f"    e4 IN cue -> first PITCH frame (incl. reaction): "
                         + (", ".join(f"{x * 1000:.0f}" for x in d) + " ms" if d else "-"))
    for h, text, ok in s["checks"]:
        lines.append(f"  {h}: {text} -> {'yes' if ok else 'no'}")
    return "\n".join(lines)
