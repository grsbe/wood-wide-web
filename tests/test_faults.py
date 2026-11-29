"""Faults found in review, each as a scenario in virtual time."""

from __future__ import annotations

import pytest

from woodwideweb.admin import Rejected
from woodwideweb.models import OutputMode, OutputPatch, RoomSettings, SensorPatch

MINUTE = 60


def engine_device(harness):
    return next(iter(harness.engine.devices.values()))


def test_output_that_stops_reporting_is_alarmed(harness):
    harness.add_device(2)
    harness.run(3 * MINUTE)
    harness.sim_output(2, "Befeuchter").name = "Nebler_neu"
    harness.run(2 * MINUTE)
    alerts = harness.alerts()
    key = next(k for k in alerts if k.endswith(":silent"))
    assert list(alerts) == [key]
    assert alerts[key]["severity"] == "critical" and "Befeuchter meldet keinen Zustand" in alerts[key]["title"]
    assert harness.output(2, "humidifier")["silent"] is True


def test_controlled_quantity_without_any_sensor_is_alarmed(harness):
    harness.add_device(2)
    harness.run(MINUTE)
    for sensor in list(harness.engine.sensors.values()):
        harness.do(harness.admin.patch_sensor(sensor.id, SensorPatch(use_humidity=False), None))
    harness.run(5 * MINUTE)
    alert = harness.alerts()["room:2:sensors"]
    assert alert["severity"] == "critical" and alert["title"].endswith("Luftfeuchte")
    assert "kein Sensor zugeordnet" in alert["message"]
    assert harness.room(2)["status"] == "alarm"
    assert harness.output(2, "humidifier")["reason"]["code"] == "no_data"


def test_a_second_total_sensor_loss_is_announced_again(harness):
    device = harness.add_device(2)
    harness.run(2 * MINUTE)
    harness.broker.control(device, freeze="*")
    harness.run(6 * MINUTE)
    alert = harness.alerts()["room:2:sensors"]
    assert alert["severity"] == "critical"
    harness.do(harness.admin.ack_alert(alert["id"], "Anna"))
    harness.broker.control(device, unfreeze="SCD41_BUS0")
    harness.run(5 * MINUTE)
    alert = harness.alerts()["room:2:sensors"]
    assert alert["severity"] == "warning" and alert["acked_by"] == "Anna"
    assert harness.room(2)["status"] == "warn"
    harness.broker.control(device, freeze="*")
    harness.run(4 * MINUTE)
    alert = harness.alerts()["room:2:sensors"]
    assert alert["severity"] == "critical" and alert["acked_at"] is None
    assert [m["severity"] for m in harness.notifier.messages] == ["critical", "critical"]
    harness.db.drain()
    assert harness.do(harness.admin.alert_history(1))[0]["severity"] == "critical"


def test_released_output_is_switched_off_even_when_the_first_command_is_lost(harness):
    harness.add_device(2)
    harness.run(2 * MINUTE)
    light = harness.output(2, "light")
    harness.broker.connected = False
    harness.engine.on_connection(False)
    harness.do(harness.admin.patch_output(light["id"], OutputPatch(role="none"), None))
    harness.run(20)
    assert harness.sim_output(2, "Licht").value == 1000
    harness.broker.connected = True
    harness.engine.on_connection(True)
    harness.run(20)
    assert harness.sim_output(2, "Licht").value == 0


def test_output_released_during_warm_up_is_switched_off(harness):
    harness.add_device(2)
    harness.run(2 * MINUTE)
    light = harness.output(2, "light")
    harness.restart()
    harness.do(harness.admin.patch_output(light["id"], OutputPatch(role="none"), None))
    harness.run(30)
    assert harness.sim_output(2, "Licht").value == 0


def test_unreadable_room_settings_stop_the_room_and_raise_an_alarm(harness):
    device = harness.add_device(6)
    harness.run(2 * MINUTE)
    broken = '{"temperature": {"low": 30, "high": 2}}'
    harness.db.call(lambda conn: conn.execute("UPDATE rooms SET settings=? WHERE id=6", (broken,)))
    harness.restart()
    harness.run(MINUTE)
    alert = harness.alerts()["room:6:settings"]
    assert alert["severity"] == "critical" and "temperature" in alert["message"]
    assert all(o.value == 0 for o in device.outputs)
    assert harness.room(6)["metrics"]["temperature"]["value"] is not None
    settings = RoomSettings.model_validate(harness.admin.room_detail(6)["settings"])
    harness.do(harness.admin.set_settings(6, settings, "", "Tobi"))
    harness.run(3 * MINUTE)
    assert "room:6:settings" not in harness.alerts()
    harness.restart()
    assert harness.engine.rooms[6].settings_error is None


def test_controller_that_keeps_dropping_out_is_reported(harness):
    device = harness.add_device(2)
    harness.run(2 * MINUTE)
    for _ in range(6):
        harness.broker.control(device, offline=95)
        harness.run(110)
    alerts = harness.alerts()
    key = next(k for k in alerts if k.endswith(":offline"))
    assert "instabil" in alerts[key]["title"] and alerts[key]["room_id"] == 2
    assert 1 <= len(harness.notifier.messages) <= 2, "one alarm, not one per dropout"
    harness.run(40 * MINUTE)
    assert not harness.alerts()


