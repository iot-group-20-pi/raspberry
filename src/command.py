from __future__ import annotations

import json
import time
from multiprocessing import Process, Queue
from threading import Thread
from typing import Literal

from mqtt_subscribe import subscriber_thread

# from RPi import GPIO
#
# GPIO.setmode(GPIO.BCM)

# Buzzer_PIN = 24
# GPIO.setup(Buzzer_PIN, GPIO.OUT, initial=GPIO.LOW)
#
# SERVO_PIN = 18  # Use GPIO18 (Pin 12)
# GPIO.setmode(GPIO.BCM)
# GPIO.setup(SERVO_PIN, GPIO.OUT)
#
# # Start PWM with 50Hz frequency
# pwm = GPIO.PWM(SERVO_PIN, 50)
# pwm.start(0)

CommandList = Literal["buzzer_on", "buzzer_off", "gate_open", "gate_close"]

buzzer_active = False
gate_open = True


def buzzer_thread():
    while buzzer_active:
        # GPIO.output(Buzzer_PIN, GPIO.HIGH)
        print("beep")
        time.sleep(0.5)

        print("boop")
        # GPIO.output(Buzzer_PIN, GPIO.LOW)
        time.sleep(1)


def move_servo(angle: int):
    duty_cycle = (angle / 18) + 2.5  # Convert angle to duty cycle
    print(f"servo moving to {angle}")
    # GPIO.output(SERVO_PIN, True)
    # pwm.ChangeDutyCycle(duty_cycle)
    time.sleep(0.5)  # Wait for servo to move
    # GPIO.output(SERVO_PIN, False)
    # pwm.ChangeDutyCycle(0)


def servo_thread():
    if gate_open:
        move_servo(90)
    else:
        move_servo(0)


def command_process(in_q: Queue[CommandList]):
    global buzzer_active, gate_open

    buzzer_t: Thread | None = None
    servo_t: Thread | None = None

    try:
        while True:
            command = in_q.get()
            match command:
                case "buzzer_on":
                    if not buzzer_active and (
                        buzzer_t is None or not buzzer_t.is_alive()
                    ):
                        buzzer_active = True
                        buzzer_t = Thread(target=buzzer_thread)
                        buzzer_t.start()
                case "buzzer_off":
                    buzzer_active = False
                case "gate_open":
                    if servo_t is None or not servo_t.is_alive():
                        gate_open = True
                        servo_t = Thread(target=servo_thread)
                        servo_t.start()
                case "gate_close":
                    if servo_t is None or not servo_t.is_alive():
                        gate_open = False
                        servo_t = Thread(target=servo_thread)
                        servo_t.start()

    except KeyboardInterrupt:
        if buzzer_t is not None and buzzer_t.is_alive():
            buzzer_active = False
            buzzer_t.join()

        # GPIO.cleanup()


if __name__ == "__main__":
    command_q: Queue[CommandList] = Queue()
    command_p = Process(target=command_process, args=(command_q,))
    command_p.start()

    while True:
        command = input("Enter command: ")
        if command in ["buzzer_on", "buzzer_off", "gate_open", "gate_close"]:
            command_q.put(command)
