from __future__ import annotations

import math
import sqlite3
from datetime import UTC, datetime

from .db import ROLLUP_S, get_json, set_json

KINDS = {
    "sensor": ("sensor_samples", "sensor_rollup", "sensors", ("temperature", "humidity", "co2", "pressure")),
    "output": ("output_samples", "output_rollup", "outputs", ("value",)),
    "room": ("room_samples", "room_rollup", "rooms", ("temperature", "humidity", "co2")),
}
BAND_COLS = tuple(f"{m}_{edge}" for m in ("temperature", "humidity", "co2") for edge in ("low", "high"))
STEPS = (5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400)
MAX_POINTS = 4000


def insert_samples(conn: sqlite3.Connection, sensors: list[tuple], outputs: list[tuple], rooms: list[tuple]) -> None:
    conn.executemany("INSERT OR REPLACE INTO sensor_samples VALUES(?,?,?,?,?,?)", sensors)
    conn.executemany("INSERT OR REPLACE INTO output_samples VALUES(?,?,?)", outputs)
    conn.executemany("INSERT OR REPLACE INTO room_samples VALUES(?,?,?,?,?,?,?,?,?,?,?)", rooms)


def _rollup_sql(kind: str) -> str:
    raw, rollup, ids, metrics = KINDS[kind]
    aggregates = ", ".join(f"AVG(x.{m}), MIN(x.{m}), MAX(x.{m})" for m in metrics)
    bands = "".join(f", AVG(x.{c})" for c in BAND_COLS) if kind == "room" else ""
    return (
        f"INSERT OR REPLACE INTO {rollup} "
        f"SELECT x.id, x.ts / {ROLLUP_S} * {ROLLUP_S} AS bucket, COUNT(*), {aggregates}{bands} "
        f"FROM {ids} AS i CROSS JOIN {raw} AS x "
        f"WHERE x.id = i.id AND x.ts >= ? AND x.ts < ? GROUP BY x.id, bucket"
    )


def rollup(conn: sqlite3.Connection, now: int) -> int:
    """Aggregate finished 5 minute buckets. Returns the number of seconds processed."""
    until = now // ROLLUP_S * ROLLUP_S
    start = get_json(conn, "meta", "rollup_until")
    if start is None:
        firsts = [conn.execute(f"SELECT MIN(ts) FROM {KINDS[k][0]}").fetchone()[0] for k in KINDS]
        firsts = [ts for ts in firsts if ts is not None]
        if not firsts:
            return 0
        start = min(firsts) // ROLLUP_S * ROLLUP_S
    until = min(until, start + 86400)
    if until <= start:
        return 0
    for kind in KINDS:
        conn.execute(_rollup_sql(kind), (start, until))
    set_json(conn, "meta", "rollup_until", until)
    return until - start


def prune(conn: sqlite3.Connection, now: int, raw_days: int, rollup_days: int) -> int:
    rolled = get_json(conn, "meta", "rollup_until", 0)
    cutoff = min(now - raw_days * 86400, rolled)
    removed = 0
    for raw, rollup_table, ids, _ in KINDS.values():
        removed += conn.execute(f"DELETE FROM {raw} WHERE id IN (SELECT id FROM {ids}) AND ts < ?", (cutoff,)).rowcount
        if rollup_days > 0:
            removed += conn.execute(
                f"DELETE FROM {rollup_table} WHERE id IN (SELECT id FROM {ids}) AND ts < ?",
                (now - rollup_days * 86400,),
            ).rowcount
    return removed


def forget(conn: sqlite3.Connection, kind: str, ids: list[int]) -> None:
    raw, rollup_table, _, _ = KINDS[kind]
    for table in (raw, rollup_table):
        conn.executemany(f"DELETE FROM {table} WHERE id=?", [(i,) for i in ids])


