"""Region of interest (ROI): the part of the camera frame where the barricade is.

The ROI is a rectangle in fractions of the frame (0..1), so it does not depend on
the camera resolution:  (x1, y1, x2, y2), (0, 0) = top-left, (1, 1) = bottom-right.

The dashboard changes it by publishing to the "roi" mqtt topic:
    {"x1": 0.25, "y1": 0.4, "x2": 0.75, "y2": 1.0}
The last value is saved to <DATA_FOLDER>/roi.json so it survives restarts.
"""

from __future__ import annotations

import json
import os
from multiprocessing import Array
from multiprocessing.sharedctypes import SynchronizedArray
from pathlib import Path

import cv2
from numpy.typing import NDArray

from utils.config import env

ROI = tuple[float, float, float, float]

DEFAULT_ROI: ROI = (0.25, 0.4, 0.75, 1.0)
# An object counts as "in the ROI" when at least this much of its box is inside
MIN_OVERLAP = 0.3
ROI_COLOR = (0, 0, 255)  # BGR red

ROI_FILE = os.path.join(env["DATA_FOLDER"], "roi.json")


def parse_roi(data: dict) -> ROI | None:
    """{'x1':..,'y1':..,'x2':..,'y2':..} -> ROI, or None if invalid."""
    try:
        x1, y1, x2, y2 = (float(data[k]) for k in ("x1", "y1", "x2", "y2"))
    except (KeyError, TypeError, ValueError):
        return None

    x1, x2 = sorted((x1, x2))
    y1, y2 = sorted((y1, y2))
    if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
        return None
    return (x1, y1, x2, y2)


def roi_to_dict(roi: ROI) -> dict[str, float]:
    return dict(zip(("x1", "y1", "x2", "y2"), (round(v, 4) for v in roi)))


def load_roi() -> ROI:
    try:
        with open(ROI_FILE) as f:
            roi = parse_roi(json.load(f))
        if roi is not None:
            return roi
    except (OSError, json.JSONDecodeError):
        pass
    return DEFAULT_ROI


def save_roi(roi: ROI):
    Path(ROI_FILE).parent.mkdir(parents=True, exist_ok=True)
    with open(ROI_FILE, "w") as f:
        json.dump(roi_to_dict(roi), f)


# ------ Shared between processes (camera reads it, command process updates it)


def create_shared_roi() -> SynchronizedArray[float]:
    return Array("d", load_roi())


def read_shared(shared: SynchronizedArray[float] | None) -> ROI:
    if shared is None:
        return DEFAULT_ROI
    with shared.get_lock():
        x1, y1, x2, y2 = shared[:]
    return (x1, y1, x2, y2)


def write_shared(shared: SynchronizedArray[float], roi: ROI):
    with shared.get_lock():
        shared[:] = roi


# ------ Geometry / drawing


def box_in_roi(box_xyxyn: list[float], roi: ROI) -> bool:
    """box in fractions of the frame (x1, y1, x2, y2)"""
    bx1, by1, bx2, by2 = box_xyxyn
    rx1, ry1, rx2, ry2 = roi

    box_area = max(bx2 - bx1, 0) * max(by2 - by1, 0)
    if box_area == 0:
        return False
    inter_w = min(bx2, rx2) - max(bx1, rx1)
    inter_h = min(by2, ry2) - max(by1, ry1)
    if inter_w <= 0 or inter_h <= 0:
        return False
    return (inter_w * inter_h) / box_area >= MIN_OVERLAP


def draw_roi(img: NDArray, roi: ROI) -> NDArray:
    """Draw the ROI rectangle on the image (in place) and return it."""
    h, w = img.shape[:2]
    x1, y1, x2, y2 = roi
    cv2.rectangle(
        img, (int(x1 * w), int(y1 * h)), (int(x2 * w) - 1, int(y2 * h) - 1), ROI_COLOR, 3
    )
    return img
