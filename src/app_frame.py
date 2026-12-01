from __future__ import annotations

import cv2
from ultralytics import YOLO
from ultralytics.engine.results import Results

from pipeline import plot_with_roi, result_pipeline
from roi import read_shared

# pipeline_kwargs are passed to result_pipeline:
# mqtt_q, file_q, object_detected, roi, gate_closing, notify_q


def _to_jpeg_part(result: Results, pipeline_kwargs: dict) -> bytes | None:
    annotated_frame = result_pipeline(result, **pipeline_kwargs)
    if annotated_frame is None:
        annotated_frame = plot_with_roi(result, read_shared(pipeline_kwargs.get("roi")))

    success, annotated_img = cv2.imencode(".jpg", annotated_frame)
    if not success:
        return None

    return (
        b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
        + annotated_img.tobytes()
        + b"\r\n"
    )


def _check(result) -> Results:
    if not isinstance(result, Results):
        raise TypeError(
            "The model result type mismatch, predict parameters may be wrong"
        )
    return result


def generate_frame_from_camera(model: YOLO, **pipeline_kwargs):
    cap = cv2.VideoCapture(0)

    while cap.isOpened():
        success, frame = cap.read()
        if not success:
            continue

        for result in model.predict(frame, verbose=False):
            part = _to_jpeg_part(_check(result), pipeline_kwargs)
            if part is not None:
                yield part


def generate_frame_from_pi_camera(model: YOLO, picam2, **pipeline_kwargs):
    # TODO: i do this to avoid libcamera module not found on laptop testing
    from picamera2 import Picamera2

    if not isinstance(picam2, Picamera2):
        raise TypeError()

    while picam2.is_open:
        frame = picam2.capture_array()

        for result in model.predict(frame, verbose=False):
            part = _to_jpeg_part(_check(result), pipeline_kwargs)
            if part is not None:
                yield part


def generate_frame_from_video(model: YOLO, **pipeline_kwargs):
    for result in model.predict("video.mp4", vid_stride=30, stream=True, verbose=False):
        part = _to_jpeg_part(_check(result), pipeline_kwargs)
        if part is not None:
            yield part
