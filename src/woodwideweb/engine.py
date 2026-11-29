"""Runtime core: live state, the control tick, actuation and alarm conditions."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import sqlite3
import statistics
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from zoneinfo import ZoneInfo

import httpx

from . import __version__, backup
from .alerts import AlertManager, Condition, Notifier
from .config import Config
from .control import FIRM, MIN_SWITCH_S, Decision, Readings, RoomMemory, Switch, debounce, decide, force
from .db import Database, add_log, get_json
from .history import insert_samples, prune, rollup
from .i18n import number, quantity, tr
from .models import METRICS, VENT_ROLES, RoomSettings, SystemSettings
from .protocol import SensorMsg, StatusMsg, alive_topic, parse, set_payload, set_topic
from .seed import seed

log = logging.getLogger(__name__)

RESEND_S = 5.0
MISMATCH_GRACE_S = 20.0
MISMATCH_DELAY_S = 30.0
STALE_DELAY_S = 180.0
OFFLINE_DELAY_S = 120.0
WATCHDOG_TEST_S = 75.0
SHORT_ALIVE_S = 12
RELEASE_ATTEMPTS = 12
RELEASE_GIVE_UP_S = 600.0
UNSTABLE_WINDOW_S = 1800.0
UNSTABLE_DROPS = 3
UNSTABLE_CRITICAL_S = 600.0
NOTIFY_FAIL_S = 600.0
STEP_FAIL_S = 120.0
RESERVED_OUTPUT = "alive"
MAX_DEVICES = 64
MAX_SENSORS = 32
MAX_OUTPUTS = 16
LATCH_OF_ROLE = {
    "humidifier": "humidifier",
    "dehumidifier": "dehumidifier",
    "heater": "heater",
    "cooler": "cooler",
    "fresh_air": "vent_co2",
    "exhaust": "vent_co2",
}
CONTROLLED_BY = {
    "temperature": ("heater", "cooler"),
    "humidity": ("humidifier", "dehumidifier"),
    "co2": VENT_ROLES,
}
OUTPUT_HINTS = (
    ("dehumidifier", ("dehum", "entfeucht")),
    ("humidifier", ("humid", "befeucht", "nebel", "fog")),
    ("uv", ("uv",)),
    ("light", ("light", "licht", "lamp", "led")),
    ("exhaust", ("outlet", "exhaust", "abluft")),
    ("fresh_air", ("inlet", "inflow", "hepa", "zuluft", "fresh", "frisch")),
    ("circulation", ("circ", "umluft")),
    ("heater", ("heat", "heiz")),
    ("cooler", ("cool", "kühl", "kuehl")),
)
SENSOR_HINTS = (
    ("inflow", ("inflow", "inlet", "zuluft")),
    ("ambient", ("ambient", "aussen", "außen", "outside", "outdoor")),
)


class Clock:
    def time(self) -> float:
        return time.time()

    def mono(self) -> float:
        return time.monotonic()


class Transport(Protocol):
    connected: bool

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool: ...

    def flush(self, timeout: float = 2.0) -> None: ...


@dataclass
class Device:
    id: int
    prefix: str
    name: str | None = None
    status: bool | None = None
    last_mono: float | None = None
    last_wall: float | None = None
    interval: float = 2.0
    alive_mono: float = -1e9
    was_online: bool = False
    link: bool | None = None
    drops: deque = field(default_factory=deque)
    test: dict | None = None
    test_result: dict | None = None

    @property
    def title(self) -> str:
        return self.name or self.prefix


@dataclass
class Sensor:
    id: int
    device_id: int
    name: str
    label: str | None = None
    room_id: int | None = None
    role: str = "room"
    use_temperature: bool = True
    use_humidity: bool = True
    use_co2: bool = True
    caps: set[str] = field(default_factory=set)
    values: dict[str, float | None] = field(default_factory=dict)
    measured_mono: float | None = None
    measured_wall: float | None = None
    seen_mono: float | None = None

    @property
    def title(self) -> str:
        return self.label or self.name

    def fresh(self, mono: float, fresh_s: float) -> bool:
        return self.measured_mono is not None and mono - self.measured_mono <= fresh_s

    def value(self, metric: str, mono: float, fresh_s: float) -> float | None:
        return self.values.get(metric) if self.fresh(mono, fresh_s) else None


@dataclass
class Output:
    id: int
    device_id: int
    name: str
    label: str | None = None
    room_id: int | None = None
    role: str = "none"
    kind: str = "switch"
    on_level: int = 100
    mode: str = "auto"
    manual_level: int = 100
    override_until: int | None = None
    min_switch_s: int | None = None
    reported: int | None = None
    reported_mono: float | None = None
    desired: int | None = None
    decision: Decision | None = None
    sent_value: int | None = None
    sent_mono: float = -1e9
    target_mono: float = 0.0
    target_from: int | None = None
    adopted: bool = False
    stuck: tuple[int, int, float] | None = None
    switch: Switch = field(default_factory=Switch)
    acc_sum: float = 0.0
    acc_n: int = 0

    @property
    def title(self) -> str:
        return self.label or self.name

    @property
    def managed(self) -> bool:
        return self.role != "none" and self.room_id is not None and self.name != RESERVED_OUTPUT


@dataclass
class Release:
    prefix: str
    name: str
    since: float
    sent_mono: float = -1e9
    attempts: int = 0


@dataclass
class Room:
    id: int
    name: str
    kind: str
    sort: int
    active: bool
    x: float | None
    y: float | None
    w: float | None
    h: float | None
    settings: RoomSettings
    profile_id: int | None = None
    phase_index: int | None = None
    phase_started_at: int | None = None
    snooze_until: int | None = None
    mem: RoomMemory = field(default_factory=RoomMemory)
    readings: Readings = field(default_factory=Readings)
    detail: dict = field(default_factory=dict)
    error: str | None = None
    settings_error: str | None = None


def guess_output_role(name: str) -> str:
    lowered = name.lower()
    return next((role for role, hints in OUTPUT_HINTS if any(h in lowered for h in hints)), "none")


def guess_sensor_role(name: str) -> str:
    lowered = name.lower()
    return next((role for role, hints in SENSOR_HINTS if any(h in lowered for h in hints)), "room")


def _read_config(conn: sqlite3.Connection) -> dict:
    tables = ("rooms", "devices", "sensors", "outputs", "profiles")
    data = {t: [dict(row) for row in conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in tables}
    data["system"] = get_json(conn, "settings", "system", {})
    return data


def _parse_settings(raw: str, where: str) -> tuple[RoomSettings, str | None]:
    try:
        return RoomSettings.model_validate(json.loads(raw)), None
    except ValueError as error:
        details = error.errors()[:3] if hasattr(error, "errors") else []
        text = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in details) or str(error)
        log.error("invalid settings stored for %s, its outputs stay off: %s", where, text)
        return RoomSettings(), text[:300]


class Engine:
    def __init__(
        self,
        cfg: Config,
        db: Database,
        transport: Transport,
        clock: Clock | None = None,
        notifier: Notifier | None = None,
    ):
        self.cfg = cfg
        self.db = db
        self.transport = transport
        self.clock = clock or Clock()
        self.tz = ZoneInfo(cfg.timezone)
        self.lang = cfg.language
        self.system = SystemSettings()
        self.notifier = notifier or Notifier(lambda: self.system.notify, cfg.public_url)
        self.alerts = AlertManager(db, self.notifier.notify, lambda: self.system.notify, cfg.language)
        self.rooms: dict[int, Room] = {}
        self.devices: dict[int, Device] = {}
        self.sensors: dict[int, Sensor] = {}
        self.outputs: dict[int, Output] = {}
        self.profiles: dict[int, dict] = {}
        self._by_prefix: dict[str, Device] = {}
        self._sensor_key: dict[tuple[int, str], Sensor] = {}
        self._output_key: dict[tuple[int, str], Output] = {}
        self.started_mono = self.clock.mono()
        self.started_wall = self.clock.time()
        self.ready = False
        self.tick_mono: float | None = None
        self.ticks = 0
        self.tick_errors = 0
        self.bad_messages = 0
        self.snapshot: dict = {}
        self.backup_error: str | None = None
        self.last_backup: str | None = None
        self.disk_free: int | None = None
        self.recovery_acked = False
        self._bucket: int | None = None
        self._mqtt_down_mono: float | None = self.started_mono
        self._db_errors = 0
        self._db_error_mono = -1e9
        self._releases: dict[tuple[str, str], Release] = {}
        self._bad_topics: set[str] = set()
        self._notify_fail_mono: float | None = None
        self._step_fail_mono = -1e9
        self._step_error: str | None = None
        self._wake: asyncio.Event | None = None
        self._last = {"rollup": 0.0, "prune": 0.0, "seen": 0.0, "heartbeat": 0.0, "backup_day": ""}

    def load(self) -> None:
        self.db.call(seed)
        data = self.db.call(_read_config)
        self.system = SystemSettings.model_validate(data["system"] or {})
        for row in data["rooms"]:
            row["settings"], row["settings_error"] = _parse_settings(row["settings"], f"room {row['id']}")
            row["active"] = bool(row["active"])
            self.rooms[row["id"]] = Room(**row)
        for row in data["devices"]:
            device = Device(id=row["id"], prefix=row["prefix"], name=row["name"], last_wall=row["last_seen_at"])
            self.devices[device.id] = self._by_prefix[device.prefix] = device
        for row in data["sensors"]:
            row.pop("created_at")
            row["caps"] = {c for c in row["caps"].split(",") if c}
            for flag in ("use_temperature", "use_humidity", "use_co2"):
                row[flag] = bool(row[flag])
            sensor = Sensor(**row)
            self.sensors[sensor.id] = self._sensor_key[(sensor.device_id, sensor.name)] = sensor
        for row in data["outputs"]:
            row.pop("created_at")
            output = Output(**row)
            self.outputs[output.id] = self._output_key[(output.device_id, output.name)] = output
        for row in data["profiles"]:
            row["phases"] = json.loads(row["phases"])
            self.profiles[row["id"]] = row
        self.db.call(lambda conn: self.alerts.load(conn, self.clock.mono()))
        self.db.submit(add_log, int(self.clock.time()), "system", tr(self.lang, "log.started", version=__version__))

    # ---- incoming MQTT ----------------------------------------------------------------------

    def on_connection(self, connected: bool) -> None:
        if connected:
            self._mqtt_down_mono = None
            for output in self.outputs.values():
                output.sent_value = None
            for device in self.devices.values():
                device.alive_mono = -1e9
        elif self._mqtt_down_mono is None:
            self._mqtt_down_mono = self.clock.mono()
        self.wake()

    def on_message(self, topic: str, payload: bytes) -> None:
        message = parse(topic, payload)
        if message is None:
            self.bad_messages += 1
            if topic not in self._bad_topics and len(self._bad_topics) < 50:
                self._bad_topics.add(topic)
                log.warning("ignoring message on %s: topic or payload not understood", topic)
            return
        if isinstance(message, StatusMsg) and not message.online and message.prefix not in self._by_prefix:
            return
        device = self._device(message.prefix)
        if device is None:
            return
        mono, wall = self.clock.mono(), self.clock.time()
        if isinstance(message, StatusMsg):
            device.status = message.online
            if message.online:
                device.last_mono, device.last_wall = mono, wall
            return
        device.status = True
        device.last_mono, device.last_wall = mono, wall
        if isinstance(message, SensorMsg):
            sensor = self._sensor(device, message.name)
            if sensor is None:
                return
            self._pace(device, sensor.seen_mono, mono)
            sensor.seen_mono = mono
            sensor.values = message.values
            sensor.measured_mono, sensor.measured_wall = mono - message.age, wall - message.age
            new_caps = {m for m, v in message.values.items() if v is not None} - sensor.caps
            if new_caps:
                sensor.caps |= new_caps
                self.db.submit(_update, "sensors", sensor.id, {"caps": ",".join(sorted(sensor.caps))})
        else:
            output = self._output(device, message.name)
            if output is None:
                return
            self._pace(device, output.reported_mono, mono)
            output.reported, output.reported_mono = message.value, mono

    def _pace(self, device: Device, previous: float | None, mono: float) -> None:
        if previous is not None and mono - previous <= max(self.system.device_timeout_s, 3 * device.interval):
            device.interval = max(0.5, min(120.0, 0.8 * device.interval + 0.2 * (mono - previous)))

    def _device(self, prefix: str) -> Device | None:
        device = self._by_prefix.get(prefix)
        if device or len(self.devices) >= MAX_DEVICES:
            return device
        now = int(self.clock.time())
        summary = tr(self.lang, "log.device_new", device=prefix)
        try:
            device_id = self.db.call(_insert_device, prefix, now, summary)
        except sqlite3.Error:
            log.exception("could not register device %s", prefix)
            return None
        device = Device(id=device_id, prefix=prefix)
        self.devices[device_id] = self._by_prefix[prefix] = device
        log.info("discovered controller %s", prefix)
        return device

    def _auto_room(self, device: Device) -> int | None:
        prefix = self.cfg.auto_assign_prefix
        if not prefix or not device.prefix.startswith(prefix):
            return None
        match = re.search(r"(\d+)\D*$", device.prefix)
        room_id = int(match.group(1)) if match else None
        return room_id if room_id in self.rooms else None

    def _sensor(self, device: Device, name: str) -> Sensor | None:
        sensor = self._sensor_key.get((device.id, name))
        if sensor or sum(1 for s in self.sensors.values() if s.device_id == device.id) >= MAX_SENSORS:
            return sensor
        room_id = self._auto_room(device)
        role = guess_sensor_role(name) if room_id else "room"
        row = {
            "device_id": device.id,
            "name": name,
            "room_id": room_id,
            "role": role,
            "created_at": int(self.clock.time()),
        }
        try:
            sensor_id = self.db.call(_insert, "sensors", row)
        except sqlite3.Error:
            log.exception("could not register sensor %s/%s", device.prefix, name)
            return None
        sensor = Sensor(id=sensor_id, device_id=device.id, name=name, room_id=room_id, role=role)
        self.sensors[sensor_id] = self._sensor_key[(device.id, name)] = sensor
        return sensor

    def _output(self, device: Device, name: str) -> Output | None:
        output = self._output_key.get((device.id, name))
        if output or sum(1 for o in self.outputs.values() if o.device_id == device.id) >= MAX_OUTPUTS:
            return output
        room_id = self._auto_room(device)
        role = guess_output_role(name) if room_id else "none"
        row = {
            "device_id": device.id,
            "name": name,
            "room_id": room_id,
            "role": role,
            "created_at": int(self.clock.time()),
        }
        try:
            output_id = self.db.call(_insert, "outputs", row)
        except sqlite3.Error:
            log.exception("could not register output %s/%s", device.prefix, name)
            return None
        output = Output(id=output_id, device_id=device.id, name=name, room_id=room_id, role=role)
        self.outputs[output_id] = self._output_key[(device.id, name)] = output
        return output

    # ---- control tick -----------------------------------------------------------------------

    def online(self, device: Device, mono: float) -> bool:
        if device.status is False or device.last_mono is None:
            return False
        return mono - device.last_mono <= max(self.system.device_timeout_s, 3 * device.interval)

    def room_sensors(self, room_id: int) -> list[Sensor]:
        return [s for s in self.sensors.values() if s.room_id == room_id and s.role != "none"]

    def room_outputs(self, room_id: int) -> list[Output]:
        return [o for o in self.outputs.values() if o.room_id == room_id and o.role != "none"]

    def tick(self) -> None:
        mono, wall = self.clock.mono(), self.clock.time()
        local = datetime.fromtimestamp(wall, self.tz)
        if not self.ready and mono - self.started_mono >= self.cfg.warmup_s:
            self._seed_latches()
            self.ready = True
        self._expire_overrides(wall)
        conditions: list[Condition] = []
        for room in self.rooms.values():
            try:
                if room.settings_error:
                    room.readings, room.detail = self._aggregate(room, mono)
                    self._halt(room, "settings", "settings_invalid", room.settings_error, conditions)
                    continue
                self._control_room(room, mono, wall, local, conditions)
                room.error = None
            except Exception as error:
                text = f"{type(error).__name__}: {error}"
                if text != room.error:
                    log.exception("control failed for room %s", room.name)
                room.error = text
                self._halt(room, "error", "control_error", text, conditions)
        self._run_watchdog_tests(mono, wall)
        if self.ready:
            self._actuate(mono)
        self.tick_mono = mono
        self.ticks += 1
        for step in (
            lambda: self._device_conditions(mono, wall, conditions),
            lambda: self._system_conditions(mono, conditions),
            lambda: self.alerts.update(conditions, mono, wall),
            lambda: self._sample(mono, wall),
            lambda: self._publish_snapshot(mono, wall),
        ):
            try:
                step()
            except Exception as error:
                self.tick_errors += 1
                text = f"{type(error).__name__}: {error}"
                if text != self._step_error or mono - self._step_fail_mono > 600:
                    log.exception("tick step failed")
                self._step_error, self._step_fail_mono = text, mono

    def _halt(self, room: Room, key: str, kind: str, error: str, conditions: list[Condition]) -> None:
        for output in self.room_outputs(room.id):
            output.desired, output.decision = 0, Decision(False, "error")
        if room.active or kind == "control_error":
            conditions.append(self._condition(f"room:{room.id}:{key}", kind, "critical", room=room, error=error))

    def _seed_latches(self) -> None:
        for output in self.outputs.values():
            room = self.rooms.get(output.room_id)
            key = LATCH_OF_ROLE.get(output.role)
            if room and key and output.reported is not None and output.reported > 500:
                room.mem.latches[key] = True

    def _expire_overrides(self, wall: float) -> None:
        for output in self.outputs.values():
            if output.mode != "auto" and output.override_until is not None and wall >= output.override_until:
                output.mode, output.override_until = "auto", None
                summary = tr(self.lang, "log.override_expired", output=output.title)
                self.db.submit(
                    _set_mode, output.id, "auto", output.manual_level, None, int(wall), summary, output.room_id, None
                )

    def _aggregate(self, room: Room, mono: float) -> tuple[Readings, dict]:
        fresh_s = self.system.fresh_s
        sensors = self.room_sensors(room.id)
        readings, detail = Readings(), {}
        for metric in METRICS:
            sources = [s for s in sensors if s.role == "room" and getattr(s, f"use_{metric}") and metric in s.caps]
            values = [v for s in sources if (v := s.value(metric, mono, fresh_s)) is not None]
            setattr(readings, metric, statistics.median(values) if values else None)
            detail[metric] = {
                "sources": len(sources),
                "valid": len(values),
                "spread": max(values) - min(values) if len(values) > 1 else 0.0,
            }
        inflow = [v for s in sensors if s.role == "inflow" and (v := s.value("temperature", mono, fresh_s)) is not None]
        readings.inflow_temperature = statistics.median(inflow) if inflow else None
        return readings, detail

    def _control_room(self, room: Room, mono: float, wall: float, local: datetime, conditions: list[Condition]) -> None:
        room.readings, room.detail = self._aggregate(room, mono)
        decisions = decide(room.settings, room.readings, room.mem, mono, local, offset=room.id * 97.0)
        for output in self.room_outputs(room.id):
            output.desired, output.decision = self._resolve(output, decisions[output.role], room, mono)
        if room.active:
            self._room_conditions(room, mono, wall, conditions)

    def _resolve(self, output: Output, decision: Decision, room: Room, mono: float) -> tuple[int, Decision]:
        if output.mode != "auto":
            output.switch = Switch()
            if output.mode == "off":
                return 0, Decision(False, "manual_off", {"until": output.override_until})
            level = output.manual_level if output.kind == "pwm" else 100
            return level * 10, Decision(True, "manual_on", {"until": output.override_until})
        if not room.active:
            output.switch = Switch()
            return 0, Decision(False, "room_inactive")
        min_switch = output.min_switch_s if output.min_switch_s is not None else MIN_SWITCH_S.get(output.role, 0)
        if decision.code in FIRM:
            force(output.switch, decision.on, mono, min_switch)
            state = decision.on
        else:
            state, wait = debounce(output.switch, decision.on, mono, min_switch)
            if state != decision.on:
                decision = Decision(state, "min_switch", {"remaining_s": wait, "next": decision.code})
        level = output.on_level if output.kind == "pwm" else 100
        return (level * 10 if state else 0), decision

    def _actuate(self, mono: float) -> None:
        for device in self.devices.values():
            online = self.online(device, mono)
            outputs = [o for o in self.outputs.values() if o.device_id == device.id and o.managed]
            if online and not device.was_online:
                for output in outputs:
                    output.sent_value = None
            device.was_online = online
            if not online or device.test or not outputs:
                continue
            grace = max(MISMATCH_GRACE_S, 3 * device.interval)
            for output in outputs:
                if output.desired is None:
                    continue
                want = output.desired
                changing = output.sent_value != want
                self._judge(output, mono, 3 * device.interval + 2 if changing else grace, changing)
                since = mono - output.sent_mono
                due = (
                    changing
                    or since >= self.cfg.refresh_interval_s
                    or (output.reported is not None and output.reported != want and since >= RESEND_S)
                )
                if due and self.transport.publish(set_topic(device.prefix, output.name), set_payload(want), qos=1):
                    if changing:
                        output.target_mono, output.target_from, output.adopted = mono, output.reported, False
                    output.sent_value, output.sent_mono = want, mono
            beat = self.cfg.alive_interval_s - self.cfg.control_interval_s
            if mono - device.alive_mono >= beat and self.transport.publish(alive_topic(device.prefix), "1"):
                device.alive_mono = mono
        self._finish_releases(mono)

    @staticmethod
    def _judge(output: Output, mono: float, grace: float, outgoing: bool) -> None:
        """Latch whether the controller follows its commands.

        A report that merely equals the command proves nothing: with the mode switch on OFF every "off" matches.
        The latch ends only when the output moved to the commanded value, under the command it had ignored or
        under a later one that asked for a change. A command about to be replaced counts as ignored only if
        it was never followed.
        """
        if output.sent_value is None or output.reported is None or (output.reported_mono or 0) < output.target_mono:
            return
        if output.reported == output.sent_value:
            output.adopted = True
            moved = output.target_from != output.sent_value
            if output.stuck and (moved or output.stuck[2] == output.target_mono):
                output.stuck = None
        elif mono - output.target_mono >= grace and not (outgoing and output.adopted):
            output.stuck = (output.sent_value, output.reported, output.target_mono)

    def release(self, output: Output) -> None:
        """Hand an output back switched off; the off command is repeated until the controller confirms it."""
        device = self.devices.get(output.device_id)
        if device and (output.sent_value or output.reported or output.reported is None):
            self._releases[(device.prefix, output.name)] = Release(device.prefix, output.name, self.clock.mono())
        output.desired = output.decision = output.sent_value = output.stuck = None
        output.switch = Switch()

    def _finish_releases(self, mono: float) -> None:
        for key, item in list(self._releases.items()):
            device = self._by_prefix.get(item.prefix)
            output = self._output_key.get((device.id, item.name)) if device else None
            if mono - item.since > RELEASE_GIVE_UP_S or (output and output.managed):
                del self._releases[key]
            elif not output or device.test or not self.online(device, mono):
                continue
            elif item.attempts and output.reported == 0 and (output.reported_mono or 0) > item.sent_mono:
                del self._releases[key]
            elif item.attempts >= RELEASE_ATTEMPTS:
                del self._releases[key]
                log.warning("released output %s/%s does not switch off", item.prefix, item.name)
                summary = tr(self.lang, "log.release_failed", output=output.title, device=device.title)
                self.db.submit(add_log, int(self.clock.time()), "system", summary, None, output.room_id)
            elif mono - item.sent_mono >= RESEND_S and self.transport.publish(
                set_topic(item.prefix, item.name), "0", qos=1
            ):
                item.sent_mono, item.attempts = mono, item.attempts + 1

    def mismatch(self, output: Output, device: Device) -> bool:
        return output.stuck is not None and not device.test

    def silent(self, output: Output, device: Device, mono: float) -> bool:
        last = output.reported_mono if output.reported_mono is not None else self.started_mono
        return mono - last > max(self.system.device_timeout_s, 3 * device.interval)

    def controlled(self, room: Room, metric: str, roles: set[str]) -> bool:
        settings = room.settings
        if not settings.band(metric).enabled or not any(r in roles for r in CONTROLLED_BY[metric]):
            return False
        if metric == "humidity":
            return "dehumidifier" in roles or settings.humidity.mode == "auto"
        return metric != "co2" or settings.co2.control

    # ---- alarm conditions -------------------------------------------------------------------

    def _condition(
        self,
        key: str,
        kind: str,
        severity: str,
        delay_s: float = 0.0,
        room: Room | None = None,
        message_key: str | None = None,
        repeat: bool = True,
        many: bool = False,
        message: str | None = None,
        **params,
    ) -> Condition:
        if room is not None:
            params.setdefault("room", room.name)
        return Condition(
            key=key,
            kind=kind,
            severity=severity,
            delay_s=delay_s,
            room_id=room.id if room else None,
            title=tr(self.lang, f"alert.{kind}.title_many" if many else f"alert.{kind}.title", **params),
            message=message or tr(self.lang, f"alert.{message_key or kind}.message", **params),
            repeat=repeat,
        )

    def _sensor_condition(self, room: Room, roles: set[str], mono: float) -> Condition | None:
        """One alarm per room for everything its sensors fail to deliver."""
        lang, fresh_s = self.lang, self.system.fresh_s
        sensors = self.room_sensors(room.id)
        reachable = [
            s for s in sensors if s.caps and (device := self.devices.get(s.device_id)) and self.online(device, mono)
        ]
        reachable_ids = {s.id for s in reachable}
        silent = [s for s in reachable if not s.fresh(mono, fresh_s)]
        missing, unassigned = [], True
        for metric in METRICS:
            if getattr(room.readings, metric) is not None:
                continue
            sources = [s for s in sensors if s.role == "room" and getattr(s, f"use_{metric}") and metric in s.caps]
            if any(s.id in reachable_ids for s in sources):
                missing.append(metric)
                unassigned = False
            elif not sources and self.controlled(room, metric, roles):
                missing.append(metric)
        if not silent and not missing:
            return None
        names = []
        for sensor in silent:
            if sensor.measured_mono is None:
                names.append(sensor.title)
            else:
                minutes = round((mono - sensor.measured_mono) / 60)
                names.append(tr(lang, "alert.sensor_item", sensor=sensor.title, minutes=minutes))
        listing = tr(lang, "alert.sensor_stale.message", sensors=", ".join(names)) if silent else ""
        key = f"room:{room.id}:sensors"
        if not missing:
            return self._condition(
                key,
                "sensor_stale",
                "warning",
                STALE_DELAY_S,
                room,
                many=len(silent) > 1,
                message=listing,
                sensor=silent[0].title,
                count=len(silent),
            )
        controlled = any(self.controlled(room, m, roles) for m in missing)
        first = tr(lang, "alert.nodata.unassigned" if unassigned else "alert.nodata.message")
        parts = [first, tr(lang, "alert.nodata.fallback") if controlled else "", listing]
        return self._condition(
            key,
            "nodata",
            "critical" if controlled else "warning",
            STALE_DELAY_S,
            room,
            message=" ".join(p for p in parts if p),
            metrics=", ".join(tr(lang, f"metric.{m}") for m in missing),
        )

    def _room_conditions(self, room: Room, mono: float, wall: float, conditions: list[Condition]) -> None:
        settings, lang = room.settings, self.lang
        roles = {o.role for o in self.room_outputs(room.id)}
        snoozed = room.snooze_until is not None and wall < room.snooze_until
        sensors = self._sensor_condition(room, roles, mono)
        if sensors:
            conditions.append(sensors)
        for metric in METRICS:
            band, value, detail = settings.band(metric), getattr(room.readings, metric), room.detail[metric]
            label = tr(lang, f"metric.{metric}")
            if value is None:
                continue
            if detail["valid"] > 1 and detail["spread"] > getattr(self.system.spread, metric):
                conditions.append(
                    self._condition(
                        f"room:{room.id}:{metric}:spread",
                        "sensor_spread",
                        "warning",
                        600,
                        room,
                        metric=label,
                        spread=quantity(lang, metric, detail["spread"]),
                        count=detail["valid"],
                    )
                )
            if not band.enabled or not settings.alarms.enabled or snoozed:
                continue
            for side, limit in (("high", band.alarm_high), ("low", band.alarm_low)):
                if limit is None or (value <= limit if side == "high" else value >= limit):
                    continue
                conditions.append(
                    self._condition(
                        f"room:{room.id}:{metric}:{side}",
                        f"climate_{side}",
                        "critical",
                        settings.alarms.delay_min * 60,
                        room,
                        message_key="climate",
                        metric=label,
                        value=quantity(lang, metric, value),
                        limit=quantity(lang, metric, limit),
                    )
                )
        paused_at, humidity = room.mem.humidifier_paused_at, settings.humidity
        recent = paused_at is not None and mono - paused_at < (humidity.max_run_min + humidity.pause_min + 2) * 60
        if recent and "humidifier" in roles:
            value = room.readings.humidity
            conditions.append(
                self._condition(
                    f"room:{room.id}:humidifier:max_run",
                    "humidifier_max_run",
                    "warning",
                    0,
                    room,
                    value=quantity(lang, "humidity", value) if value is not None else "–",
                    minutes=humidity.max_run_min,
                )
            )
        phase = self.phase_info(room, wall)
        if phase and phase["days"] and phase["day"] is not None and phase["day"] > phase["days"]:
            conditions.append(
                self._condition(
                    f"room:{room.id}:phase:{room.profile_id}:{room.phase_index}",
                    "phase_due",
                    "info",
                    0,
                    room,
                    repeat=False,
                    phase=phase["phase"],
                    day=phase["day"],
                    days=number(lang, phase["days"], 0),
                )
            )

    def _device_conditions(self, mono: float, wall: float, conditions: list[Condition]) -> None:
        lang = self.lang
        rooms = sorted(self.rooms.values(), key=lambda r: (r.sort, r.id))
        for device in self.devices.values():
            outputs = [o for o in self.outputs.values() if o.device_id == device.id and o.managed]
            online = self.online(device, mono)
            drops = device.drops
            if device.link and not online:
                drops.append([mono, None])
            elif online and drops and drops[-1][1] is None:
                drops[-1][1] = mono
            device.link = online
            while drops and drops[0][1] is not None and drops[0][1] < mono - UNSTABLE_WINDOW_S:
                drops.popleft()
            used = {o.room_id for o in outputs}
            used |= {s.room_id for s in self.sensors.values() if s.device_id == device.id and s.role != "none"}
            affected = [r for r in rooms if r.active and r.id in used]
            common = {
                "room": affected[0] if len(affected) == 1 else None,
                "device": device.title,
                "rooms": ", ".join(r.name for r in affected),
            }
            unstable = len(drops) >= UNSTABLE_DROPS
            if affected and not online and not (unstable and mono - drops[-1][0] < OFFLINE_DELAY_S):
                minutes = round((wall - device.last_wall) / 60) if device.last_wall else "?"
                conditions.append(
                    self._condition(
                        f"device:{device.id}:offline",
                        "device_offline",
                        "critical",
                        OFFLINE_DELAY_S,
                        minutes=minutes,
                        **common,
                    )
                )
            elif affected and unstable:
                start = mono - UNSTABLE_WINDOW_S
                lost = sum((end if end is not None else mono) - max(begin, start) for begin, end in drops)
                conditions.append(
                    self._condition(
                        f"device:{device.id}:offline",
                        "device_unstable",
                        "critical" if lost >= UNSTABLE_CRITICAL_S else "warning",
                        count=len(drops),
                        minutes=round(lost / 60),
                        **common,
                    )
                )
            if not online:
                continue
            for kind, found in (
                ("output_mismatch", [o for o in outputs if self.mismatch(o, device)]),
                ("output_silent", [o for o in outputs if self.silent(o, device, mono)]),
            ):
                if not found:
                    continue
                room = self.rooms.get(found[0].room_id) if len({o.room_id for o in found}) == 1 else None
                if kind == "output_mismatch":
                    items = [
                        tr(
                            lang,
                            "alert.output_mismatch.item",
                            output=o.title,
                            want=number(lang, o.stuck[0] / 10, 0),
                            have=number(lang, o.stuck[1] / 10, 0),
                        )
                        for o in found
                    ]
                else:
                    items = [o.title for o in found]
                conditions.append(
                    self._condition(
                        f"device:{device.id}:{kind.removeprefix('output_')}",
                        kind,
                        "critical",
                        MISMATCH_DELAY_S,
                        room,
                        many=len(found) > 1 or room is None,
                        output=found[0].title,
                        device=device.title,
                        count=len(found),
                        outputs="; ".join(items),
                    )
                )

    def _system_conditions(self, mono: float, conditions: list[Condition]) -> None:
        if self._mqtt_down_mono is not None and not self.transport.connected:
            conditions.append(
                self._condition(
                    "system:mqtt", "mqtt_down", "critical", 60, minutes=round((mono - self._mqtt_down_mono) / 60)
                )
            )
        if self.db.write_errors != self._db_errors:
            self._db_errors, self._db_error_mono = self.db.write_errors, mono
        if mono - self._db_error_mono < 600:
            conditions.append(self._condition("system:storage", "storage_error", "warning", error=self.db.last_error))
        if self.backup_error:
            conditions.append(self._condition("system:backup", "backup_failed", "warning", error=self.backup_error))
        known = self.alerts.active.get("system:recovered")
        if self.db.recovered_from and not self.recovery_acked:
            conditions.append(
                self._condition(
                    "system:recovered", "db_recovered", "critical", repeat=False, source=self.db.recovered_from
                )
            )
        elif known and known.acked_at is None:
            conditions.append(
                self._condition("system:recovered", "db_recovered", "critical", repeat=False, message=known.message)
            )
        error = self.notifier.last_error
        if error is None:
            self._notify_fail_mono = None
        elif self._notify_fail_mono is None:
            self._notify_fail_mono = mono
        elif mono - self._notify_fail_mono >= NOTIFY_FAIL_S:
            conditions.append(self._condition("system:notify", "notify_failed", "warning", error=error))
        if mono - self._step_fail_mono < STEP_FAIL_S:
            conditions.append(self._condition("system:internal", "internal_error", "critical", error=self._step_error))
        if self.disk_free is not None and self.disk_free < 1_000_000_000:
            conditions.append(
                self._condition("system:disk", "disk_low", "warning", free=number(self.lang, self.disk_free / 1e9, 1))
            )

    # ---- commissioning: alive timeout test --------------------------------------------------

    def start_watchdog_test(self, device: Device) -> str | None:
        mono = self.clock.mono()
        if not self.online(device, mono):
            return "offline"
        watched = [o.id for o in self.outputs.values() if o.device_id == device.id and o.managed and o.reported]
        if not watched:
            return "no_output_on"
        device.test = {"started": mono, "watched": watched}
        device.test_result = None
        return None

    def _run_watchdog_tests(self, mono: float, wall: float) -> None:
        for device in self.devices.values():
            test = device.test
            if not test:
                continue
            elapsed = mono - test["started"]
            watched = [self.outputs[i] for i in test["watched"] if i in self.outputs]
            if not self.online(device, mono) or not watched:
                result, key = {"result": "aborted"}, "log.watchdog_aborted"
            elif all(o.reported == 0 for o in watched) and elapsed < SHORT_ALIVE_S:
                result, key = {"result": "short", "seconds": round(elapsed)}, "log.watchdog_short"
            elif all(o.reported == 0 for o in watched):
                result, key = {"result": "ok", "seconds": round(elapsed)}, "log.watchdog_ok"
            elif elapsed >= WATCHDOG_TEST_S:
                result, key = {"result": "missing"}, "log.watchdog_missing"
            else:
                continue
            device.test, device.test_result = None, {**result, "at": int(wall)}
            for output in watched:
                output.sent_value = None
            device.alive_mono = -1e9
            summary = tr(self.lang, key, device=device.title, seconds=result.get("seconds"))
            self.db.submit(add_log, int(wall), "system", summary, None, None, result)

    # ---- history ----------------------------------------------------------------------------

    def _sample(self, mono: float, wall: float) -> None:
        interval = self.cfg.sample_interval_s
        for output in self.outputs.values():
            device = self.devices.get(output.device_id)
            if output.managed and output.reported is not None and device and self.online(device, mono):
                output.acc_sum += output.reported
                output.acc_n += 1
        bucket = int(wall) // interval * interval
        if self._bucket is None or bucket == self._bucket:
            self._bucket = bucket if self._bucket is None else self._bucket
            return
        self._bucket = bucket
        sensors = [
            (
                s.id,
                bucket,
                s.values.get("temperature"),
                s.values.get("humidity"),
                s.values.get("co2"),
                s.values.get("pressure"),
            )
            for s in self.sensors.values()
            if s.fresh(mono, interval + 5) and any(v is not None for v in s.values.values())
        ]
        outputs = []
        for output in self.outputs.values():
            if output.acc_n:
                outputs.append((output.id, bucket, round(output.acc_sum / output.acc_n, 1)))
            output.acc_sum, output.acc_n = 0.0, 0
        rooms = []
        for room in self.rooms.values():
            r = room.readings
            if r.temperature is None and r.humidity is None and r.co2 is None:
                continue
            bands = []
            for metric in METRICS:
                band = room.settings.band(metric)
                bands += [band.low, band.high] if band.enabled and room.active else [None, None]
            rooms.append((room.id, bucket, r.temperature, r.humidity, r.co2, *bands))
        if sensors or outputs or rooms:
            self.db.submit(insert_samples, sensors, outputs, rooms)

    # ---- snapshot for the UI ----------------------------------------------------------------

    def phase_info(self, room: Room, wall: float) -> dict | None:
        profile = self.profiles.get(room.profile_id)
        if not profile or room.phase_index is None or room.phase_index >= len(profile["phases"]):
            return None
        phase = profile["phases"][room.phase_index]
        day = int((wall - room.phase_started_at) // 86400) + 1 if room.phase_started_at else None
        return {
            "profile_id": profile["id"],
            "profile": profile["name"],
            "phase_index": room.phase_index,
            "phase": phase["name"],
            "phases": len(profile["phases"]),
            "days": phase.get("days"),
            "day": day,
            "started_at": room.phase_started_at,
        }

    def _output_view(self, output: Output, mono: float) -> dict:
        device = self.devices.get(output.device_id)
        online = bool(device and self.online(device, mono))
        watched = online and output.managed and not device.test
        decision = output.decision
        reason = None
        if decision:
            params = {k: round(v, 2) if isinstance(v, float) else v for k, v in decision.params.items()}
            reason = {"code": decision.code, **params}
        return {
            "id": output.id,
            "name": output.name,
            "label": output.title,
            "device_id": output.device_id,
            "room_id": output.room_id,
            "role": output.role,
            "kind": output.kind,
            "on_level": output.on_level,
            "mode": output.mode,
            "manual_level": output.manual_level,
            "override_until": output.override_until,
            "min_switch_s": output.min_switch_s,
            "desired": output.desired,
            "reported": output.reported,
            "on": bool(output.desired) if output.managed else bool(output.reported),
            "reason": reason,
            "online": online,
            "mismatch": {"want": output.stuck[0], "have": output.stuck[1]} if watched and output.stuck else None,
            "silent": bool(watched and self.silent(output, device, mono)),
        }

    def _sensor_view(self, sensor: Sensor, mono: float) -> dict:
        age = round(mono - sensor.measured_mono) if sensor.measured_mono is not None else None
        return {
            "id": sensor.id,
            "name": sensor.name,
            "label": sensor.title,
            "device_id": sensor.device_id,
            "room_id": sensor.room_id,
            "role": sensor.role,
            "caps": sorted(sensor.caps),
            "use": {m: getattr(sensor, f"use_{m}") for m in METRICS},
            "values": sensor.values,
            "age_s": age,
            "stale": not sensor.fresh(mono, self.system.fresh_s),
        }

    def _room_view(self, room: Room, mono: float, wall: float, alerts: list[dict]) -> dict:
        metrics, worst = {}, 0
        configured = False
        for metric in METRICS:
            band, value = room.settings.band(metric), getattr(room.readings, metric)
            detail = room.detail.get(metric, {"sources": 0, "valid": 0, "spread": 0.0})
            status = band.status(value)
            if value is None and not detail["sources"]:
                status = "absent"
            configured = configured or bool(detail["sources"])
            rank = {"alarm_low": 3, "alarm_high": 3, "nodata": 2, "low": 1, "high": 1}.get(status, 0)
            worst = max(worst, rank if band.enabled or status == "nodata" else 0)
            metrics[metric] = {
                "value": None if value is None else round(value, 2),
                "status": status,
                "enabled": band.enabled,
                "low": band.low,
                "high": band.high,
                "alarm_low": band.alarm_low,
                "alarm_high": band.alarm_high,
                "sources": detail["sources"],
                "valid": detail["valid"],
                "spread": round(detail["spread"], 2),
            }
        mine = [a for a in alerts if a["room_id"] == room.id]
        if any(a["severity"] == "critical" for a in mine):
            worst = 3
        elif any(a["severity"] == "warning" for a in mine):
            worst = max(worst, 1)
        if not room.active:
            status = "inactive"
        elif not configured and not mine:
            status = "unconfigured"
        else:
            status = ("ok", "warn", "nodata", "alarm")[worst]
        outputs = sorted(self.room_outputs(room.id), key=lambda o: (o.role, o.id))
        sensors = sorted(self.room_sensors(room.id), key=lambda s: (s.role, s.id))
        return {
            "id": room.id,
            "name": room.name,
            "kind": room.kind,
            "sort": room.sort,
            "active": room.active,
            "layout": {"x": room.x, "y": room.y, "w": room.w, "h": room.h},
            "status": status,
            "metrics": metrics,
            "inflow_temperature": None
            if room.readings.inflow_temperature is None
            else round(room.readings.inflow_temperature, 2),
            "outputs": [self._output_view(o, mono) for o in outputs],
            "sensors": [self._sensor_view(s, mono) for s in sensors],
            "phase": self.phase_info(room, wall),
            "snooze_until": room.snooze_until if room.snooze_until and room.snooze_until > wall else None,
            "error": room.settings_error or room.error,
        }

    def _publish_snapshot(self, mono: float, wall: float) -> None:
        alerts = sorted((a.public() for a in self.alerts.active.values()), key=lambda a: -a["started_at"])
        devices = []
        for device in self.devices.values():
            test = None
            if device.test:
                test = {"elapsed_s": round(mono - device.test["started"]), "limit_s": WATCHDOG_TEST_S}
            devices.append(
                {
                    "id": device.id,
                    "prefix": device.prefix,
                    "name": device.title,
                    "online": self.online(device, mono),
                    "last_seen": device.last_wall,
                    "interval_s": round(device.interval, 1),
                    "test": test,
                    "test_result": device.test_result,
                    "sensors": [self._sensor_view(s, mono) for s in self.sensors.values() if s.device_id == device.id],
                    "outputs": [self._output_view(o, mono) for o in self.outputs.values() if o.device_id == device.id],
                }
            )
        rooms = sorted(self.rooms.values(), key=lambda r: (r.sort, r.id))
        self.snapshot = {
            "ts": wall,
            "rooms": [self._room_view(room, mono, wall, alerts) for room in rooms],
            "devices": devices,
            "alerts": alerts,
            "system": self.health(mono),
        }

    def health(self, mono: float | None = None) -> dict:
        mono = self.clock.mono() if mono is None else mono
        tick_age = None if self.tick_mono is None else round(mono - self.tick_mono, 1)
        return {
            "ok": tick_age is not None and tick_age < 30,
            "version": __version__,
            "ready": self.ready,
            "tick_age_s": tick_age,
            "uptime_s": round(mono - self.started_mono),
            "mqtt": self.transport.connected,
            "mqtt_error": getattr(self.transport, "last_error", None),
            "db_errors": self.db.write_errors,
            "tick_errors": self.tick_errors,
            "bad_messages": self.bad_messages,
            "notify_error": self.notifier.last_error,
            "degraded": mono - self._step_fail_mono < STEP_FAIL_S
            or (self._notify_fail_mono is not None and mono - self._notify_fail_mono >= NOTIFY_FAIL_S),
            "last_backup": self.last_backup,
            "backup_error": self.backup_error,
            "disk_free": self.disk_free,
            "timezone": self.cfg.timezone,
            "language": self.lang,
            "sample_interval_s": self.cfg.sample_interval_s,
        }

    # ---- background work --------------------------------------------------------------------

    def wake(self) -> None:
        if self._wake:
            self._wake.set()

    async def run(self) -> None:
        self._wake = asyncio.Event()
        await asyncio.gather(
            self._control_loop(),
            self._supervise("maintenance", self._maintenance_loop),
            self._supervise("notifier", self.notifier.run),
        )

    @staticmethod
    async def _supervise(name: str, factory) -> None:
        while True:
            try:
                await factory()
            except Exception:
                log.exception("%s task crashed, restarting it", name)
            await asyncio.sleep(5)

    async def _control_loop(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:
                self.tick_errors += 1
                log.exception("control tick failed")
            try:
                await asyncio.wait_for(self._wake.wait(), self.cfg.control_interval_s)
            except TimeoutError:
                pass
            self._wake.clear()

    async def _maintenance_loop(self) -> None:
        while True:
            await asyncio.sleep(20)
            try:
                await self.maintain()
            except Exception:
                log.exception("maintenance failed")

    async def maintain(self) -> None:
        mono, wall = self.clock.mono(), self.clock.time()
        last = self._last
        self.disk_free = shutil.disk_usage(self.cfg.data_dir).free
        if mono - last["rollup"] >= 60:
            last["rollup"] = mono
            while await self.db.run(rollup, int(wall)) >= 86400:
                pass
        if mono - last["prune"] >= 3600:
            last["prune"] = mono
            await self.db.run(prune, int(wall), self.system.raw_retention_days, self.system.rollup_retention_days)
        if mono - last["seen"] >= 300:
            last["seen"] = mono
            seen = [(int(d.last_wall), d.id) for d in self.devices.values() if d.last_wall]
            await self.db.run(lambda conn: conn.executemany("UPDATE devices SET last_seen_at=? WHERE id=?", seen))
        local = datetime.fromtimestamp(wall, self.tz)
        day = local.strftime("%Y-%m-%d")
        if last["backup_day"] != day and local.hour >= self.cfg.backup_hour:
            last["backup_day"] = day
            newest = backup.list_backups(self.cfg.backup_dir)
            if not newest or wall - newest[0]["created_at"] > 20 * 3600:
                await self.make_backup()
        state = self.health(mono)
        if self.cfg.heartbeat_url and mono - last["heartbeat"] >= 60 and state["ok"] and not state["degraded"]:
            last["heartbeat"] = mono
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    await client.get(self.cfg.heartbeat_url)
            except httpx.HTTPError as error:
                log.warning("heartbeat ping failed: %s", error)

    async def make_backup(self) -> str:
        try:
            path = await asyncio.to_thread(backup.create, self.cfg.db_path, self.cfg.backup_dir, self.cfg.backup_keep)
        except Exception as error:
            self.backup_error = f"{type(error).__name__}: {error}"
            log.exception("backup failed")
            raise
        self.backup_error, self.last_backup = None, path.name
        self.db.submit(add_log, int(self.clock.time()), "system", tr(self.lang, "log.backup", name=path.name))
        return path.name

    async def shutdown(self) -> None:
        if self.cfg.shutdown_outputs == "off":
            mono = self.clock.mono()
            for output in self.outputs.values():
                device = self.devices.get(output.device_id)
                if output.managed and device and self.online(device, mono):
                    self.transport.publish(set_topic(device.prefix, output.name), "0", qos=1)
            await asyncio.to_thread(self.transport.flush, 2.0)
        self.db.submit(add_log, int(self.clock.time()), "system", tr(self.lang, "log.stopped"))
        self.db.drain()


def _insert(conn: sqlite3.Connection, table: str, row: dict) -> int:
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    return conn.execute(f"INSERT INTO {table}({columns}) VALUES({marks})", tuple(row.values())).lastrowid


def _insert_device(conn: sqlite3.Connection, prefix: str, now: int, summary: str) -> int:
    device_id = _insert(conn, "devices", {"prefix": prefix, "created_at": now, "last_seen_at": now})
    add_log(conn, now, "mapping", summary)
    return device_id


def _update(conn: sqlite3.Connection, table: str, row_id: int, values: dict) -> None:
    assignments = ", ".join(f"{column}=?" for column in values)
    conn.execute(f"UPDATE {table} SET {assignments} WHERE id=?", (*values.values(), row_id))


def _set_mode(
    conn: sqlite3.Connection,
    output_id: int,
    mode: str,
    level: int,
    until: int | None,
    ts: int,
    summary: str,
    room_id: int | None,
    actor: str | None,
) -> None:
    _update(conn, "outputs", output_id, {"mode": mode, "manual_level": level, "override_until": until})
    add_log(conn, ts, "override", summary, actor, room_id)
