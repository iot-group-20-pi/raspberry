"""Driver for the barricade's 360° (continuous rotation) SG90 servo.

A 360° SG90 has no position feedback, so the pulse width does NOT set an
angle. It sets speed and direction:

    STOP_US   -> stop (about 1500 us, but different for every servo)
    > STOP_US -> anticlockwise, faster the further from STOP_US
    < STOP_US -> clockwise, faster the further from STOP_US

How far the gate turns = speed x run time.
To stop, the signal is switched off (no pulses), which needs no calibration.

Calibrate on the Pi:
    1. uv run src/servo.py sweep          # watch when it stops turning -> STOP_US
    2. uv run src/servo.py close          # adjust CLOSE_SEC until it turns the right angle
    3. uv run src/servo.py open           # adjust OPEN_SEC until it turns the right angle
"""

from __future__ import annotations

import time
from threading import Lock

from gpiozero import PWMOutputDevice

SERVO_PIN = 18  # GPIO18 (pin 12)
FRAME_US = 20_000  # 50 Hz servo frame

# Pulse width (microseconds) where this servo does not turn. Find it with `sweep`.
STOP_US = 1500

# Speed = distance from STOP_US (microseconds). Same value = same speed both ways.
OPEN_SPEED_US = 200  # anticlockwise: STOP_US + OPEN_SPEED_US
CLOSE_SPEED_US = 200  # clockwise:     STOP_US - CLOSE_SPEED_US

# Run times (seconds): set how far the gate turns
OPEN_SEC = 0.3
CLOSE_SEC = 0.22  # shorter than open: clockwise turns faster on this servo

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
    """Drive the servo at `pulse_us` for `seconds`, then switch the signal off.

    No "brake" pulse: if STOP_US is not exactly this servo's stop point, a brake
    pulse makes it turn (that made "open" spin back clockwise).
    """
    with _lock:
        _set_pulse(pulse_us)
        time.sleep(seconds)
        _set_pulse(None)


def move_gate(open: bool, seconds: float | None = None, speed_us: int | None = None):
    """seconds / speed_us override the constants (used for trying values)."""
    if open:
        run(STOP_US + (speed_us or OPEN_SPEED_US), seconds or OPEN_SEC)
    else:
        run(STOP_US - (speed_us or CLOSE_SPEED_US), seconds or CLOSE_SEC)


def close_device():
    global _device
    if _device is not None:
        _device.close()
        _device = None


def sweep(start_us: int, end_us: int, step_us: int, hold_sec: float):
    """Step through pulse widths so you can see where the servo stops turning."""
    print("Watch the servo. Note the range where it does NOT turn;")
    print("STOP_US = the middle of that range.  (Ctrl+C to stop)")
    with _lock:
        for us in range(start_us, end_us + 1, step_us):
            print(f"  {us} us", flush=True)
            _set_pulse(us)
            time.sleep(hold_sec)
        _set_pulse(None)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Servo calibration helper")
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("open", "close"):
        m = sub.add_parser(name, help=f"run the {name} move")
        m.add_argument("--sec", type=float, help=f"try a run time instead of {name.upper()}_SEC")
        m.add_argument("--speed", type=int, help=f"try a speed instead of {name.upper()}_SPEED_US")
    p = sub.add_parser("pulse", help="send one pulse width for some seconds")
    p.add_argument("us", type=float, help="pulse width in microseconds (e.g. 1500)")
    p.add_argument("seconds", type=float, help="how long to send it")
    s = sub.add_parser("sweep", help="step pulse widths to find STOP_US")
    s.add_argument("--start", type=int, default=1400)
    s.add_argument("--end", type=int, default=1650)
    s.add_argument("--step", type=int, default=10)
    s.add_argument("--hold", type=float, default=1.0, help="seconds per step")
    args = parser.parse_args()

    print(
        f"servo: stop={STOP_US}us "
        f"open={STOP_US + OPEN_SPEED_US}us/{OPEN_SEC}s "
        f"close={STOP_US - CLOSE_SPEED_US}us/{CLOSE_SEC}s"
    )
    try:
        if args.action in ("open", "close"):
            is_open = args.action == "open"
            seconds = args.sec or (OPEN_SEC if is_open else CLOSE_SEC)
            speed = args.speed or (OPEN_SPEED_US if is_open else CLOSE_SPEED_US)
            pulse = STOP_US + speed if is_open else STOP_US - speed
            print(f"{args.action}: {pulse}us for {seconds}s")
            move_gate(is_open, args.sec, args.speed)
        elif args.action == "sweep":
            sweep(args.start, args.end, args.step, args.hold)
        else:
            run(args.us, args.seconds)
    except KeyboardInterrupt:
        pass
    finally:
        _set_pulse(None)
        close_device()
