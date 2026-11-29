# Database

Everything is stored in one SQLite database, `woodwideweb.sqlite`. It runs in WAL mode with full synchronisation:
a change that was confirmed in the interface is on disk.

Time is stored as seconds since 1970 (UTC) in integer columns named `ts` or ending in `_at`.

## Configuration tables

| Table | Contents |
|---|---|
| `rooms` | Name, kind, position on the floor plan (`x`, `y`, `w`, `h` in mm), `active`, the settings as JSON, the applied profile phase and when it started, the end of an alarm pause. |
| `devices` | Controllers: MQTT `prefix`, display name, first and last seen. |
| `sensors` | Per controller and name: label, `room_id`, `role`, which quantities contribute (`use_*`), and `caps`, the quantities this sensor has ever delivered. |
| `outputs` | Per controller and name: label, `room_id`, `role`, `kind`, `on_level`, the manual `mode` with `manual_level` and `override_until`. |
| `profiles` | Name, species, description and the phases as JSON. |
| `settings` | System settings as JSON under the key `system`. |
| `meta` | Internal values: the secret that signs sessions, the progress of the rollup. |

## Logbook and alarms

```sql
logbook(id, ts, actor, room_id, category, summary, details)
alerts(id, key, kind, severity, room_id, title, message,
       started_at, ended_at, acked_at, acked_by, notified_at, notify_count)
```

`details` is JSON. For changes it contains `changes`, a list of `{"path", "old", "new"}`, and the `comment` if
one was given. An alarm with `ended_at IS NULL` is active.

## Measurements

Each kind of series has a table of samples and a table of 5-minute rollups. `id` refers to the sensor, output or
room.

```sql
sensor_samples(id, ts, temperature, humidity, co2, pressure)
output_samples(id, ts, value)                      -- 0…1000, mean over the sample interval
room_samples  (id, ts, temperature, humidity, co2,
               temperature_low, temperature_high,  -- the target band valid at that time
               humidity_low, humidity_high, co2_low, co2_high)

sensor_rollup(id, ts, n, temperature, temperature_min, temperature_max, … pressure_max)
output_rollup(id, ts, n, value, value_min, value_max)
room_rollup  (id, ts, n, temperature, temperature_min, temperature_max, …,
              temperature_low, … co2_high)
```

In the rollup tables `ts` is the start of a 5-minute interval, the plain column is the average over it, and `n`
the number of samples it was built from. A quantity that was not measured is `NULL`. An interval without any
sample has no row.

All measurement tables have the primary key `(id, ts)`. Always query them with a condition on `id`; a query by
time alone has to read the whole table.

## Example queries

Run these on an unpacked backup, as described in [Data, backup and restore](../operation/data.md#getting-data-out).

```sql
-- hours per day the humidifier of room 2 was running
SELECT date(x.ts, 'unixepoch', 'localtime') AS day,
       round(sum(x.value / 1000.0 * 300) / 3600, 1) AS hours_on
FROM output_rollup x
JOIN outputs o ON o.id = x.id
WHERE o.room_id = 2 AND o.role = 'humidifier'
GROUP BY day ORDER BY day;

-- share of time each room spent inside its humidity band, last 7 days
SELECT r.name,
       round(100.0 * sum(x.humidity BETWEEN x.humidity_low AND x.humidity_high) / count(*), 1) AS percent_in_band
FROM room_rollup x JOIN rooms r ON r.id = x.id
WHERE x.ts > strftime('%s', 'now', '-7 days') AND x.humidity_low IS NOT NULL
GROUP BY r.name;

-- every change to the settings of room 4
SELECT datetime(ts, 'unixepoch', 'localtime') AS at, actor, summary, details
FROM logbook WHERE room_id = 4 AND category IN ('settings', 'profile')
ORDER BY ts DESC;

-- how long each alarm lasted
SELECT title, datetime(started_at, 'unixepoch', 'localtime') AS started,
       round((coalesce(ended_at, strftime('%s', 'now')) - started_at) / 60.0) AS minutes, acked_by
FROM alerts ORDER BY started_at DESC;
```

## Schema changes

The schema version is stored in the database (`PRAGMA user_version`). Newer versions of the software apply the
missing steps at start. Settings are stored as JSON and read with defaults for anything that is missing, so a
new setting does not need a schema change.
