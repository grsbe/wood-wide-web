"""End-to-end scenarios in virtual time: the engine against simulated Climatronic controllers."""

from __future__ import annotations

import sqlite3

import pytest

from woodwideweb import control
from woodwideweb.models import ApplyProfile, OutputMode, OutputPatch, RoomPatch, RoomSettings, SensorPatch

MINUTE = 60
HOUR = 3600


def test_controller_is_discovered_and_assigned_by_prefix(harness):
    harness.add_device(2)
    harness.run(10)
    room = harness.room(2)
    assert {o["role"] for o in room["outputs"]} == {"fresh_air", "humidifier", "uv", "light", "exhaust"}
    assert {s["role"] for s in room["sensors"]} == {"room", "inflow", "ambient"}
    assert room["metrics"]["co2"]["sources"] == 2 and room["metrics"]["humidity"]["sources"] == 4
    unassigned = [o for o in harness.engine.outputs.values() if o.role == "none"]
    assert {o.name for o in unassigned} == {"OUT7", "OUT8"}


def test_real_controller_stays_unassigned_until_the_operator_maps_it(harness):
    device = harness.add_device(2)
    device.prefix = "climacontrol"
    harness.broker.sent.clear()
    device.connect()
    harness.run(60)
    real = next(d for d in harness.engine.devices.values() if d.prefix == "climacontrol")
    assert all(
        o.room_id is None and o.role == "none" for o in harness.engine.outputs.values() if o.device_id == real.id
    )
    assert not [topic for topic, _ in harness.broker.sent if topic.startswith("climacontrol/")], "observe only"


def test_closed_loop_holds_a_fruiting_room_inside_its_bands(harness):
    device = harness.add_device(2)
    harness.run(3 * HOUR)
    room = harness.room(2)
    settings = harness.engine.rooms[2].settings
    assert settings.humidity.low - 1 <= device.room.humidity <= settings.humidity.high + 1
    assert device.room.co2 <= settings.co2.high + 50
    assert room["status"] == "ok" and not harness.alerts()
    assert harness.output(2, "light")["on"] is True
    commands = {topic.split("/")[2] for topic, payload in harness.broker.sent if payload == "1000"}
    assert {"Befeuchter", "Zuluft", "Abluft", "HEPA_Zuluft", "Licht"} <= commands
    assert harness.notifier.messages == []


def test_measurements_are_stored_and_rolled_up(harness):
    from woodwideweb import history

    harness.add_device(2)
    harness.run(20 * MINUTE)
    harness.db.drain()
    now = int(harness.clock.time())
    assert harness.db.call(history.rollup, now) > 0

    def counts(conn: sqlite3.Connection):
        return [
            conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("sensor_samples", "room_samples", "room_rollup")
        ]

    sensor_rows, room_rows, rollups = harness.db.call(counts)
    assert room_rows >= 75 and sensor_rows >= 6 * 75 and rollups >= 3
    result = harness.do(harness.admin.series([("room", 2, "humidity"), ("room", 2, "co2")], now - 900, now, 100))
    assert result["source"] == "raw" and result["step"] == 15
    humidity = result["series"][0]
    assert sum(v is not None for v in humidity["avg"]) >= 55
    assert {v for v in humidity["band_low"] if v is not None} == {85.0}
    coarse = harness.do(harness.admin.series([("room", 2, "humidity")], now - 7200, now, 24))
    assert (coarse["source"], coarse["step"]) == ("rollup", 300)
    points = [v for v in coarse["series"][0]["avg"] if v is not None]
    assert len(points) >= 3 and all(84 <= v <= 96 for v in points)
    week = harness.do(harness.admin.series([("room", 2, "humidity")], now - 7 * 86400, now, 500))
    assert week["source"] == "rollup" and len(week["t"]) <= 500


