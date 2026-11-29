from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

ROLLUP_S = 300

_METRIC_COLS = ("temperature", "humidity", "co2", "pressure")


def _agg_cols(cols: tuple[str, ...]) -> str:
    return ", ".join(f"{c} REAL, {c}_min REAL, {c}_max REAL" for c in cols)


MIGRATIONS: list[str] = [
    f"""
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE rooms(
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'other',
        sort INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
        x REAL, y REAL, w REAL, h REAL, settings TEXT NOT NULL,
        profile_id INTEGER, phase_index INTEGER, phase_started_at INTEGER, snooze_until INTEGER);
    CREATE TABLE devices(
        id INTEGER PRIMARY KEY, prefix TEXT NOT NULL UNIQUE, name TEXT,
        created_at INTEGER NOT NULL, last_seen_at INTEGER);
    CREATE TABLE sensors(
        id INTEGER PRIMARY KEY, device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
        name TEXT NOT NULL, label TEXT, room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
        role TEXT NOT NULL DEFAULT 'room', use_temperature INTEGER NOT NULL DEFAULT 1,
        use_humidity INTEGER NOT NULL DEFAULT 1, use_co2 INTEGER NOT NULL DEFAULT 1,
        caps TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL, UNIQUE(device_id, name));
    CREATE TABLE outputs(
        id INTEGER PRIMARY KEY, device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
        name TEXT NOT NULL, label TEXT, room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
        role TEXT NOT NULL DEFAULT 'none', kind TEXT NOT NULL DEFAULT 'switch',
        on_level INTEGER NOT NULL DEFAULT 100, mode TEXT NOT NULL DEFAULT 'auto',
        manual_level INTEGER NOT NULL DEFAULT 100, override_until INTEGER, min_switch_s INTEGER,
        created_at INTEGER NOT NULL, UNIQUE(device_id, name));
    CREATE TABLE profiles(
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, species TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '', phases TEXT NOT NULL, builtin INTEGER NOT NULL DEFAULT 0,
        updated_at INTEGER NOT NULL);
    CREATE TABLE logbook(
        id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, actor TEXT, room_id INTEGER,
        category TEXT NOT NULL, summary TEXT NOT NULL, details TEXT);
    CREATE INDEX logbook_ts ON logbook(ts);
    CREATE TABLE alerts(
        id INTEGER PRIMARY KEY, key TEXT NOT NULL, kind TEXT NOT NULL, severity TEXT NOT NULL,
        room_id INTEGER, title TEXT NOT NULL, message TEXT NOT NULL, started_at INTEGER NOT NULL,
        ended_at INTEGER, acked_at INTEGER, acked_by TEXT, notified_at INTEGER,
        notify_count INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX alerts_open ON alerts(ended_at, started_at);
    CREATE TABLE sensor_samples(
        id INTEGER NOT NULL, ts INTEGER NOT NULL,
        temperature REAL, humidity REAL, co2 REAL, pressure REAL,
        PRIMARY KEY(id, ts)) WITHOUT ROWID;
    CREATE TABLE output_samples(
        id INTEGER NOT NULL, ts INTEGER NOT NULL, value REAL,
        PRIMARY KEY(id, ts)) WITHOUT ROWID;
    CREATE TABLE room_samples(
        id INTEGER NOT NULL, ts INTEGER NOT NULL,
        temperature REAL, humidity REAL, co2 REAL,
        temperature_low REAL, temperature_high REAL, humidity_low REAL, humidity_high REAL,
        co2_low REAL, co2_high REAL,
        PRIMARY KEY(id, ts)) WITHOUT ROWID;
    CREATE TABLE sensor_rollup(
        id INTEGER NOT NULL, ts INTEGER NOT NULL, n INTEGER NOT NULL, {_agg_cols(_METRIC_COLS)},
        PRIMARY KEY(id, ts)) WITHOUT ROWID;
    CREATE TABLE output_rollup(
        id INTEGER NOT NULL, ts INTEGER NOT NULL, n INTEGER NOT NULL, {_agg_cols(("value",))},
        PRIMARY KEY(id, ts)) WITHOUT ROWID;
    CREATE TABLE room_rollup(
        id INTEGER NOT NULL, ts INTEGER NOT NULL, n INTEGER NOT NULL, {_agg_cols(_METRIC_COLS[:3])},
        temperature_low REAL, temperature_high REAL, humidity_low REAL, humidity_high REAL,
        co2_low REAL, co2_high REAL,
        PRIMARY KEY(id, ts)) WITHOUT ROWID;
    """,
]


