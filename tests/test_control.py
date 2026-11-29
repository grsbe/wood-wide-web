from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from woodwideweb.control import Readings, RoomMemory, Switch, debounce, decide, interval_active, schedule_active
from woodwideweb.models import RoomSettings

BERLIN = ZoneInfo("Europe/Berlin")
NOON = datetime(2026, 6, 1, 12, 0, tzinfo=BERLIN)


def settings(**sections) -> RoomSettings:
    return RoomSettings.model_validate(sections)


def run(s, mem, mono=0.0, wall=NOON, **readings):
    return decide(s, Readings(**readings), mem, mono, wall)


def test_humidifier_switches_inside_the_band():
    s, mem = settings(humidity={"low": 90, "high": 94}), RoomMemory()
    assert run(s, mem, humidity=92.5)["humidifier"].on is False
    assert run(s, mem, humidity=91.5)["humidifier"].on is False
    assert run(s, mem, humidity=90.9)["humidifier"].on is True
    assert run(s, mem, humidity=91.9)["humidifier"].on is True
    decision = run(s, mem, humidity=92.0)["humidifier"]
    assert decision.on is False and decision.params == {"value": 92.0, "on": 91.0, "off": 92.0}


def test_humidifier_without_reading_is_off_or_runs_the_fallback_interval():
    s, mem = settings(humidity={"low": 90, "high": 94}), RoomMemory()
    assert run(s, mem, humidity=85)["humidifier"].on is True
    decision = run(s, mem)["humidifier"]
    assert (decision.on, decision.code) == (False, "no_data")
    s = settings(humidity={"fallback": "interval", "interval_on_s": 60, "interval_every_min": 10})
    states = {run(s, mem, wall=NOON + timedelta(seconds=n))["humidifier"].on for n in range(0, 600, 30)}
    assert states == {True, False}
    assert run(s, mem)["humidifier"].code == "fallback_interval"


def test_humidifier_interval_mode_ignores_the_sensor():
    s, mem = settings(humidity={"mode": "interval", "interval_on_s": 120, "interval_every_min": 10}), RoomMemory()
    on = [run(s, mem, wall=NOON + timedelta(seconds=n), humidity=99)["humidifier"].on for n in range(600)]
    assert sum(on) == 120


def test_humidifier_pauses_after_the_maximum_run_time():
    s, mem = settings(humidity={"max_run_min": 10, "pause_min": 3}), RoomMemory()
    assert all(run(s, mem, mono=t, humidity=80)["humidifier"].on for t in range(0, 600, 10))
    assert run(s, mem, mono=600, humidity=80)["humidifier"].code == "max_run_pause"
    assert run(s, mem, mono=700, humidity=80)["humidifier"].on is False
    assert run(s, mem, mono=781, humidity=80)["humidifier"].on is True
    assert mem.humidifier_paused_at == 600


def test_heater_and_cooler_leave_a_dead_zone():
    s, mem = settings(temperature={"low": 12, "high": 20, "alarm_low": 10, "alarm_high": 22}), RoomMemory()
    assert run(s, mem, temperature=13.9)["heater"].on is True
    assert run(s, mem, temperature=15.9)["heater"].on is True
    assert run(s, mem, temperature=16.0)["heater"].on is False
    assert run(s, mem, temperature=17.9)["cooler"].on is False
    assert run(s, mem, temperature=18.1)["cooler"].on is True
    assert run(s, mem, temperature=16.1)["cooler"].on is True
    assert run(s, mem, temperature=16.0)["cooler"].on is False
    assert not run(s, mem)["heater"].on and not run(s, mem)["cooler"].on


def test_ventilation_follows_co2_and_drives_inlet_and_exhaust_together():
    s, mem = settings(co2={"low": 600, "high": 800}), RoomMemory()
    assert run(s, mem, co2=740)["fresh_air"].on is False
    decisions = run(s, mem, co2=760)
    assert decisions["fresh_air"].on and decisions["exhaust"].on and decisions["fresh_air"].code == "co2_high"
    assert run(s, mem, co2=710)["exhaust"].on is True
    assert run(s, mem, co2=700)["exhaust"].on is False


def test_ventilation_without_co2_reading_runs_the_fallback_interval():
    s = settings(ventilation={"fallback_on_min": 5, "fallback_every_min": 20})
    mem = RoomMemory()
    on = [run(s, mem, wall=NOON + timedelta(minutes=m))["fresh_air"].on for m in range(60)]
    assert sum(on) == 15
    codes = {run(s, mem, wall=NOON + timedelta(minutes=m))["fresh_air"].code for m in range(60)}
    assert codes == {"fallback_interval", "fallback_wait"}


def test_interval_ventilation_adds_to_co2_control():
    s = settings(ventilation={"interval_enabled": True, "interval_on_min": 6, "interval_every_min": 60})
    mem = RoomMemory()
    on = [run(s, mem, wall=NOON + timedelta(minutes=m), co2=650)["fresh_air"].on for m in range(120)]
    assert sum(on) == 12


