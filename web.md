# Website / Dashboard integration (Raspberry Pi barricade)

This document is for the website team. It describes the MQTT messages the
Raspberry Pi sends and receives for the barricade, the region of interest (ROI),
and the Gemini notifications.

All timestamps are **nanoseconds since epoch** (`Date.now() * 1e6` in JS).
All payloads are JSON.

## What changed

| Topic          | Status      | Summary                                                                 |
| -------------- | ----------- | ----------------------------------------------------------------------- |
| `train`        | **changed** | Any message starts the train cycle. `detected` / `passed` are no longer used |
| `roi`          | **new**     | Website sets the barricade area on the camera image                     |
| `notification` | **new**     | Pi sends a Gemini description + image when something is in the ROI during a train |
| `status`       | **changed** | Added `gate_closing` and `roi`                                          |
| `sensors`      | unchanged fields | `temp_bmp180` and `pressure` now come from the Pi. `pressure` is in **hPa** |

## Train cycle

The gate no longer waits for a "train passed" message. It re-opens on a timer.

```mermaid
sequenceDiagram
    participant W as Website / train source
    participant P as Raspberry Pi
    W->>P: train
    P->>P: buzzer on, gate_closing = true
    alt object inside ROI
        P->>P: wait until the ROI is clear
        P-->>W: notification (Gemini description + image)
    end
    P->>P: close gate
    Note over P: 10 s countdown (restarted by another "train")
    P->>P: open gate, buzzer off, gate_closing = false
    P-->>W: status
```

- `gate_closing` is `true` from the `train` message until the 10 s countdown ends.
- A manual `gate_open` or `gate_close` command cancels the countdown and ends the cycle.

## Topics the website publishes

### `train`

Starts the train cycle. Any payload works. If `timestamp` is included, messages
older than 60 s are ignored (this protects against a retained message firing on restart).

```json
{ "timestamp": 1796154434364106800 }
```

### `command`

Manual control. Ignored if older than 30 s.

```json
{ "command": "gate_open", "timestamp": 1796154434364106800 }
```

`command` is one of `buzzer_on`, `buzzer_off`, `gate_open`, `gate_close`.

### `roi` (new)

The rectangle on the camera image where the barricade is. Values are **fractions of
the image (0 to 1)**, so they do not depend on the camera or display size.

```json
{ "x1": 0.25, "y1": 0.4, "x2": 0.75, "y2": 1.0 }
```

```text
(0,0) ────────────────────────── (1,0)
  │        (x1,y1) ┌─────────┐       │
  │                │   ROI   │       │
  │                └─────────┘ (x2,y2)
(0,1) ────────────────────────── (1,1)
```

- Publish with **retain = true** so the Pi gets it again after it reconnects.
  (The Pi also saves it to a file, so it survives a restart.)
- The Pi swaps `x1`/`x2` or `y1`/`y2` if they are reversed. Values outside 0–1 or a
  zero-size rectangle are ignored.
- After a valid change the Pi sends a `status` with the new `roi`. Use it to confirm.
- Default ROI: `{ "x1": 0.25, "y1": 0.4, "x2": 0.75, "y2": 1.0 }`.
- An object counts as "inside" when at least 30% of its detection box is inside the ROI.

Converting a rectangle drawn on an `<img>` (in CSS pixels) to ROI values:

```js
function toRoi(img, rect) {
  // rect = { left, top, right, bottom } relative to the image element
  const clamp = (v) => Math.min(1, Math.max(0, v));
  return {
    x1: clamp(rect.left / img.clientWidth),
    y1: clamp(rect.top / img.clientHeight),
    x2: clamp(rect.right / img.clientWidth),
    y2: clamp(rect.bottom / img.clientHeight),
  };
}
```

The camera image is 16:9 (1280×720). If the image is displayed with
`object-fit: contain`, subtract the letterbox before dividing.

## Topics the Pi publishes

