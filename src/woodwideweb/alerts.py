from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from .db import Database, add_log
from .i18n import duration, tr
from .models import Notify

log = logging.getLogger(__name__)

LEVEL = {"info": 0, "warning": 1, "critical": 2}
TAGS = {
    "info": "information_source",
    "warning": "warning",
    "critical": "rotating_light",
    "resolved": "white_check_mark",
}
CLEAR_S = 60.0


@dataclass
class Condition:
    key: str
    kind: str
    severity: str
    title: str
    message: str
    delay_s: float = 0.0
    room_id: int | None = None
    repeat: bool = True


@dataclass
class Alert:
    id: int
    key: str
    kind: str
    severity: str
    room_id: int | None
    title: str
    message: str
    started_at: int
    acked_at: int | None = None
    acked_by: str | None = None
    notified_mono: float = 0.0
    seen_mono: float = 0.0
    repeat: bool = True
    peak: str = ""
    lower_since: float | None = None

    def public(self) -> dict:
        return {
            "id": self.id,
            "key": self.key,
            "kind": self.kind,
            "severity": self.severity,
            "room_id": self.room_id,
            "title": self.title,
            "message": self.message,
            "started_at": self.started_at,
            "acked_at": self.acked_at,
            "acked_by": self.acked_by,
        }


class Notifier:
    """ntfy client with a bounded retry queue; never blocks the control loop."""

    def __init__(self, settings: Callable[[], Notify], public_url: str = ""):
        self._settings = settings
        self._public_url = public_url
        self._queue: deque[dict] = deque(maxlen=200)
        self._wake = asyncio.Event()
        self.last_error: str | None = None
        self.sent = 0

    def notify(
        self, severity: str, title: str, message: str, tag: str | None = None, room_id: int | None = None
    ) -> None:
        cfg = self._settings()
        if not cfg.enabled or not cfg.topic or LEVEL.get(severity, 0) < LEVEL[cfg.min_severity]:
            return
        priority = {"critical": cfg.priority_critical, "warning": cfg.priority_warning}.get(severity, 3)
        if tag == "resolved":
            priority = min(priority, 3)
        body = {
            "topic": cfg.topic,
            "title": title,
            "message": message,
            "priority": priority,
            "tags": [TAGS.get(tag or severity, "mushroom")],
        }
        if self._public_url:
            body["click"] = f"{self._public_url}/#/room/{room_id}" if room_id else self._public_url
        self._queue.append(body)
        self._wake.set()

    async def post(self, client: httpx.AsyncClient, body: dict) -> None:
        cfg = self._settings()
        headers = {"Authorization": f"Bearer {cfg.token}"} if cfg.token else {}
        response = await client.post(cfg.server.rstrip("/") + "/", json=body, headers=headers)
        response.raise_for_status()

    async def test(self, lang: str) -> str | None:
        cfg = self._settings()
        if not cfg.topic:
            return "no topic configured"
        body = {
            "topic": cfg.topic,
            "title": tr(lang, "alert.test.title"),
            "message": tr(lang, "alert.test.message"),
            "tags": ["mushroom"],
        }
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await self.post(client, body)
        except Exception as error:
            return f"{type(error).__name__}: {error}"
        return None

    async def run(self) -> None:
        delay = 10.0
        async with httpx.AsyncClient(timeout=10) as client:
            while True:
                await self._wake.wait()
                while self._queue:
                    body = self._queue[0]
                    try:
                        await self.post(client, body)
                    except Exception as error:
                        self.last_error = f"{type(error).__name__}: {error}"
                        status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else 0
                        if 400 <= status < 500 and status not in (408, 429):
                            log.error("ntfy rejected a notification, dropping it: %s", self.last_error)
                        else:
                            log.warning("ntfy delivery failed, retrying in %.0f s: %s", delay, self.last_error)
                            await asyncio.sleep(delay)
                            delay = min(delay * 2, 900.0)
                            continue
                    else:
                        self.sent += 1
                        self.last_error = None
                        delay = 10.0
                    if self._queue and self._queue[0] is body:
                        self._queue.popleft()
                self._wake.clear()


