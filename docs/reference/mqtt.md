# MQTT contract

The server talks to the controllers only through the MQTT interface of the Climatronic firmware. This page
describes that interface as the server uses it, including behaviour that is not in the firmware's own
documentation but follows from its source code (`components/mqtt_interface` in the firmware repository).

`<prefix>` is the topic prefix set on the controller, `<name>` the name of a sensor or output.

## Topics

| Topic | Direction | Payload | QoS, retain |
|---|---|---|---|
| `<prefix>/sensors/<name>/state` | controller → server | JSON, see below | 1, not retained |
| `<prefix>/outputs/<name>/state` | controller → server | integer `0`…`1000` | 1, not retained |
| `<prefix>/status` | controller → server | `online` on connect, `offline` as last will | 1, retained |
| `<prefix>/outputs/<name>/set` | server → controller | integer `0`…`1000` | 1, not retained |
| `<prefix>/outputs/alive/set` | server → controller | `1` | 0, not retained |

The server subscribes to `+/sensors/+/state`, `+/outputs/+/state` and `+/status`. That is how it discovers
controllers: nothing is configured in advance.

## Sensor state

```json
{"temperature":20.38,"pressure":null,"humidity":54.17,"co2":796.00,"age":4}
```

| Field | Unit | Notes |
|---|---|---|
| `temperature` | °C | |
| `pressure` | hPa | BME280 and BME680 only. Recorded, not used for control. |
| `humidity` | % relative | |
| `co2` | ppm | SCD41 only. Sent with two decimals. |
| `age` | s | Time since this measurement was taken. |

A quantity a sensor does not measure is `null`.

!!! warning "A dead sensor keeps publishing"
    When a sensor stops answering on the I²C bus, the firmware keeps its last good values and goes on publishing
    them. Only `age` shows it: it grows by the publish interval with every message. The server computes the time
    of measurement as time of arrival minus `age` and ignores readings older than 120 seconds.

Sensors are detected once, when the controller starts. A sensor that is plugged in later appears after a restart
of the controller. A sensor that has never delivered a measurement is not published at all.

The firmware supports BME280 and BMP280 (the latter without humidity), BME680 and SCD41, one of each kind per
I²C bus. The default name is `<TYPE>_BUS<n>`.

## Output state

The state is the value the controller currently applies, from `0` (off) to `1000` (100 %). A digital output is
on above 500. For AC outputs with speed control the hardware resolves steps of 5 %.

The reported state is the value the firmware has set, not a measurement of the load.

## Commands

`<prefix>/outputs/<name>/set` takes a decimal integer from `0` to `1000`. The firmware is strict:

- digits only: no sign, no decimal point, no spaces, no line break;
- the output must have **MQTT write** enabled;
- the mode switch of the controller must be on **AUTO**.

A command that fails one of these is dropped without any reply. The server therefore compares the reported state
with what it commanded and raises an alarm when a command is not followed.

The controller subscribes to its command topics when it connects to the broker. After renaming an output or
ticking **MQTT write**, restart the controller so that the change takes effect.

The server never publishes commands with the retain flag. A retained command would be delivered again to a
controller whenever it reconnects, long after the decision behind it has expired.

## Alive timeout

Each controller has an *output alive timeout* of 0 or 500…60 000 ms.

- Every accepted `set` command and every `1` on `<prefix>/outputs/alive/set` restarts the timer.
- When the timer runs out, the controller sets all outputs with MQTT write to `0`. They stay off until new
  commands arrive.
- `0` on the alive topic switches those outputs off immediately. The server does not use this.
- With a timeout of `0` the timer never runs: the controller keeps its outputs indefinitely.
- At start the timer is loaded once, so a controller that never hears from a server switches off after one
  timeout. Outputs are at `0` after a restart anyway.
- The timer only acts while the mode switch is on AUTO. If it runs out in another position, nothing is switched
  off and the timer is not started again. Back on AUTO, the outputs resume the values last commanded, without a
  watchdog until the server sends its next sign of life.

The timeout is not visible over MQTT. The [watchdog test](../operation/commissioning.md#6-test-the-watchdog)
finds out whether it is set by going silent and watching the outputs.

## What the server sends, and when

| Message | When |
|---|---|
| `set` for an output | when the wanted value changes; every 15 s regardless; every 5 s while the reported state differs; at once when the controller or the broker connection returns |
| `alive` = `1` | every 4 s per controller, from inside the control loop |
| `set` = `0` for an output that was unassigned | every 5 s until the controller reports it off, at most a minute |
| nothing | to controllers without any assigned output; to outputs without a room and function; during a watchdog test |

Because every value is repeated, a lost message or a restarted controller is corrected within 15 seconds.

## Controller presence

A controller counts as online while messages arrive from it. It is considered offline when its `status` is
`offline`, or when nothing has arrived for 30 seconds or three publish intervals, whichever is longer. The
publish interval is measured, not configured.

The last-will message alone would not be enough: with the firmware's default keep-alive the broker only notices
a vanished controller after about three minutes.

## Limits

| | |
|---|---|
| Topic prefix | at most 31 characters, no `/`, `+` or `#`, unique per controller. The firmware would accept a `/`; the server listens exactly one level deep and would not see such a controller. |
| Sensor and output names | at most 24 characters, no `/`. Messages the server cannot read are counted under *System → Info* and named once in its log. |
| Output name `alive` | reserved. Its command topic is the heartbeat topic, where a `0` switches every output off. The server refuses to control an output with this name. |
| Publish interval | 500…60 000 ms, 2000 by default |
| Controllers per server | 64 |
| Sensors, outputs per controller | 16 and 8 in the firmware |
| MQTT client id of the server | `woodwideweb`; a second server with the same id displaces the first |

## Trying it by hand

With the demo running:

```sh
# watch everything
docker compose exec mosquitto mosquitto_sub -v -t '#'

# switch an output yourself (only lasts if the server does not manage it)
docker compose exec mosquitto mosquitto_pub -t sim_raum2/outputs/OUT8/set -m 1000
```