def test_long_ranges_include_the_minutes_not_rolled_up_yet(harness):
    harness.add_device(2)
    harness.run(4 * MINUTE)
    harness.db.drain()
    now = int(harness.clock.time())
    day = harness.do(harness.admin.series([("room", 2, "temperature")], now - 86400, now, 200))
    assert day["source"] == "rollup" and day["series"][0]["avg"][-1] is not None
    assert day["series"][0]["band_low"][-1] == 12.0
    harness.run(12 * MINUTE)
    harness.db.drain()
    from woodwideweb import history

    harness.db.call(history.rollup, int(harness.clock.time()))
    now = int(harness.clock.time())
    day = harness.do(harness.admin.series([("room", 2, "temperature")], now - 86400, now, 200))
    recent = [v for v in day["series"][0]["avg"][-4:] if v is not None]
    assert len(recent) >= 2 and all(14 < v < 18 for v in recent)
    low, high = day["series"][0]["min"][-2], day["series"][0]["max"][-2]
    assert low <= day["series"][0]["avg"][-2] <= high


def test_dead_sensors_fall_back_and_raise_an_alert(harness):
    device = harness.add_device(2)
    harness.run(5 * MINUTE)
    harness.broker.control(device, freeze="*")
    harness.run(harness.engine.system.fresh_s + 30)
    room = harness.room(2)
    assert room["metrics"]["humidity"]["value"] is None and room["metrics"]["humidity"]["status"] == "nodata"
    assert harness.output(2, "humidifier")["reason"]["code"] == "no_data"
    assert harness.sim_output(2, "Befeuchter").value == 0
    assert harness.output(2, "fresh_air")["reason"]["code"] in ("fallback_interval", "fallback_wait")
    harness.run(5 * MINUTE)
    alerts = harness.alerts()
    assert list(alerts) == ["room:2:sensors"], "one alarm for one cause"
    alert = alerts["room:2:sensors"]
    assert alert["severity"] == "critical" and alert["title"].endswith("Temperatur, Luftfeuchte, CO₂")
    assert "Notbetrieb" in alert["message"] and "SCD41_BUS0" in alert["message"]
    assert room["status"] != "ok" and harness.room(2)["status"] == "alarm"
    assert len(harness.notifier.messages) == 1
    harness.broker.control(device, unfreeze="*")
    harness.run(3 * MINUTE)
    assert not harness.alerts() and harness.room(2)["metrics"]["humidity"]["value"] is not None
    resolved = [m for m in harness.notifier.messages if m["tag"] == "resolved"]
    assert len(resolved) == 1 and "Der Alarm bestand" in resolved[0]["message"]


def test_one_dead_sensor_of_two_only_warns(harness):
    device = harness.add_device(2)
    harness.run(2 * MINUTE)
    harness.broker.control(device, freeze="SCD41_BUS0")
    harness.run(8 * MINUTE)
    room = harness.room(2)
    assert room["metrics"]["co2"]["valid"] == 1 and room["metrics"]["co2"]["value"] is not None
    alerts = harness.alerts()
    assert list(alerts) == ["room:2:sensors"]
    assert alerts["room:2:sensors"]["severity"] == "warning" and "SCD41_BUS0" in alerts["room:2:sensors"]["title"]
    assert room["status"] == "warn"


def test_sensor_alarm_escalates_when_a_controlled_value_is_lost(harness):
    device = harness.add_device(2)
    harness.run(2 * MINUTE)
    harness.broker.control(device, freeze="SCD41_BUS0")
    harness.run(8 * MINUTE)
    first = harness.alerts()["room:2:sensors"]
    harness.do(harness.admin.ack_alert(first["id"], "Anna"))
    harness.broker.control(device, freeze="*")
    harness.run(4 * MINUTE)
    alerts = harness.alerts()
    assert list(alerts) == ["room:2:sensors"]
    alert = alerts["room:2:sensors"]
    assert alert["id"] == first["id"] and alert["severity"] == "critical" and alert["acked_at"] is None
    assert "keine Messwerte" in alert["title"] and "Sensoren liefern" not in alert["title"]
    assert [m["severity"] for m in harness.notifier.messages] == ["warning", "critical"]
    harness.db.drain()
    stored = harness.do(harness.admin.alert_history(5))[0]
    assert stored["severity"] == "critical" and "keine Messwerte" in stored["title"] and stored["acked_at"] is None


