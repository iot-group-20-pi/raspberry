from __future__ import annotations

from multiprocessing import Process, Queue, Value
from multiprocessing.sharedctypes import Synchronized
from typing import Literal

from flask import Flask, Response, render_template

from command import command_process
from file import FILE_DATA, file_thread
from mqtt_publish import MQTT_PUB_DATA, publisher_thread
from mqtt_subscribe import MQTT_SUB_DATA, subscriber_thread
from notify import NOTIFY_DATA, notify_process
from roi import create_shared_roi


def app_thread(
    model_path: str,
    frame: Literal["camera", "pi-camera", "video"] = "video",
    **pipeline_kwargs,
):
    """pipeline_kwargs: mqtt_q, file_q, object_detected, roi, gate_closing, notify_q"""
    app = Flask(__name__)

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/video_feed")
    def video_feed():
        model = get_model(model_path)

        if frame == "camera":
            from app_frame import generate_frame_from_camera

            generator = generate_frame_from_camera(model, **pipeline_kwargs)
        elif frame == "pi-camera":
            from app_frame import generate_frame_from_pi_camera

            generator = generate_frame_from_pi_camera(
                model, app.config["picam2"], **pipeline_kwargs
            )
        else:
            from app_frame import generate_frame_from_video

            generator = generate_frame_from_video(model, **pipeline_kwargs)

        return Response(generator, mimetype="multipart/x-mixed-replace; boundary=frame")

    if frame == "pi-camera":
        from utils.camera import start_pi_camera

        app.config["picam2"] = start_pi_camera()
    app.run(host="0.0.0.0", port=5000)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("model_path", help="Path to the YOLO model")
    parser.add_argument(
        "frame",
        choices=["camera", "pi-camera", "video"],
        help="Frame to generate from (camera or video)",
    )
    parser.add_argument("--mqtt", default=False, action=argparse.BooleanOptionalAction)
    parser.add_argument("--file", default=False, action=argparse.BooleanOptionalAction)
    parser.add_argument(
        "--upload", default=False, action=argparse.BooleanOptionalAction
    )
    parser.add_argument(
        "--command", default=False, action=argparse.BooleanOptionalAction
    )
    parser.add_argument("--i2c", default=False, action=argparse.BooleanOptionalAction)
    parser.add_argument(
        "--notify", default=False, action=argparse.BooleanOptionalAction
    )
    parser.add_argument(
        "--verbose", default=False, action=argparse.BooleanOptionalAction
    )

    args = parser.parse_args()

    model_path = str(args.model_path)
    frame = str(args.frame)
    mqtt = bool(args.mqtt)
    file = bool(args.file)
    upload = bool(args.upload)
    command = bool(args.command)
    i2c = bool(args.i2c)
    notify = bool(args.notify)
    verbose = bool(args.verbose)

    from utils.model import get_model

    mqtt_pub_q: Queue[MQTT_PUB_DATA] | None = None
    mqtt_sub_q: Queue[MQTT_SUB_DATA] | None = None
    file_q: Queue[FILE_DATA] | None = None
    notify_q: Queue[NOTIFY_DATA] | None = None
    object_detected: Synchronized[int] = Value("i", 0)
    gate_closing: Synchronized[int] = Value("i", 0)
    roi = create_shared_roi()

    if mqtt:
        mqtt_pub_q = Queue()
        mqtt_pub_p = Process(target=publisher_thread, args=(mqtt_pub_q, verbose))
        mqtt_pub_p.start()

        mqtt_sub_q = Queue()
        mqtt_sub_p = Process(target=subscriber_thread, args=(mqtt_sub_q, verbose))
        mqtt_sub_p.start()

    if mqtt and command:
        command_p = Process(
            target=command_process,
            args=(mqtt_sub_q, object_detected, mqtt_pub_q, gate_closing, roi),
        )
        command_p.start()

    if mqtt and notify:
        notify_q = Queue(maxsize=1)  # one Gemini request at a time
        notify_p = Process(target=notify_process, args=(notify_q, mqtt_pub_q))
        notify_p.start()

    if file:
        file_q = Queue()
        file_p = Process(target=file_thread, args=(file_q, upload))
        file_p.start()

    if i2c:
        from i2c import i2c_process

        i2c_p = Process(target=i2c_process, args=(mqtt_pub_q, True))
        i2c_p.start()

    app_thread(
        model_path,
        frame,
        mqtt_q=mqtt_pub_q,
        file_q=file_q,
        object_detected=object_detected,
        roi=roi,
        gate_closing=gate_closing,
        notify_q=notify_q,
    )
