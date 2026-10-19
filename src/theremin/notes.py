"""Note names and positions for the pitch display (12-TET, A4 = 440 Hz).

ASCII names only ("C#4"): cv2.putText cannot draw anything else.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from theremin.mapping import PitchMap

A4_HZ = 440.0
A4_MIDI = 69
NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def midi_of_log2f(log2f: float) -> float:
    """Fractional MIDI note number of a pitch given as log2 of Hz."""
    return A4_MIDI + 12.0 * (log2f - math.log2(A4_HZ))


def log2f_of_midi(midi: float) -> float:
    return math.log2(A4_HZ) + (midi - A4_MIDI) / 12.0


def name(midi: int) -> str:
    """'G3' for 55, 'C#4' for 61 (MIDI octave numbering: C4 = 60)."""
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"


def nearest(log2f: float) -> tuple[str, float]:
    """Nearest note name and the offset from it in cents (-50 .. +50)."""
    m = midi_of_log2f(log2f)
    k = int(round(m))
    return name(k), 100.0 * (m - k)


@dataclass(frozen=True)
class NoteLine:
    u: float            # position on the pitch axis, u_p in [0, 1]
    midi: int
    label: str
    natural: bool       # no sharp
    is_c: bool


def note_lines(pitch_map: PitchMap) -> list[NoteLine]:
    """One line per semitone inside the pitch range (G3..G6 by default: 37 lines)."""
    lo = math.log2(pitch_map.f_min)
    first = math.ceil(midi_of_log2f(lo) - 1e-9)
    last = math.floor(midi_of_log2f(lo + pitch_map.octaves) + 1e-9)
    lines = []
    for m in range(first, last + 1):
        u = (log2f_of_midi(m) - lo) / pitch_map.octaves
        label = name(m)
        lines.append(NoteLine(min(max(u, 0.0), 1.0), m, label, "#" not in label, m % 12 == 0))
    return lines
