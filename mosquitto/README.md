# MQTT Setup

Setup the client certificate (if using mTLS)

Download the CA certificate (`ca.crt`) and key (`ca.key`) to this directory.

```sh
openssl genrsa -aes256 -out client.key 2048
openssl req -out client.csr -key client.key -new
sudo openssl x509 -req -in client.csr \
-CA ca.crt -CAkey ca.key \
-CAcreateserial -out client.crt -days 15
```

```sh
# Test Connection (use client password)
mosquitto_sub -h mqtt.server -t test -u username -P password \
--cafile ca.crt --cert client.crt --key client.key

mosquitto_pub -m test -h mqtt.server -t test -u username -P password \
--cafile ca.crt --cert client.crt --key client.key
```

Update `.env`

```env
MQTT_HOSTNAME="mqtt.server"
MQTT_PORT="8883"
MQTT_USERNAME="username"
MQTT_PASSWORD="password"
MQTT_CACERTS="mosquitto/ca.crt"
MQTT_CERTFILE="mosquitto/client.crt"
MQTT_KEYFILE="mosquitto/client.key"
MQTT_KEYFILE_PASSWORD="client"
```

Test the application

```sh
uv run src/mqtt_subscribe.py
uv run src/mqtt_publish.py
```
