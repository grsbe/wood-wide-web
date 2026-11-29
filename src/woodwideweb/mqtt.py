from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable

import paho.mqtt.client as mqtt

from .config import Config

log = logging.getLogger(__name__)


class MqttTransport:
    """paho client on its own network thread; callbacks are handed to the asyncio loop."""

    def __init__(self, cfg: Config, client_id: str = "woodwideweb"):
        self.cfg = cfg
        self.connected = False
        self.last_error: str | None = None
        self.on_message: Callable[[str, bytes], None] = lambda topic, payload: None
        self.on_connection: Callable[[bool], None] = lambda connected: None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pending: deque[mqtt.MQTTMessageInfo] = deque(maxlen=64)
        self._stopping = False
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=True)
        if cfg.mqtt_username:
            client.username_pw_set(cfg.mqtt_username, cfg.mqtt_password or None)
        if cfg.mqtt_tls:
            client.tls_set()
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.max_queued_messages_set(500)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        self._client = client

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._client.connect_async(self.cfg.mqtt_host, self.cfg.mqtt_port, keepalive=20)
        self._client.loop_start()

    def stop(self) -> None:
        self._stopping = True
        self._client.disconnect()
        self._client.loop_stop()
        self.connected = False

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        if not self.connected:
            return False
        info = self._client.publish(topic, payload, qos=qos, retain=retain)
        if qos:
            self._pending.append(info)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def flush(self, timeout: float = 2.0) -> None:
        while self._pending:
            try:
                self._pending.popleft().wait_for_publish(timeout)
            except (RuntimeError, ValueError):
                pass

    def _dispatch(self, fn: Callable, *args) -> None:
        try:
            self._loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:
            pass

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            self.last_error = str(reason_code)
            log.error("MQTT broker refused the connection: %s", reason_code)
            return
        self.last_error = None
        client.subscribe([(topic, 0) for topic in self.cfg.mqtt_filters])
        self.connected = True
        log.info("connected to MQTT broker %s:%s", self.cfg.mqtt_host, self.cfg.mqtt_port)
        self._dispatch(lambda: self.on_connection(True))

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        if self.connected and not self._stopping:
            log.warning("lost connection to MQTT broker: %s", reason_code)
        self.connected = False
        self._dispatch(lambda: self.on_connection(False))

    def _on_message(self, client, userdata, message) -> None:
        topic, payload = message.topic, bytes(message.payload)
        self._dispatch(lambda: self.on_message(topic, payload))
