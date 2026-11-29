from __future__ import annotations

from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

METRICS = ("temperature", "humidity", "co2")
SENSOR_ROLES = ("room", "inflow", "ambient", "none")
OUTPUT_ROLES = (
    "none",
    "manual",
    "humidifier",
    "fresh_air",
    "exhaust",
    "circulation",
    "light",
    "uv",
    "heater",
    "cooler",
    "dehumidifier",
)
VENT_ROLES = ("fresh_air", "exhaust")
ROOM_KINDS = ("incubation", "pinning", "fruiting", "harvest", "storage", "corridor", "other")

HHMM = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
SensorRole = Literal["room", "inflow", "ambient", "none"]
OutputRole = Literal[
    "none",
    "manual",
    "humidifier",
    "fresh_air",
    "exhaust",
    "circulation",
    "light",
    "uv",
    "heater",
    "cooler",
    "dehumidifier",
]


class Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Band(Model):
    """Target band [low, high] plus optional alarm limits outside of it."""

    min_width: ClassVar[float] = 0.0
    enabled: bool = True
    low: float
    high: float
    alarm_low: float | None = None
    alarm_high: float | None = None

    @model_validator(mode="after")
    def _ordered(self):
        if self.high - self.low < self.min_width:
            raise ValueError(f"high must be at least {self.min_width:g} above low")
        if self.alarm_low is not None and self.alarm_low > self.low:
            raise ValueError("alarm_low must not be above low")
        if self.alarm_high is not None and self.alarm_high < self.high:
            raise ValueError("alarm_high must not be below high")
        return self

    @property
    def mid(self) -> float:
        return (self.low + self.high) / 2

    @property
    def raise_on(self) -> float:
        return self.low + (self.high - self.low) / 4

    @property
    def lower_on(self) -> float:
        return self.high - (self.high - self.low) / 4

    def status(self, value: float | None) -> str:
        if value is None:
            return "nodata"
        if not self.enabled:
            return "neutral"
        if self.alarm_low is not None and value < self.alarm_low:
            return "alarm_low"
        if self.alarm_high is not None and value > self.alarm_high:
            return "alarm_high"
        if value < self.low:
            return "low"
        if value > self.high:
            return "high"
        return "ok"


class Temperature(Band):
    min_width: ClassVar[float] = 0.4
    low: float = Field(12.0, ge=-10, le=50)
    high: float = Field(17.0, ge=-10, le=50)
    alarm_low: float | None = Field(10.0, ge=-20, le=60)
    alarm_high: float | None = Field(19.0, ge=-20, le=60)
    vent_assist: bool = False


class Humidity(Band):
    min_width: ClassVar[float] = 1.0
    low: float = Field(90.0, ge=0, le=100)
    high: float = Field(95.0, ge=0, le=100)
    alarm_low: float | None = Field(85.0, ge=0, le=100)
    alarm_high: float | None = Field(None, ge=0, le=100)
    mode: Literal["auto", "interval", "off"] = "auto"
    interval_on_s: int = Field(60, ge=5, le=3600)
    interval_every_min: int = Field(10, ge=1, le=1440)
    fallback: Literal["off", "interval"] = "off"
    max_run_min: int = Field(30, ge=0, le=1440)
    pause_min: int = Field(5, ge=1, le=240)

    @model_validator(mode="after")
    def _interval(self):
        if self.interval_on_s > self.interval_every_min * 60:
            raise ValueError("interval_on_s must not exceed the interval length")
        return self


class Co2(Band):
    min_width: ClassVar[float] = 40.0
    low: float = Field(600.0, ge=0, le=40000)
    high: float = Field(800.0, ge=0, le=40000)
    alarm_low: float | None = Field(None, ge=0, le=40000)
    alarm_high: float | None = Field(1000.0, ge=0, le=40000)
    control: bool = True


class Ventilation(Model):
    interval_enabled: bool = False
    interval_on_min: float = Field(5.0, ge=0.5, le=1440)
    interval_every_min: int = Field(60, ge=1, le=1440)
    fallback_on_min: float = Field(5.0, ge=0, le=1440)
    fallback_every_min: int = Field(20, ge=1, le=1440)

    @model_validator(mode="after")
    def _interval(self):
        if self.interval_on_min > self.interval_every_min or self.fallback_on_min > self.fallback_every_min:
            raise ValueError("on time must not exceed the interval length")
        return self


class Light(Model):
    mode: Literal["off", "schedule", "on"] = "off"
    on_time: HHMM = "08:00"
    hours: float = Field(12.0, ge=0, le=24)


