"""Driver for the barricade's 360° (continuous rotation) SG90 servo.

A 360° SG90 has no position feedback, so the pulse width does NOT set an
angle. It sets speed and direction:

    ~1500 us  -> stop (neutral; varies a little per servo, calibrate it)
    > neutral -> anticlockwise, faster the further from neutral
    < neutral -> clockwise, faster the further from neutral

How far the gate turns = speed x run time. Each direction gets its own pulse
width and run time, because the two directions are rarely symmetric (neutral
offset and the weight of the gate arm).

Calibrate on the Pi:
    uv run src/servo.py pulse 1500 3     # hold a pulse; find the value where it does not creep
    uv run src/servo.py pulse 1300 0.3   # try a clockwise speed/time
    uv run src/servo.py close            # run the configured close move
    uv run src/servo.py open             # run the configured open move
then put the values in the constants below.
"""

from __future__ import annotations

import time
from threading import Lock

from gpiozero import PWMOutputDevice

SERVO_PIN = 18  # GPIO18 (pin 12)
FRAME_US = 20_000  # 50 Hz servo frame

# Pulse widths (microseconds): set speed and direction
STOP_US = 1500  # neutral, the servo should not creep at this value
OPEN_US = 1700  # anticlockwise
CLOSE_US = 1300  # clockwise

# Run times (seconds): set how far the gate turns
OPEN_SEC = 0.3
CLOSE_SEC = 0.3

_lock = Lock()
_device: PWMOutputDevice | None = None


def _get_device() -> PWMOutputDevice:
    # Create the PWM output once and reuse it (re-creating it on every move
    # restarts the PWM mid-pulse and gives the servo garbage pulses).
    global _device
    if _device is None:
        _device = PWMOutputDevice(SERVO_PIN, frequency=50, initial_value=0)
    return _device


def _set_pulse(pulse_us: float | None):
    """Output a pulse width in microseconds, or None to stop sending pulses."""
    _get_device().value = 0 if pulse_us is None else pulse_us / FRAME_US


def run(pulse_us: float, seconds: float):
    """Drive the servo at `pulse_us` for `seconds`, then brake and go idle."""
    with _lock:
        _set_pulse(pulse_us)
        time.sleep(seconds)
        # Brake with the neutral pulse briefly, then stop the signal so a
        # slightly-off neutral value does not make the gate creep.
        _set_pulse(STOP_US)
        time.sleep(0.1)
        _set_pulse(None)


def move_gate(open: bool):
    if open:
        run(OPEN_US, OPEN_SEC)
    else:
        run(CLOSE_US, CLOSE_SEC)


def close_device():
    global _device
    if _device is not None:
        _device.close()
        _device = None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Servo calibration helper")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("open", help="run the configured open move")
    sub.add_parser("close", help="run the configured close move")
    p = sub.add_parser("pulse", help="send one pulse width for some seconds")
    p.add_argument("us", type=float, help="pulse width in microseconds (e.g. 1500)")
    p.add_argument("seconds", type=float, help="how long to send it")
    args = parser.parse_args()

    print(
        f"servo: stop={STOP_US}us open={OPEN_US}us/{OPEN_SEC}s "
        f"close={CLOSE_US}us/{CLOSE_SEC}s"
    )
    try:
        if args.action == "open":
            move_gate(True)
        elif args.action == "close":
            move_gate(False)
        else:
            run(args.us, args.seconds)
    finally:
        close_device()
