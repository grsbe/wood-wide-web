# The main ideas

This page explains how the system is put together. The pages after it go into detail.

## The parts

```mermaid
flowchart TB
  subgraph Controllers
    direction LR
    K1["Controller<br>prefix raum1"]
    K2["Controller<br>prefix raum2"]
    K3["…"]
  end
  M[("Mosquitto<br>MQTT broker")]
  subgraph App["Application (one process)"]
    direction TB
    IN["Ingest<br>parse, check plausibility and age"]
    ST["Live state<br>devices · sensors · outputs"]
    CT["Control tick, every 2 s<br>aggregate → decide → command"]
    AL["Alarms<br>debounce → notify"]
    HI["History<br>15 s samples, 5 min rollups"]
    WEB["Web server<br>API · live stream · pages"]
    IN --> ST --> CT
    CT --> AL
    CT --> HI
    ST --> WEB
  end
  DB[("SQLite")]
  Controllers <--> M <--> IN
  CT -- "set / alive" --> M
  HI --> DB
  WEB <--> DB
  AL --> NT["ntfy"]
  WEB --> BR["Browser"]
```

| Part | What it is | Why it is there |
|---|---|---|
| **Controller** | A Climatronic board with an ESP32. Up to 16 sensors on six I²C buses, eight outputs. Its firmware lives in the [climatronic](https://github.com/TronicPunk/climatronic) repository. | Measures and switches. Publishes its state every two seconds, accepts output commands. |
| **Broker** | Eclipse Mosquitto. | The meeting point. Controllers only need to reach this one address. |
| **Application** | One Python process: `woodwideweb`. | Everything else: control, alarms, storage and the web interface. |
| **Database** | One SQLite file in a Docker volume. | Settings, logbook, alarms and all measurements. One file is easy to back up and to query. |

The application is deliberately a single process. There is no message queue between "control" and "web", no
separate database server, and so far fewer ways for the system to be half-working.

## The words used everywhere

Room
:   A physical room of the farm. It owns the **settings**: target bands, schedules and alarm limits. The seven
    rooms of the building are created at first start; more can be added.

Controller
:   One Climatronic board. It is identified by its MQTT **prefix**, which you set on the board. The server
    discovers controllers when they publish; nothing has to be registered beforehand.

Sensor
:   One sensor chip on a controller. You assign it to a room and give it a **use**: room climate, inflow air or
    outside air. Several room-climate sensors form the room's value together.

Output
:   One of the eight switched outputs of a controller. You assign it to a room and give it a **function**:
    humidifier, fresh air, exhaust, circulation, light, UV, heater, cooler, dehumidifier, or manual only.

Profile
:   A named set of settings per cultivation phase, for example *Kräuterseitling → Fruchtkörperbildung*. Applying
    a phase copies its settings into a room.

The assignment of sensors and outputs to rooms is the only configuration a new controller needs, and it is done
in the browser. One controller can serve several rooms, and one room can be served by several controllers.

## One control tick

Every two seconds the application runs through all rooms. This is the whole control algorithm:

```mermaid
flowchart LR
  A["Collect<br>fresh readings of the<br>room's sensors"] --> B["Aggregate<br>median per quantity"]
  B --> C["Decide<br>per function, from the<br>target band and schedules"]
  C --> D["Resolve per output<br>manual override,<br>room out of service,<br>switching pause"]
  D --> E["Command<br>send what changed,<br>repeat the rest,<br>send the heartbeat"]
  E --> F["Check<br>alarm conditions,<br>did the output follow?"]
```

1. **Collect.** Only readings younger than two minutes count. The controller reports the age of each measurement,
   and the server uses it: a sensor that stopped measuring keeps sending its last value, and without this check
   it would look healthy forever.
2. **Aggregate.** The room's value for each quantity is the median of all sensors assigned to it. One failed
   sensor of several changes nothing. With three or more sensors one that drifts away is outvoted; in any
   case sensors that disagree are reported.
3. **Decide.** Each function gets an on/off decision and a reason, for example "runs until 92.5 %, now 91.4 %,
   switched on below 91.3 %". The reasons are shown in the interface.
4. **Resolve.** A manual override wins over everything. A room taken out of service has its outputs off. A change
   that would come too soon after the last one is held back for a few seconds.
5. **Command.** Changed values are sent at once. All values are repeated every 15 seconds and the heartbeat every
   five, so a controller that restarted or missed a message is back in line quickly.
6. **Check.** The controller reports the state of every output. If it does not match the command, something on
   the board prevents it, and that becomes an alarm.

The decision step is a pure function: readings, settings and time in, decisions out. It has no access to the
network or the database, which is what makes it testable. More in [How control works](control.md).

## What is stored

| Kind | Resolution | Kept |
|---|---|---|
| Sensor readings, room values, output states | one value every 15 s | 30 days by default |
| The same, as average, minimum and maximum | 5 minutes | forever by default |
| Settings, profiles, assignments | current state | forever |
| Logbook | every change, with old and new value | forever |
| Alarms | start, end, who acknowledged | forever |

The room value is stored as its own series together with the target band that was valid at that moment. A chart
of last month therefore shows the band as it was then, not as it is today.

## Layers of protection

No single mechanism is trusted to catch everything. From the device upwards:

| Layer | Protects against |
|---|---|
| **Alive timeout on the controller** | Server, broker or network gone: the controller switches its outputs off by itself. |
| **Readback of every output** | Commands that do not arrive or are refused, for example the mode switch not on AUTO. |
| **Age and plausibility of readings** | Dead or disconnected sensors, impossible values. |
| **Several sensors per room** | A single sensor failing or drifting. |
| **Fallback behaviour per function** | Controlling blind: the humidifier stops, ventilation runs a fixed interval. |
| **Run-time limit for the humidifier** | Humidifying without effect, for example an empty tank or a wrong reading. |
| **Alarms with delay, reminder and all-clear** | Anything above going unnoticed. |
| **Process watchdog and container restart** | A hanging control loop. |
| **Daily verified backups, automatic restore** | A damaged database. |
| **External heartbeat (optional)** | The whole server being dead, when it can no longer send an alarm itself. |

Each of these is described in [What happens when things fail](safety.md).
