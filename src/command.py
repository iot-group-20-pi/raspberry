from __future__ import annotations

import json
import time
from multiprocessing import Process, Queue, Value
from multiprocessing.sharedctypes import Synchronized, SynchronizedArray
from queue import Queue as ThreadQueue
from threading import Lock, Thread, Timer
from typing import Literal

from gpiozero import PWMOutputDevice

from mqtt_publish import MQTT_PUB_DATA, publisher_thread
from mqtt_subscribe import MQTT_SUB_DATA, subscriber_thread
from roi import create_shared_roi, parse_roi, read_shared, roi_to_dict, save_roi, write_shared
from servo import close_device as close_servo
from servo import move_gate
from utils.config import env

COMMANDS = ["buzzer_on", "buzzer_off", "gate_open", "gate_close"]
TRAIN_GATE_SECONDS = 10  # how long the barricade stays closed after "train"

buzzer_on = False
gate_open = True  # requested gate state (the servo worker follows it)
servo_is_open = True  # physical gate state, only changed by the servo worker
keep_observing = False

buzzer_t: Thread | None = None
servo_t: Thread | None = None
observe_t: Thread | None = None
train_timer: Timer | None = None

_gate_q: ThreadQueue[bool | None] = ThreadQueue()
_train_lock = Lock()
_mqtt_out_q: Queue[MQTT_PUB_DATA] | None = None
# 1 during a train cycle ("train" message -> countdown done), read by the camera
_gate_closing: Synchronized[int] | None = None
_roi: SynchronizedArray[float] | None = None


def _set_gate_closing(closing: bool):
    if _gate_closing is not None:
        _gate_closing.value = 1 if closing else 0


# ------ Buzzer


def _buzzer_wait(on: bool, second: float):
    buzzer = PWMOutputDevice(13)
    buzzer.frequency = 400

    if buzzer_on:
        buzzer.value = 1 if on else 0
        print("^" if on else "_", flush=True, end="")
        time.sleep(second)

    buzzer.value = 0


def buzzer_thread():
    while buzzer_on:
        _buzzer_wait(True, 0.33)
        _buzzer_wait(False, 0.66)

        _buzzer_wait(True, 0.33)
        _buzzer_wait(False, 0.33)

        _buzzer_wait(True, 0.33)
        _buzzer_wait(False, 0.66)


# ------ Gate (servo)


def _servo_worker():
    """Moves the servo one request at a time, in the order requested.

    Requests are queued instead of dropped, so an "open" that arrives while
    the gate is still closing is not lost.
    """
    global servo_is_open

    while True:
        target = _gate_q.get()
        if target is None:
            return
        if target != servo_is_open:
            print(f"moving gate {'open' if target else 'closed'}")
            move_gate(target)
            servo_is_open = target


def _ensure_servo_worker():
    global servo_t
    if servo_t is None or not servo_t.is_alive():
        servo_t = Thread(target=_servo_worker, daemon=True)
        servo_t.start()


def set_is_gate_open(open: bool):
    global gate_open, keep_observing

    keep_observing = False
    if gate_open != open:
        gate_open = open
        print(f"setting gate to {open}")
        _ensure_servo_worker()
        _gate_q.put(open)


# ------ Commands


def cancel_train_countdown():
    global train_timer
    if train_timer is not None:
        train_timer.cancel()
        train_timer = None
    _set_gate_closing(False)


def handle_command(
    command: Literal["buzzer_on", "buzzer_off", "gate_open", "gate_close"],
):
    global buzzer_on, buzzer_t

    match command:
        case "buzzer_on":
            if not buzzer_on and (buzzer_t is None or not buzzer_t.is_alive()):
                buzzer_on = True
                buzzer_t = Thread(target=buzzer_thread, daemon=True)
                buzzer_t.start()
        case "buzzer_off":
            buzzer_on = False
        case "gate_open":
            # a manual gate command takes over from the train countdown
            cancel_train_countdown()
            set_is_gate_open(True)
        case "gate_close":
            cancel_train_countdown()
            set_is_gate_open(False)


# ------ Train


def _observe_thread(object_detected: Synchronized[int] | None):
    """Wait until nothing is in the way, then close the gate."""
    global keep_observing
    keep_observing = True

    while keep_observing and object_detected is not None and object_detected.value == 1:
        time.sleep(0.5)

    if keep_observing:
        set_is_gate_open(False)
        keep_observing = False
        send_status()


def _train_countdown_done():
    global keep_observing, train_timer

    with _train_lock:
        train_timer = None
        _set_gate_closing(False)
        print("train countdown finished, opening gate")
        keep_observing = False
        set_is_gate_open(True)
        handle_command("buzzer_off")
    send_status()


def handle_train(object_detected: Synchronized[int] | None):
    """A train is coming: buzzer on, close the gate (once nothing is in the
    way), then open it again after TRAIN_GATE_SECONDS.

    Another "train" message during the countdown restarts the countdown.
    """
    global observe_t, train_timer

    with _train_lock:
        handle_command("buzzer_on")

        if observe_t is None or not observe_t.is_alive():
            if object_detected is None or object_detected.value == 0:
                set_is_gate_open(False)
            else:
                print("object in the way, waiting before closing the gate")
                observe_t = Thread(
                    target=_observe_thread, args=(object_detected,), daemon=True
                )
                observe_t.start()

        cancel_train_countdown()
        train_timer = Timer(TRAIN_GATE_SECONDS, _train_countdown_done)
        train_timer.daemon = True
        train_timer.start()
        _set_gate_closing(True)
        print(f"train: gate opens again in {TRAIN_GATE_SECONDS}s")


