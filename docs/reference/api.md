# HTTP API

The web interface uses a JSON API under `/api`. Everything the interface can do, a script can do too. A machine
readable description is served at `/api/openapi.json`.

## Conventions

- **Login.** If `WEB_PASSWORD` is set, send it once to `POST /api/login`; the response sets a session cookie
  that is valid for 30 days. Without a password no login is needed. Repeated wrong passwords lock the login for
  a growing time.
- **Writes need a header.** Every request other than `GET` must carry `X-Requested-With: woodwideweb`. This
  keeps other websites from sending requests through a logged-in browser.
- **Who.** An optional `X-Actor` header, URL-encoded, is recorded as the author of a change in the logbook.
- **Time** is in seconds since 1970 (UTC) everywhere.
- **Errors** are `{"detail": …}` with status 401 (not logged in), 403 (header missing), 404, 409 (not possible in
  the current state) or 422 (invalid value, with the offending field).

```sh
BASE=http://localhost:8080
curl -c jar -H 'X-Requested-With: woodwideweb' -H 'Content-Type: application/json' \
     -d '{"password":"…"}' $BASE/api/login
curl -b jar $BASE/api/state
```

## Live state

| Request | Returns |
|---|---|
| `GET /api/health` | `{"ok", "tick_age_s", "mqtt"}`; status 503 when the control loop is stalled. No login needed. |
| `GET /api/state` | The complete current state: rooms with values, bands, outputs and their reasons, sensors; controllers; active alarms; server health. |
| `GET /api/events` | The same as a stream of server-sent events, one `data:` message per control tick. |
| `GET /api/meta` | The lists of functions, uses and room kinds, and the default settings. |

A room in the state looks like this, shortened:

```json
{
  "id": 2, "name": "Kulturraum 1", "status": "ok", "active": true,
  "metrics": {
    "humidity": {"value": 91.4, "status": "ok", "low": 90, "high": 95, "alarm_low": 85, "alarm_high": null,
                 "sources": 4, "valid": 4, "spread": 0.9}
  },
  "outputs": [
    {"id": 9, "label": "Befeuchter", "role": "humidifier", "mode": "auto", "on": true,
     "desired": 1000, "reported": 1000, "online": true, "mismatch": null, "silent": false,
     "reason": {"code": "below", "value": 91.4, "on": 91.25, "off": 92.5}}
  ],
  "phase": {"profile": "Kräuterseitling (Groos)", "phase": "Fruchtkörperbildung", "day": 4, "days": 10}
}
```

## Rooms

| Request | Body | Effect |
|---|---|---|
| `GET /api/rooms/{id}` | | Name, kind, full settings, phase. |
| `PUT /api/rooms/{id}/settings` | `{"settings": {…}, "comment": ""}` | Replace the settings. Returns the list of changes. |
| `POST /api/rooms/{id}/profile` | `{"profile_id", "phase_index", "restart_clock": true, "comment": ""}` | Apply a profile phase. |
| `POST /api/rooms/{id}/snooze` | `{"minutes": 60}` | Pause climate alarms; `0` ends the pause. |
| `PATCH /api/rooms/{id}` | `{"name"?, "kind"?, "active"?}` | Rename, change kind, take in or out of service. |
| `POST /api/rooms` | `{"name", "kind"?}` | Create a room. It starts out of service. |
| `DELETE /api/rooms/{id}` | | Delete a room and its history; release its sensors and outputs. |

The settings object is described in [Room settings](settings.md). It is always sent as a whole.

## Controllers, sensors, outputs

| Request | Body | Effect |
|---|---|---|
| `PATCH /api/sensors/{id}` | `{"room_id"?, "role"?, "label"?, "use_temperature"?, "use_humidity"?, "use_co2"?}` | Assign or configure a sensor. |
| `PATCH /api/outputs/{id}` | `{"room_id"?, "role"?, "kind"?, "on_level"?, "label"?, "min_switch_s"?}` | Assign or configure an output. |
| `POST /api/outputs/{id}/mode` | `{"mode": "auto"\|"on"\|"off", "minutes"?, "level"?}` | Manual override. Without `minutes` it lasts until changed. |
| `POST /api/devices/{id}/assign/{room_id}` | | Assign everything of a controller to a room, guessing functions from names. |
| `POST /api/devices/{id}/watchdog-test` | | Start the alive timeout test. |
| `PATCH /api/devices/{id}` | `{"name"}` | Display name. |
| `DELETE /api/devices/{id}` | | Forget a controller, its assignments and its sensor history. |

`role` of a sensor is `room`, `inflow`, `ambient` or `none`. `role` of an output is `none`, `manual`,
`humidifier`, `fresh_air`, `exhaust`, `circulation`, `light`, `uv`, `heater`, `cooler` or `dehumidifier`.
`room_id` may be `null` to remove the assignment.

## Profiles

| Request | Body |
|---|---|
| `GET /api/profiles` | |
| `POST /api/profiles` | `{"name", "species", "description", "phases": [{"name", "days", "notes", "settings"}]}` |
| `PUT /api/profiles/{id}` | as above |
| `DELETE /api/profiles/{id}` | |

## History

### `GET /api/series`

| Parameter | Meaning |
|---|---|
| `items` | Comma-separated list of `kind:id:metric`, up to 40. `kind` is `room`, `sensor` or `output`. Metrics are `temperature`, `humidity`, `co2`, for sensors also `pressure`, for outputs `value`. |
| `from`, `to` | Period. Default: the last 24 hours. |
| `points` | Roughly how many points are wanted, 10 to 4000, default 600. |

The server picks a step that fits the period into about that many points, and returns all series on one common
time axis:

```json
{
  "step": 300, "source": "rollup",
  "t": [1795890300, 1795890600],
  "series": [
    {"kind": "room", "id": 2, "metric": "humidity",
     "avg": [91.2, 91.6], "min": [90.8, 91.1], "max": [91.9, 92.0],
     "band_low": [90, 90], "band_high": [95, 95]}
  ]
}
```

Intervals without data are `null`. Room series carry the target band that was valid at the time. Output values
are 0 to 1000; averaged over an interval they give the share of time the output was on.

### `GET /api/export.csv`

| Parameter | Meaning |
|---|---|
| `kind` | `room`, `sensor` or `output` |
| `ids` | comma-separated ids |
| `from`, `to` | period |
| `source` | `raw` for the 15-second samples, `rollup` for the 5-minute values |

Returns one row per sample with a UTC timestamp. At most one million rows per request.

## Logbook and alarms

| Request | Parameters or body |
|---|---|
| `GET /api/logbook` | `room`, `category`, `q` (text search), `before` (entry id, for paging), `after` (time), `limit` up to 500 |
| `POST /api/logbook` | `{"text", "room_id"?}` adds a note |
| `GET /api/alerts` | `limit`; all alarms, newest first. Active ones have no `ended_at`. |
| `POST /api/alerts/{id}/ack` | acknowledge an active alarm |

Logbook categories are `settings`, `profile`, `override`, `mapping`, `alarm`, `note` and `system`.

## System

| Request | Effect |
|---|---|
| `GET /api/system` | Health, system settings, storage and backups, configuration. |
| `PUT /api/system/settings` | Replace the system settings, including notifications. The ntfy token is returned masked; sending the mask back keeps the stored token. |
| `POST /api/system/notify-test` | Send a test notification. |
| `POST /api/system/backup` | Write a backup now. |
| `GET /api/system/backups/{name}` | Download a backup. |
