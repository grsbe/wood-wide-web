# Wood Wide Web

Wood Wide Web is the server side of a mushroom farm's climate control. Climatronic controllers (ESP32) measure
temperature, humidity and CO₂ in each growing room and switch humidifiers, fans and lights. They do not decide
anything themselves. This software does: it collects their readings over MQTT, decides what every output should
do, records everything, and tells you when something is wrong.

![Overview page with floor plan and one card per room](assets/overview.png)

## What it does

- **Controls** each room towards a target band for temperature, humidity and CO₂, plus timed light, UV and
  circulation.
- **Shows** the current state of all rooms on one page, laid out like the building.
- **Records** every reading and every switching action, with charts from the last hour to the last years.
- **Logs** every change to a setting: who, when, what was the value before, and why.
- **Alerts** by push notification ([ntfy](https://ntfy.sh)) when a room leaves its limits or a device fails.
- **Keeps profiles** of settings per mushroom and cultivation phase, applied to a room with one click.

It runs as two containers, a MQTT broker and the application, on any machine that can run Docker: a laptop, a
mini PC or Raspberry Pi in the building, or a server elsewhere.

## The idea in one picture

```mermaid
flowchart LR
  subgraph Farm["Growing rooms"]
    C1["Climatronic<br>controller"] --- S1["Sensors<br>SCD41 · BME680 · BME280"]
    C1 --- A1["Outputs<br>humidifier · fans · light · UV"]
  end
  subgraph Server["Server (Docker Compose)"]
    B[("MQTT broker<br>Mosquitto")]
    E["Wood Wide Web<br>control · history · alarms · web"]
    D[("SQLite<br>one file")]
    E --- D
  end
  C1 -- "readings, output states<br>every 2 s" --> B --> E
  E -- "commands + heartbeat" --> B --> C1
  E -- "web pages" --> U["Browser<br>phone · tablet · PC"]
  E -- "alarms" --> N["ntfy push"]
```

Three ideas shape everything else:

1. **The controller is the hands, the server is the head.** A controller only measures and switches. All
   decisions live in one place, so a setting changed in the browser takes effect within two seconds, and every
   decision can be explained on screen.
2. **You describe a target band, not switching points.** For each room you say "humidity between 90 and 95 %".
   The server derives when to switch from that band and shows you the result.
3. **Doubt means safe.** A reading the server cannot trust is treated as missing. A server the controller has
   not heard from means outputs off. Anything that goes wrong becomes an alarm rather than a silent state.

## Where to go next

| You want to | Read |
|---|---|
| See it running without any hardware | [Try it](quickstart.md) |
| Understand how the parts fit together | [The main ideas](structure/index.md) |
| Know exactly when an output switches | [How control works](structure/control.md) |
| Know what happens on a failure | [What happens when things fail](structure/safety.md) |
| Understand the cultivation the defaults are built for | [King oyster, phase by phase](growing/index.md) |
| Put it into operation | [Install and configure](operation/install.md), then [Connect a controller](operation/commissioning.md) |

!!! warning "This software switches real equipment"
    Set the *Output Alive Timeout* on every controller before you rely on it. Without it, a controller keeps its
    outputs in their last state when the server disappears, for example a humidifier left running. See
    [Connect a controller](operation/commissioning.md#3-set-the-alive-timeout).
