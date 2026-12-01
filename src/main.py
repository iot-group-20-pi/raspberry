from __future__ import annotations

from datetime import UTC, datetime
from multiprocessing import Process, Queue, Value
from multiprocessing.sharedctypes import Synchronized

from ultralytics.engine.results import Results

from command import command_process
from file import FILE_DATA, file_thread
from mqtt_publish import MQTT_PUB_DATA, publisher_thread
from mqtt_subscribe import MQTT_SUB_DATA, subscriber_thread
from notify import NOTIFY_DATA, notify_process
from pipeline import result_pipeline
from roi import create_shared_roi
from utils.camera import start_pi_camera
from utils.model import get_model


def main_thread(model_path, **pipeline_kwargs):
    picam2 = start_pi_camera()
    model = get_model(model_path)

    while picam2.is_open:
        current_time = datetime.now(tz=UTC)
        frame = picam2.capture_array()

        for result in model.predict(frame, verbose=False):
            # OPTIM: remove after everything works
            if not isinstance(result, Results):
                raise TypeError(
                    "The model result type mismatch, predict parameters may be wrong"
                )

            # TODO: maybe stream the image to somewhere
            result_pipeline(result, current_time=current_time, **pipeline_kwargs)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("model_path", help="Path to the YOLO model")
    parser.add_argument("--mqtt", default=True, action=argparse.BooleanOptionalAction)
    parser.add_argument("--file", default=True, action=argparse.BooleanOptionalAction)
    parser.add_argument("--upload", default=True, action=argparse.BooleanOptionalAction)
    parser.add_argument(
        "--command", default=True, action=argparse.BooleanOptionalAction
    )
    parser.add_argument("--i2c", default=True, action=argparse.BooleanOptionalAction)
    parser.add_argument(
        "--notify", default=True, action=argparse.BooleanOptionalAction
    )

    args = parser.parse_args()

    model_path = str(args.model_path)
    mqtt = bool(args.mqtt)
    file = bool(args.file)
    upload = bool(args.upload)
    command = bool(args.command)
    i2c = bool(args.i2c)
    notify = bool(args.notify)

    mqtt_pub_q: Queue[MQTT_PUB_DATA] | None = None
    mqtt_sub_q: Queue[MQTT_SUB_DATA] | None = None
    file_q: Queue[FILE_DATA] | None = None
    notify_q: Queue[NOTIFY_DATA] | None = None
    object_detected: Synchronized[int] = Value("i", 0)
    gate_closing: Synchronized[int] = Value("i", 0)
    roi = create_shared_roi()

    if mqtt:
        mqtt_pub_q = Queue()
        mqtt_pub_p = Process(target=publisher_thread, args=(mqtt_pub_q,))
        mqtt_pub_p.start()

        mqtt_sub_q = Queue()
        mqtt_sub_p = Process(target=subscriber_thread, args=(mqtt_sub_q,))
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

        i2c_p = Process(target=i2c_process, args=(mqtt_pub_q,))
        i2c_p.start()

    main_thread(
        model_path,
        mqtt_q=mqtt_pub_q,
        file_q=file_q,
        object_detected=object_detected,
        roi=roi,
        gate_closing=gate_closing,
        notify_q=notify_q,
    )
