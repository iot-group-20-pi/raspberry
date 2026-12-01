"""Describe what is blocking the barricade with Gemini and send it to the dashboard.

The camera pipeline puts a request in the queue when an object is inside the ROI
while the gate is closing (train cycle). This process asks Gemini to describe
the image and publishes the result to the "notification" mqtt topic:

    {
        "device": "raspberry",
        "timestamp": 1796154434364106800,      # ns, when the frame was captured
        "type": "roi_object",
        "objects": {"person": 1, "dog": 1},    # YOLO objects inside the ROI
        "description": "A person is walking a dog across the tracks ...",
        "gemini_ok": true,                     # false -> description is a fallback
        "roi": {"x1": 0.25, "y1": 0.4, "x2": 0.75, "y2": 1.0},
        "image": "<base64 jpeg>",              # annotated frame for the dashboard
        "image_type": "image/jpeg"
    }

Test Gemini on a picture (no camera needed):
    uv run src/notify.py some_image.jpg
"""

from __future__ import annotations

import base64
import json
import time
from multiprocessing import Queue

from mqtt_publish import MQTT_PUB_DATA
from roi import ROI, roi_to_dict
from utils.config import env

# (timestamp ns, {object name: count}, roi, jpeg for gemini, jpeg for the dashboard)
NOTIFY_DATA = tuple[int, dict[str, int], ROI, bytes, bytes]

GEMINI_MODEL = "gemini-flash-latest"
GEMINI_TIMEOUT_MS = 20_000

PROMPT = """\
You are watching the camera of a railway level crossing. A train is coming and \
the barricade is closing. The red rectangle marks the barricade area. \
An object detector found these inside it: {objects}.

In one or two short sentences, describe what is inside the red rectangle and \
why it may be dangerous (for example a person, vehicle or animal on the \
crossing). Write plain text only, no markdown."""


def format_objects(objects: dict[str, int]) -> str:
    return ", ".join(f"{count} {name}" for name, count in objects.items())


def create_gemini_client():
    api_key = env["GEMINI_API_KEY"]
    if not api_key:
        print("GEMINI_API_KEY is not set, notifications will use a fallback text")
        return None

    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=api_key, http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS)
    )


def describe(client, jpeg: bytes, objects: dict[str, int]) -> str:
    from google.genai import types

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[
            types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"),
            PROMPT.format(objects=format_objects(objects)),
        ],
    )
    text = (response.text or "").strip()
    if not text:
        raise ValueError("Gemini returned an empty description")
    return text


def notify_process(in_q: Queue[NOTIFY_DATA], mqtt_out_q: Queue[MQTT_PUB_DATA]):
    client = create_gemini_client()

    while True:
        timestamp, objects, roi, gemini_jpeg, dashboard_jpeg = in_q.get()

        gemini_ok = False
        description = f"Object in the barricade area: {format_objects(objects)}"
        if client is not None:
            started = time.monotonic()
            try:
                description = describe(client, gemini_jpeg, objects)
                gemini_ok = True
            except Exception as e:  # network, quota, safety block ...
                print("Gemini failed:", e)
            print(f"gemini took {time.monotonic() - started:.1f}s: {description}")

        payload = {
            "device": env["DEVICE_NAME"],
            "timestamp": timestamp,
            "type": "roi_object",
            "objects": objects,
            "description": description,
            "gemini_ok": gemini_ok,
            "roi": roi_to_dict(roi),
            "image": base64.b64encode(dashboard_jpeg).decode("ascii"),
            "image_type": "image/jpeg",
        }
        mqtt_out_q.put(("notification", json.dumps(payload)))


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        sys.exit("usage: uv run src/notify.py <image.jpg>")

    with open(sys.argv[1], "rb") as f:
        image = f.read()

    gemini = create_gemini_client()
    if gemini is None:
        sys.exit(1)
    print(describe(gemini, image, {"object": 1}))
