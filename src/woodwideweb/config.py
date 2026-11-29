from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_FILTERS = ("+/sensors/+/state", "+/outputs/+/state", "+/status")


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _num(value: str | None, default: float, lo: float, hi: float) -> float:
    try:
        return min(hi, max(lo, float(value))) if value not in (None, "") else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    data_dir: Path = Path("data")
    backup_dir: Path = Path("backups")
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_tls: bool = False
    mqtt_filters: tuple[str, ...] = DEFAULT_FILTERS
    http_host: str = "0.0.0.0"
    http_port: int = 8080
    web_password: str = ""
    public_url: str = ""
    timezone: str = "Europe/Berlin"
    language: str = "de"
    control_interval_s: float = 2.0
    alive_interval_s: float = 5.0
    refresh_interval_s: float = 15.0
    sample_interval_s: int = 15
    warmup_s: float = 10.0
    shutdown_outputs: str = "off"
    auto_assign_prefix: str = "sim"
    heartbeat_url: str = ""
    backup_hour: int = 3
    backup_keep: int = 7
    mqtt_client_id: str = "woodwideweb"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "woodwideweb.sqlite"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Config:
        e = os.environ if env is None else env
        get = lambda key: e.get(f"WWW_{key}")  # noqa: E731
        data_dir = Path(get("DATA_DIR") or "data")
        filters = tuple(f.strip() for f in (get("MQTT_FILTERS") or "").split(",") if f.strip())
        language = (get("LANGUAGE") or "de").lower()
        shutdown = (get("SHUTDOWN_OUTPUTS") or "off").lower()
        return cls(
            data_dir=data_dir,
            backup_dir=Path(get("BACKUP_DIR") or data_dir / "backups"),
            mqtt_host=get("MQTT_HOST") or "localhost",
            mqtt_port=int(_num(get("MQTT_PORT"), 1883, 1, 65535)),
            mqtt_username=get("MQTT_USERNAME") or "",
            mqtt_password=get("MQTT_PASSWORD") or "",
            mqtt_tls=_bool(get("MQTT_TLS"), False),
            mqtt_filters=filters or DEFAULT_FILTERS,
            http_host=get("HTTP_HOST") or "0.0.0.0",
            http_port=int(_num(get("HTTP_PORT"), 8080, 1, 65535)),
            web_password=get("PASSWORD") or "",
            public_url=(get("PUBLIC_URL") or "").rstrip("/"),
            timezone=get("TIMEZONE") or e.get("TZ") or "Europe/Berlin",
            language=language if language in ("de", "en") else "de",
            control_interval_s=_num(get("CONTROL_INTERVAL_S"), 2.0, 0.5, 30),
            alive_interval_s=_num(get("ALIVE_INTERVAL_S"), 5.0, 0.2, 30),
            refresh_interval_s=_num(get("REFRESH_INTERVAL_S"), 15.0, 2, 300),
            sample_interval_s=int(_num(get("SAMPLE_INTERVAL_S"), 15, 5, 300)),
            warmup_s=_num(get("WARMUP_S"), 10.0, 0, 120),
            shutdown_outputs=shutdown if shutdown in ("off", "keep") else "off",
            auto_assign_prefix=get("AUTO_ASSIGN_PREFIX") if get("AUTO_ASSIGN_PREFIX") is not None else "sim",
            heartbeat_url=get("HEARTBEAT_URL") or "",
            backup_hour=int(_num(get("BACKUP_HOUR"), 3, 0, 23)),
            backup_keep=int(_num(get("BACKUP_KEEP"), 7, 1, 365)),
            mqtt_client_id=get("MQTT_CLIENT_ID") or "woodwideweb",
        )