def test_disagreeing_sensors_are_reported(harness):
    device = harness.add_device(2)
    device.sensors[0].offsets = (4.0, 0.0, 0.0)
    harness.run(15 * MINUTE)
    assert "room:2:temperature:spread" in harness.alerts()
    assert harness.room(2)["metrics"]["temperature"]["spread"] > 3


def test_offline_controller_is_detected_and_commands_resume(harness):
    device = harness.add_device(2)
    harness.run(5 * MINUTE)
    harness.broker.control(device, offline=10 * MINUTE)
    harness.run(4 * MINUTE)
    alerts = harness.alerts()
    key = next(k for k in alerts if k.endswith(":offline"))
    assert list(alerts) == [key], "the missing readings are part of the offline alarm"
    assert alerts[key]["severity"] == "critical" and "sim_raum2" in alerts[key]["title"]
    assert "Kulturraum 1" in alerts[key]["message"] and alerts[key]["room_id"] == 2
    assert harness.room(2)["status"] == "alarm"
    assert all(o.value == 0 for o in device.outputs), "the alive timeout must have switched everything off"
    assert harness.output(2, "light")["online"] is False
    harness.run(8 * MINUTE)
    assert not harness.alerts()
    assert harness.sim_output(2, "Licht").value == 1000


def test_outputs_fail_safe_when_the_server_stops(harness):
    device = harness.add_device(2, alive_timeout=30.0)
    harness.run(5 * MINUTE)
    assert harness.sim_output(2, "Licht").value == 1000
    harness.run(20, ticking=False)
    assert harness.sim_output(2, "Licht").value == 1000
    harness.run(15, ticking=False)
    assert all(o.value == 0 for o in device.outputs)
    harness.run(10)
    assert harness.sim_output(2, "Licht").value == 1000


def test_mode_switch_not_on_auto_is_reported_as_mismatch(harness):
    device = harness.add_device(2)
    harness.run(3 * MINUTE)
    harness.broker.control(device, mode="off")
    harness.run(2 * MINUTE)
    alerts = harness.alerts()
    key = next(k for k in alerts if k.endswith(":mismatch"))
    assert list(alerts) == [key] and key.startswith("device:")
    alert = alerts[key]
    assert alert["severity"] == "critical" and alert["room_id"] == 2
    assert "AUTO" in alert["message"] and "Licht: Soll 100 %, gemeldet 0 %" in alert["message"]
    assert harness.output(2, "light")["mismatch"] == {"want": 1000, "have": 0}
    harness.broker.control(device, mode="auto")
    harness.run(3 * MINUTE)
    assert not [k for k in harness.alerts() if k.endswith(":mismatch")]
    assert harness.sim_output(2, "Licht").value == 1000


def test_climate_alarm_waits_for_its_delay_and_respects_snooze(harness):
    device = harness.add_device(4)
    harness.run(2 * MINUTE)
    device.room.env_temperature = 24.0
    device.room.temperature = 21.0
    harness.run(10 * MINUTE)
    assert harness.room(4)["metrics"]["temperature"]["status"] == "alarm_high"
    assert "room:4:temperature:high" not in harness.alerts()
    harness.run(7 * MINUTE)
    alert = harness.alerts()["room:4:temperature:high"]
    assert alert["severity"] == "critical" and "Vorfruchtraum" in alert["title"] and "18" in alert["message"]
    assert harness.room(4)["status"] == "alarm"
    assert [m["severity"] for m in harness.notifier.messages] == ["critical"]

    harness.do(harness.admin.snooze(4, 60, "Tobi"))
    harness.run(3 * MINUTE)
    assert "room:4:temperature:high" not in harness.alerts()
    assert not harness.notifier.titles("resolved"), "a paused alarm is not announced as resolved"
    harness.run(60 * MINUTE)
    assert "room:4:temperature:high" not in harness.alerts(), "the delay starts again after the pause"
    harness.run(16 * MINUTE)
    assert "room:4:temperature:high" in harness.alerts()


