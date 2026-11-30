"""Read messages from the ESP32 (I2C slave 0x08) on a Raspberry Pi."""

from __future__ import annotations

import json
import math
import time
from multiprocessing import Process, Queue
from typing import NoReturn

from smbus2 import SMBus, i2c_msg

from mqtt_publish import MQTT_PUB_DATA, publisher_thread
from utils.config import env

ADDR = 0x08  # ESP32 I2C address
MSG_SIZE = 96  # must match MSG_SIZE in ESP32
POLL_SEC = 0.2  # read every 200 ms

bus = SMBus(1)


def read_esp():
    """Read one message. Returns the text ('NONE' if nothing is waiting)."""
    msg = i2c_msg.read(ADDR, MSG_SIZE)  # plain read, no register byte
    bus.i2c_rdwr(msg)
    return bytes(msg).split(b"\0")[0].decode("ascii", "ignore").strip()


def parse_sensors(text):
    """'TEMP:26.0,HUM:58.0,...' -> {'TEMP': 26.0, 'HUM': 58.0, ...}
    A failed sensor value is 'nan' and becomes float('nan')."""
    data = {}
    for part in text.split(","):
        key, _, value = part.partition(":")
        try:
            data[key] = float(value)
        except ValueError:
            data[key] = math.nan
    return data


def fmt(value, unit):
    return "ERROR" if math.isnan(value) else f"{value}{unit}"


def handle_message(text: str, out_q: Queue[MQTT_PUB_DATA] | None = None, verbose=False):
    timestamp = time.time_ns()

    if text == "TRAIN_PASSED":
        payload = {
            "device": env["DEVICE_NAME"],
            "passed": True,
            "timestamp": timestamp,
        }

        if out_q is not None:
            out_q.put(("train", json.dumps(payload)))
            if verbose:
                print(json.dumps(payload))
        else:
            print(payload)

    elif text.startswith("TEMP:"):
        data = parse_sensors(text)
        payload = {
            "device": env["DEVICE_NAME"],
            "temp_dht11": data.get("TEMP", math.nan),
            "temp_bmp180": data.get("BTEMP", math.nan),
            "humidity": data.get("HUM", math.nan),
            "pressure": data.get("PRES", math.nan),
            "light": data.get("LIGHT", math.nan),
            "timestamp": timestamp,
        }
        if data.get("LED") is not None:
            payload["led_on"] = data.get("LED") == 1

        valid_payload = {
            k: v
            for k, v in payload.items()
            if isinstance(v, (str, bool))
            or (isinstance(v, (int, float)) and not math.isnan(v))
        }
        if out_q is not None:
            out_q.put(("sensors", json.dumps(valid_payload)))
            if verbose:
                print(json.dumps(valid_payload))
        else:
            print(valid_payload)
    else:
        print("Unknown message:", repr(text))


def i2c_process(out_q: Queue[MQTT_PUB_DATA] | None = None, verbose=False) -> NoReturn:
    while True:
        try:
            text = read_esp()
            if text and text != "NONE":
                handle_message(text, out_q, verbose)
        except OSError as e:
            print("I2C read failed:", e)  # check wiring / ESP32 power
            time.sleep(5)
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--mqtt", default=False, action=argparse.BooleanOptionalAction)
    args = parser.parse_args()

    mqtt = bool(args.mqtt)
    mqtt_pub_q: Queue[MQTT_PUB_DATA] | None = None

    if mqtt:
        mqtt_pub_q = Queue()
        mqtt_pub_process = Process(target=publisher_thread, args=(mqtt_pub_q,))
        mqtt_pub_process.start()

    i2c_process(mqtt_pub_q, verbose=True)