class AlertManager:
    """Debounces conditions into alerts, persists them and hands them to the notifier."""

    def __init__(self, db: Database, notify: Callable[..., None], settings: Callable[[], Notify], lang: str):
        self.db = db
        self._notify = notify
        self._settings = settings
        self.lang = lang
        self.pending: dict[str, float] = {}
        self.active: dict[str, Alert] = {}
        self._next_id = 1

    def load(self, conn: sqlite3.Connection, mono: float) -> None:
        self._next_id = (conn.execute("SELECT MAX(id) FROM alerts").fetchone()[0] or 0) + 1
        for row in conn.execute("SELECT * FROM alerts WHERE ended_at IS NULL"):
            self.active[row["key"]] = Alert(
                id=row["id"],
                key=row["key"],
                kind=row["kind"],
                severity=row["severity"],
                room_id=row["room_id"],
                title=row["title"],
                message=row["message"],
                started_at=row["started_at"],
                acked_at=row["acked_at"],
                acked_by=row["acked_by"],
                notified_mono=mono,
                seen_mono=mono,
                peak=row["severity"],
            )

    def update(self, conditions: list[Condition], mono: float, wall: float) -> None:
        present = set()
        for condition in conditions:
            present.add(condition.key)
            alert = self.active.get(condition.key)
            if alert:
                alert.seen_mono = mono
                alert.kind, alert.room_id, alert.repeat = condition.kind, condition.room_id, condition.repeat
                alert.title, alert.message = condition.title, condition.message
                self._follow(alert, condition.severity, mono, wall)
                continue
            first = self.pending.setdefault(condition.key, mono)
            if mono - first >= condition.delay_s:
                del self.pending[condition.key]
                self._raise(condition, mono, wall)
        for key in [k for k in self.pending if k not in present]:
            del self.pending[key]
        repeat_s = self._settings().repeat_hours * 3600
        for key, alert in list(self.active.items()):
            if key not in present and mono - alert.seen_mono >= CLEAR_S:
                self._resolve(alert, mono, wall)
            elif (
                repeat_s > 0
                and alert.repeat
                and alert.acked_at is None
                and alert.severity != "info"
                and mono - alert.notified_mono >= repeat_s
            ):
                alert.notified_mono = mono
                self._notify(
                    alert.severity,
                    tr(self.lang, "alert.reminder", title=alert.title),
                    alert.message,
                    room_id=alert.room_id,
                )
                self.db.submit(_touch, alert.id, int(wall))

    def _raise(self, condition: Condition, mono: float, wall: float) -> None:
        alert = Alert(
            id=self._next_id,
            key=condition.key,
            kind=condition.kind,
            severity=condition.severity,
            room_id=condition.room_id,
            title=condition.title,
            message=condition.message,
            started_at=int(wall),
            notified_mono=mono,
            seen_mono=mono,
            repeat=condition.repeat,
            peak=condition.severity,
        )
        self._next_id += 1
        self.active[alert.key] = alert
        log.warning("alert raised [%s] %s: %s", alert.severity, alert.title, alert.message)
        self._notify(alert.severity, alert.title, alert.message, room_id=alert.room_id)
        self.db.submit(_insert, alert, tr(self.lang, "log.alert_raised", title=alert.title))

    def _follow(self, alert: Alert, severity: str, mono: float, wall: float) -> None:
        """Severity follows the condition: up at once and announced, down only once it has held for a while."""
        if LEVEL[severity] >= LEVEL[alert.severity]:
            alert.lower_since = None
            if LEVEL[severity] > LEVEL[alert.severity]:
                self._escalate(alert, severity, mono, wall)
        elif alert.lower_since is None:
            alert.lower_since = mono
        elif mono - alert.lower_since >= CLEAR_S:
            alert.severity, alert.lower_since = severity, None

    def _escalate(self, alert: Alert, severity: str, mono: float, wall: float) -> None:
        alert.severity, alert.acked_at, alert.acked_by, alert.notified_mono = severity, None, None, mono
        alert.peak = max(alert.peak or severity, severity, key=LEVEL.__getitem__)
        log.warning("alert escalated [%s] %s: %s", alert.severity, alert.title, alert.message)
        self._notify(alert.severity, alert.title, alert.message, room_id=alert.room_id)
        self.db.submit(_amend, alert, int(wall), tr(self.lang, "log.alert_raised", title=alert.title))

    def _resolve(self, alert: Alert, mono: float, wall: float, quiet: bool = False) -> None:
        del self.active[alert.key]
        alert.severity = alert.peak or alert.severity
        log.info("alert %s: %s", "withdrawn" if quiet else "resolved", alert.title)
        if not quiet and self._settings().notify_resolved and alert.severity != "info":
            self._notify(
                alert.severity,
                tr(self.lang, "alert.resolved", title=alert.title),
                tr(self.lang, "alert.resolved.message", duration=duration(wall - alert.started_at)),
                tag="resolved",
                room_id=alert.room_id,
            )
        self.db.submit(_close, alert, int(wall), tr(self.lang, "log.alert_cleared", title=alert.title))

    def ack(self, alert_id: int, actor: str | None, wall: float) -> Alert | None:
        for alert in self.active.values():
            if alert.id == alert_id:
                alert.acked_at, alert.acked_by = int(wall), actor
                return alert
        return None

    def drop(self, prefix: str, mono: float, wall: float, suffixes: tuple[str, ...] = ("",)) -> None:
        """End alarms an operator action made moot, without announcing them as resolved."""
        for key, alert in list(self.active.items()):
            if key.startswith(prefix) and key.endswith(suffixes):
                self._resolve(alert, mono, wall, quiet=True)
        for key in [k for k in self.pending if k.startswith(prefix) and k.endswith(suffixes)]:
            del self.pending[key]