### `status`

Every 15 s and after every change.

```json
{
  "device": "raspberry",
  "timestamp": 1796154434364106800,
  "buzzer_on": true,
  "gate_open": false,
  "gate_closing": true,
  "roi": { "x1": 0.25, "y1": 0.4, "x2": 0.75, "y2": 1.0 }
}
```

- `gate_open`: the requested gate position.
- `gate_closing`: `true` while a train cycle is running.
- `roi`: the ROI currently in use. Draw it over the camera view.

### `notification` (new)

Sent when at least one object is inside the ROI while `gate_closing` is `true`.
At most one every 15 s.

```json
{
  "device": "raspberry",
  "timestamp": 1796154434364106800,
  "type": "roi_object",
  "objects": { "person": 1, "dog": 1 },
  "description": "A person is walking a dog across the tracks inside the barricade area.",
  "gemini_ok": true,
  "roi": { "x1": 0.25, "y1": 0.4, "x2": 0.75, "y2": 1.0 },
  "image": "/9j/4AAQSkZJRgABAQ...",
  "image_type": "image/jpeg"
}
```

| Field         | Meaning                                                                    |
| ------------- | -------------------------------------------------------------------------- |
| `timestamp`   | When the camera frame was captured (Gemini takes a few seconds after this)  |
| `objects`     | YOLO objects inside the ROI and their counts                               |
| `description` | One or two sentences from Gemini                                           |
| `gemini_ok`   | `false` = Gemini failed. `description` is then a fallback like `Object in the barricade area: 1 person` |
| `roi`         | The ROI used for this frame                                                |
| `image`       | Base64 JPEG, 640 px wide, with the ROI (red) and detection boxes drawn     |

Showing it:

```js
const n = JSON.parse(message.toString());
showToast({
  title: `Object in barricade area: ${Object.entries(n.objects)
    .map(([name, count]) => `${count} ${name}`)
    .join(", ")}`,
  body: n.description,
  image: `data:${n.image_type};base64,${n.image}`,
  time: new Date(n.timestamp / 1e6),
  warning: !n.gemini_ok,
});
```

A message is about 30–60 KB because of the image. Do not publish it with retain.

### `sensors`

Same fields as before. `temp_bmp180` and `pressure` now come from a BMP180 on the Pi.

```json
{
  "device": "raspberry",
  "timestamp": 1796154434364106800,
  "temp_dht11": 26.0,
  "temp_bmp180": 27.3,
  "humidity": 58.0,
  "pressure": 1008.52,
  "light": 312.5,
  "led_on": false
}
```

- `pressure` is in **hPa** (about 1000).
- A field is missing when its sensor failed to read.

### `detection`

Unchanged. Every frame with any object, anywhere in the image (not only the ROI).

```json
{ "device": "raspberry", "timestamp": 1796154434364106800, "object": { "person": 2 } }
```

## Example: mqtt.js

```js
import mqtt from "mqtt";

const client = mqtt.connect("wss://<broker>:<port>", { username, password });

client.on("connect", () => {
  client.subscribe(["status", "notification", "sensors", "detection"]);
});

client.on("message", (topic, message) => {
  const data = JSON.parse(message.toString());
  switch (topic) {
    case "status":       updateGate(data); drawRoi(data.roi); break;
    case "notification": showNotification(data); break;
    case "sensors":      updateSensors(data); break;
    case "detection":    updateDetections(data); break;
  }
});

// start a train cycle
client.publish("train", JSON.stringify({ timestamp: Date.now() * 1e6 }));

// set the ROI (retained)
client.publish("roi", JSON.stringify({ x1: 0.2, y1: 0.35, x2: 0.8, y2: 1 }), {
  qos: 1,
  retain: true,
});

// manual command
client.publish(
  "command",
  JSON.stringify({ command: "gate_open", timestamp: Date.now() * 1e6 }),
);
```
