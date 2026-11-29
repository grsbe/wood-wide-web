# How control works

## From a band to switching points

For temperature, humidity and CO₂ you set a **target band**: the range you want the room to stay in. You do not
set switching points. The server derives them, always inside the band, so that the value does not swing from one
edge of the band to the other.

Take a band from `low` to `high` and call its width `w`:

| Kind of actuator | Switches on | Switches off |
|---|---|---|
| Raises the value: humidifier, heater | below `low + w/4` | at the middle, `low + w/2` |
| Lowers the value: ventilation for CO₂, cooler, dehumidifier | above `high − w/4` | at the middle, `high − w/2` |

```mermaid
flowchart LR
  subgraph band["Target band 90 – 95 % humidity"]
    direction LR
    L["90"] --- Q1["91.25<br>humidifier ON below"] --- M["92.5<br>everything OFF here"] --- Q3["93.75<br>dehumidifier ON above"] --- H["95"]
  end
```

Both directions stop at the middle of the band and start a quarter of the band away from it. That leaves a zone
around the middle where nothing runs, so a heater and a cooler in the same room never work against each other.
The settings page shows the resulting switching points next to each band, and the room page shows them in the
reason of each actuator.

Outside the band, further out, are the **alarm limits**. They do not switch anything; they decide when you are
notified. See [Alarms and notifications](../operation/alarms.md).

!!! example "Worked example"
    Fruiting phase, humidity band 90–95 %. The humidifier starts when the room falls below 91.25 % and runs until
    92.5 % is reached. With a CO₂ band of 600–800 ppm the fans start above 750 ppm and stop at 700 ppm.

## The room's value

Sensors assigned to a room with the use *room climate* form the room's value: the **median** of their current
readings, separately for temperature, humidity and CO₂. With three or more sensors a single outlier does not move
the value; with two it is their mean.

A reading only counts when it is

- **fresh**: measured no longer than 120 seconds ago (configurable). The controller sends the age of each
  measurement along with it, and the age keeps growing when a sensor stops responding;
- **plausible**: inside the physical range of the sensor (−40…85 °C, 0…100 %, 0…40 000 ppm);
- **wanted**: each sensor can be excluded per quantity, for example the humidity of a CO₂ sensor that reads
  less accurately than the others.

If no reading of a quantity is left, the room has no value for it and the functions that depend on it switch to
their [fallback](#without-a-valid-reading).

Sensors with the use *inflow air* tell the server how warm the supply air is. *Outside air* sensors are only
recorded and displayed.

## The functions

Each output has one function. All outputs of a room with the same function switch together.

### Humidifier

| Mode | Behaviour |
|---|---|
| By reading (default) | On below `low + w/4`, off at the middle of the humidity band. |
| Fixed interval | On for a set number of seconds every set number of minutes, regardless of the reading. This is the classic interval misting. |
| Off | Never. |

**Run-time limit.** In the first mode the humidifier may run for at most 30 minutes at a stretch (configurable,
0 disables the limit). Then it pauses for five minutes and a warning is raised: a humidifier that runs without
the humidity rising usually means an empty tank, a blocked nozzle or a wrong reading.

### Ventilation: fresh air and exhaust

Outputs with the functions *fresh air* and *exhaust* form the ventilation of a room and always run together. They
run when **any** of these asks for it:

| Cause | Condition |
|---|---|
| CO₂ | Above `high − w/4` of the CO₂ band, until the middle of the band is reached. |
| Temperature (optional) | The room is too warm and the inflow air is at least 1 K cooler, or too cold and the inflow air at least 1 K warmer. Stops at the middle of the temperature band or when the inflow air no longer helps. Needs an inflow sensor. |
| Baseline interval (optional) | A set number of minutes every set number of minutes, whatever the readings say. |

A CO₂ band with a high upper edge, for example 2000–3000 ppm for the days after scratching, simply means the fans
stay off until 2750 ppm. The server cannot add CO₂; it can only leave it in the room.

### Heater, cooler, dehumidifier

Plain band control as in the table at the top. The standard hardware has none of these, but spare outputs can be
used for them. Without a heater or cooler the temperature is monitored and alarmed, not controlled, unless you
enable ventilation by temperature.

### Light

Off, always on, or a daily schedule: start time and hours. The schedule follows local time including daylight
saving, and it lasts its real duration on the two days the clocks change: twelve hours stay twelve hours. The incubation room stays dark; every other phase of the king oyster wants up to twelve hours of light.

### UV

Off, a daily schedule (start time and minutes), or together with the ventilation, which suits a lamp in the air
duct. UV-C harms eyes and skin; the server has no way of knowing whether someone is in the room.

### Circulation

Off, always on, at an interval, or together with the humidifier to distribute the fog.

### Manual only

No automatic control. The output can only be switched by hand in the interface.

## Without a valid reading

| Function | When its reading is missing |
|---|---|
| Humidifier | Off. Optionally it runs its interval instead; choose this if your room dries out faster than a sensor is replaced. |
| Ventilation by CO₂ | A fallback interval, five minutes in every twenty by default. |
| Heater, cooler, dehumidifier | Off. |
| Light, UV, circulation | Not affected, they do not use readings. |

In every case the missing reading raises an alarm after three minutes. That includes a quantity that is
controlled in a room to which no sensor for it is assigned.

## What can override a decision

In this order:

1. **Manual override.** *Ein* or *Aus* set by a person wins over everything, including a room that is out of
   service. It ends by itself after the chosen time unless you choose *dauerhaft* (until changed). Overrides are
   logged and survive a restart.
2. **Room out of service.** All its outputs are off and it raises no alarms. Use this for empty rooms and
   cleaning.
3. **Switching pause.** To protect equipment from rapid cycling, an output keeps its state for a minimum time
   after each automatic change: 20 s for a humidifier, 30 s for fans, 60 s for a heater, 180 s for a cooler or
   dehumidifier. Manual switching is not delayed. The pause applies to decisions that follow a measured value.
   Intervals and schedules switch exactly as set, and an output goes off at once when its reading is lost, its
   band is disabled or the humidifier reaches its maximum run time.

## Timing

| What | Every |
|---|---|
| Controller publishes readings and output states | 2 s (set on the controller, 0.5–60 s) |
| Control tick | 2 s, and immediately after any change in the interface |
| Heartbeat to each controller | 5 s |
| Repeat of all commanded values | 15 s |
| Repeat of a value the controller has not adopted | 5 s |
| Sample stored | 15 s |

After a start the server listens for ten seconds before it sends its first command. An output that was running
keeps running across a restart as long as its reading is still between its switching points.

## Intervals do not run in step

Interval functions are tied to the clock, with a different offset for each room. Seven humidifiers on the same
interval therefore do not all start in the same second, and an interval continues where it was after a restart.