def test_unacknowledged_alarms_are_repeated_until_acknowledged(harness):
    device = harness.add_device(4)
    device.room.env_temperature, device.room.temperature = 24.0, 22.0
    harness.run(20 * MINUTE)
    assert len(harness.notifier.messages) == 1
    harness.run(4 * HOUR + MINUTE)
    assert len(harness.notifier.messages) == 2 and "Besteht weiter" in harness.notifier.messages[1]["title"]
    alert = harness.alerts()["room:4:temperature:high"]
    harness.do(harness.admin.ack_alert(alert["id"], "Tobi"))
    harness.run(9 * HOUR)
    assert len(harness.notifier.messages) == 2
    assert harness.alerts()["room:4:temperature:high"]["acked_by"] == "Tobi"


def test_inactive_room_switches_off_and_stays_quiet(harness):
    device = harness.add_device(2)
    harness.run(5 * MINUTE)
    harness.do(harness.admin.update_room(2, RoomPatch(active=False), "Tobi"))
    harness.run(MINUTE)
    assert all(o.value == 0 for o in device.outputs)
    assert harness.room(2)["status"] == "inactive"
    harness.broker.control(device, freeze="*")
    harness.run(30 * MINUTE)
    assert not harness.alerts() and harness.notifier.messages == []


def test_manual_override_wins_and_expires(harness):
    harness.add_device(2)
    harness.run(2 * MINUTE)
    light = harness.output(2, "light")
    harness.do(harness.admin.set_output_mode(light["id"], OutputMode(mode="off", minutes=30), "Tobi"))
    harness.run(10)
    assert harness.sim_output(2, "Licht").value == 0
    assert harness.output(2, "light")["reason"]["code"] == "manual_off"
    harness.run(31 * MINUTE)
    light = harness.output(2, "light")
    assert light["mode"] == "auto" and harness.sim_output(2, "Licht").value == 1000

    harness.do(harness.admin.update_room(2, RoomPatch(active=False), None))
    uv = harness.output(2, "uv")
    harness.do(harness.admin.set_output_mode(uv["id"], OutputMode(mode="on"), "Tobi"))
    harness.run(10)
    assert harness.sim_output(2, "UV").value == 1000, "manual control works in a room that is out of service"
    harness.db.drain()
    entries = harness.do(harness.admin.logbook(2, "override", None, None, None, 10))
    assert [e["summary"] for e in entries] == [
        "UV: manuell EIN",
        "Licht: manuelle Übersteuerung abgelaufen, wieder Automatik",
        "Licht: manuell AUS für 30 min",
    ]
    assert entries[0]["actor"] == "Tobi"


def test_pwm_output_uses_its_configured_level(harness):
    device = harness.add_device(2)
    harness.run(30)
    pwm = next(o for o in harness.engine.outputs.values() if o.name == "OUT7")
    harness.do(harness.admin.patch_output(pwm.id, OutputPatch(room_id=2, role="light", kind="pwm", on_level=40), None))
    harness.run(10)
    assert next(o for o in device.outputs if o.name == "OUT7").value == 400
    harness.do(harness.admin.set_output_mode(pwm.id, OutputMode(mode="on", level=75), None))
    harness.run(10)
    assert next(o for o in device.outputs if o.name == "OUT7").value == 750


def test_unassigning_an_output_switches_it_off_and_then_leaves_it_alone(harness):
    device = harness.add_device(2)
    harness.run(2 * MINUTE)
    light = harness.output(2, "light")
    assert harness.sim_output(2, "Licht").value == 1000
    harness.do(harness.admin.patch_output(light["id"], OutputPatch(role="none"), None))
    harness.broker.sent.clear()
    harness.run(MINUTE)
    assert harness.sim_output(2, "Licht").value == 0
    assert [p for t, p in harness.broker.sent if "/Licht/" in t] == ["0"], "confirmed after the first command"
    assert device.alive_timer > 0


