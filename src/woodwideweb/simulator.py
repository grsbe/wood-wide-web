"""Software twin of a Climatronic controller with a crude room climate model.

Mirrors climatronic/components/mqtt_interface: topics, payload formats, the AUTO/OFF/FIX
mode switch, write flags and the output alive timeout.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

log = logging.getLogger("simulator")

Publish = Callable[[str, str, int, bool], None]
SENSOR_PERIOD_S = {"scd41": 5.0, "bme680": 3.0, "bme280": 1.0}
ROOM_KINDS = {1: "incubation", 2: "fruiting", 3: "fruiting", 4: "pinning", 5: "harvest", 6: "storage", 7: "corridor"}


@dataclass
class RoomModel:
    temperature: float = 16.0
    humidity: float = 90.0
    co2: float = 700.0
    env_temperature: float = 15.0
    inflow_temperature: float = 14.0
    inflow_humidity: float = 70.0
    outside_temperature: float = 8.0
    outside_humidity: float = 80.0
    wall: float = 0.4
    leak: float = 0.15
    vent_ach: float = 8.0
    co2_source: float = 600.0
    heat_source: float = 0.4
    moisture_source: float = 6.0
    humidifier_rate: float = 45.0
    clock: float = 0.0

    def step(
        self,
        dt: float,
        vent: float = 0.0,
        humidifier: float = 0.0,
        light: float = 0.0,
        heater: float = 0.0,
        cooler: float = 0.0,
    ) -> None:
        hours = dt / 3600
        self.clock += dt
        env = self.env_temperature + math.sin(self.clock / 86400 * 2 * math.pi)
        exchange = self.leak + self.vent_ach * vent
        self.co2 += (self.co2_source - exchange * (self.co2 - 450.0)) * hours
        self.temperature += hours * (
            self.wall * (env - self.temperature)
            + self.vent_ach * vent * 0.35 * (self.inflow_temperature - self.temperature)
            + self.heat_source
            + 0.5 * light
            + 6.0 * heater
            - 6.0 * cooler
        )
        drying = (self.leak * 4 + self.vent_ach * vent * 0.25) * (self.humidity - self.inflow_humidity)
        self.humidity += hours * (
            self.humidifier_rate * humidifier + self.moisture_source * (100 - self.humidity) / 10 - drying
        )
        self.humidity = max(5.0, min(100.0, self.humidity))
        self.co2 = max(400.0, min(40000.0, self.co2))


def room_model(kind: str) -> RoomModel:
    if kind == "incubation":
        return RoomModel(
            temperature=21.5,
            humidity=75,
            co2=2500,
            env_temperature=20,
            inflow_temperature=16,
            inflow_humidity=55,
            co2_source=1500,
            heat_source=0.8,
            moisture_source=3,
        )
    if kind == "pinning":
        return RoomModel(temperature=15, humidity=92, co2=700, env_temperature=14.5, co2_source=450, heat_source=0.3)
    if kind == "harvest":
        return RoomModel(temperature=15.5, humidity=80, co2=750, env_temperature=15, inflow_humidity=60, co2_source=500)
    if kind == "storage":
        return RoomModel(
            temperature=1.6,
            humidity=85,
            co2=480,
            env_temperature=6,
            inflow_temperature=6,
            inflow_humidity=80,
            co2_source=10,
            heat_source=0,
            moisture_source=1,
        )
    if kind == "corridor":
        return RoomModel(
            temperature=13,
            humidity=65,
            co2=520,
            env_temperature=13,
            inflow_humidity=60,
            co2_source=20,
            heat_source=0,
            moisture_source=0,
        )
    return RoomModel(temperature=16, humidity=90, co2=750, env_temperature=15.5, co2_source=600)


@dataclass
class SimSensor:
    name: str
    kind: str
    source: str = "room"
    offsets: tuple[float, float, float] = (0.0, 0.0, 0.0)
    values: dict[str, float | None] | None = None
    sampled: float = 0.0
    due: float = 0.0
    frozen: bool = False
    readable: bool = True


@dataclass
class SimOutput:
    name: str
    effect: str | None = None
    kind: str = "digital"
    default: int = 0
    writable: bool = True
    readable: bool = True
    request: int = 0
    value: int = 0

    @property
    def level(self) -> float:
        if self.kind == "digital":
            return 1.0 if self.value > 500 else 0.0
        return self.value / 1000


def default_sensors(kind: str, rng: random.Random) -> list[SimSensor]:
    def jitter() -> tuple[float, float, float]:
        return (rng.uniform(-0.15, 0.15), rng.uniform(-0.8, 0.8), rng.uniform(-12, 12))

    if kind == "storage":
        return [
            SimSensor("BME280_BUS0", "bme280", offsets=jitter()),
            SimSensor("BME280_BUS1", "bme280", offsets=jitter()),
        ]
    if kind == "corridor":
        return [
            SimSensor("SCD41_BUS0", "scd41", offsets=jitter()),
            SimSensor("BME280_BUS1", "bme280", offsets=jitter()),
        ]
    return [
        SimSensor("SCD41_BUS0", "scd41", offsets=jitter()),
        SimSensor("BME680_BUS0", "bme680", offsets=jitter()),
        SimSensor("SCD41_BUS1", "scd41", offsets=jitter()),
        SimSensor("BME680_BUS1", "bme680", offsets=jitter()),
        SimSensor("BME280_Zuluft", "bme280", "inflow"),
        SimSensor("BME280_Aussen", "bme280", "outside"),
    ]


def default_outputs(kind: str) -> list[SimOutput]:
    if kind == "corridor":
        return [SimOutput(f"OUT{i}") for i in range(1, 9)]
    if kind == "storage":
        return [SimOutput("Kuehlaggregat", "cooler"), SimOutput("Licht", "light")] + [
            SimOutput(f"OUT{i}") for i in range(3, 9)
        ]
    return [
        SimOutput("HEPA_Zuluft", "vent"),
        SimOutput("Befeuchter", "humidifier"),
        SimOutput("UV", "uv"),
        SimOutput("Licht", "light"),
        SimOutput("Zuluft", "vent"),
        SimOutput("Abluft", "vent"),
        SimOutput("OUT7", kind="pwm"),
        SimOutput("OUT8", kind="pwm"),
    ]


class SimDevice:
    def __init__(
        self,
        prefix: str,
        publish: Publish,
        room: RoomModel | None = None,
        kind: str = "fruiting",
        sensors: list[SimSensor] | None = None,
        outputs: list[SimOutput] | None = None,
        publish_interval: float = 2.0,
        alive_timeout: float = 30.0,
        seed: int = 0,
    ):
        self.prefix = prefix
        self.publish = publish
        self.rng = random.Random(seed)
        self.room = room or room_model(kind)
        self.sensors = sensors if sensors is not None else default_sensors(kind, self.rng)
        self.outputs = outputs if outputs is not None else default_outputs(kind)
        self.publish_interval = publish_interval
        self.alive_timeout = alive_timeout
        self.alive_timer = alive_timeout
        self.mode = "auto"
        self.online = True
        self.uptime = 0.0
        self._next_publish = 0.0
        self.offline_until: float | None = None

    @property
    def subscriptions(self) -> list[str]:
        topics = [f"{self.prefix}/outputs/{o.name}/set" for o in self.outputs if o.writable]
        return [*topics, f"{self.prefix}/outputs/alive/set", f"{self.prefix}/sim"]

    def connect(self) -> None:
        self.online = True
        self._publish_state()
        self.publish(f"{self.prefix}/status", "online", 1, True)

    def on_message(self, topic: str, payload: bytes) -> None:
        if topic == f"{self.prefix}/sim":
            self._control(payload)
            return
        if not self.online:
            return
        if topic == f"{self.prefix}/outputs/alive/set":
            if payload == b"1":
                self.alive_timer = self.alive_timeout
            elif payload == b"0":
                self.alive_timer = 0.0
                self._disable_outputs()
            return
        for output in self.outputs:
            if topic != f"{self.prefix}/outputs/{output.name}/set":
                continue
            if not output.writable or self.mode != "auto" or not 0 < len(payload) < 16:
                return
            if not all(48 <= byte <= 57 for byte in payload) or int(payload) > 1000:
                return
            output.request = int(payload)
            self.alive_timer = self.alive_timeout
            return

    def _control(self, payload: bytes) -> None:
        try:
            command = json.loads(payload)
        except ValueError:
            return
        if not isinstance(command, dict):
            return
        if command.get("mode") in ("auto", "off", "fix"):
            self.mode = command["mode"]
        if "alive_timeout" in command:
            self.alive_timeout = float(command["alive_timeout"])
        for sensor in self.sensors:
            if command.get("freeze") in (sensor.name, "*"):
                sensor.frozen = True
            if command.get("unfreeze") in (sensor.name, "*"):
                sensor.frozen = False
        if "offline" in command:
            self.online = False
            self.offline_until = self.uptime + float(command["offline"])
        for key, value in (command.get("room") or {}).items():
            if hasattr(self.room, key) and isinstance(value, (int, float)):
                setattr(self.room, key, float(value))
        log.info("%s: sim command %s", self.prefix, command)

    def _disable_outputs(self) -> None:
        if self.mode == "auto":
            for output in self.outputs:
                if output.writable:
                    output.request = 0

    def _level(self, effect: str) -> float:
        levels = [o.level for o in self.outputs if o.effect == effect]
        return sum(levels) / len(levels) if levels else 0.0

    def step(self, dt: float) -> None:
        self.uptime += dt
        if self.alive_timer > 0:
            self.alive_timer -= dt
            if self.alive_timer <= 0:
                self.alive_timer = 0.0
                self._disable_outputs()
        for output in self.outputs:
            output.value = output.request if self.mode == "auto" else output.default if self.mode == "fix" else 0
        self.room.step(
            dt,
            vent=self._level("vent"),
            humidifier=self._level("humidifier"),
            light=self._level("light"),
            heater=self._level("heater"),
            cooler=self._level("cooler"),
        )
        for sensor in self.sensors:
            if not sensor.frozen and self.uptime >= sensor.due:
                sensor.due = self.uptime + SENSOR_PERIOD_S[sensor.kind]
                sensor.sampled = self.uptime
                sensor.values = self._measure(sensor)
        if self.offline_until is not None and self.uptime >= self.offline_until:
            self.offline_until = None
            self.connect()
        if self.online and self.uptime >= self._next_publish:
            self._next_publish = self.uptime + self.publish_interval
            self._publish_state()

    def _measure(self, sensor: SimSensor) -> dict[str, float | None]:
        room, rng = self.room, self.rng
        if sensor.source == "inflow":
            temperature, humidity, co2 = room.inflow_temperature, room.inflow_humidity, 450.0
        elif sensor.source == "outside":
            temperature, humidity, co2 = room.outside_temperature, room.outside_humidity, 420.0
        else:
            temperature, humidity, co2 = room.temperature, room.humidity, room.co2
        temperature += sensor.offsets[0] + rng.gauss(0, 0.03)
        humidity = max(0.0, min(100.0, humidity + sensor.offsets[1] + rng.gauss(0, 0.15)))
        if sensor.kind == "scd41":
            return {
                "temperature": temperature,
                "pressure": None,
                "humidity": humidity,
                "co2": float(round(co2 + sensor.offsets[2] + rng.gauss(0, 6))),
            }
        return {"temperature": temperature, "pressure": 1013.0 + rng.gauss(0, 0.05), "humidity": humidity, "co2": None}

    def _publish_state(self) -> None:
        for sensor in self.sensors:
            if sensor.values is None or not sensor.readable:
                continue
            fields = ",".join(
                f'"{key}":' + ("null" if sensor.values[key] is None else f"{sensor.values[key]:.2f}")
                for key in ("temperature", "pressure", "humidity", "co2")
            )
            payload = f'{{{fields},"age":{int(self.uptime) - int(sensor.sampled)}}}'
            self.publish(f"{self.prefix}/sensors/{sensor.name}/state", payload, 1, False)
        for output in self.outputs:
            if output.readable:
                self.publish(f"{self.prefix}/outputs/{output.name}/state", str(output.value), 1, False)


@dataclass
class _Runner:
    device: SimDevice
    client: object
    lock: threading.Lock = field(default_factory=threading.Lock)


def main() -> None:
    import paho.mqtt.client as mqtt

    env = os.environ
    parser = argparse.ArgumentParser(description="Simulated Climatronic controllers")
    parser.add_argument("--host", default=env.get("WWW_MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(env.get("WWW_MQTT_PORT", "1883")))
    parser.add_argument("--username", default=env.get("WWW_MQTT_USERNAME", ""))
    parser.add_argument("--password", default=env.get("WWW_MQTT_PASSWORD", ""))
    parser.add_argument("--rooms", default=env.get("SIM_ROOMS", "1,2,3,4,5,6,7"))
    parser.add_argument("--prefix", default=env.get("SIM_PREFIX", "sim_raum"))
    parser.add_argument("--speed", type=float, default=float(env.get("SIM_SPEED", "1")))
    parser.add_argument("--interval", type=float, default=float(env.get("SIM_INTERVAL", "2")))
    parser.add_argument("--alive-timeout", type=float, default=float(env.get("SIM_ALIVE_TIMEOUT", "30")))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    runners: list[_Runner] = []
    for number in (int(part) for part in args.rooms.split(",") if part.strip()):
        prefix = f"{args.prefix}{number}"
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"sim-{prefix}", clean_session=True)
        if args.username:
            client.username_pw_set(args.username, args.password or None)
        client.will_set(f"{prefix}/status", "offline", qos=1, retain=True)
        client.reconnect_delay_set(1, 15)

        def publish(topic, payload, qos, retain, client=client):
            client.publish(topic, payload, qos=qos, retain=retain)

        device = SimDevice(
            prefix,
            publish,
            kind=ROOM_KINDS.get(number, "fruiting"),
            publish_interval=args.interval,
            alive_timeout=args.alive_timeout,
            seed=number,
        )
        runner = _Runner(device, client)

        def on_connect(c, userdata, flags, reason_code, properties, runner=runner):
            if reason_code.is_failure:
                log.error("%s: connection refused: %s", runner.device.prefix, reason_code)
                return
            c.subscribe([(topic, 1) for topic in runner.device.subscriptions])
            with runner.lock:
                runner.device.connect()
            log.info("%s connected", runner.device.prefix)

        def on_message(c, userdata, message, runner=runner):
            with runner.lock:
                runner.device.on_message(message.topic, bytes(message.payload))

        client.on_connect, client.on_message = on_connect, on_message
        client.connect_async(args.host, args.port, keepalive=30)
        client.loop_start()
        runners.append(runner)

    stop = threading.Event()
    for name in ("SIGINT", "SIGTERM"):
        signal.signal(getattr(signal, name), lambda *_: stop.set())
    log.info("simulating %d controllers against %s:%s at %gx speed", len(runners), args.host, args.port, args.speed)
    tick = 0.5
    previous = time.monotonic()
    while not stop.wait(tick):
        now = time.monotonic()
        elapsed, previous = now - previous, now
        for runner in runners:
            with runner.lock:
                device = runner.device
                was_offline = device.offline_until is not None
                steps = max(1, round(args.speed))
                for _ in range(steps):
                    device.step(elapsed * args.speed / steps)
                if device.offline_until is not None and not was_offline:
                    runner.client.publish(f"{device.prefix}/status", "offline", qos=1, retain=True)
    for runner in runners:
        runner.client.publish(f"{runner.device.prefix}/status", "offline", qos=1, retain=True)
        runner.client.disconnect()
        runner.client.loop_stop()


if __name__ == "__main__":
    main()
