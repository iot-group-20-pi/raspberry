from __future__ import annotations

import json
import time
from multiprocessing import Process, Queue, Value
from multiprocessing.sharedctypes import Synchronized
from threading import Thread
from typing import Literal

from gpiozero import PWMOutputDevice
from RPi import GPIO

from mqtt_publish import MQTT_PUB_DATA, publisher_thread
from mqtt_subscribe import MQTT_SUB_DATA, subscriber_thread
from utils.config import env

buzzer_on = False
gate_open = True
keep_observing = False

buzzer_t: Thread | None = None
servo_t: Thread | None = None
observe_t: Thread | None = None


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


def set_angle(angle):
    SERVO_PIN = 18  # Use GPIO18 (Pin 12)
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(SERVO_PIN, GPIO.OUT)

    pwm = GPIO.PWM(SERVO_PIN, 50)
    pwm.start(0)

    duty_cycle = (angle / 18) + 2.5  # Convert angle to duty cycle
    GPIO.output(SERVO_PIN, True)
    pwm.ChangeDutyCycle(duty_cycle)
    time.sleep(0.5)  # Wait for servo to move
    GPIO.output(SERVO_PIN, False)
    pwm.ChangeDutyCycle(0)


def move_servo(open: bool):
    if open:
        set_angle(95)
    else:
        set_angle(85)


def set_is_gate_open(open: bool):
    global gate_open, servo_t, keep_observing

    keep_observing = False
    if gate_open != open and (servo_t is None or not servo_t.is_alive()):
        gate_open = open
        print(f"setting gate to {open}")
        servo_t = Thread(target=move_servo, args=(open,))
        servo_t.start()


def handle_command(
    command: Literal["buzzer_on", "buzzer_off", "gate_open", "gate_close"],
):
    global buzzer_on, buzzer_t

    match command:
        case "buzzer_on":
            if not buzzer_on and (buzzer_t is None or not buzzer_t.is_alive()):
                buzzer_on = True
                buzzer_t = Thread(target=buzzer_thread)
                buzzer_t.start()
        case "buzzer_off":
            buzzer_on = False
        case "gate_open":
            set_is_gate_open(True)
        case "gate_close":
            set_is_gate_open(False)


def _observe_thread(object_detected: Synchronized[int] | None):
    global keep_observing
    keep_observing = True

    while keep_observing and object_detected is not None and object_detected.value == 1:
        time.sleep(0.5)

    if keep_observing:
        handle_command("gate_close")
        keep_observing = False


def handle_train_detected(object_detected: Synchronized[int] | None):
    global observe_t

    handle_command("buzzer_on")

    if observe_t is not None and observe_t.is_alive():
        return

    print("observe_t passed")
    if object_detected is None or object_detected.value == 0:
        handle_command("gate_close")
    else:
        observe_t = Thread(target=_observe_thread, args=(object_detected,))
        observe_t.start()


def handle_train_passed():
    global keep_observing

    keep_observing = False
    if not gate_open:
        handle_command("gate_open")
    if buzzer_on:
        handle_command("buzzer_off")


def send_status(
    mqtt_out_q: Queue[MQTT_PUB_DATA],
):
    mqtt_out_q.put(
        (
            "status",
            json.dumps(
                {
                    "device": env["DEVICE_NAME"],
                    "timestamp": time.time_ns(),
                    "buzzer_on": buzzer_on,
                    "gate_open": gate_open,
                }
            ),
        )
    )


def status_thread(
    mqtt_out_q: Queue[MQTT_PUB_DATA],
):
    start_time = time.time()

    while True:
        time.sleep(4)
        if (time.time() - start_time) > 15:
            send_status(mqtt_out_q)
            start_time = time.time()


def command_process(
    mqtt_in_q: Queue[MQTT_SUB_DATA],
    object_detected: Synchronized[int] | None,
    mqtt_out_q: Queue[MQTT_PUB_DATA] | None,
):
    try:
        if mqtt_out_q is not None:
            status_t = Thread(target=status_thread, args=(mqtt_out_q,))
            status_t.start()

        while True:
            topic, payload = mqtt_in_q.get()
            if topic == "command":
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue

                # if command is from less than past 30 seconds
                if ((time.time_ns() - data["timestamp"]) < 30e9) and data[
                    "command"
                ] in ["buzzer_on", "buzzer_off", "gate_open", "gate_close"]:
                    handle_command(data["command"])

                if mqtt_out_q is not None:
                    send_status(mqtt_out_q)

            if topic == "train":
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue

                if (
                    time.time_ns() - data["timestamp"]
                ) < 60e9:  # if command is from less than past 60 seconds
                    if data.get("detected"):
                        handle_train_detected(object_detected)
                    elif data.get("passed"):
                        handle_train_passed()

                if mqtt_out_q is not None:
                    send_status(mqtt_out_q)

    except KeyboardInterrupt:
        global buzzer_on
        if buzzer_t is not None and buzzer_t.is_alive():
            buzzer_on = False
            buzzer_t.join()

        if not gate_open:
            move_servo(True)

        GPIO.cleanup()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--mqtt", default=False, action=argparse.BooleanOptionalAction)
    args = parser.parse_args()

    mqtt = bool(args.mqtt)

    mqtt_sub_q = None
    mqtt_pub_q = None

    if mqtt:
        mqtt_pub_q = Queue()
        mqtt_pub_p = Process(target=publisher_thread, args=(mqtt_pub_q,))
        mqtt_pub_p.start()

        mqtt_sub_q = Queue()
        mqtt_sub_process = Process(target=subscriber_thread, args=(mqtt_sub_q,))
        mqtt_sub_process.start()

    object_detected: Synchronized[int] = Value("d", 0)

    command_p = Process(
        target=command_process, args=(mqtt_sub_q, object_detected, mqtt_pub_q)
    )
    command_p.start()

    if not mqtt:
        mqtt_sub_q = Queue()

        while True:
            command = input("Enter command|detected|passed|obj_yes|obj_no: ")
            if command in ["buzzer_on", "buzzer_off", "gate_open", "gate_close"]:
                mqtt_sub_q.put(
                    (
                        "command",
                        json.dumps({"command": command, "timestamp": time.time_ns()}),
                    )
                )
            elif command == "detected":
                mqtt_sub_q.put(
                    (
                        "train",
                        json.dumps({"detected": True, "timestamp": time.time_ns()}),
                    )
                )
            elif command == "passed":
                mqtt_sub_q.put(
                    (
                        "train",
                        json.dumps({"passed": True, "timestamp": time.time_ns()}),
                    )
                )
            elif command == "obj_yes":
                print("objected detected")
                object_detected.value = True
            elif command == "obj_no":
                print("objected not detected")
                object_detected.value = False

    command_p.join()