def test_settings_change_is_validated_applied_and_logged(harness):
    harness.add_device(2)
    harness.run(MINUTE)
    data = harness.admin.room_detail(2)["settings"]
    data["humidity"].update(low=70, high=75, alarm_low=65)
    data["light"]["mode"] = "off"
    changes = harness.do(harness.admin.set_settings(2, RoomSettings.model_validate(data), "trockener fahren", "Tobi"))
    assert {c["path"] for c in changes} == {"humidity.low", "humidity.high", "humidity.alarm_low", "light.mode"}
    harness.run(10)
    assert harness.sim_output(2, "Licht").value == 0
    entry = harness.do(harness.admin.logbook(2, "settings", None, None, None, 5))[0]
    assert entry["actor"] == "Tobi" and entry["details"]["comment"] == "trockener fahren"
    assert {"path": "humidity.low", "old": 85.0, "new": 70.0} in entry["details"]["changes"]
    assert harness.admin.room_detail(2)["modified"] is True
    with pytest.raises(ValueError):
        RoomSettings.model_validate({"humidity": {"low": 99, "high": 80}})


def test_profile_phase_is_applied_and_counts_days(harness):
    harness.add_device(4)
    profile = next(p for p in harness.admin.profiles() if "Groos" in p["name"])
    harness.do(harness.admin.apply_profile(4, ApplyProfile(profile_id=profile["id"], phase_index=2), "Tobi"))
    harness.run(10)
    room = harness.room(4)
    assert room["phase"]["phase"] == "Fruchtkörperwachstum" and room["phase"]["day"] == 1
    assert room["metrics"]["temperature"]["high"] == 20
    harness.run(6 * 86400 + MINUTE, dt=20.0)
    assert harness.room(4)["phase"]["day"] == 7
    due = [a for key, a in harness.alerts().items() if ":phase:" in key]
    assert due and due[0]["severity"] == "info"
    assert sum("geplante Dauer" in m["title"] for m in harness.notifier.messages) == 1


def test_restart_restores_configuration_and_does_not_repeat_notifications(harness):
    device = harness.add_device(4)
    device.room.env_temperature, device.room.temperature = 24.0, 22.0
    harness.run(20 * MINUTE)
    light = harness.output(4, "light")
    harness.do(harness.admin.set_output_mode(light["id"], OutputMode(mode="off"), None))
    harness.run(10)
    assert len(harness.notifier.messages) == 1
    harness.restart()
    assert harness.engine.outputs[light["id"]].mode == "off"
    harness.run(5 * MINUTE)
    assert "room:4:temperature:high" in harness.alerts()
    assert len(harness.notifier.messages) == 1
    assert harness.sim_output(4, "Licht").value == 0
    assert harness.room(4)["metrics"]["co2"]["sources"] == 2


def test_running_outputs_survive_a_quick_restart(harness):
    device = harness.add_device(2)
    harness.run(5 * MINUTE)
    device.room.humidity = 86.6
    harness.run(20)
    assert harness.sim_output(2, "Befeuchter").value == 1000
    device.room.humidity = 89.5
    harness.broker.sent.clear()
    harness.restart()
    harness.run(12)
    assert harness.sim_output(2, "Befeuchter").value == 1000, "inside the hysteresis band the humidifier keeps running"
    assert ("sim_raum2/outputs/Befeuchter/set", "0") not in harness.broker.sent


def test_shutdown_switches_managed_outputs_off(harness):
    device = harness.add_device(2)
    harness.run(5 * MINUTE)
    assert harness.sim_output(2, "Licht").value == 1000
    harness.do(harness.engine.shutdown())
    device.step(1)
    assert all(o.value == 0 for o in device.outputs)


def test_a_failing_room_does_not_take_the_others_down(harness, monkeypatch):
    harness.add_device(2)
    other = harness.add_device(3)
    harness.run(2 * MINUTE)
    original = control.decide

    def broken(settings, readings, mem, mono, wall, offset=0.0):
        if offset == 2 * 97.0:
            raise RuntimeError("boom")
        return original(settings, readings, mem, mono, wall, offset)

    monkeypatch.setattr("woodwideweb.engine.decide", broken)
    harness.run(MINUTE)
    assert all(o.value == 0 for o in harness.devices[2].outputs)
    assert harness.alerts()["room:2:error"]["severity"] == "critical"
    assert next(o for o in other.outputs if o.name == "Licht").value == 1000 and other.alive_timer > 20
    assert harness.devices[2].alive_timer > 20


