from __future__ import annotations

import json
import time
from multiprocessing import Process, Queue, Value
from multiprocessing.sharedctypes import Synchronized
from threading import Thread
from typing import Literal

from mqtt_subscribe import MQTT_SUB_DATA, subscriber_thread

# from RPi import GPIO
#
# GPIO.setmode(GPIO.BCM)

# Buzzer_PIN = 13
# GPIO.setup(Buzzer_PIN, GPIO.OUT, initial=GPIO.LOW)
#
# SERVO_PIN = 18  # Use GPIO18 (Pin 12)
# GPIO.setmode(GPIO.BCM)
# GPIO.setup(SERVO_PIN, GPIO.OUT)
#
# # Start PWM with 50Hz frequency
# pwm = GPIO.PWM(SERVO_PIN, 50)
# pwm.start(0)

buzzer_on = False
gate_open = True
keep_observing = False

buzzer_t: Thread | None = None
servo_t: Thread | None = None
observe_t: Thread | None = None


def _buzzer_wait(on: bool, second: float):
    if buzzer_on:
        # GPIO.output(Buzzer_PIN, GPIO.HIGH if on else GPIO.LOW)
        print("^" if on else "_", flush=True, end="")
        time.sleep(second)


def buzzer_thread():
    while buzzer_on:
        _buzzer_wait(True, 0.33)
        _buzzer_wait(False, 0.66)

        _buzzer_wait(True, 0.33)
        _buzzer_wait(False, 0.33)

        _buzzer_wait(True, 0.33)
        _buzzer_wait(False, 0.66)

    # GPIO.output(Buzzer_PIN, GPIO.LOW)


def move_servo(open: bool):
    # GPIO.output(SERVO_PIN, True)
    if open:
        print("opening")
        # pwm.ChangeDutyCycle(7.5) # Tells the servo to turn to the neutral position ( at 0 deg position )
    else:
        print("closing")
        # pwm.ChangeDutyCycle(5) # Tells the servo to turn to the left ( -90 deg position )

    time.sleep(0.5)  # Wait for servo to move
    # GPIO.output(SERVO_PIN, False)


def set_is_gate_open(open: bool):
    global gate_open, servo_t, keep_observing

    keep_observing = False
    if servo_t is None or not servo_t.is_alive():
        gate_open = open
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


def command_process(
    mqtt_in_q: Queue[MQTT_SUB_DATA], object_detected: Synchronized[int] | None
):
    try:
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

            if topic == "train":
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue

                print(data)

                if (
                    time.time_ns() - data["timestamp"]
                ) < 60e9:  # if command is from less than past 60 seconds
                    if data.get("detected") and data.get("passed"):
                        handle_train_passed()
                    elif data.get("detected"):
                        handle_train_detected(object_detected)
                    elif data.get("passed"):
                        handle_train_passed()

    except KeyboardInterrupt:
        global buzzer_on
        if buzzer_t is not None and buzzer_t.is_alive():
            buzzer_on = False
            buzzer_t.join()

        # GPIO.cleanup()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--mqtt", default=False, action=argparse.BooleanOptionalAction)
    args = parser.parse_args()

    mqtt = bool(args.mqtt)

    mqtt_sub_q = Queue()

    if mqtt:
        mqtt_sub_process = Process(target=subscriber_thread, args=(mqtt_sub_q,))
        mqtt_sub_process.start()

    object_detected: Synchronized[int] = Value("d", 0)

    command_p = Process(target=command_process, args=(mqtt_sub_q, object_detected))
    command_p.start()

    if not mqtt:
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
