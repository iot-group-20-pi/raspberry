from __future__ import annotations

import json
import time
from collections import Counter
from datetime import UTC, datetime
from multiprocessing import Queue
from multiprocessing.sharedctypes import Synchronized, SynchronizedArray
from queue import Full

import cv2
import torch
from numpy.typing import NDArray
from ultralytics.engine.results import Results

from file import FILE_DATA
from mqtt_publish import MQTT_PUB_DATA
from notify import NOTIFY_DATA
from roi import ROI, box_in_roi, draw_roi, read_shared
from utils.config import env

# Minimum seconds between two Gemini notifications
NOTIFY_COOLDOWN_SEC = 15
DASHBOARD_IMAGE_WIDTH = 640

_last_notify = 0.0
_last_state: tuple | None = None


def _log(*args):
    print("[notify]", *args, flush=True)


def _log_state_change(objects_in_roi: list[str], closing: bool | None, enabled: bool):
    """Log only when something changes, not every frame."""
    global _last_state
    state = (tuple(sorted(set(objects_in_roi))), closing, enabled)
    if state == _last_state:
        return
    _last_state = state
    _log(
        f"camera: objects in ROI={list(state[0]) or 'none'}, "
        f"gate_closing={closing}, notify enabled={enabled}"
    )


def plot_with_roi(result: Results, roi: ROI) -> NDArray:
    """YOLO boxes + the ROI rectangle"""
    return draw_roi(result.plot(), roi)


def _encode_jpeg(img: NDArray, quality: int) -> bytes | None:
    success, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes() if success else None


def _request_notification(
    result: Results,
    roi: ROI,
    objects_in_roi: list[str],
    notify_q: Queue[NOTIFY_DATA],
    current_time: datetime,
):
    """Send a frame to the Gemini notifier (at most once per NOTIFY_COOLDOWN_SEC)."""
    global _last_notify

    now = time.monotonic()
    if now - _last_notify < NOTIFY_COOLDOWN_SEC:
        return  # sent one recently

    # Gemini gets the clean frame with only the ROI drawn on it
    gemini_jpeg = _encode_jpeg(draw_roi(result.orig_img.copy(), roi), 85)

    # The dashboard gets a smaller annotated frame
    dashboard_img = plot_with_roi(result, roi)
    h, w = dashboard_img.shape[:2]
    if w > DASHBOARD_IMAGE_WIDTH:
        dashboard_img = cv2.resize(
            dashboard_img, (DASHBOARD_IMAGE_WIDTH, h * DASHBOARD_IMAGE_WIDTH // w)
        )
    dashboard_jpeg = _encode_jpeg(dashboard_img, 70)

    if gemini_jpeg is None or dashboard_jpeg is None:
        _log("could not encode the frame as JPEG, skipped")
        return

    try:
        notify_q.put_nowait(
            (
                int(current_time.timestamp() * 1e9),
                dict(Counter(objects_in_roi)),
                roi,
                gemini_jpeg,
                dashboard_jpeg,
            )
        )
        _last_notify = now
        _log(f"camera: frame sent to notifier, objects in ROI: {objects_in_roi}")
    except Full:
        _log("camera: notifier still busy with the previous frame, skipped")
        _last_notify = now  # wait a cooldown instead of retrying every frame


def result_pipeline(
    result: Results,
    mqtt_q: Queue[MQTT_PUB_DATA] | None = None,
    file_q: Queue[FILE_DATA] | None = None,
    object_detected: Synchronized[int] | None = None,
    current_time: datetime | None = None,
    roi: SynchronizedArray[float] | None = None,
    gate_closing: Synchronized[int] | None = None,
    notify_q: Queue[NOTIFY_DATA] | None = None,
) -> NDArray | None:
    if current_time is None:
        current_time = datetime.now(tz=UTC)

    # OPTIM: remove after everything works
    if result.boxes is None or not isinstance(result.boxes.cls, torch.Tensor):
        raise TypeError(
            "The model result type mismatch, predict parameters may be wrong"
        )

    roi_box = read_shared(roi)

    # Objects inside the ROI (the barricade area)
    objects_in_roi = [
        result.names[int(cls)]
        for cls, box in zip(result.boxes.cls.tolist(), result.boxes.xyxyn.tolist())
        if box_in_roi(box, roi_box)
    ]

    # object_detected = 1 means something is in the way of the barricade
    if object_detected is not None:
        object_detected.value = 1 if objects_in_roi else 0

    _log_state_change(
        objects_in_roi,
        None if gate_closing is None else gate_closing.value == 1,
        notify_q is not None,
    )

    # Something in the barricade area while the gate is closing -> notify dashboard
    if (
        objects_in_roi
        and notify_q is not None
        and gate_closing is not None
        and gate_closing.value == 1
    ):
        _request_notification(result, roi_box, objects_in_roi, notify_q, current_time)

    # TODO: Create a detection criteria
    is_detected = len(result.boxes.cls) > 0
    if not is_detected:
        return

    # ------ Send alerts
    if mqtt_q is not None:
        cls, count = result.boxes.cls.unique(return_counts=True)
        payload = {
            "device": env["DEVICE_NAME"],
            "timestamp": int(current_time.timestamp() * 1e9),
            "object": {
                result.names[cls[i].item()]: count[i].item() for i in range(len(cls))
            },
        }

        mqtt_q.put(("detection", json.dumps(payload)))

    annotated_frame = plot_with_roi(result, roi_box)
    # ------ Save result files
    if file_q is not None:
        file_q.put(
            (
                current_time.isoformat(timespec="milliseconds"),
                annotated_frame,
            )
        )

    return annotated_frame
