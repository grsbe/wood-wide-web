"""Static checks on the web interface: translations are complete and assets are local."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from woodwideweb.control import Readings, RoomMemory, decide
from woodwideweb.models import OUTPUT_ROLES, ROOM_KINDS, SENSOR_ROLES, RoomSettings

STATIC = Path(__file__).parents[1] / "src" / "woodwideweb" / "static"
SOURCES = [p for p in (STATIC / "js").rglob("*.js") if p.parent.name != "i18n" and p.name != "icons.js"]


def dictionary(language: str) -> dict[str, str]:
    text = (STATIC / "js" / "i18n" / f"{language}.js").read_text(encoding="utf-8")
    return json.loads(text.removeprefix("export default ").rstrip().removesuffix(";"))


def used_keys() -> set[str]:
    keys = set()
    for path in SOURCES:
        text = path.read_text(encoding="utf-8")
        keys |= set(re.findall(r'\bt\(\s*"([^"]+)"', text))
        for call in re.finditer(r"\bt\(([^()]*\?[^()]*)\)", text):
            keys |= set(re.findall(r'"([a-z_]+\.[a-z0-9_.]+)"', call.group(1)))
    return keys


def choice_keys() -> set[str]:
    schema = RoomSettings.model_json_schema()
    keys = set()
    for section, reference in schema["properties"].items():
        definition = schema["$defs"][reference["$ref"].split("/")[-1]] if "$ref" in reference else reference
        for field, spec in definition.get("properties", {}).items():
            for value in spec.get("enum", []):
                keys.add(f"set.{section}.{field}.{value}")
    return keys


def families() -> set[str]:
    reasons = {
        "unassigned",
        "satisfied_raise",
        "satisfied_lower",
        "idle_co2",
        "until",
        "manual_on",
        "manual_off",
        "room_inactive",
        "min_switch",
        "error",
    }
    for readings in (Readings(), Readings(temperature=30, humidity=10, co2=9000), Readings(temperature=1, humidity=99)):
        for settings in (RoomSettings(), RoomSettings.model_validate({"humidity": {"mode": "interval"}})):
            reasons |= {
                d.code
                for d in decide(
                    settings, readings, RoomMemory(), 0.0, __import__("datetime").datetime.now().astimezone()
                ).values()
            }
    reasons -= {"satisfied"}
    sections = RoomSettings.model_fields
    keys = {f"reason.{code}" for code in reasons}
    keys |= {f"role.{role}" for role in OUTPUT_ROLES} | {f"sensor_role.{role}" for role in SENSOR_ROLES}
    keys |= {f"kind.{kind}" for kind in ROOM_KINDS} | {f"set.section.{name}" for name in sections}
    keys |= {f"metric.{m}" for m in ("temperature", "humidity", "co2")}
    keys |= {f"status.{s}" for s in ("ok", "warn", "nodata", "alarm", "inactive", "unconfigured")}
    keys |= {f"mstatus.{s}" for s in ("ok", "low", "high", "alarm_low", "alarm_high", "nodata", "neutral", "absent")}
    keys |= {f"logcat.{c}" for c in ("settings", "profile", "override", "mapping", "alarm", "note", "system")}
    keys |= {f"range.{r}" for r in ("1h", "6h", "24h", "7d", "30d", "90d")}
    keys |= {f"severity.{s}" for s in ("info", "warning", "critical")}
    keys |= {f"notify.priority.{n}" for n in range(1, 6)}
    keys |= {f"devices.watchdog.{r}" for r in ("ok", "missing", "aborted")}
    keys |= {f"info.shutdown.{m}" for m in ("off", "keep")}
    keys |= {f"set.band.{k}" for k in ("alarm_low", "low", "high", "alarm_high")}
    return keys | choice_keys()


@pytest.mark.parametrize("language", ["de", "en"])
def test_every_text_the_interface_asks_for_is_translated(language):
    table = dictionary(language)
    missing = sorted((used_keys() | families()) - set(table))
    assert not missing, f"missing in {language}.js: {missing}"
    assert all(isinstance(v, str) and v.strip() for v in table.values())


def test_both_languages_have_the_same_keys_and_placeholders():
    de, en = dictionary("de"), dictionary("en")
    assert sorted(set(de) ^ set(en)) == []
    placeholders = lambda text: sorted(re.findall(r"\{(\w+)\}", text))  # noqa: E731
    different = [key for key in de if placeholders(de[key]) != placeholders(en[key])]
    assert different == []


def test_the_interface_loads_nothing_from_other_hosts():
    for path in [STATIC / "index.html", STATIC / "app.css", *SOURCES]:
        text = path.read_text(encoding="utf-8")
        for url in re.findall(r"""(?:src|href)\s*=\s*["'](https?:)?//[^"']+""", text) + re.findall(
            r"@import\s+url", text
        ):
            raise AssertionError(f"{path.name} references an external resource: {url}")
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    for asset in re.findall(r"""(?:src|href)="([^"#]+)\"""", index):
        assert (STATIC / asset).is_file(), asset


def test_every_icon_used_exists():
    icons = set(re.findall(r'^\s+"([a-z0-9-]+)":', (STATIC / "js" / "icons.js").read_text(encoding="utf-8"), re.M))
    used = set()
    for path in SOURCES:
        text = path.read_text(encoding="utf-8")
        used |= set(re.findall(r'name="([a-z0-9-]+)"', text))
        used |= set(re.findall(r'(?:icon|Icon)\w*\s*[:=]\s*"([a-z0-9-]+)"', text))
        for block in re.findall(r"(?:ROLE_ICON|STATUS_ICON|METRIC_ICON|CATEGORY_ICON)\s*=\s*\{([^}]*)\}", text):
            used |= set(re.findall(r':\s*"([a-z0-9-]+)"', block))
    assert sorted(used - icons) == []
