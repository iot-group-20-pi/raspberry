from __future__ import annotations

import json
import time
from multiprocessing import Process, Queue
from typing import Literal

from flask import Flask, Response, render_template

from command import CommandList, command_process
from file import FILE_DATA, file_thread
from mqtt_publish import MQTT_PUB_DATA, publisher_thread
from mqtt_subscribe import subscriber_thread


def app_thread(
    model_path: str,
    frame: Literal["camera", "pi-camera", "video"] = "video",
    mqtt_q: Queue[MQTT_PUB_DATA] | None = None,
    file_q: Queue[FILE_DATA] | None = None,
):
    app = Flask(__name__)

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/video_feed")
    def video_feed():
        model = get_model(model_path)

        if frame == "camera":
            from app_frame import generate_frame_from_camera

            generator = generate_frame_from_camera(model, mqtt_q, file_q)
        elif frame == "pi-camera":
            from app_frame import generate_frame_from_pi_camera

            generator = generate_frame_from_pi_camera(
                model, app.config["picam2"], mqtt_q, file_q
            )
        else:
            from app_frame import generate_frame_from_video

            generator = generate_frame_from_video(model, mqtt_q, file_q)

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
    args = parser.parse_args()

    model_path = str(args.model_path)
    frame = str(args.frame)
    mqtt = bool(args.mqtt)
    file = bool(args.file)
    upload = bool(args.upload)
    command = bool(args.command)
    i2c = bool(args.i2c)

    from utils.model import get_model

    mqtt_pub_q: Queue[MQTT_PUB_DATA] | None = None
    mqtt_sub_q: Queue[MQTT_PUB_DATA] | None = None
    file_q: Queue[FILE_DATA] | None = None
    command_q: Queue[CommandList] | None = None

    if mqtt:
        mqtt_pub_q = Queue()
        mqtt_pub_process = Process(target=publisher_thread, args=(mqtt_pub_q,))
        mqtt_pub_process.start()

        mqtt_sub_q = Queue()
        mqtt_sub_process = Process(target=subscriber_thread, args=(mqtt_sub_q,))
        mqtt_sub_process.start()

    if file:
        file_q = Queue()
        file_process = Process(target=file_thread, args=(file_q, upload))
        file_process.start()

    if command:
        command_q = Queue()
        command_p = Process(target=command_process, args=(command_q,))
        command_p.start()

    if i2c:
        from i2c import i2c_process

        i2c_process = Process(target=i2c_process, args=())

    app_process = Process(
        target=app_thread, args=(model_path, frame, mqtt_pub_q, file_q)
    )
    app_process.start()

    while True:
        if mqtt_sub_q is not None and command_q is not None:
            topic, payload = mqtt_sub_q.get()
            if topic == "command":
                data = json.loads(payload)
                # if command is from less than past 30 seconds
                if ((time.time_ns() - data["timestamp"]) < 30e9) and data[
                    "command"
                ] in [
                    "buzzer_on",
                    "buzzer_off",
                    "gate_open",
                    "gate_close",
                ]:
                    command_q.put(data["command"])
