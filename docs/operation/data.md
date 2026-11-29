# Data, backup and restore

## What is recorded

Every 15 seconds the server stores one sample per sensor, per assigned output and per room. Every five minutes
it condenses those samples into an average, a minimum and a maximum.

| Data | Kept by default | Setting |
|---|---|---|
| 15-second samples | 30 days | *Einzelwerte aufbewahren* |
| 5-minute values | forever | *5-Minuten-Werte aufbewahren*, 0 = forever |
| Settings, logbook, alarms | forever | – |

Both settings are under *System → Daten und Backup*. With seven fully equipped controllers the database grows by
roughly 15 MB per day until the 30 days are full, which is about 450 MB, and by about 0.6 GB per year after
that.

A sample is only stored when the sensor actually delivered a fresh measurement. A sensor that is dead leaves a
gap in the chart rather than a flat line.

## Backups

The whole system is in one database file: measurements, settings, profiles, logbook, alarms. A backup of that
file is a backup of everything.

**Automatically.** Every day at 03:00 the server writes a consistent snapshot of the running database, checks
its integrity, compresses it and stores it in the folder `backups/` next to `compose.yaml`. The newest seven are
kept. Time and number are set with `BACKUP_HOUR` and `BACKUP_KEEP`. A failed backup raises an alarm.

**By hand.** *System → Daten und Backup → Jetzt sichern* does the same at once. Each backup in the list can be
downloaded in the browser.

The `backups/` folder is on the same disk as the database, which protects against a damaged database but not
against a dead disk or a fire. **Copy the folder somewhere else regularly**: a NAS, a USB stick, a synchronised
folder. The files are named by date and never change once written, so any copying tool will do.

## Restore

To put a backup back, on the same machine or a new one:

```sh
docker compose stop app
docker compose run --rm app python -m woodwideweb.backup list
docker compose run --rm app python -m woodwideweb.backup restore woodwideweb-20261128-030000.sqlite.gz
docker compose up -d
```

Use the name of the backup you want. The application must be stopped while you restore. The database that was
replaced is kept in the volume as `woodwideweb.sqlite.replaced-<date>`; everything recorded after the backup is
otherwise gone.

**Automatic recovery.** If the server finds its database unreadable at start, it sets the damaged file aside,
restores the newest backup that passes the integrity check, and raises the alarm *Datenbank wurde
wiederhergestellt*. Without any usable backup it starts empty, with the default rooms and profiles, so that it
is at least reachable. The damaged file stays in the volume as `woodwideweb.sqlite.corrupt-<date>`.

**Moving to another machine.** Install the software there, copy the latest backup into its `backups/` folder,
and restore it as above. Point the controllers at the new address, or give the new machine the old one.

## Getting data out

CSV
:   The *Verlauf* page exports the selected period, room values or individual sensors, as CSV with a UTC
    timestamp per row.

HTTP
:   The same data is available as JSON; see the [HTTP API](../reference/api.md).

SQL
:   A backup is an ordinary SQLite database. Unpack it and open it with any SQLite tool:

    ```sh
    gunzip -k woodwideweb-20261128-030000.sqlite.gz
    sqlite3 woodwideweb-20261128-030000.sqlite
    ```

    ```sql
    -- daily minimum, average and maximum temperature per room for the last 30 days
    SELECT r.name,
           date(x.ts, 'unixepoch', 'localtime') AS day,
           round(min(x.temperature_min), 1) AS t_min,
           round(avg(x.temperature), 1)     AS t_avg,
           round(max(x.temperature_max), 1) AS t_max
    FROM room_rollup x JOIN rooms r ON r.id = x.id
    WHERE x.ts > strftime('%s', 'now', '-30 days')
    GROUP BY r.name, day
    ORDER BY r.name, day;
    ```

    The tables are described in [Database](../reference/database.md). Work on a copy; do not open the live
    database file of a running server with other tools.