def pick_step(span: int, points: int, base: int) -> int:
    want = max(base, math.ceil(span / max(points, 10)))
    return next((s for s in STEPS if s >= want), STEPS[-1])


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def _series_sql(kind: str, metric: str, use_rollup: bool, band: bool) -> str:
    raw, rollup_table, _, _ = KINDS[kind]
    bands = f", AVG({metric}_low) AS band_low, AVG({metric}_high) AS band_high" if band else ""
    source = (
        f"SELECT ts / :step * :step AS bucket, SUM({metric}) AS total, COUNT({metric}) AS n, "
        f"MIN({metric}) AS lo, MAX({metric}) AS hi{bands} "
        f"FROM {raw} WHERE id=:id AND ts>=:raw_from AND ts<=:end GROUP BY bucket"
    )
    if use_rollup:
        source = (
            f"SELECT ts / :step * :step AS bucket, SUM({metric} * n) AS total, "
            f"SUM(CASE WHEN {metric} IS NULL THEN 0 ELSE n END) AS n, "
            f"MIN({metric}_min) AS lo, MAX({metric}_max) AS hi{bands} "
            f"FROM {rollup_table} WHERE id=:id AND ts>=:first AND ts<:raw_from GROUP BY bucket "
            f"UNION ALL {source}"
        )
    outer = ", AVG(band_low), AVG(band_high)" if band else ""
    return f"SELECT bucket, SUM(total) / NULLIF(SUM(n), 0), MIN(lo), MAX(hi){outer} FROM ({source}) GROUP BY bucket"


def series(
    conn: sqlite3.Connection,
    items: list[tuple[str, int, str]],
    start: int,
    end: int,
    points: int,
    base_step: int,
    raw_days: int,
    now: int,
) -> dict:
    """Aligned time series. Long ranges read the 5 minute rollups and take the newest minutes from raw samples."""
    span = max(1, end - start)
    step = pick_step(span, min(points, MAX_POINTS), base_step)
    use_rollup = step >= ROLLUP_S or start < now - raw_days * 86400
    if use_rollup:
        step = max(step, ROLLUP_S)
    while span // step > MAX_POINTS:
        step = next((s for s in STEPS if s > step), step * 2)
    first = start // step * step
    count = (end - first) // step + 1
    index = {first + i * step: i for i in range(count)}
    rolled = get_json(conn, "meta", "rollup_until") if use_rollup else None
    params = {"step": step, "first": first, "end": end, "raw_from": max(first, rolled) if rolled else first}
    out = []
    for kind, item_id, metric in items:
        if metric not in KINDS[kind][3]:
            continue
        band = kind == "room" and metric in ("temperature", "humidity", "co2")
        avg, low, high = [None] * count, [None] * count, [None] * count
        band_low, band_high = ([None] * count, [None] * count) if band else (None, None)
        for row in conn.execute(_series_sql(kind, metric, use_rollup, band), {**params, "id": item_id}):
            i = index.get(row[0])
            if i is None:
                continue
            avg[i], low[i], high[i] = _round(row[1]), _round(row[2]), _round(row[3])
            if band:
                band_low[i], band_high[i] = _round(row[4]), _round(row[5])
        entry = {"kind": kind, "id": item_id, "metric": metric, "avg": avg, "min": low, "max": high}
        if band:
            entry["band_low"], entry["band_high"] = band_low, band_high
        out.append(entry)
    return {"step": step, "source": "rollup" if use_rollup else "raw", "t": list(index), "series": out}


def export_rows(conn: sqlite3.Connection, kind: str, ids: list[int], start: int, end: int, source: str):
    raw, rollup_table, id_table, metrics = KINDS[kind]
    names = {row[0]: row[1] for row in conn.execute(f"SELECT id, name FROM {id_table}")}
    if source == "rollup":
        cols = [c for m in metrics for c in (m, f"{m}_min", f"{m}_max")]
        table = rollup_table
    else:
        cols, table = list(metrics), raw
    yield ["time_utc", "epoch", "id", "name", *cols]
    for item_id in ids:
        query = f"SELECT ts, {', '.join(cols)} FROM {table} WHERE id=? AND ts>=? AND ts<=? ORDER BY ts"
        for row in conn.execute(query, (item_id, start, end)):
            stamp = datetime.fromtimestamp(row[0], UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            yield [stamp, row[0], item_id, names.get(item_id, ""), *("" if v is None else round(v, 3) for v in row[1:])]
