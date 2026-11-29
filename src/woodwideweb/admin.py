"""Operator actions: every change is validated, persisted, logged and then applied to the engine."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import backup, history
from .db import add_log, set_json
from .engine import (
    RESERVED_OUTPUT,
    Engine,
    Room,
    _insert,
    _set_mode,
    _update,
    guess_output_role,
    guess_sensor_role,
)
from .i18n import tr
from .models import (
    METRICS,
    ApplyProfile,
    DevicePatch,
    OutputMode,
    OutputPatch,
    ProfileIn,
    RoomCreate,
    RoomPatch,
    RoomSettings,
    SensorPatch,
    SystemSettings,
)


class NotFound(Exception):
    pass


class Rejected(Exception):
    pass


def diff(old: Any, new: Any, path: str = "") -> list[dict]:
    if isinstance(old, dict) and isinstance(new, dict):
        changes = []
        for key in sorted(set(old) | set(new)):
            changes += diff(old.get(key), new.get(key), f"{path}.{key}" if path else key)
        return changes
    return [] if old == new else [{"path": path, "old": old, "new": new}]


class Admin:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.db = engine.db

    @property
    def lang(self) -> str:
        return self.engine.lang

    def _now(self) -> int:
        return int(self.engine.clock.time())

    def _room(self, room_id: int) -> Room:
        room = self.engine.rooms.get(room_id)
        if room is None:
            raise NotFound(f"room {room_id}")
        return room

    def _withdraw_climate(self, room: Room, everything: bool = False) -> None:
        """Climate alarms the operator just switched off end without an all-clear."""
        engine, settings = self.engine, room.settings
        mono, wall = engine.clock.mono(), engine.clock.time()
        for metric in METRICS:
            if everything or not settings.alarms.enabled or not settings.band(metric).enabled:
                engine.alerts.drop(f"room:{room.id}:{metric}:", mono, wall, (":high", ":low"))

    # ---- rooms ------------------------------------------------------------------------------

    def room_detail(self, room_id: int) -> dict:
        room = self._room(room_id)
        phase = self.engine.phase_info(room, self.engine.clock.time())
        modified = False
        if phase:
            source = self.engine.profiles[room.profile_id]["phases"][room.phase_index]["settings"]
            modified = RoomSettings.model_validate(source) != room.settings
        return {
            "id": room.id,
            "name": room.name,
            "kind": room.kind,
            "active": room.active,
            "sort": room.sort,
            "layout": {"x": room.x, "y": room.y, "w": room.w, "h": room.h},
            "settings": room.settings.model_dump(),
            "phase": phase,
            "modified": modified,
            "snooze_until": room.snooze_until,
        }

    async def create_room(self, data: RoomCreate, actor: str | None) -> int:
        engine, settings = self.engine, RoomSettings()
        sort = max((r.sort for r in engine.rooms.values()), default=0) + 1
        row = {"name": data.name, "kind": data.kind, "sort": sort, "active": 0, "settings": settings.model_dump_json()}
        summary = tr(self.lang, "log.room_created", name=data.name)

        def write(conn: sqlite3.Connection) -> int:
            room_id = _insert(conn, "rooms", row)
            add_log(conn, self._now(), "settings", summary, actor, room_id)
            return room_id

        room_id = await self.db.run(write)
        engine.rooms[room_id] = Room(
            id=room_id,
            name=data.name,
            kind=data.kind,
            sort=sort,
            active=False,
            x=None,
            y=None,
            w=None,
            h=None,
            settings=settings,
        )
        engine.wake()
        return room_id

    async def update_room(self, room_id: int, patch: RoomPatch, actor: str | None) -> None:
        room = self._room(room_id)
        changes = {
            k: v for k, v in patch.model_dump(exclude_unset=True).items() if v is not None and getattr(room, k) != v
        }
        if not changes:
            return
        entries = []
        if "name" in changes:
            entries.append(tr(self.lang, "log.room_renamed", old=room.name, new=changes["name"]))
        if "active" in changes:
            entries.append(tr(self.lang, "log.room_active" if changes["active"] else "log.room_inactive"))

        def write(conn: sqlite3.Connection) -> None:
            _update(conn, "rooms", room_id, {k: int(v) if isinstance(v, bool) else v for k, v in changes.items()})
            for summary in entries:
                add_log(conn, self._now(), "settings", summary, actor, room_id)

        await self.db.run(write)
        for key, value in changes.items():
            setattr(room, key, value)
        if changes.get("active") is False:
            self.engine.alerts.drop(f"room:{room_id}:", self.engine.clock.mono(), self.engine.clock.time())
        self.engine.wake()

    async def delete_room(self, room_id: int, actor: str | None) -> None:
        room, engine = self._room(room_id), self.engine
        summary = tr(self.lang, "log.room_deleted", name=room.name)

        def write(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE outputs SET room_id=NULL, role='none', mode='auto', override_until=NULL WHERE room_id=?",
                (room_id,),
            )
            conn.execute("UPDATE sensors SET room_id=NULL WHERE room_id=?", (room_id,))
            conn.execute("DELETE FROM rooms WHERE id=?", (room_id,))
            history.forget(conn, "room", [room_id])
            add_log(conn, self._now(), "settings", summary, actor)

        await self.db.run(write)
        for output in engine.outputs.values():
            if output.room_id == room_id:
                engine.release(output)
                output.room_id, output.role = None, "none"
                output.mode, output.override_until = "auto", None
        for sensor in engine.sensors.values():
            if sensor.room_id == room_id:
                sensor.room_id = None
        del engine.rooms[room_id]
        engine.alerts.drop(f"room:{room_id}:", engine.clock.mono(), engine.clock.time())
        engine.wake()

    async def set_settings(self, room_id: int, settings: RoomSettings, comment: str, actor: str | None) -> list[dict]:
        room = self._room(room_id)
        changes = diff(room.settings.model_dump(), settings.model_dump())
        if not changes and not room.settings_error:
            return []
        summary = tr(self.lang, "log.settings", count=len(changes))
        details = {"changes": changes, "comment": comment} if comment else {"changes": changes}

        def write(conn: sqlite3.Connection) -> None:
            _update(conn, "rooms", room_id, {"settings": settings.model_dump_json()})
            add_log(conn, self._now(), "settings", summary, actor, room_id, details)

        await self.db.run(write)
        room.settings, room.settings_error = settings, None
        self._withdraw_climate(room)
        self.engine.wake()
        return changes

    async def apply_profile(self, room_id: int, data: ApplyProfile, actor: str | None) -> None:
        room = self._room(room_id)
        profile = self.engine.profiles.get(data.profile_id)
        if profile is None or data.phase_index >= len(profile["phases"]):
            raise NotFound("profile phase")
        phase = profile["phases"][data.phase_index]
        settings = RoomSettings.model_validate(phase["settings"])
        started = self._now() if data.restart_clock or room.phase_started_at is None else room.phase_started_at
        changes = diff(room.settings.model_dump(), settings.model_dump())
        summary = tr(self.lang, "log.profile", profile=profile["name"], phase=phase["name"])
        details = {"changes": changes, "profile_id": profile["id"], "phase_index": data.phase_index}
        if data.comment:
            details["comment"] = data.comment
        values = {
            "settings": settings.model_dump_json(),
            "profile_id": profile["id"],
            "phase_index": data.phase_index,
            "phase_started_at": started,
        }

        def write(conn: sqlite3.Connection) -> None:
            _update(conn, "rooms", room_id, values)
            add_log(conn, self._now(), "profile", summary, actor, room_id, details)

        await self.db.run(write)
        room.settings, room.profile_id, room.settings_error = settings, profile["id"], None
        room.phase_index, room.phase_started_at = data.phase_index, started
        self._withdraw_climate(room)
        self.engine.wake()

    async def snooze(self, room_id: int, minutes: int, actor: str | None) -> None:
        room = self._room(room_id)
        until = self._now() + minutes * 60 if minutes else None
        summary = tr(self.lang, "log.snooze", minutes=minutes) if minutes else tr(self.lang, "log.snooze_off")

        def write(conn: sqlite3.Connection) -> None:
            _update(conn, "rooms", room_id, {"snooze_until": until})
            add_log(conn, self._now(), "alarm", summary, actor, room_id)

        await self.db.run(write)
        room.snooze_until = until
        if until:
            self._withdraw_climate(room, everything=True)
        self.engine.wake()

    # ---- devices, sensors, outputs ----------------------------------------------------------

    def _check_room(self, fields: dict) -> None:
        if fields.get("room_id") is not None and fields["room_id"] not in self.engine.rooms:
            raise NotFound(f"room {fields['room_id']}")

    async def patch_device(self, device_id: int, patch: DevicePatch) -> None:
        device = self.engine.devices.get(device_id)
        if device is None:
            raise NotFound(f"device {device_id}")
        name = (patch.name or "").strip() or None
        await self.db.run(_update, "devices", device_id, {"name": name})
        device.name = name

    async def delete_device(self, device_id: int, actor: str | None) -> None:
        engine = self.engine
        device = engine.devices.get(device_id)
        if device is None:
            raise NotFound(f"device {device_id}")
        sensors = [s for s in engine.sensors.values() if s.device_id == device_id]
        outputs = [o for o in engine.outputs.values() if o.device_id == device_id]
        summary = tr(self.lang, "log.device_deleted", device=device.title)

        def write(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM devices WHERE id=?", (device_id,))
            history.forget(conn, "sensor", [s.id for s in sensors])
            history.forget(conn, "output", [o.id for o in outputs])
            add_log(conn, self._now(), "mapping", summary, actor)

        await self.db.run(write)
        for output in outputs:
            engine.release(output)
            del engine.outputs[output.id]
            del engine._output_key[(device_id, output.name)]
        for sensor in sensors:
            del engine.sensors[sensor.id]
            del engine._sensor_key[(device_id, sensor.name)]
        del engine.devices[device_id]
        del engine._by_prefix[device.prefix]
        mono, wall = engine.clock.mono(), engine.clock.time()
        engine.alerts.drop(f"device:{device_id}:", mono, wall)
        engine.wake()

    async def patch_sensor(self, sensor_id: int, patch: SensorPatch, actor: str | None) -> None:
        sensor = self.engine.sensors.get(sensor_id)
        if sensor is None:
            raise NotFound(f"sensor {sensor_id}")
        fields = patch.model_dump(exclude_unset=True)
        self._check_room(fields)
        if "label" in fields:
            fields["label"] = (fields["label"] or "").strip() or None
        changes = {
            k: v for k, v in fields.items() if (v is not None or k in ("room_id", "label")) and getattr(sensor, k) != v
        }
        if not changes:
            return
        summary = tr(self.lang, "log.sensor_mapped", sensor=sensor.title)
        before = {k: getattr(sensor, k) for k in changes}

        def write(conn: sqlite3.Connection) -> None:
            _update(conn, "sensors", sensor_id, {k: int(v) if isinstance(v, bool) else v for k, v in changes.items()})
            add_log(
                conn,
                self._now(),
                "mapping",
                summary,
                actor,
                changes.get("room_id", sensor.room_id),
                {"changes": diff(before, changes)},
            )

        await self.db.run(write)
        for key, value in changes.items():
            setattr(sensor, key, value)
        self.engine.wake()

    async def patch_output(self, output_id: int, patch: OutputPatch, actor: str | None) -> None:
        output = self.engine.outputs.get(output_id)
        if output is None:
            raise NotFound(f"output {output_id}")
        fields = patch.model_dump(exclude_unset=True)
        self._check_room(fields)
        if "label" in fields:
            fields["label"] = (fields["label"] or "").strip() or None
        nullable = ("room_id", "label", "min_switch_s")
        changes = {k: v for k, v in fields.items() if (v is not None or k in nullable) and getattr(output, k) != v}
        if not changes:
            return
        if output.name == RESERVED_OUTPUT and changes.get("role", "none") != "none":
            raise Rejected(
                "an output named 'alive' cannot be controlled: its command topic is the controller's heartbeat. "
                "Rename the output on the controller."
            )
        summary = tr(self.lang, "log.output_mapped", output=output.title)
        before = {k: getattr(output, k) for k in changes}
        leaving = output.managed and ("room_id" in changes or "role" in changes)
        stored = {**changes, "mode": "auto", "override_until": None} if leaving else changes

        def write(conn: sqlite3.Connection) -> None:
            _update(conn, "outputs", output_id, stored)
            add_log(
                conn,
                self._now(),
                "mapping",
                summary,
                actor,
                changes.get("room_id", output.room_id),
                {"changes": diff(before, changes)},
            )

        await self.db.run(write)
        was_managed = output.managed
        moved = "room_id" in changes or "role" in changes
        for key, value in changes.items():
            setattr(output, key, value)
        if was_managed and (moved or not output.managed):
            self.engine.release(output)
            output.mode, output.override_until = "auto", None
        self.engine.wake()

    async def set_output_mode(self, output_id: int, data: OutputMode, actor: str | None) -> None:
        output = self.engine.outputs.get(output_id)
        if output is None:
            raise NotFound(f"output {output_id}")
        if not output.managed:
            raise Rejected("output is not assigned to a room")
        level = data.level if data.level is not None else output.manual_level
        until = self._now() + data.minutes * 60 if data.minutes and data.mode != "auto" else None
        duration = tr(self.lang, "log.duration", minutes=data.minutes) if until else ""
        key = {"on": "log.override_on", "off": "log.override_off", "auto": "log.override_auto"}[data.mode]
        summary = tr(self.lang, key, output=output.title, duration=duration)
        await self.db.run(_set_mode, output_id, data.mode, level, until, self._now(), summary, output.room_id, actor)
        output.mode, output.manual_level, output.override_until = data.mode, level, until
        self.engine.wake()

    async def auto_assign(self, device_id: int, room_id: int, actor: str | None) -> None:
        engine = self.engine
        if device_id not in engine.devices:
            raise NotFound(f"device {device_id}")
        self._room(room_id)
        for sensor in [s for s in engine.sensors.values() if s.device_id == device_id]:
            await self.patch_sensor(sensor.id, SensorPatch(room_id=room_id, role=guess_sensor_role(sensor.name)), actor)
        for output in [o for o in engine.outputs.values() if o.device_id == device_id]:
            await self.patch_output(output.id, OutputPatch(room_id=room_id, role=guess_output_role(output.name)), actor)

    def watchdog_test(self, device_id: int) -> None:
        device = self.engine.devices.get(device_id)
        if device is None:
            raise NotFound(f"device {device_id}")
        if error := self.engine.start_watchdog_test(device):
            raise Rejected(error)

    # ---- profiles ---------------------------------------------------------------------------

    def profiles(self) -> list[dict]:
        used = {}
        for room in self.engine.rooms.values():
            if room.profile_id is not None:
                used.setdefault(room.profile_id, []).append(room.id)
        return [
            {**p, "rooms": used.get(p["id"], [])} for p in sorted(self.engine.profiles.values(), key=lambda p: p["id"])
        ]

    async def save_profile(self, profile_id: int | None, data: ProfileIn, actor: str | None) -> int:
        engine = self.engine
        if profile_id is not None and profile_id not in engine.profiles:
            raise NotFound(f"profile {profile_id}")
        payload = data.model_dump()
        values = {
            "name": payload["name"],
            "species": payload["species"],
            "description": payload["description"],
            "phases": json.dumps(payload["phases"]),
            "updated_at": self._now(),
        }
        summary = tr(self.lang, "log.profile_saved", profile=data.name)

        def write(conn: sqlite3.Connection) -> int:
            if profile_id is None:
                new_id = _insert(conn, "profiles", values)
            else:
                _update(conn, "profiles", profile_id, values)
                new_id = profile_id
            add_log(conn, self._now(), "profile", summary, actor)
            return new_id

        new_id = await self.db.run(write)
        builtin = engine.profiles.get(new_id, {}).get("builtin", 0)
        engine.profiles[new_id] = {"id": new_id, **payload, "builtin": builtin, "updated_at": values["updated_at"]}
        for room in engine.rooms.values():
            if room.profile_id == new_id and (room.phase_index or 0) >= len(payload["phases"]):
                room.profile_id = room.phase_index = room.phase_started_at = None
                await self.db.run(
                    _update, "rooms", room.id, {"profile_id": None, "phase_index": None, "phase_started_at": None}
                )
        return new_id

    async def delete_profile(self, profile_id: int, actor: str | None) -> None:
        engine = self.engine
        profile = engine.profiles.get(profile_id)
        if profile is None:
            raise NotFound(f"profile {profile_id}")
        summary = tr(self.lang, "log.profile_deleted", profile=profile["name"])

        def write(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
            conn.execute(
                "UPDATE rooms SET profile_id=NULL, phase_index=NULL, phase_started_at=NULL WHERE profile_id=?",
                (profile_id,),
            )
            add_log(conn, self._now(), "profile", summary, actor)

        await self.db.run(write)
        del engine.profiles[profile_id]
        for room in engine.rooms.values():
            if room.profile_id == profile_id:
                room.profile_id = room.phase_index = room.phase_started_at = None

    # ---- logbook and alerts -----------------------------------------------------------------

    async def logbook(
        self,
        room_id: int | None,
        category: str | None,
        search: str | None,
        before: int | None,
        after: int | None,
        limit: int,
    ) -> list[dict]:
        clauses, params = [], []
        for clause, value in (
            ("room_id=?", room_id),
            ("category=?", category),
            ("id<?", before),
            ("ts>=?", after),
        ):
            if value is not None:
                clauses.append(clause)
                params.append(value)
        if search:
            clauses.append("(summary LIKE ? OR details LIKE ? OR actor LIKE ?)")
            params += [f"%{search}%"] * 3
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        def read(conn: sqlite3.Connection) -> list[dict]:
            rows = conn.execute(f"SELECT * FROM logbook {where} ORDER BY id DESC LIMIT ?", (*params, limit))
            return [{**dict(r), "details": json.loads(r["details"]) if r["details"] else None} for r in rows]

        return await self.db.query(read)

    async def add_note(self, room_id: int | None, text: str, actor: str | None) -> int:
        if room_id is not None:
            self._room(room_id)
        return await self.db.run(add_log, self._now(), "note", text.strip(), actor, room_id)

    async def alert_history(self, limit: int) -> list[dict]:
        def read(conn: sqlite3.Connection) -> list[dict]:
            return [dict(r) for r in conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,))]

        return await self.db.query(read)

    async def ack_alert(self, alert_id: int, actor: str | None) -> None:
        engine = self.engine
        alert = engine.alerts.ack(alert_id, actor, engine.clock.time())
        if alert is None:
            raise NotFound(f"alert {alert_id}")
        if alert.key == "system:recovered":
            engine.recovery_acked = True
        summary = tr(self.lang, "log.alert_ack", title=alert.title)

        def write(conn: sqlite3.Connection) -> None:
            _update(conn, "alerts", alert_id, {"acked_at": alert.acked_at, "acked_by": actor})
            add_log(conn, self._now(), "alarm", summary, actor, alert.room_id)

        await self.db.run(write)

    # ---- system -----------------------------------------------------------------------------

    def system_settings(self) -> dict:
        data = self.engine.system.model_dump()
        data["notify"]["token"] = "********" if data["notify"]["token"] else ""
        return data

    async def set_system(self, settings: SystemSettings, actor: str | None) -> None:
        engine = self.engine
        if settings.notify.token == "********":
            settings.notify.token = engine.system.notify.token
        changes = diff(engine.system.model_dump(), settings.model_dump())
        if not changes:
            return
        for change in changes:
            if change["path"] == "notify.token":
                change["old"], change["new"] = "…", "…"
        summary = tr(self.lang, "log.system_settings", count=len(changes))

        def write(conn: sqlite3.Connection) -> None:
            set_json(conn, "settings", "system", settings.model_dump())
            add_log(conn, self._now(), "system", summary, actor, None, {"changes": changes})

        await self.db.run(write)
        engine.system = settings
        engine.wake()

    async def test_notify(self) -> str | None:
        return await self.engine.notifier.test(self.lang)

    def backups(self) -> list[dict]:
        return backup.list_backups(self.engine.cfg.backup_dir)

    async def series(self, items: list[tuple[str, int, str]], start: int, end: int, points: int) -> dict:
        engine = self.engine
        return await self.db.query(
            history.series,
            items,
            start,
            end,
            points,
            engine.cfg.sample_interval_s,
            engine.system.raw_retention_days,
            self._now(),
        )

    async def storage_info(self) -> dict:
        def read(conn: sqlite3.Connection) -> dict:
            first = conn.execute("SELECT MIN(ts) FROM room_rollup").fetchone()[0]
            return {"first_rollup": first}

        info = await self.db.query(read)
        return {**info, "db_bytes": self.db.size_bytes(), "backups": self.backups()}