def test_watchdog_test_tells_whether_the_alive_timeout_is_configured(harness):
    device = harness.add_device(2, alive_timeout=30.0)
    harness.run(2 * MINUTE)
    engine_device = next(iter(harness.engine.devices.values()))
    harness.admin.watchdog_test(engine_device.id)
    harness.run(40)
    assert engine_device.test is None and engine_device.test_result["result"] == "ok"
    assert 28 <= engine_device.test_result["seconds"] <= 36
    harness.run(20)
    assert harness.sim_output(2, "Licht").value == 1000

    device.alive_timeout = device.alive_timer = 0.0
    harness.admin.watchdog_test(engine_device.id)
    harness.run(80)
    assert engine_device.test_result["result"] == "missing"


def test_broker_outage_is_reported_and_recovered(harness):
    harness.add_device(2)
    harness.run(2 * MINUTE)
    harness.broker.connected = False
    harness.engine.on_connection(False)
    harness.run(3 * MINUTE)
    assert harness.alerts()["system:mqtt"]["severity"] == "critical"
    harness.broker.connected = True
    harness.engine.on_connection(True)
    harness.devices[2].connect()
    harness.run(3 * MINUTE)
    assert "system:mqtt" not in harness.alerts()
    assert harness.sim_output(2, "Licht").value == 1000


def test_sensor_can_be_excluded_from_the_room_value(harness):
    device = harness.add_device(2)
    device.sensors[0].offsets = (0.0, -9.0, 0.0)
    harness.run(MINUTE)
    biased = next(s for s in harness.engine.sensors.values() if s.name == "SCD41_BUS0")
    before = harness.room(2)["metrics"]["humidity"]
    harness.do(harness.admin.patch_sensor(biased.id, SensorPatch(use_humidity=False), None))
    harness.run(10)
    after = harness.room(2)["metrics"]["humidity"]
    assert (before["sources"], after["sources"]) == (4, 3) and after["spread"] < before["spread"]


def test_corrupt_database_is_replaced_by_the_latest_backup(harness):
    harness.add_device(2)
    harness.run(MINUTE)
    harness.do(harness.admin.update_room(2, RoomPatch(name="Kulturraum Eins"), None))
    harness.do(harness.engine.make_backup())
    harness.db.close()
    harness.cfg.db_path.write_bytes(b"this is not a database" * 500)
    for suffix in ("-wal", "-shm"):
        harness.cfg.db_path.with_name(harness.cfg.db_path.name + suffix).unlink(missing_ok=True)
    harness.start()
    assert harness.engine.rooms[2].name == "Kulturraum Eins"
    harness.run(10)
    assert harness.alerts()["system:recovered"]["severity"] == "critical"
    assert list(harness.cfg.data_dir.glob("*.corrupt-*"))
    harness.db.drain()
    harness.restart()
    harness.run(3 * MINUTE)
    alert = harness.alerts()["system:recovered"]
    assert not harness.notifier.titles("resolved"), "it stays until somebody has seen it"
    harness.do(harness.admin.ack_alert(alert["id"], "Tobi"))
    harness.run(3 * MINUTE)
    assert "system:recovered" not in harness.alerts()


def test_backup_command_restores_a_chosen_backup(harness, monkeypatch, capsys):
    from woodwideweb import backup

    harness.do(harness.admin.update_room(3, RoomPatch(name="Vor dem Backup"), None))
    name = harness.do(harness.engine.make_backup())
    harness.do(harness.admin.update_room(3, RoomPatch(name="Nach dem Backup"), None))
    harness.db.close()
    monkeypatch.setenv("WWW_DATA_DIR", str(harness.cfg.data_dir))
    monkeypatch.setenv("WWW_BACKUP_DIR", str(harness.cfg.backup_dir))
    assert backup.main(["list"]) == 0 and name in capsys.readouterr().out
    assert backup.main(["restore", "../etc/passwd"]) == 1
    assert backup.main(["restore", name]) == 0
    harness.start()
    assert harness.engine.rooms[3].name == "Vor dem Backup"
    assert list(harness.cfg.data_dir.glob("*.replaced-*")), "the replaced database is kept"
