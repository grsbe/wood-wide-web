"""MQTT contract of the Climatronic firmware (climatronic/components/mqtt_interface)."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

OUTPUT_MAX = 1000
NAME_MAX = 24
PREFIX_MAX = 31

_SENSOR = re.compile(r"^(?P<prefix>.+)/sensors/(?P<name>[^/]+)/state$")
_OUTPUT = re.compile(r"^(?P<prefix>.+)/outputs/(?P<name>[^/]+)/state$")
_STATUS = re.compile(r"^(?P<prefix>.+)/status$")

LIMITS = {
    "temperature": (-40.0, 85.0),
    "humidity": (0.0, 100.0),
    "co2": (0.0, 40000.0),
    "pressure": (300.0, 1100.0),
}
MAX_AGE_S = 7 * 86400


@dataclass(frozen=True)
class SensorMsg:
    prefix: str
    name: str
    values: dict[str, float | None]
    age: float


@dataclass(frozen=True)
class OutputMsg:
    prefix: str
    name: str
    value: int


@dataclass(frozen=True)
class StatusMsg:
    prefix: str
    online: bool


def _number(raw) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return None
    return float(raw)


def _valid_prefix(prefix: str) -> bool:
    return 0 < len(prefix) <= PREFIX_MAX and "+" not in prefix and "#" not in prefix


def parse(topic: str, payload: bytes) -> SensorMsg | OutputMsg | StatusMsg | None:
    if m := _SENSOR.match(topic):
        if not _valid_prefix(m["prefix"]) or len(m["name"]) > NAME_MAX:
            return None
        try:
            data = json.loads(payload)
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        values = {}
        for metric, (lo, hi) in LIMITS.items():
            value = _number(data.get(metric))
            values[metric] = value if value is not None and lo <= value <= hi else None
        age = _number(data.get("age"))
        if age is None or not 0 <= age <= MAX_AGE_S:
            return None
        return SensorMsg(m["prefix"], m["name"], values, age)
    if m := _OUTPUT.match(topic):
        text = payload.decode("ascii", "replace").strip()
        if not _valid_prefix(m["prefix"]) or len(m["name"]) > NAME_MAX or not text.isdigit() or len(text) > 4:
            return None
        value = int(text)
        return OutputMsg(m["prefix"], m["name"], value) if value <= OUTPUT_MAX else None
    if m := _STATUS.match(topic):
        text = payload.decode("ascii", "replace").strip()
        if not _valid_prefix(m["prefix"]) or text not in ("online", "offline"):
            return None
        return StatusMsg(m["prefix"], text == "online")
    return None


def set_topic(prefix: str, name: str) -> str:
    return f"{prefix}/outputs/{name}/set"


def alive_topic(prefix: str) -> str:
    return f"{prefix}/outputs/alive/set"


def set_payload(value: int) -> str:
    return str(max(0, min(OUTPUT_MAX, int(value))))
