"""Pure control logic: readings + settings + time -> desired state per output role."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .models import Band, Circulation, Humidity, Light, RoomSettings, Uv

MIN_SWITCH_S = {"humidifier": 20, "fresh_air": 30, "exhaust": 30, "heater": 60, "cooler": 180, "dehumidifier": 180}
INFLOW_START_MARGIN = 1.0
INFLOW_STOP_MARGIN = 0.3
# Decisions that follow a clock or a missing reading, not a noisy value: they switch at once.
FIRM = frozenset(
    {"disabled", "no_data", "interval", "fallback_interval", "fallback_wait", "max_run_pause", "schedule", "always_on"}
)


@dataclass
class Readings:
    temperature: float | None = None
    humidity: float | None = None
    co2: float | None = None
    inflow_temperature: float | None = None


@dataclass
class Decision:
    on: bool
    code: str
    params: dict = field(default_factory=dict)


@dataclass
class RoomMemory:
    latches: dict[str, bool] = field(default_factory=dict)
    humidifier_since: float | None = None
    humidifier_pause_until: float = 0.0
    humidifier_paused_at: float | None = None


def interval_active(epoch: float, on_s: float, every_s: float, offset: float = 0.0) -> bool:
    if on_s <= 0 or every_s <= 0:
        return False
    if on_s >= every_s:
        return True
    return (epoch + offset) % every_s < on_s


def schedule_active(now: datetime, on_time: str, duration: timedelta) -> bool:
    if duration <= timedelta(0):
        return False
    if duration >= timedelta(hours=24):
        return True
    hour, minute = (int(part) for part in on_time.split(":"))
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0)
    elapsed = (now.timestamp() - s.timestamp() for s in (start, start - timedelta(days=1)))
    return any(0 <= seconds < duration.total_seconds() for seconds in elapsed)


def _latch_raise(mem: RoomMemory, key: str, value: float, on_below: float, off_at: float) -> bool:
    on = mem.latches.get(key, False)
    if value < on_below:
        on = True
    elif value >= off_at:
        on = False
    mem.latches[key] = on
    return on


def _latch_lower(mem: RoomMemory, key: str, value: float, on_above: float, off_at: float) -> bool:
    on = mem.latches.get(key, False)
    if value > on_above:
        on = True
    elif value <= off_at:
        on = False
    mem.latches[key] = on
    return on


def _raise(band: Band, value: float | None, mem: RoomMemory, key: str) -> Decision:
    if not band.enabled or value is None:
        mem.latches[key] = False
        return Decision(False, "disabled" if not band.enabled else "no_data")
    on = _latch_raise(mem, key, value, band.raise_on, band.mid)
    return Decision(on, "below" if on else "satisfied", {"value": value, "on": band.raise_on, "off": band.mid})


def _lower(band: Band, value: float | None, mem: RoomMemory, key: str) -> Decision:
    if not band.enabled or value is None:
        mem.latches[key] = False
        return Decision(False, "disabled" if not band.enabled else "no_data")
    on = _latch_lower(mem, key, value, band.lower_on, band.mid)
    return Decision(on, "above" if on else "satisfied", {"value": value, "on": band.lower_on, "off": band.mid})


def _humidifier(
    h: Humidity, value: float | None, mem: RoomMemory, mono: float, epoch: float, offset: float
) -> Decision:
    def interval() -> bool:
        return interval_active(epoch, h.interval_on_s, h.interval_every_min * 60, offset)

    closed_loop = False
    if h.mode == "off":
        decision = Decision(False, "disabled")
    elif h.mode == "interval":
        decision = Decision(interval(), "interval", {"on_s": h.interval_on_s, "every_min": h.interval_every_min})
    elif not h.enabled:
        decision = Decision(False, "disabled")
    elif value is None:
        if h.fallback == "interval":
            decision = Decision(interval(), "fallback_interval")
        else:
            decision = Decision(False, "no_data")
    else:
        closed_loop = True
        on = _latch_raise(mem, "humidifier", value, h.raise_on, h.mid)
        decision = Decision(on, "below" if on else "satisfied", {"value": value, "on": h.raise_on, "off": h.mid})
    if not closed_loop:
        mem.latches["humidifier"] = False

    if not closed_loop or h.max_run_min <= 0:
        mem.humidifier_since = None
        mem.humidifier_pause_until = 0.0
        return decision
    if mono < mem.humidifier_pause_until:
        return Decision(False, "max_run_pause", {"remaining_s": mem.humidifier_pause_until - mono})
    if not decision.on:
        mem.humidifier_since = None
        return decision
    if mem.humidifier_since is None:
        mem.humidifier_since = mono
    elif mono - mem.humidifier_since >= h.max_run_min * 60:
        mem.humidifier_since = None
        mem.humidifier_pause_until = mono + h.pause_min * 60
        mem.humidifier_paused_at = mono
        return Decision(False, "max_run_pause", {"remaining_s": h.pause_min * 60})
    return decision


def _vent_temperature(s: RoomSettings, r: Readings, mem: RoomMemory) -> Decision | None:
    t = s.temperature
    room, inflow = r.temperature, r.inflow_temperature
    if not (t.enabled and t.vent_assist) or room is None or inflow is None:
        mem.latches["vent_cool"] = mem.latches["vent_heat"] = False
        return None
    if mem.latches.get("vent_cool"):
        cool = room > t.mid and inflow < room - INFLOW_STOP_MARGIN
    else:
        cool = room > t.lower_on and inflow < room - INFLOW_START_MARGIN
    if mem.latches.get("vent_heat"):
        heat = room < t.mid and inflow > room + INFLOW_STOP_MARGIN
    else:
        heat = room < t.raise_on and inflow > room + INFLOW_START_MARGIN
    mem.latches["vent_cool"], mem.latches["vent_heat"] = cool, heat
    if cool or heat:
        return Decision(True, "cooling" if cool else "heating", {"value": room, "inflow": inflow})
    return None


def _ventilation(s: RoomSettings, r: Readings, mem: RoomMemory, epoch: float, offset: float) -> Decision:
    c, v = s.co2, s.ventilation
    blind = False
    if c.enabled and c.control:
        if r.co2 is None:
            mem.latches["vent_co2"] = False
            blind = True
            if interval_active(epoch, v.fallback_on_min * 60, v.fallback_every_min * 60, offset):
                return Decision(True, "fallback_interval")
        elif _latch_lower(mem, "vent_co2", r.co2, c.lower_on, c.mid):
            return Decision(True, "co2_high", {"value": r.co2, "on": c.lower_on, "off": c.mid})
    else:
        mem.latches["vent_co2"] = False
    if decision := _vent_temperature(s, r, mem):
        return decision
    if v.interval_enabled and interval_active(epoch, v.interval_on_min * 60, v.interval_every_min * 60, offset):
        return Decision(True, "interval", {"on_min": v.interval_on_min, "every_min": v.interval_every_min})
    if blind:
        return Decision(False, "fallback_wait")
    params = {"value": r.co2, "on": c.lower_on, "off": c.mid} if c.enabled and c.control and r.co2 is not None else {}
    return Decision(False, "idle", params)


def _light(light: Light, wall: datetime) -> Decision:
    if light.mode == "off":
        return Decision(False, "disabled")
    if light.mode == "on":
        return Decision(True, "always_on")
    on = schedule_active(wall, light.on_time, timedelta(hours=light.hours))
    return Decision(on, "schedule", {"from": light.on_time, "hours": light.hours})


def _uv(uv: Uv, wall: datetime, ventilating: bool) -> Decision:
    if uv.mode == "off":
        return Decision(False, "disabled")
    if uv.mode == "with_ventilation":
        return Decision(ventilating, "with_ventilation")
    on = schedule_active(wall, uv.on_time, timedelta(minutes=uv.minutes))
    return Decision(on, "schedule", {"from": uv.on_time, "minutes": uv.minutes})


def _circulation(circ: Circulation, epoch: float, offset: float, humidifying: bool) -> Decision:
    if circ.mode == "off":
        return Decision(False, "disabled")
    if circ.mode == "on":
        return Decision(True, "always_on")
    if circ.mode == "with_humidifier":
        return Decision(humidifying, "with_humidifier")
    on = interval_active(epoch, circ.on_min * 60, circ.every_min * 60, offset)
    return Decision(on, "interval", {"on_min": circ.on_min, "every_min": circ.every_min})


def decide(
    s: RoomSettings, r: Readings, mem: RoomMemory, mono: float, wall: datetime, offset: float = 0.0
) -> dict[str, Decision]:
    epoch = wall.timestamp()
    humidifier = _humidifier(s.humidity, r.humidity, mem, mono, epoch, offset)
    vent = _ventilation(s, r, mem, epoch, offset)
    return {
        "humidifier": humidifier,
        "dehumidifier": _lower(s.humidity, r.humidity, mem, "dehumidifier"),
        "heater": _raise(s.temperature, r.temperature, mem, "heater"),
        "cooler": _lower(s.temperature, r.temperature, mem, "cooler"),
        "fresh_air": vent,
        "exhaust": vent,
        "light": _light(s.light, wall),
        "uv": _uv(s.uv, wall, vent.on),
        "circulation": _circulation(s.circulation, epoch, offset, humidifier.on),
        "manual": Decision(False, "manual_only"),
    }


@dataclass
class Switch:
    on: bool | None = None
    changed: float = 0.0


def debounce(sw: Switch, want: bool, mono: float, min_switch_s: float) -> tuple[bool, float]:
    """Apply the anti short-cycle delay. Returns (state, seconds still to wait)."""
    if sw.on is None:
        sw.on, sw.changed = want, mono - min_switch_s
        return want, 0.0
    if want == sw.on:
        return want, 0.0
    remaining = min_switch_s - (mono - sw.changed)
    if remaining > 0:
        return sw.on, remaining
    sw.on, sw.changed = want, mono
    return want, 0.0


def force(sw: Switch, want: bool, mono: float, min_switch_s: float) -> None:
    if sw.on is None:
        sw.on, sw.changed = want, mono - min_switch_s
    elif sw.on != want:
        sw.on, sw.changed = want, mono
