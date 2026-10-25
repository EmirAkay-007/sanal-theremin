"""Guided measurement scenarios (Phase 2 B): stages, countdown, stage times in the record.

A scenario is a list of stages (docs/plan-faz2.md, section 8). Each stage
has a get-ready pause before it, a duration and an instruction shown on
screen (English, ASCII: cv2.putText). The Runner is a small state machine
driven by the UI thread's clock; it never sleeps.

Stage times are the planned ones (pause end, pause end + duration), not
the moment the UI noticed them: if the UI thread stalls (a window being
dragged), the stage boundaries in the record stay exact. Events go to a
callback as (t, kind, text) with kind "stage_start", "stage_end" or
"stage_abort" and text = the stage name; stage_intervals() turns them back
into (name, kind, t0, t1) for the analysis. The first SETTLE_S of every
stage is left out there (the hand settles after the instruction).

Some stages give cues on screen at fixed times (e3 CROSS, e4 OUT / IN):
Stage.cues cycles every Stage.cue_s from the stage start; each cue is an
event "cue" with text "<stage>:<cue>" at its planned time, and
Status.cue is the cue shown for CUE_SHOW_S after it.

Keys (UI thread): S starts the scenario, P holds it (a running stage is
aborted and repeated after P again).

Pure Python, no OpenCV: the tests drive the Runner with a fake clock.
"""

from __future__ import annotations

from typing import Callable, NamedTuple

SETTLE_S = 1.0
FIRST_PAUSE_S = 5.0
CUE_SHOW_S = 1.5


class Stage(NamedTuple):
    name: str           # unique within the scenario, e.g. "a1.2"
    kind: str           # what the analysis groups by: a0, a1, a2, aB, vib, steady, e1 ...
    duration_s: float
    text: str           # instruction, English and ASCII
    pause_s: float = 5.0
    cues: tuple = ()        # shown in turn every cue_s seconds (e3, e4)
    cue_s: float = 0.0


# Two hands in view in every a / b stage, as in playing: the right hand
# (or the reference, a0) does the task in the right half, the left hand
# rests in the left half. With both hands tracked MediaPipe skips the palm
# detector (O1: inference by hand count), as it will when playing in
# Phase 3, and a0 and the real-hand stages run the graph the same way.
LEFT_REST = "LEFT hand rests in the left half."

_TEXT = {
    "a0": ("Reference hand fixed in the RIGHT half. Do not touch the table. "
           "LEFT hand in the left half, not on the table."),
    "a1": f"RIGHT hand: elbow on the table, palm to the camera. Hold still. {LEFT_REST}",
    "a2": f"RIGHT hand: playing position, elbow in the air. Hold still. {LEFT_REST}",
    "aB": f"RIGHT hand: move slowly towards the camera and back, twice. {LEFT_REST}",
    "vib": f"RIGHT hand: vibrato, a small fast side-to-side shake. {LEFT_REST}",
    "steady": f"RIGHT hand: hold still at the same place. {LEFT_REST}",
    "e1": "Play: both hands move as when playing. RIGHT hand in the right half, LEFT in the left.",
    "e2": "Both hands side by side close to the middle line, palms to the camera, small movements.",
    "e3": ("At CROSS: move the RIGHT hand into the left half and the LEFT hand into the right half, "
           "hold 2 s, then back."),
    "e4": "RIGHT hand: at OUT take it out of view (down), at IN bring it back to playing position.",
    "e5": "RIGHT hand: fast sweeps from side to side across the right half. LEFT hand still.",
}

# Scenario e (docs/plan-faz2.md, section 8 e): (kind, seconds, cues, cue every s).
LOSS_STAGES = (
    ("e1", 60.0, (), 0.0),
    ("e2", 30.0, (), 0.0),
    ("e3", 40.0, ("CROSS",), 7.0),          # 5 cues at 7 ... 35 s
    ("e4", 40.0, ("OUT", "IN"), 3.8),       # 5 x OUT / IN, the last IN at 38 s
    ("e5", 30.0, (), 0.0),
)


