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

Keys (UI thread): S starts the scenario, P holds it (a running stage is
aborted and repeated after P again).

Pure Python, no OpenCV: the tests drive the Runner with a fake clock.
"""

from __future__ import annotations

from typing import Callable, NamedTuple

SETTLE_S = 1.0
FIRST_PAUSE_S = 5.0


class Stage(NamedTuple):
    name: str           # unique within the scenario, e.g. "a1.2"
    kind: str           # what the analysis groups by: a0, a1, a2, aB, vib, steady, e1 ...
    duration_s: float
    text: str           # instruction, English and ASCII
    pause_s: float = 5.0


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
}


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


SCENARIO_KINDS = {
    "still": ("a0", "a1", "a2", "aB"),
    "vibrato": ("vib", "steady"),
}


def build(name: str, kinds: tuple[str, ...] | None = None, reps: int = 3,
          seconds: float | None = None) -> list[Stage]:
    if name == "still":
        return still_stages(kinds or SCENARIO_KINDS["still"], reps, seconds or 30.0)
    if name == "vibrato":
        return vibrato_stages(reps, seconds or 10.0)
    raise ValueError(f"unknown scenario {name!r}")


def total_s(stages: list[Stage]) -> float:
    return sum(s.duration_s + s.pause_s for s in stages)


class Status(NamedTuple):
    phase: str              # "wait" (before S), "pause", "stage", "hold", "done"
    index: int              # current / next stage index
    stage: Stage | None
    remaining_s: float      # of the pause or the stage
    done: int               # stages completed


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
            else:
                self._emit(self.t_phase_end, "stage_end", stage.name)
                self.completed.append(stage.name)
                self.index += 1
                if self.index >= len(self.stages):
                    self.phase = "done"
                else:
                    self._pause(self.t_phase_end, self.stages[self.index].pause_s)
        stage = self.stages[self.index] if self.index < len(self.stages) else None
        remaining = max(0.0, self.t_phase_end - t) if self.phase in ("pause", "stage") else 0.0
        return Status(self.phase, self.index, stage, remaining, len(self.completed))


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