# ------ ROI


def handle_roi(data: dict):
    """Dashboard changed the region of interest: {'x1':..,'y1':..,'x2':..,'y2':..}"""
    roi = parse_roi(data)
    if roi is None or _roi is None:
        print("invalid roi:", data)
        return
    write_shared(_roi, roi)
    save_roi(roi)
    print("roi set to", roi_to_dict(roi))


# ------ Status


def send_status(mqtt_out_q: Queue[MQTT_PUB_DATA] | None = None):
    mqtt_out_q = mqtt_out_q if mqtt_out_q is not None else _mqtt_out_q
    if mqtt_out_q is None:
        return

    mqtt_out_q.put(
        (
            "status",
            json.dumps(
                {
                    "device": env["DEVICE_NAME"],
                    "timestamp": time.time_ns(),
                    "buzzer_on": buzzer_on,
                    "gate_open": gate_open,
                    "gate_closing": bool(_gate_closing and _gate_closing.value),
                    "roi": roi_to_dict(read_shared(_roi)),
                }
            ),
        )
    )


def status_thread(
    mqtt_out_q: Queue[MQTT_PUB_DATA],
):
    while True:
        send_status(mqtt_out_q)
        time.sleep(15)


def _is_fresh(data: dict, max_age_sec: float) -> bool:
    timestamp = data.get("timestamp")
    if not isinstance(timestamp, (int, float)):
        return True  # no timestamp, assume it is current
    return (time.time_ns() - timestamp) < max_age_sec * 1e9


def command_process(
    mqtt_in_q: Queue[MQTT_SUB_DATA],
    object_detected: Synchronized[int] | None,
    mqtt_out_q: Queue[MQTT_PUB_DATA] | None,
    gate_closing: Synchronized[int] | None = None,
    roi: SynchronizedArray[float] | None = None,
):
    global _mqtt_out_q, _gate_closing, _roi, buzzer_on, keep_observing
    _mqtt_out_q = mqtt_out_q
    _gate_closing = gate_closing
    _roi = roi

    try:
        _ensure_servo_worker()

        if mqtt_out_q is not None:
            status_t = Thread(target=status_thread, args=(mqtt_out_q,), daemon=True)
            status_t.start()

        while True:
            topic, payload = mqtt_in_q.get()

            try:
                data = json.loads(payload)
            except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
                data = {}
            if not isinstance(data, dict):
                data = {}

            if topic == "command":
                # if command is from less than past 30 seconds
                if _is_fresh(data, 30) and data.get("command") in COMMANDS:
                    handle_command(data["command"])
                send_status()

            elif topic == "train":
                # any "train" message starts the close -> countdown -> open cycle
                if _is_fresh(data, 60):
                    handle_train(object_detected)
                send_status()

            elif topic == "roi":
                # no freshness check: a retained roi message should still apply
                handle_roi(data)
                send_status()

    except KeyboardInterrupt:
        pass
    finally:
        cancel_train_countdown()
        keep_observing = False

        if buzzer_t is not None and buzzer_t.is_alive():
            buzzer_on = False
            buzzer_t.join()

        # leave the gate open on exit
        _gate_q.put(True)
        _gate_q.put(None)
        if servo_t is not None:
            servo_t.join(timeout=5)

        close_servo()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--mqtt", default=False, action=argparse.BooleanOptionalAction)
    args = parser.parse_args()

    mqtt = bool(args.mqtt)

    mqtt_sub_q: Queue[MQTT_SUB_DATA] = Queue()
    mqtt_pub_q = None

    if mqtt:
        mqtt_pub_q = Queue()
        mqtt_pub_p = Process(target=publisher_thread, args=(mqtt_pub_q,))
        mqtt_pub_p.start()

        mqtt_sub_process = Process(target=subscriber_thread, args=(mqtt_sub_q,))
        mqtt_sub_process.start()

    object_detected: Synchronized[int] = Value("i", 0)
    gate_closing: Synchronized[int] = Value("i", 0)
    shared_roi = create_shared_roi()

    command_p = Process(
        target=command_process,
        args=(mqtt_sub_q, object_detected, mqtt_pub_q, gate_closing, shared_roi),
    )
    command_p.start()

    if not mqtt:
        while True:
            command = input(
                f"Enter {'|'.join(COMMANDS)}|train|obj_yes|obj_no|roi x1 y1 x2 y2: "
            )
            if command.startswith("roi "):
                values = command.split()[1:]
                if len(values) == 4:
                    mqtt_sub_q.put(
                        ("roi", json.dumps(dict(zip(("x1", "y1", "x2", "y2"), values))))
                    )
                continue
            if command in COMMANDS:
                mqtt_sub_q.put(
                    (
                        "command",
                        json.dumps({"command": command, "timestamp": time.time_ns()}),
                    )
                )
            elif command == "train":
                mqtt_sub_q.put(
                    ("train", json.dumps({"timestamp": time.time_ns()}))
                )
            elif command == "obj_yes":
                print("object detected")
                object_detected.value = 1
            elif command == "obj_no":
                print("object not detected")
                object_detected.value = 0

    command_p.join()