def still_stages(kinds=("a0", "a1", "a2", "aB"), reps: int = 3, seconds: float = 30.0) -> list[Stage]:
    """Scenario a: a0, a1, a2 (reps x seconds each) and aB (10 s)."""
    out = []
    for kind in kinds:
        if kind == "aB":
            out.append(Stage("aB", "aB", 10.0, _TEXT["aB"], 8.0))
            continue
        for r in range(1, reps + 1):
            # a0 repeats back to back (nothing moves); real hands rest 10 s;
            # the first real-hand stage after a0 leaves 15 s to take the reference away.
            if r == 1:
                pause = 15.0 if out and out[-1].kind == "a0" else 5.0
            else:
                pause = 5.0 if kind == "a0" else 10.0
            out.append(Stage(f"{kind}.{r}", kind, seconds, _TEXT[kind], pause))
    return out


def vibrato_stages(rounds: int = 3, seconds: float = 10.0) -> list[Stage]:
    """Scenario b: rounds x (vibrato + steady)."""
    out = []
    for r in range(1, rounds + 1):
        out.append(Stage(f"b{r}.vib", "vib", seconds, _TEXT["vib"], 5.0 if r == 1 else 8.0))
        out.append(Stage(f"b{r}.steady", "steady", seconds, _TEXT["steady"], 3.0))
    return out


def compare_stages(kinds=("a1", "a2", "aB", "b"), reps: int = 3, seconds: float | None = None) -> list[Stage]:
    """Scenarios c / d (one camera setting per run): a0 once if asked, a1 and a2 reps times,
    aB, one round of b.

    The rules of c and d rest on a1 (O2: spread over repeats 12 % for a1,
    45 % for a2; docs/plan-faz2.md, section 8 c); a2 is reported as the
    playing posture, aB gives the detection over the reach.
    """
    out = []
    for kind in kinds:
        if kind == "a0":
            out += still_stages(("a0",), 1, seconds or 30.0)
        elif kind in ("a1", "a2"):
            out += still_stages((kind,), reps, seconds or 30.0)
        elif kind == "aB":
            out += still_stages(("aB",))
        elif kind == "b":
            out += vibrato_stages(1, seconds or 10.0)
    # The real hand after the reference: 15 s to take it away.
    for i in range(1, len(out)):
        if out[i - 1].kind == "a0" and out[i].kind != "a0":
            out[i] = out[i]._replace(pause_s=15.0)
    return out


def loss_stages(kinds=tuple(k for k, *_ in LOSS_STAGES), seconds: float | None = None) -> list[Stage]:
    """Scenario e: e1 ... e5, each once."""
    out = []
    for kind, dur, cues, every in LOSS_STAGES:
        if kind in kinds:
            d = seconds or dur
            out.append(Stage(kind, kind, d, _TEXT[kind], 8.0 if out else 5.0, cues,
                             every * d / dur if cues else 0.0))
    return out


SCENARIO_KINDS = {
    "still": ("a0", "a1", "a2", "aB"),
    "vibrato": ("vib", "steady"),
    "compare": ("a0", "a1", "a2", "aB", "b"),
    "loss": tuple(k for k, *_ in LOSS_STAGES),
}
# Kinds run when --stages is not given (compare: a0 only with a reference).
DEFAULT_KINDS = dict(SCENARIO_KINDS, compare=("a1", "a2", "aB", "b"))
# Scenarios whose stage kinds can be chosen (--stages).
SELECTABLE = ("still", "compare", "loss")


def build(name: str, kinds: tuple[str, ...] | None = None, reps: int = 3,
          seconds: float | None = None) -> list[Stage]:
    if name == "still":
        return still_stages(kinds or SCENARIO_KINDS["still"], reps, seconds or 30.0)
    if name == "vibrato":
        return vibrato_stages(reps, seconds or 10.0)
    if name == "compare":
        return compare_stages(kinds or DEFAULT_KINDS["compare"], reps, seconds)
    if name == "loss":
        return loss_stages(kinds or SCENARIO_KINDS["loss"], seconds)
    raise ValueError(f"unknown scenario {name!r}")


def cue_times(stage: Stage, t0: float) -> list[tuple[float, str]]:
    """Planned cues of a stage started at t0: [(t, cue)], strictly inside the stage."""
    if not stage.cues or stage.cue_s <= 0:
        return []
    out = []
    k = 1
    while k * stage.cue_s < stage.duration_s - 1e-9:
        out.append((t0 + k * stage.cue_s, stage.cues[(k - 1) % len(stage.cues)]))
        k += 1
    return out


def total_s(stages: list[Stage]) -> float:
    return sum(s.duration_s + s.pause_s for s in stages)


