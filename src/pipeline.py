from __future__ import annotations

import json
from datetime import UTC, datetime
from multiprocessing import Queue
from multiprocessing.sharedctypes import Synchronized

import torch
from numpy.typing import NDArray
from ultralytics.engine.results import Results

from file import FILE_DATA
from mqtt_publish import MQTT_PUB_DATA
from utils.config import env


def result_pipeline(
    result: Results,
    mqtt_q: Queue[MQTT_PUB_DATA] | None = None,
    file_q: Queue[FILE_DATA] | None = None,
    object_detected: Synchronized[int] | None = None,
    current_time: datetime | None = None,
) -> NDArray | None:
    if current_time is None:
        current_time = datetime.now(tz=UTC)

    # OPTIM: remove after everything works
    if result.boxes is None or not isinstance(result.boxes.cls, torch.Tensor):
        raise TypeError(
            "The model result type mismatch, predict parameters may be wrong"
        )

    # TODO: Create a detection criteria
    # object_detected = 1 means something is in the way of the barricade
    is_detected = len(result.boxes.cls) > 0

    if object_detected is not None:
        object_detected.value = 1 if is_detected else 0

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

    annotated_frame = result.plot()
    # ------ Save result files
    if file_q is not None:
        file_q.put(
            (
                current_time.isoformat(timespec="milliseconds"),
                annotated_frame,
            )
        )

    return annotated_frame
