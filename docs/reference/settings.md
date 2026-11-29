# Room settings

Every room has one set of settings. A profile phase has exactly the same set; applying a phase copies it into the
room. The names in the first column are the ones used in the logbook, the API and the database.

How the values are used is explained in [How control works](../structure/control.md).

## Temperature, humidity, CO₂

Each of `temperature`, `humidity` and `co2` has a band and alarm limits.

| Setting | Label | Meaning |
|---|---|---|
| `enabled` | Zielbereich verwenden | Off: the value is only displayed and recorded. No control, no climate alarm. |
| `low`, `high` | Ziel von, Ziel bis | The target band. Switching points are derived from it. |
| `alarm_low`, `alarm_high` | Alarm unter, Alarm über | Alarm limits. Empty means no alarm on that side. They must lie outside the band or on its edge. |

The band must have a minimum width: 0.4 K, 1 % humidity, 40 ppm.

### Only for temperature

| Setting | Label | Default | Meaning |
|---|---|---|---|
| `vent_assist` | Lüftung zur Temperaturführung nutzen | off | Ventilate when the room is too warm or too cold and the inflow air is at least 1 K better. Needs a sensor with the use *Zuluft*. |

### Only for humidity

| Setting | Label | Default | Meaning |
|---|---|---|---|
| `mode` | Befeuchtung | `auto` | `auto`: by reading. `interval`: fixed interval. `off`: never. |
| `interval_on_s` | Intervall: Einschaltdauer | 60 s | On-time of the interval. |
| `interval_every_min` | Intervall: alle | 10 min | Length of one interval cycle. |
| `fallback` | Ohne gültigen Messwert | `off` | What the humidifier does without a reading: stay off, or run the interval. |
| `max_run_min` | Maximale Laufzeit am Stück | 30 min | Longest uninterrupted run in `auto` mode. 0 = unlimited. |
| `pause_min` | Pause danach | 5 min | Pause after reaching the maximum run time. |

### Only for CO₂

| Setting | Label | Default | Meaning |
|---|---|---|---|
| `control` | Lüftung nach CO₂ regeln | on | Off: CO₂ is monitored and alarmed but does not start the fans. |

## Ventilation

| Setting | Label | Default | Meaning |
|---|---|---|---|
| `interval_enabled` | Grundlüftung im Intervall | off | Run the fans at fixed intervals in addition to CO₂ control. |
| `interval_on_min` | Einschaltdauer | 5 min | |
| `interval_every_min` | alle | 60 min | |
| `fallback_on_min` | Notbetrieb: Einschaltdauer | 5 min | Interval used while CO₂ control has no reading. 0 = fans stay off. |
| `fallback_every_min` | Notbetrieb: alle | 20 min | |

## Light

| Setting | Label | Default | Meaning |
|---|---|---|---|
| `mode` | Betriebsart | `off` | `off`, `schedule` or `on`. |
| `on_time` | Beginn | 08:00 | Start of the daily light period, local time. |
| `hours` | Dauer | 12 h | Length of the light period. It may run past midnight. |

## UV

| Setting | Label | Default | Meaning |
|---|---|---|---|
| `mode` | Betriebsart | `off` | `off`, `schedule`, or `with_ventilation`: on while the fans run. |
| `on_time` | Beginn | 03:00 | |
| `minutes` | Dauer | 30 min | |

## Circulation

| Setting | Label | Default | Meaning |
|---|---|---|---|
| `mode` | Betriebsart | `off` | `off`, `on`, `interval`, or `with_humidifier`. |
| `on_min` | Einschaltdauer | 5 min | |
| `every_min` | alle | 30 min | |

## Alarms

| Setting | Label | Default | Meaning |
|---|---|---|---|
| `enabled` | Klimaalarme für diesen Raum | on | Off: no alarms for values beyond their limits. Technical alarms stay active. |
| `delay_min` | Verzögerung | 15 min | How long a value must stay beyond its limit before the alarm is raised. |

## Settings of an output

These belong to the output, not the room, and are set under *System → Geräte und Zuordnung*.

| Setting | Meaning |
|---|---|
| Room, function | Where the output belongs and what it does. Without both it is never commanded. |
| Kind: *Schalten* or *Stufenlos* | Switched outputs are commanded 0 or 100 %. Variable outputs are commanded 0 or their level. |
| Level | The percentage a variable output runs at when on, for fan speed or light intensity. |
| Label | A display name replacing the controller's name. |

## Settings of a sensor

| Setting | Meaning |
|---|---|
| Room, use | *Raumklima* contributes to the room value. *Zuluft* is the supply air reference. *Außen* is recorded only. |
| In den Raumwert | Per quantity, whether this sensor contributes. Untick the humidity of a sensor that reads less accurately than the others. |
| Label | A display name. |

## System settings

Under *System → Daten und Backup*.

| Setting | Default | Meaning |
|---|---|---|
| Messwert gültig für | 120 s | Older measurements are treated as missing. |
| Controller offline nach | 30 s | Silence after which a controller counts as offline. At least three of its publish intervals are always allowed. |
| Warnen ab Sensorabweichung | 2 K, 8 %, 300 ppm | Largest accepted distance between the sensors of a room. |
| Einzelwerte aufbewahren | 30 days | |
| 5-Minuten-Werte aufbewahren | 0 = forever | |