class Status(NamedTuple):
    phase: str              # "wait" (before S), "pause", "stage", "hold", "done"
    index: int              # current / next stage index
    stage: Stage | None
    remaining_s: float      # of the pause or the stage
    done: int               # stages completed
    cue: str = ""           # cue on screen now ("" = none)


class Runner:
    def __init__(self, stages: list[Stage], on_event: Callable[[float, str, str], None] | None = None
                 ) -> None:
        if not stages:
            raise ValueError("a scenario needs at least one stage")
        self.stages = list(stages)
        self.on_event = on_event
        self.phase = "wait"
        self.index = 0
        self.t_phase_end = 0.0
        self.completed: list[str] = []
        self.aborted: list[str] = []
        self._cues: list[tuple[float, str]] = []
        self._cue_shown = ("", -1.0)

    def _emit(self, t: float, kind: str, name: str) -> None:
        if self.on_event is not None:
            self.on_event(t, kind, name)

    def start(self, t: float) -> None:
        if self.phase == "wait":
            self._pause(t, max(self.stages[0].pause_s, FIRST_PAUSE_S))

    def _pause(self, t: float, seconds: float) -> None:
        self.phase = "pause"
        self.t_phase_end = t + seconds

    def toggle_hold(self, t: float) -> None:
        if self.phase in ("pause", "stage"):
            if self.phase == "stage":
                name = self.stages[self.index].name
                self.aborted.append(name)
                self._emit(t, "stage_abort", name)
                self._cues = []
            self.phase = "hold"
        elif self.phase == "hold":
            self._pause(t, self.stages[self.index].pause_s)

    def update(self, t: float) -> Status:
        # Loop: a long UI stall may pass several boundaries at once.
        while self.phase in ("pause", "stage") and t >= self.t_phase_end:
            stage = self.stages[self.index]
            if self.phase == "pause":
                self.phase = "stage"
                start = self.t_phase_end
                self.t_phase_end = start + stage.duration_s
                self._emit(start, "stage_start", stage.name)
                self._cues = cue_times(stage, start)
                continue
            self._fire_cues(stage, self.t_phase_end)
            self._emit(self.t_phase_end, "stage_end", stage.name)
            self.completed.append(stage.name)
            self.index += 1
            if self.index >= len(self.stages):
                self.phase = "done"
            else:
                self._pause(self.t_phase_end, self.stages[self.index].pause_s)
        stage = self.stages[self.index] if self.index < len(self.stages) else None
        if self.phase == "stage":
            self._fire_cues(stage, t)
        remaining = max(0.0, self.t_phase_end - t) if self.phase in ("pause", "stage") else 0.0
        text, at = self._cue_shown
        cue = text if self.phase == "stage" and at <= t < at + CUE_SHOW_S else ""
        return Status(self.phase, self.index, stage, remaining, len(self.completed), cue)

    def _fire_cues(self, stage: Stage, t: float) -> None:
        while self._cues and self._cues[0][0] <= t:
            at, cue = self._cues.pop(0)
            self._emit(at, "cue", f"{stage.name}:{cue}")
            self._cue_shown = (cue, at)


def stage_intervals(events: list[dict], stages: list[Stage] | None = None
                    ) -> list[tuple[str, str, float, float]]:
    """Completed stages from the record's events: [(name, kind, t_start, t_end)].

    An aborted attempt is dropped; the repeat that follows counts. kind comes
    from `stages` (by name) or from the name before the first dot.
    """
    kinds = {s.name: s.kind for s in stages or []}
    open_at: dict[str, float] = {}
    out = []
    for e in sorted(events, key=lambda e: e["t"]):
        name = e.get("text", "")
        if e["kind"] == "stage_start":
            open_at[name] = e["t"]
        elif e["kind"] == "stage_abort":
            open_at.pop(name, None)
        elif e["kind"] == "stage_end" and name in open_at:
            kind = kinds.get(name) or _kind_from_name(name)
            out.append((name, kind, open_at.pop(name), e["t"]))
    return out


def _kind_from_name(name: str) -> str:
    if name.startswith("b") and "." in name:
        return name.split(".", 1)[1]
    return name.split(".", 1)[0]


def wrap(text: str, width: int) -> list[str]:
    """Greedy word wrap for the panel (putText has no wrapping)."""
    lines, cur = [], ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > width:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}" if cur else word
    if cur:
        lines.append(cur)
    return lines