def connect(path: Path, readonly: bool = False, durable: bool = True) -> sqlite3.Connection:
    uri = f"{path.resolve().as_uri()}?mode=ro" if readonly else path.resolve().as_uri()
    conn = sqlite3.connect(uri, uri=True, timeout=30, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    if not readonly:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(f"PRAGMA synchronous={'FULL' if durable else 'OFF'}")
    return conn


CONFIG_TABLES = ("meta", "settings", "rooms", "devices", "sensors", "outputs", "profiles")


def healthy(path: Path) -> bool:
    """Cheap startup check: the file opens and every configuration table is readable."""
    try:
        conn = sqlite3.connect(path, timeout=30)
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in CONFIG_TABLES:
                if table in tables:
                    conn.execute(f"SELECT * FROM {table}").fetchall()
            return True
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def verified(path: Path) -> bool:
    try:
        conn = sqlite3.connect(path, timeout=30)
        try:
            return conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for index in range(version, len(MIGRATIONS)):
        conn.execute("BEGIN")
        try:
            for statement in MIGRATIONS[index].split(";"):
                if statement.strip():
                    conn.execute(statement)
            conn.execute(f"PRAGMA user_version={index + 1}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


class Database:
    """One writer thread and a small reader pool on a WAL-mode SQLite file."""

    def __init__(self, path: Path, durable: bool = True):
        self.path = path
        self.durable = durable
        self.write_errors = 0
        self.last_error: str | None = None
        self.recovered_from: str | None = None
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="db-write")
        self._readers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="db-read")
        self._local = threading.local()
        self._conn: sqlite3.Connection | None = None
        self._read_conns: list[sqlite3.Connection] = []
        self._lock = threading.Lock()

    def open(self, backup_dir: Path | None = None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and not healthy(self.path):
            self._recover(backup_dir)
        self._conn = self._writer.submit(self._open_writer).result()

    def _open_writer(self) -> sqlite3.Connection:
        conn = connect(self.path, durable=self.durable)
        migrate(conn)
        return conn

    def _recover(self, backup_dir: Path | None) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for suffix in ("", "-wal", "-shm"):
            source = Path(f"{self.path}{suffix}")
            if source.exists():
                source.rename(Path(f"{self.path}.corrupt-{stamp}{suffix}"))
        log.critical("database %s is corrupt, moved aside", self.path)
        from .backup import list_backups, restore

        for item in list_backups(backup_dir) if backup_dir else []:
            try:
                restore(backup_dir / item["name"], self.path)
            except Exception:
                log.exception("backup %s is not usable", item["name"])
                continue
            self.recovered_from = item["name"]
            log.critical("restored database from backup %s", item["name"])
            return
        self.recovered_from = "empty"
        log.critical("no usable backup found, starting with an empty database")

    def close(self) -> None:
        self._writer.submit(self._close_writer).result()
        self._writer.shutdown(wait=True)
        self._readers.shutdown(wait=True)
        with self._lock:
            for conn in self._read_conns:
                conn.close()
            self._read_conns.clear()

    def _close_writer(self) -> None:
        if self._conn:
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self._conn.close()
            self._conn = None

    def _write(self, fn: Callable[..., Any], args: tuple) -> Any:
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            result = fn(conn, *args)
            conn.execute("COMMIT")
            return result
        except BaseException:
            conn.execute("ROLLBACK")
            raise

    def _read(self, fn: Callable[..., Any], args: tuple) -> Any:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._local.conn = connect(self.path, readonly=True)
            with self._lock:
                self._read_conns.append(conn)
        return fn(conn, *args)

    def _watch(self, future: Future) -> None:
        if error := future.exception():
            self.write_errors += 1
            self.last_error = f"{type(error).__name__}: {error}"
            log.error("database write failed: %s", self.last_error)

    def call(self, fn: Callable[..., Any], *args) -> Any:
        return self._writer.submit(self._write, fn, args).result()

    def submit(self, fn: Callable[..., Any], *args) -> Future:
        future = self._writer.submit(self._write, fn, args)
        future.add_done_callback(self._watch)
        return future

    async def run(self, fn: Callable[..., Any], *args) -> Any:
        return await asyncio.wrap_future(self._writer.submit(self._write, fn, args))

    async def query(self, fn: Callable[..., Any], *args) -> Any:
        return await asyncio.wrap_future(self._readers.submit(self._read, fn, args))

    def query_sync(self, fn: Callable[..., Any], *args) -> Any:
        return self._readers.submit(self._read, fn, args).result()

    def drain(self) -> None:
        self._writer.submit(lambda: None).result()

    def size_bytes(self) -> int:
        return sum(Path(f"{self.path}{s}").stat().st_size for s in ("", "-wal") if Path(f"{self.path}{s}").exists())


def get_json(conn: sqlite3.Connection, table: str, key: str, default: Any = None) -> Any:
    row = conn.execute(f"SELECT value FROM {table} WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_json(conn: sqlite3.Connection, table: str, key: str, value: Any) -> None:
    conn.execute(
        f"INSERT INTO {table}(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)),
    )


def add_log(
    conn: sqlite3.Connection,
    ts: int,
    category: str,
    summary: str,
    actor: str | None = None,
    room_id: int | None = None,
    details: Any = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO logbook(ts, actor, room_id, category, summary, details) VALUES(?,?,?,?,?,?)",
        (ts, actor, room_id, category, summary, json.dumps(details) if details is not None else None),
    )
    return cur.lastrowid
