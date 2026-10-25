"""Hand landmarks -> control features (Phase 2): palm centre, single points, hand size.

Pure NumPy, no MediaPipe or OpenCV: the tests feed synthetic landmark arrays.

Inputs are MediaPipe's normalized image landmarks, shape (..., 21, 3):
x divided by the image width, y by the image height (two different scales),
z relative depth. Distances are therefore computed in pixels, after
to_px() multiplies x by the width and y by the height.

The image the landmarks come from is the mirrored (selfie) view: the camera
frame is flipped horizontally before inference (docs/plan-faz2.md). In that
view the user's right hand appears in the right half. The labels here are
the user's hands: mediapipe 1.1.0 names a mirrored right hand "Left", and
theremin.tracking swaps it back (MIRRORED_LABELS_SWAPPED, session O1).

Features (docs/arge.md, section 5):
  palm centre   mean of the wrist (0) and the four finger MCP joints
                (5, 9, 13, 17). One reference point that does not jump when
                the fingers move.
  single points the middle finger MCP (9) is the main comparison point; the
                wrist (0) and the index finger tip (8, pitch feature C) are
                reported as well.
  hand size     wrist (0) to middle finger MCP (9) distance in pixels,
                a proxy for the distance to the camera (pitch feature B).

Hand roles by screen half (docs/arge.md, section 5): palm centre right of
the image centre -> PITCH, left -> VOLUME. When both hands are in the same
half, the one further right is PITCH and the frame is marked as a conflict.

Control signal in pixels and cents. The pitch control value is linear in x,
u_p = (x - x0) / region_px, and Phase 1's PitchMap is exponential in u_p,
so a pitch jitter in cents is exactly sigma_px * 1200 * octaves / region_px.
The control region is a fraction of the image width, so 640x480 and
1280x720 are compared in the same units. Phase 2 reports two regions
(owner, 2026-10-25): 0.625 of the width (400 px at 640, the docs/arge.md
assumption, 9 cent/px) and 0.5 (320 px, the most a hand restricted to the
right half can use, 11.25 cent/px). The choice is a Phase 3 decision.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from theremin.mapping import PitchMap, VolumeMap

WRIST = 0
INDEX_TIP = 8
MIDDLE_MCP = 9
PALM_IDS = (0, 5, 9, 13, 17)
SINGLE_POINTS = (MIDDLE_MCP, WRIST, INDEX_TIP)
N_LANDMARKS = 21

# Pairs of landmark indices joined in the overlay (MediaPipe's hand topology).
HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
)

# Control regions as fractions of the image width (see the module docstring).
REGION_FRACTIONS = (0.625, 0.5)

ROLE_NONE = 0
ROLE_PITCH = 1
ROLE_VOLUME = 2
ROLE_NAMES = {ROLE_NONE: "-", ROLE_PITCH: "PITCH", ROLE_VOLUME: "VOLUME"}

# Handedness (the user's hand) as a small integer for the record (-1 = no hand).
LABEL_LEFT = 0
LABEL_RIGHT = 1
LABEL_NONE = -1
LABEL_NAMES = {LABEL_LEFT: "Left", LABEL_RIGHT: "Right", LABEL_NONE: "-"}


def label_code(name: str) -> int:
    return {"Left": LABEL_LEFT, "Right": LABEL_RIGHT}.get(name, LABEL_NONE)


def to_px(landmarks: np.ndarray, width: int, height: int) -> np.ndarray:
    """Normalized (..., 21, >=2) -> pixel (..., 21, 2) coordinates."""
    lm = np.asarray(landmarks, dtype=np.float64)
    return lm[..., :2] * np.array([width, height], dtype=np.float64)


def palm_center(px: np.ndarray) -> np.ndarray:
    """(..., 21, 2) pixels -> (..., 2): mean of the wrist and the four MCP joints."""
    return np.asarray(px)[..., PALM_IDS, :].mean(axis=-2)


def point(px: np.ndarray, index: int) -> np.ndarray:
    return np.asarray(px)[..., index, :]


def hand_size(px: np.ndarray) -> np.ndarray:
    """(..., 21, 2) pixels -> (...): wrist to middle finger MCP distance."""
    px = np.asarray(px)
    return np.linalg.norm(px[..., MIDDLE_MCP, :] - px[..., WRIST, :], axis=-1)


def assign_roles(center_x: np.ndarray, width: int) -> tuple[np.ndarray, bool]:
    """Roles by screen half for up to two detected hands.

    center_x: palm centre x in pixels of each detected hand (length 0, 1 or 2).
    Returns (roles, conflict): roles[i] is ROLE_PITCH or ROLE_VOLUME for hand
    i; conflict is True when two hands are in the same half (the one further
    right is PITCH then).
    """
    x = np.asarray(center_x, dtype=np.float64)
    half = width / 2.0
    roles = np.full(x.shape[0], ROLE_NONE, dtype=np.int8)
    if x.shape[0] == 1:
        roles[0] = ROLE_PITCH if x[0] >= half else ROLE_VOLUME
        return roles, False
    if x.shape[0] == 2:
        right = int(np.argmax(x))
        roles[right] = ROLE_PITCH
        roles[1 - right] = ROLE_VOLUME
        conflict = (x[0] >= half) == (x[1] >= half)
        return roles, bool(conflict)
    if x.shape[0] > 2:
        raise ValueError("at most two hands")
    return roles, False


def cents_per_px(region_px: float, octaves: float = PitchMap().octaves) -> float:
    """Slope of the pitch mapping: 1200 * octaves cents over region_px pixels."""
    if not region_px > 0:
        raise ValueError("region_px must be positive")
    return 1200.0 * octaves / region_px


class PitchRegion(NamedTuple):
    """Pitch control region: right-aligned in the image, `fraction` of its width.

    Right-aligned is a display convention for the live note readout only; the
    jitter in cents depends on the width alone (cents_per_px).
    """

    fraction: float
    width: int

    @property
    def px(self) -> float:
        return self.fraction * self.width

    @property
    def x0(self) -> float:
        return self.width - self.px

    def u(self, x: float) -> float:
        return (x - self.x0) / self.px

    def cents_per_px(self, pitch_map: PitchMap = PitchMap()) -> float:
        return cents_per_px(self.px, pitch_map.octaves)


class VolumeRegion(NamedTuple):
    """Volume control region: bottom-aligned, `fraction` of the image height.

    u_v = (height - y) / (fraction * height): hand at the bottom = silent,
    as with the mouse in Phase 1. Secondary in Phase 2 (dB jitter only).
    """

    fraction: float
    height: int

    @property
    def px(self) -> float:
        return self.fraction * self.height

    def u(self, y: float) -> float:
        return (self.height - y) / self.px

    def db_per_px(self, volume_map: VolumeMap = VolumeMap()) -> float:
        """dB per pixel above the dead zone (Phase 1 VolumeMap, -52 ... -12 dBFS)."""
        return volume_map.db_per_u() / self.px


class HandFeatures(NamedTuple):
    """Features of one detected hand in pixels of the mirrored image."""

    center: tuple[float, float]
    points: dict[int, tuple[float, float]]
    size: float
    role: int
    label: int
    score: float


def frame_features(landmarks: np.ndarray, labels, scores, width: int, height: int
                   ) -> tuple[list[HandFeatures], bool]:
    """Features of every hand in one result.

    landmarks: (n, 21, 3) normalized, n = 0, 1 or 2; labels: n label codes;
    scores: n handedness scores. Returns ([HandFeatures], conflict).
    """
    lm = np.asarray(landmarks, dtype=np.float64).reshape(-1, N_LANDMARKS, 3)
    px = to_px(lm, width, height)
    centers = palm_center(px)
    sizes = hand_size(px)
    roles, conflict = assign_roles(centers[:, 0], width)
    hands = [
        HandFeatures(
            center=(float(centers[i, 0]), float(centers[i, 1])),
            points={k: (float(px[i, k, 0]), float(px[i, k, 1])) for k in SINGLE_POINTS},
            size=float(sizes[i]),
            role=int(roles[i]),
            label=int(labels[i]),
            score=float(scores[i]),
        )
        for i in range(lm.shape[0])
    ]
    return hands, conflict