def _insert(conn: sqlite3.Connection, alert: Alert, summary: str) -> None:
    a = alert
    conn.execute(
        "INSERT OR REPLACE INTO alerts(id, key, kind, severity, room_id, title, message, started_at, notified_at,"
        " notify_count) VALUES(?,?,?,?,?,?,?,?,?,1)",
        (a.id, a.key, a.kind, a.severity, a.room_id, a.title, a.message, a.started_at, a.started_at),
    )
    add_log(conn, alert.started_at, "alarm", summary, room_id=alert.room_id, details={"message": alert.message})


def _amend(conn: sqlite3.Connection, alert: Alert, ts: int, summary: str) -> None:
    a = alert
    conn.execute(
        "UPDATE alerts SET kind=?, severity=?, room_id=?, title=?, message=?, acked_at=NULL, acked_by=NULL,"
        " notified_at=?, notify_count=notify_count+1 WHERE id=?",
        (a.kind, a.severity, a.room_id, a.title, a.message, ts, a.id),
    )
    add_log(conn, ts, "alarm", summary, room_id=a.room_id, details={"message": a.message})


def _close(conn: sqlite3.Connection, alert: Alert, ts: int, summary: str) -> None:
    a = alert
    conn.execute(
        "UPDATE alerts SET ended_at=?, kind=?, severity=?, room_id=?, title=?, message=? WHERE id=?",
        (ts, a.kind, a.severity, a.room_id, a.title, a.message, a.id),
    )
    add_log(conn, ts, "alarm", summary, room_id=a.room_id)


def _touch(conn: sqlite3.Connection, alert_id: int, ts: int) -> None:
    conn.execute("UPDATE alerts SET notified_at=?, notify_count=notify_count+1 WHERE id=?", (ts, alert_id))