def test_temperature_ventilation_needs_helpful_inflow_air():
    s = settings(temperature={"low": 12, "high": 16, "vent_assist": True}, co2={"control": False})
    mem = RoomMemory()
    assert run(s, mem, temperature=15.5, inflow_temperature=15.0)["fresh_air"].on is False
    assert run(s, mem, temperature=15.5, inflow_temperature=13.0)["fresh_air"].code == "cooling"
    assert run(s, mem, temperature=14.5, inflow_temperature=13.0)["fresh_air"].on is True
    assert run(s, mem, temperature=14.0, inflow_temperature=13.0)["fresh_air"].on is False
    assert run(s, mem, temperature=12.5, inflow_temperature=15.0)["fresh_air"].code == "heating"
    assert run(s, mem, temperature=12.5)["fresh_air"].on is False


def test_light_schedule_uses_local_wall_time():
    s, mem = settings(light={"mode": "schedule", "on_time": "08:00", "hours": 12}), RoomMemory()
    at = lambda h, m=0: run(s, mem, wall=datetime(2026, 6, 1, h, m, tzinfo=BERLIN))["light"].on  # noqa: E731
    assert [at(7, 59), at(8), at(19, 59), at(20)] == [False, True, True, False]
    assert run(settings(light={"mode": "on"}), mem)["light"].on is True
    assert run(settings(), mem)["light"].on is False


def test_schedule_wraps_past_midnight_and_handles_daylight_saving():
    late = timedelta(hours=8)
    assert schedule_active(datetime(2026, 6, 2, 3, 0, tzinfo=BERLIN), "22:00", late)
    assert not schedule_active(datetime(2026, 6, 2, 6, 0, tzinfo=BERLIN), "22:00", late)
    assert schedule_active(datetime(2026, 3, 29, 8, 30, tzinfo=BERLIN), "08:00", timedelta(hours=12))
    assert schedule_active(datetime(2026, 10, 25, 19, 30, tzinfo=BERLIN), "08:00", timedelta(hours=12))
    assert schedule_active(NOON, "00:00", timedelta(hours=24))
    assert not schedule_active(NOON, "00:00", timedelta(0))


def test_schedules_last_their_real_duration_across_clock_changes():
    def minutes_on(start: datetime, on_time: str, duration: timedelta) -> int:
        moments = (start + timedelta(minutes=m) for m in range(24 * 60))
        return sum(schedule_active(moment.astimezone(BERLIN), on_time, duration) for moment in moments)

    for day in (datetime(2026, 10, 24, 12, tzinfo=UTC), datetime(2026, 3, 28, 12, tzinfo=UTC)):
        assert minutes_on(day, "02:30", timedelta(minutes=30)) == 30
        assert minutes_on(day, "20:00", timedelta(hours=12)) == 720


def test_uv_and_circulation_modes():
    mem = RoomMemory()
    s = settings(
        uv={"mode": "with_ventilation"}, circulation={"mode": "with_humidifier"}, co2={"low": 600, "high": 800}
    )
    decisions = run(s, mem, co2=900, humidity=80)
    assert decisions["uv"].on and decisions["circulation"].on
    decisions = run(s, RoomMemory(), co2=600, humidity=99)
    assert not decisions["uv"].on and not decisions["circulation"].on
    s = settings(uv={"mode": "schedule", "on_time": "11:50", "minutes": 20})
    assert run(s, mem)["uv"].on is True
    assert run(s, mem, wall=NOON + timedelta(minutes=11))["uv"].on is False


def test_disabled_bands_control_nothing():
    s = settings(temperature={"enabled": False}, humidity={"enabled": False}, co2={"enabled": False})
    decisions = run(s, RoomMemory(), temperature=40, humidity=10, co2=9000)
    assert not any(decisions[role].on for role in ("heater", "cooler", "humidifier", "dehumidifier", "fresh_air"))


def test_interval_edges():
    assert not interval_active(0, 0, 600)
    assert interval_active(5, 600, 600)
    assert interval_active(599 - 97, 60, 600, offset=97) is False
    assert interval_active(600 - 97, 60, 600, offset=97) is True


def test_debounce_blocks_short_cycling_but_not_the_first_decision():
    switch = Switch()
    assert debounce(switch, True, 100.0, 30) == (True, 0.0)
    assert debounce(switch, False, 100.0, 30) == (False, 0.0)
    assert debounce(switch, True, 110.0, 30) == (False, 20.0)
    assert debounce(switch, True, 130.0, 30) == (True, 0.0)


def test_settings_validation_rejects_inconsistent_bands():
    for bad in (
        {"humidity": {"low": 95, "high": 90}},
        {"temperature": {"low": 12, "high": 17, "alarm_low": 13}},
        {"co2": {"low": 600, "high": 800, "alarm_high": 700}},
        {"light": {"on_time": "25:00"}},
        {"ventilation": {"interval_on_min": 90, "interval_every_min": 60}},
    ):
        with pytest.raises(ValidationError):
            settings(**bad)
