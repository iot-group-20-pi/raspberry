from __future__ import annotations

from multiprocessing import Queue
import time
from typing import Literal

from paho.mqtt.client import Client, PayloadType
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

from mqtt_client import MQTTClient

# "train" is not published by the Pi: it subscribes to it (publishing it would
# re-trigger its own barricade)
MQTT_TOPIC = Literal["detection", "sensors", "status", "notification"]
MQTT_PUB_DATA = tuple[MQTT_TOPIC, PayloadType]


def on_publish(
    client: Client,
    userdata,
    mid: int,
    reason_code: ReasonCode,
    properties: Properties,
):
    print("on_publish", reason_code)


def publisher_thread(in_q: Queue[MQTT_PUB_DATA], verbose=False):
    while True:
        mqttc = MQTTClient()
        try:
            mqttc.connect()

            mqttc.loop_start()
            while True:
                topic, message = in_q.get()
                if verbose:
                    print(f"mqtt_pub ({topic}): {message}")
                info = mqttc.publish(topic, message)
                if topic == "notification":
                    # rc 0 = handed to the client, otherwise e.g. not connected
                    print(
                        f"[notify] mqtt publish 'notification': rc={info.rc} "
                        f"connected={mqttc.is_connected()}",
                        flush=True,
                    )

            mqttc.loop_stop()
        except Exception as e:
            print("mqtt_pub_process error retrying", e)
            mqttc.disconnect()
            mqttc.loop_stop()
            time.sleep(5)


if __name__ == "__main__":
    mqttc = MQTTClient()

    mqttc.on_publish = on_publish

    mqttc.connect()

    mqttc.loop_start()

    mqttc.publish("test", "my message", qos=1).wait_for_publish()
    mqttc.disconnect()

    mqttc.loop_stop()
