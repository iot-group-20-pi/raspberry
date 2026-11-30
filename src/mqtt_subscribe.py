from __future__ import annotations

from multiprocessing import Queue
from typing import Literal

from paho.mqtt.client import Client, ConnectFlags, MQTTMessage, PayloadType
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

from mqtt_client import MQTTClient

MQTT_SUB_TOPIC = Literal["detection"]
MQTT_SUB_DATA = tuple[MQTT_SUB_TOPIC, PayloadType]


def on_subscribe(
    client: Client,
    userdata,
    mid: int,
    reason_code_list: list[ReasonCode],
    properties: Properties | None,
):
    print("on_subscribe", reason_code_list)


def on_unsubscribe(
    client: Client,
    userdata,
    mid: int,
    reason_code_list: list[ReasonCode],
    properties: Properties | None,
):
    print("on_unsubscribe", reason_code_list)
    client.disconnect()


def on_message(client: Client, userdata, message: MQTTMessage):
    print(f"({message.topic}) {message.payload}")


def on_connect(
    client: Client,
    userdata,
    flags: ConnectFlags,
    reason_code: ReasonCode,
    properties: Properties | None,
):
    print("on_connect", reason_code)

    if not reason_code.is_failure:
        client.subscribe("#")


def subscriber_thread(out_q: Queue[MQTT_SUB_DATA]):
    mqttc = MQTTClient()
    mqttc.connect()

    def on_message(client: Client, userdata, message: MQTTMessage):
        if message.topic in ["command", "train"]:
            out_q.put((message.topic, message.payload))

    def on_connect(
        client: Client,
        userdata,
        flags: ConnectFlags,
        reason_code: ReasonCode,
        properties: Properties | None,
    ):
        print("on_connect", reason_code)

        if not reason_code.is_failure:
            client.subscribe([("command", 0), ("train", 0)])

    mqttc.on_connect = on_connect
    mqttc.on_message = on_message
    mqttc.on_subscribe = on_subscribe
    mqttc.on_unsubscribe = on_unsubscribe

    mqttc.connect()
    mqttc.loop_forever()


if __name__ == "__main__":
    mqttc = MQTTClient()

    mqttc.on_connect = on_connect
    mqttc.on_message = on_message
    mqttc.on_subscribe = on_subscribe
    mqttc.on_unsubscribe = on_unsubscribe

    mqttc.connect()

    mqttc.loop_forever()
