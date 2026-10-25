"""Text report and raw-data files of an audio engine run.

Shared by tools/engine_probe.py (Phase 1 B, headless) and
tools/mouse_theremin.py (Phase 1 C), so both print the same closing summary
and write the same .npz / .json pair that engine_probe.py --reanalyze reads
(docs/kararlar.md, PR #4 review: closing summary of Phase 1 C and Phase 3).

Acceptance (docs/kararlar.md, PR #4 review):
  mandatory   lost blocks at most DEFAULT_MAX_LOST. Since 2026-10-25 (LOST
              taban yöntemi) counted between the deficit floors of the
              first and the last 1 s window (stats.count_blocks); the
              end-point count used before is printed next to it.
  diagnostic  loss events (when), intervals > 20 ms, interval max,
              duration max. The underflow flag is reported only: PortAudio's
              WASAPI host API did not raise it for lost blocks.

Small rises (docs/plan-faz0-faz1.md, section 6, Phase 1 C note): loss events
start at 0.9 block, so their sum can fall short of LOST. When the gap is
larger than DEVIATION_BLOCKS (the +-2 block end-point noise of the count),
the rises of the deficit floor between 0.3 and 0.9 block are listed too,
each with whether an interval > 20 ms ends near it.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from theremin.audio.dsp import BLOCK_SIZE, SAMPLE_RATE
from theremin.audio.stats import (
    BURST_INTERVAL_MS,
    DEFAULT_SKIP_START_S,
    EVENT_GROUP_S,
    EVENT_MIN_BLOCKS,
    StatsCollector,
    Summary,
    loss_events,
)

PERIOD_S = BLOCK_SIZE / SAMPLE_RATE
NOMINAL_INTERVAL_MS = 1000.0 * PERIOD_S
# Kept at 3 when the count moved to the floor method (Emir, 2026-10-25), until
# that method's noise is measured. End-point count: idle / cpu +0.5 / -0.9.
DEFAULT_MAX_LOST = 3.0
MAX_EVENTS_LISTED = 20
LONG_INTERVAL_MS = 20.0
UNDERFLOW_NOTE = "not reliable on WASAPI: not raised for lost blocks; reported only"

# |LOST - sum of events| above this lists the small rises (end-point noise is +-2).
DEVIATION_BLOCKS = 2.0
SMALL_RISE_MIN_BLOCKS = 0.3


def verdicts(s: Summary, max_lost: float = DEFAULT_MAX_LOST) -> dict[str, bool]:
    return {"mandatory_lost_blocks": s.blocks.lost <= max_lost}


def format_report(scenario: str, s: Summary, counters: dict, info: dict,
                  max_lost: float = DEFAULT_MAX_LOST) -> str:
    v = verdicts(s, max_lost)
    b = s.blocks
    over = ", ".join(f"> {th:g} ms: {n}" for th, n in s.intervals_over_ms.items())
    uf_times = ", ".join(f"{x:.2f}" for x in s.underflow_times_s[:20])
    if len(s.underflow_times_s) > 20:
        uf_times += ", ..."
    latency = info.get("stream_latency_ms")
    switch = info.get("switch_interval_ms")
    lines = [
        f"[{scenario}] {info.get('load', '?')}; switchinterval "
        f"{'?' if switch is None else f'{switch:.1f}'} ms; stream.latency {latency} ms",
        f"  callbacks {s.callbacks} in {s.elapsed_s:.1f} s, lost ring entries {s.lost}",
        *format_blocks(b),
        f"  loss events {len(s.events)}" + (f": {format_events(s.events)}" if s.events else ""),
        f"  callback duration ms: p50 {s.duration_ms.p50:.3f}  p99 {s.duration_ms.p99:.3f}  "
        f"max {s.duration_ms.max:.3f}",
        f"  callback interval ms: p50 {s.interval_ms.p50:.3f}  p99 {s.interval_ms.p99:.3f}  "
        f"max {s.interval_ms.max:.3f}  (nominal {NOMINAL_INTERVAL_MS:.3f}); {over}",
        f"  underflow flags {s.underflows}" + (f" at t = {uf_times} s" if uf_times else "")
        + f" ({UNDERFLOW_NOTE})",
    ]
    if b.method == "floor":
        drop = round(b.end_floor_drop, 2) + 0.0          # no "-0.00"
        lines.append(f"  end of run: floor of the last 1 s {drop:.2f} blk below that of the 1 s before "
                     f"(its lowest callback {b.end_floor_before_last_s * 1000:.0f} ms before the last one); "
                     f"intervals < {BURST_INTERVAL_MS:g} ms: {100 * s.burst_share:.1f} %")
    if counters:
        lines.append(f"  limiter: clip blocks {counters.get('clip_blocks', '?')}, non-finite blocks "
                     f"{counters.get('nonfinite_blocks', '?')}; callback errors {counters.get('errors', '?')}, "
                     f"bad frame counts {counters.get('bad_frames', '?')}")
    if "stop_reached" in info:
        lines.append(f"  stop: release reached the floor = {info['stop_reached']}")
    lines += [
        f"  MANDATORY lost blocks <= {max_lost:g}: {'PASS' if v['mandatory_lost_blocks'] else 'FAIL'}",
        f"  DIAGNOSTIC loss events: {len(s.events)}; "
        f"intervals > {LONG_INTERVAL_MS:g} ms: {s.intervals_over_ms.get(LONG_INTERVAL_MS, '?')}; "
        f"interval max {s.interval_ms.max:.1f} ms; duration max {s.duration_ms.max:.1f} ms",
    ]
    if scenario == "gil" and "gil_loops" in info:
        lines.append(f"  gil thread loops: {info['gil_loops']}")
    return "\n".join(lines)


def format_blocks(b) -> list[str]:
    """LOST and, for the floor method, the end-point count it replaced with its parts."""
    head = f"  blocks from {b.anchor_s:.2f} s to the end ({b.span_s:.1f} s): LOST {b.lost:.1f} "
    tail = f"{b.lost_s * 1000:.0f} ms of audio, {b.lost_ppm:.0f} ppm)"
    if b.method != "floor":
        return [head + "(end-point count: run shorter than the start skip + 2 s; " + tail]
    return [head + "(floor method: floor of the last 1 s - floor of the 1 s after the anchor; " + tail,
            f"  end-point count (before 2026-10-25): expected {b.expected:.1f}, delivered {b.delivered}, "
            f"difference {b.lost_endpoint:.1f} = LOST + last callback {b.last_above_floor:.2f} - anchor "
            f"{b.anchor_above_floor:.2f} (blk above their window's floor)"]


def format_events(events) -> str:
    """'t = 12.34 s: 1.9 blk, ...'; long lists are cut, the total is given."""
    shown = ", ".join(f"t = {e.t_s:.2f} s: {e.blocks:.1f} blk" for e in events[:MAX_EVENTS_LISTED])
    if len(events) > MAX_EVENTS_LISTED:
        shown += f", ... ({len(events) - MAX_EVENTS_LISTED} more)"
    return shown + f" (sum {sum(e.blocks for e in events):.1f} blk)"


# --- Small rises (plan section 6) ------------------------------------------------

@dataclass
class SmallRise:
    t_s: float                 # same time base as LossEvent.t_s
    blocks: float              # between SMALL_RISE_MIN_BLOCKS and EVENT_MIN_BLOCKS
    long_interval: bool        # an interval > LONG_INTERVAL_MS ends within EVENT_GROUP_S


def events_deviation(s: Summary) -> float:
    """LOST minus the sum of the loss events, in blocks."""
    return s.blocks.lost - sum(e.blocks for e in s.events)


def small_rises(t: np.ndarray, period_s: float = PERIOD_S,
                skip_start_s: float = DEFAULT_SKIP_START_S) -> list[SmallRise]:
    """Lasting rises of the deficit floor below the event threshold.

    Same method as stats.loss_events, with the threshold lowered to
    SMALL_RISE_MIN_BLOCKS; rises that reach EVENT_MIN_BLOCKS are events and
    not repeated here. t: callback entry times relative to the first one.
    """
    if t.size < 2:
        return []
    rises = [e for e in loss_events(t, period_s, skip_start_s, min_blocks=SMALL_RISE_MIN_BLOCKS)
             if e.blocks < EVENT_MIN_BLOCKS]
    long_end = t[1:][np.diff(t) * 1000.0 > LONG_INTERVAL_MS]
    return [SmallRise(e.t_s, e.blocks,
                      bool(long_end.size and np.min(np.abs(long_end - e.t_s)) <= EVENT_GROUP_S))
            for e in rises]


def format_small_rises(s: Summary, t: np.ndarray, period_s: float = PERIOD_S,
                       skip_start_s: float = DEFAULT_SKIP_START_S) -> str:
    """Empty unless |LOST - event sum| > DEVIATION_BLOCKS."""
    dev = events_deviation(s)
    if abs(dev) <= DEVIATION_BLOCKS:
        return ""
    rises = small_rises(t, period_s, skip_start_s)
    matched = sum(r.long_interval for r in rises)
    shown = ", ".join(f"t = {r.t_s:.2f} s: {r.blocks:.2f} blk{' (>20 ms)' if r.long_interval else ''}"
                      for r in rises[:MAX_EVENTS_LISTED])
    if len(rises) > MAX_EVENTS_LISTED:
        shown += f", ... ({len(rises) - MAX_EVENTS_LISTED} more)"
    return (f"  LOST - event sum = {dev:.1f} blk (> {DEVIATION_BLOCKS:g}): small rises "
            f"{SMALL_RISE_MIN_BLOCKS:g}-{EVENT_MIN_BLOCKS:g} blk: {len(rises)}, sum "
            f"{sum(r.blocks for r in rises):.1f} blk, {matched} next to an interval > {LONG_INTERVAL_MS:g} ms"
            + (f": {shown}" if rises else ""))


# --- When: loss events next to markers and UI stalls (Phase 1 C) ------------------

def event_context(t_s: float, markers: np.ndarray, stalls: np.ndarray) -> str:
    """'3.1 s after marker 2; UI stalled 640 ms' for a loss event at t_s.

    markers: marker times (marker k is markers[k - 1]); stalls: (start, length)
    rows of UI loop gaps. An event counts as inside a stall from the stall's
    start to EVENT_GROUP_S after its end (the event time is the first
    callback after the gap, so it can come slightly later).
    """
    parts = []
    before = np.flatnonzero(markers <= t_s)
    if before.size:
        k = int(before[-1])
        parts.append(f"{t_s - float(markers[k]):.1f} s after marker {k + 1}")
    for start, length in stalls:
        if start <= t_s <= start + length + EVENT_GROUP_S:
            parts.append(f"UI stalled {length * 1000:.0f} ms")
            break
    return "; ".join(parts)


def format_event_context(events, markers: np.ndarray, stalls: np.ndarray) -> str:
    """One line per loss event with its context; empty without events."""
    stalls = np.asarray(stalls, dtype=np.float64).reshape(-1, 2)
    markers = np.asarray(markers, dtype=np.float64)
    lines = [f"    t = {e.t_s:8.2f} s: {e.blocks:5.1f} blk"
             + (f"  ({ctx})" if (ctx := event_context(e.t_s, markers, stalls)) else "")
             for e in events[:MAX_EVENTS_LISTED]]
    if len(events) > MAX_EVENTS_LISTED:
        lines.append(f"    ... ({len(events) - MAX_EVENTS_LISTED} more in the .json)")
    return ("  loss events with markers and UI stalls:\n" + "\n".join(lines)) if lines else ""


# --- Files -------------------------------------------------------------------------

def summary_doc(summary: Summary) -> dict:
    doc = asdict(summary)
    doc["intervals_over_ms"] = {str(k): n for k, n in summary.intervals_over_ms.items()}
    doc["blocks"]["lost_s"] = summary.blocks.lost_s
    doc["blocks"]["lost_ppm"] = summary.blocks.lost_ppm
    return doc


def save(out_dir: Path, scenario: str, stamp: str, collector: StatsCollector, summary: Summary,
         counters: dict, info: dict, max_lost: float = DEFAULT_MAX_LOST,
         extra_arrays: dict[str, np.ndarray] | None = None, extra_doc: dict | None = None) -> Path:
    """data/faz1/engine_<scenario>_<stamp>.npz + .json; returns the path without suffix.

    The .npz always holds t_enter_s (relative to the first callback),
    duration_s and underflow, the arrays --reanalyze reads; extra_arrays and
    extra_doc carry tool-specific data next to them.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    t, d, u, _ = collector.arrays()
    base = out_dir / f"engine_{scenario}_{stamp}"
    np.savez_compressed(base.with_suffix(".npz"), t_enter_s=t, duration_s=d, underflow=u,
                        **(extra_arrays or {}))
    doc = {"scenario": scenario, "info": info, "counters": counters, "summary": summary_doc(summary),
           "verdicts": verdicts(summary, max_lost)}
    doc.update(extra_doc or {})
    base.with_suffix(".json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return base


def summary_table(rows: list[tuple[str, dict, Summary]], max_lost: float) -> str:
    lines = ["Summary",
             f"  {'scenario':8s} {'switch':>6s} {'callbacks':>9s} {'lost blk':>8s} {'events':>6s} {'>20 ms':>6s} "
             f"{'int max':>7s} {'dur max':>7s} {'uf flag':>7s}  mandatory  end-point (before 2026-10-25)"]
    for scenario, info, s in rows:
        switch = info.get("switch_interval_ms")
        passed = verdicts(s, max_lost)["mandatory_lost_blocks"]
        lines.append(f"  {scenario:8s} {'?' if switch is None else f'{switch:g}':>6s} {s.callbacks:9d} "
                     f"{s.blocks.lost:8.1f} {len(s.events):6d} {s.intervals_over_ms.get(LONG_INTERVAL_MS, 0):6d} "
                     f"{s.interval_ms.max:7.1f} {s.duration_ms.max:7.1f} {s.underflows:7d}  "
                     f"{'PASS' if passed else 'FAIL':9s}  {s.blocks.lost_endpoint:8.1f}")
    return "\n".join(lines)
