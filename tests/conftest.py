from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from woodwideweb.admin import Admin
from woodwideweb.config import Config
from woodwideweb.db import Database
from woodwideweb.engine import Engine
from woodwideweb.simulator import ROOM_KINDS, SimDevice

NOON = datetime(2026, 6, 1, 12, 0, tzinfo=ZoneInfo("Europe/Berlin")).timestamp()


class FakeClock:
    def __init__(self, wall: float = NOON):
        self.wall = wall
        self.monotonic = 1000.0

    def time(self) -> float:
        return self.wall

    def mono(self) -> float:
        return self.monotonic

    def advance(self, seconds: float) -> None:
        self.wall += seconds
        self.monotonic += seconds


class FakeBroker:
    """In-memory stand-in for Mosquitto that connects the engine and simulated controllers."""

    def __init__(self):
        self.connected = True
        self.engine: Engine | None = None
        self.devices: list[SimDevice] = []
        self.sent: list[tuple[str, str]] = []

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        if not self.connected:
            return False
        self.sent.append((topic, payload))
        for device in self.devices:
            if topic in device.subscriptions:
                device.on_message(topic, payload.encode())
        return True

    def flush(self, timeout: float = 2.0) -> None:
        pass

    def from_device(self, topic: str, payload: str, qos: int, retain: bool) -> None:
        if self.connected and self.engine:
            self.engine.on_message(topic, payload.encode())

    def control(self, device: SimDevice, **command) -> None:
        import json

        device.on_message(f"{device.prefix}/sim", json.dumps(command).encode())
        if "offline" in command:
            self.engine.on_message(f"{device.prefix}/status", b"offline")


class RecordingNotifier:
    def __init__(self):
        self.messages: list[dict] = []
        self.last_error = None

    def notify(self, severity, title, message, tag=None, room_id=None) -> None:
        self.messages.append({"severity": severity, "title": title, "message": message, "tag": tag, "room_id": room_id})

    async def run(self) -> None:
        await asyncio.Event().wait()

    async def test(self, lang: str):
        return None

    def titles(self, tag=None) -> list[str]:
        return [m["title"] for m in self.messages if m["tag"] == tag]


class Harness:
    def __init__(self, tmp_path, **overrides):
        self.clock = FakeClock()
        base = Config(data_dir=tmp_path, backup_dir=tmp_path / "backups", warmup_s=4.0, sample_interval_s=15)
        self.cfg = dataclasses.replace(base, **overrides)
        self.broker = FakeBroker()
        self.notifier = RecordingNotifier()
        self.devices: dict[int, SimDevice] = {}
        self._since_tick = 0.0
        self.start()

    def start(self) -> None:
        self.db = Database(self.cfg.db_path, durable=False)
        self.db.open(self.cfg.backup_dir)
        self.engine = Engine(self.cfg, self.db, self.broker, clock=self.clock, notifier=self.notifier)
        self.engine.load()
        self.broker.engine = self.engine
        self.admin = Admin(self.engine)

    def restart(self) -> None:
        self.db.close()
        self.start()

    def add_device(self, room: int, **kwargs) -> SimDevice:
        kwargs.setdefault("kind", ROOM_KINDS.get(room, "fruiting"))
        device = SimDevice(f"sim_raum{room}", self.broker.from_device, seed=room, **kwargs)
        self.devices[room] = device
        self.broker.devices.append(device)
        device.connect()
        return device

    def run(self, seconds: float, dt: float = 1.0, ticking: bool = True) -> None:
        for _ in range(round(seconds / dt)):
            self.clock.advance(dt)
            for device in self.devices.values():
                device.step(dt)
            self._since_tick += dt
            if ticking and self._since_tick >= self.cfg.control_interval_s:
                self._since_tick = 0.0
                self.engine.tick()

    def do(self, coroutine):
        return asyncio.run(coroutine)

    def room(self, room_id: int) -> dict:
        return next(r for r in self.engine.snapshot["rooms"] if r["id"] == room_id)

    def output(self, room_id: int, role: str) -> dict:
        return next(o for o in self.room(room_id)["outputs"] if o["role"] == role)

    def sim_output(self, room: int, name: str):
        return next(o for o in self.devices[room].outputs if o.name == name)

    def alerts(self) -> dict[str, dict]:
        return {a["key"]: a for a in self.engine.snapshot["alerts"]}

    def close(self) -> None:
        self.db.close()


@pytest.fixture
def harness(tmp_path):
    instance = Harness(tmp_path)
    yield instance
    instance.close()