def test_a_long_outage_does_not_distort_the_offline_detection(harness):
    device = harness.add_device(2)
    harness.run(2 * MINUTE)
    harness.broker.control(device, offline=600)
    harness.run(11 * MINUTE)
    assert engine_device(harness).interval < 5


def test_manual_override_ends_when_an_output_is_unassigned(harness):
    harness.add_device(2)
    harness.run(MINUTE)
    uv = harness.output(2, "uv")
    harness.do(harness.admin.set_output_mode(uv["id"], OutputMode(mode="on"), None))
    harness.run(10)
    assert harness.sim_output(2, "UV").value == 1000
    harness.do(harness.admin.patch_output(uv["id"], OutputPatch(role="none"), None))
    harness.run(20)
    assert harness.sim_output(2, "UV").value == 0 and harness.engine.outputs[uv["id"]].mode == "auto"
    harness.restart()
    assert harness.engine.outputs[uv["id"]].mode == "auto"
    harness.do(harness.admin.patch_output(uv["id"], OutputPatch(room_id=2, role="uv"), None))
    harness.run(30)
    assert harness.sim_output(2, "UV").value == 0


def test_ignored_commands_are_reported_once_even_when_they_are_short(harness):
    device = harness.add_device(2)
    harness.run(MINUTE)
    data = harness.admin.room_detail(2)["settings"]
    data["humidity"].update(mode="interval", interval_on_s=30, interval_every_min=2)
    data["light"]["mode"] = "off"
    harness.do(harness.admin.set_settings(2, RoomSettings.model_validate(data), "", None))
    harness.broker.control(device, mode="off")
    harness.run(10 * MINUTE)
    alerts = harness.alerts()
    key = next(k for k in alerts if k.endswith(":mismatch"))
    assert "Befeuchter: Soll 100 %, gemeldet 0 %" in alerts[key]["message"]
    assert len(harness.notifier.messages) == 1 and harness.output(2, "humidifier")["mismatch"]
    harness.broker.control(device, mode="auto")
    harness.run(5 * MINUTE)
    assert not harness.alerts()


def test_short_interval_misting_is_not_stretched_by_the_minimum_switch_time(harness):
    harness.add_device(2)
    data = harness.admin.room_detail(2)["settings"]
    data["humidity"].update(mode="interval", interval_on_s=6, interval_every_min=5)
    harness.do(harness.admin.set_settings(2, RoomSettings.model_validate(data), "", None))
    harness.run(MINUTE)
    seconds_on = 0
    for _ in range(30 * MINUTE):
        harness.run(1)
        seconds_on += harness.sim_output(2, "Befeuchter").value > 0
    assert 24 <= seconds_on <= 60, "six runs of about 6 s"


def test_no_humidifier_warning_in_a_room_without_humidifier(harness):
    device = harness.add_device(2)
    harness.run(MINUTE)
    humidifier = harness.output(2, "humidifier")
    harness.do(harness.admin.patch_output(humidifier["id"], OutputPatch(role="none"), None))
    device.room.humidity = 70.0
    harness.run(50 * MINUTE)
    assert not [key for key in harness.alerts() if "max_run" in key]


def test_short_alive_timeout_is_served_and_flagged_by_the_watchdog_test(harness):
    harness.add_device(2, alive_timeout=6.0)
    harness.run(2 * MINUTE)
    dropped = 0
    for _ in range(3 * MINUTE):
        harness.run(1)
        dropped += harness.sim_output(2, "Licht").value == 0
    assert dropped == 0, "the heartbeat arrives more often than every 6 s"
    device = engine_device(harness)
    harness.admin.watchdog_test(device.id)
    harness.run(20)
    assert device.test_result["result"] == "short"


def test_an_output_named_alive_is_never_commanded(harness):
    harness.add_device(2)
    harness.run(30)
    harness.sim_output(2, "OUT7").name = "alive"
    harness.run(30)
    output = next(o for o in harness.engine.outputs.values() if o.name == "alive")
    with pytest.raises(Rejected):
        harness.do(harness.admin.patch_output(output.id, OutputPatch(room_id=2, role="light"), None))
    assert not output.managed


def test_failures_of_the_alarm_path_are_visible(harness, monkeypatch):
    harness.add_device(2)
    harness.run(MINUTE)
    harness.notifier.last_error = "HTTPStatusError: 403"
    harness.run(12 * MINUTE)
    assert harness.alerts()["system:notify"]["severity"] == "warning"
    assert harness.engine.health()["degraded"] is True
    harness.notifier.last_error = None
    harness.run(3 * MINUTE)
    assert not harness.alerts() and harness.engine.health()["degraded"] is False
    monkeypatch.setattr(harness.engine, "_sample", lambda mono, wall: 1 / 0)
    harness.run(10)
    assert harness.alerts()["system:internal"]["severity"] == "critical"
    assert harness.engine.health()["degraded"] is True