class Uv(Model):
    mode: Literal["off", "schedule", "with_ventilation"] = "off"
    on_time: HHMM = "03:00"
    minutes: int = Field(30, ge=1, le=1440)


class Circulation(Model):
    mode: Literal["off", "on", "interval", "with_humidifier"] = "off"
    on_min: float = Field(5.0, ge=0.5, le=1440)
    every_min: int = Field(30, ge=1, le=1440)

    @model_validator(mode="after")
    def _interval(self):
        if self.on_min > self.every_min:
            raise ValueError("on time must not exceed the interval length")
        return self


class Alarms(Model):
    enabled: bool = True
    delay_min: int = Field(15, ge=0, le=1440)


class RoomSettings(Model):
    temperature: Temperature = Field(default_factory=Temperature)
    humidity: Humidity = Field(default_factory=Humidity)
    co2: Co2 = Field(default_factory=Co2)
    ventilation: Ventilation = Field(default_factory=Ventilation)
    light: Light = Field(default_factory=Light)
    uv: Uv = Field(default_factory=Uv)
    circulation: Circulation = Field(default_factory=Circulation)
    alarms: Alarms = Field(default_factory=Alarms)

    def band(self, metric: str) -> Band:
        return getattr(self, metric)


class Phase(Model):
    name: str = Field(min_length=1, max_length=80)
    days: float | None = Field(None, ge=0, le=365)
    notes: str = Field("", max_length=4000)
    settings: RoomSettings = Field(default_factory=RoomSettings)


class ProfileIn(Model):
    name: str = Field(min_length=1, max_length=80)
    species: str = Field("", max_length=80)
    description: str = Field("", max_length=4000)
    phases: list[Phase] = Field(min_length=1, max_length=40)


class Notify(Model):
    enabled: bool = False
    server: str = Field("https://ntfy.sh", max_length=300)
    topic: str = Field("", max_length=120)
    token: str = Field("", max_length=300)
    priority_critical: int = Field(5, ge=1, le=5)
    priority_warning: int = Field(3, ge=1, le=5)
    notify_resolved: bool = True
    repeat_hours: float = Field(4.0, ge=0, le=168)
    min_severity: Literal["info", "warning", "critical"] = "info"


class Spread(Model):
    temperature: float = Field(2.0, gt=0, le=20)
    humidity: float = Field(8.0, gt=0, le=50)
    co2: float = Field(300.0, gt=0, le=5000)


class SystemSettings(Model):
    notify: Notify = Field(default_factory=Notify)
    spread: Spread = Field(default_factory=Spread)
    fresh_s: int = Field(120, ge=10, le=3600)
    device_timeout_s: int = Field(30, ge=5, le=600)
    raw_retention_days: int = Field(30, ge=1, le=3650)
    rollup_retention_days: int = Field(0, ge=0, le=36500)


class RoomPatch(Model):
    name: str | None = Field(None, min_length=1, max_length=60)
    kind: Literal["incubation", "pinning", "fruiting", "harvest", "storage", "corridor", "other"] | None = None
    active: bool | None = None
    x: float | None = None
    y: float | None = None
    w: float | None = Field(None, gt=0)
    h: float | None = Field(None, gt=0)


class RoomCreate(Model):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["incubation", "pinning", "fruiting", "harvest", "storage", "corridor", "other"] = "other"


class SettingsUpdate(Model):
    settings: RoomSettings
    comment: str = Field("", max_length=500)


class ApplyProfile(Model):
    profile_id: int
    phase_index: int = Field(ge=0)
    restart_clock: bool = True
    comment: str = Field("", max_length=500)


class SensorPatch(Model):
    label: str | None = Field(None, max_length=60)
    room_id: int | None = None
    role: SensorRole | None = None
    use_temperature: bool | None = None
    use_humidity: bool | None = None
    use_co2: bool | None = None


class OutputPatch(Model):
    label: str | None = Field(None, max_length=60)
    room_id: int | None = None
    role: OutputRole | None = None
    kind: Literal["switch", "pwm"] | None = None
    on_level: int | None = Field(None, ge=1, le=100)
    min_switch_s: int | None = Field(None, ge=0, le=3600)


class OutputMode(Model):
    mode: Literal["auto", "on", "off"]
    level: int | None = Field(None, ge=1, le=100)
    minutes: int | None = Field(None, ge=1, le=10080)


class DevicePatch(Model):
    name: str | None = Field(None, max_length=60)


class Note(Model):
    room_id: int | None = None
    text: str = Field(min_length=1, max_length=4000)


class Snooze(Model):
    minutes: int = Field(ge=0, le=1440)


class Login(Model):
    password: str = Field(max_length=200)
