# What happens when things fail

The mushrooms do not care why the humidifier stopped. This page lists what can go wrong, what the system does
about it, and where its protection ends.

## The dead man's switch

The most important safety function is not in this software but in the controller's firmware: the **output alive
timeout**. When it is set, the controller expects a sign of life from the server, either a command or a heartbeat,
at least once per timeout. If none arrives it switches every remotely controlled output off.

The server sends a heartbeat to each controller every four seconds, but only from inside the control loop. A
server that is running but no longer controlling stops the heartbeat too.

```mermaid
sequenceDiagram
  participant S as Server
  participant C as Controller
  loop every 4 s
    S->>C: outputs/alive/set = 1
  end
  loop every 15 s, and on every change
    S->>C: outputs/Befeuchter/set = 1000
  end
  Note over S: server, broker or network fails
  Note over C: no sign of life for 30 s
  C->>C: all outputs off
  Note over S: server is back
  S->>C: all values again, within seconds
```

!!! danger "The timeout is off by default"
    A new controller has the timeout set to 0, which disables it. With 0, a controller that loses the server
    keeps its outputs as they were, for as long as it has power. Set it to 30 000 ms on every controller, and use
    the [watchdog test](../operation/commissioning.md#6-test-the-watchdog) to prove that it works.

"All outputs off" is the safe state the firmware offers, and it is the right one for the dangerous cases: a
humidifier, heater or UV lamp that never stops. It is not harmless for long. Without ventilation the CO₂ in a
fruiting room rises within hours. That is why a failure must also reach you; see the last section.

## Failures and responses

### Server side

| What fails | What happens | How you learn of it |
|---|---|---|
| The application crashes | Docker restarts it within seconds. It reads its settings, listens for ten seconds, then resumes. Outputs keep their state meanwhile, provided the restart is shorter than the alive timeout. | Entry "Server gestartet" in the logbook. |
| The control loop hangs | The heartbeat stops, so controllers switch off after their timeout. A watchdog thread ends the process after 90 s and Docker restarts it. | As above. |
| The whole machine is off | Controllers switch off after their timeout. | Only through the [external heartbeat](../operation/alarms.md#when-the-server-itself-dies), if configured. |
| The broker is down | As above for the controllers. The server keeps trying to reconnect. | Alarm "MQTT-Broker nicht erreichbar" after 1 minute. |
| The internet is down | Nothing changes for control; everything needed is local. Notifications wait in a queue and are retried. | Delayed notifications. |
| The disk is full | Control continues, it does not need the disk. New measurements are lost. | Alarms "Speicherplatz wird knapp" below 1 GB and "Datenbank-Schreibfehler". |
| The database is damaged | At start the file is set aside, the newest backup that passes an integrity check is restored, and the server starts with that. | Critical alarm "Datenbank wurde wiederhergestellt" until acknowledged, also across restarts. |
| The stored settings of a room cannot be read | The outputs of that room are switched off; nothing is replaced by defaults. | Critical alarm "gespeicherte Einstellungen ungültig" until the settings are saved again. |
| Notifications cannot be delivered, or a step of the control cycle keeps failing | Control continues. The server stops calling the external heartbeat. | Alarm in the interface and logbook; the [external watcher](../operation/alarms.md#when-the-server-itself-dies) reports the silence. |
| The control logic fails for one room | The outputs of that room are switched off. All other rooms continue. | Critical alarm "Regelungsfehler". |
| The server is stopped on purpose | Its managed outputs are switched off first (`SHUTDOWN_OUTPUTS=off`, the default). | Entry "Server gestoppt" in the logbook. |

### Controller side

| What fails | What happens | How you learn of it |
|---|---|---|
| A controller loses power or network | It no longer publishes. | Critical alarm "Controller … ist offline" after 2 minutes, naming the rooms it serves. |
| A controller keeps dropping out for a minute or two | Each time its outputs go off through the alive timeout and come back. | Alarm "Verbindung instabil" from the third dropout within 30 minutes; critical once it was offline for 10 of them. |
| An output is renamed on the controller, or its "MQTT sichtbar" is switched off | The output keeps its last state and the server can neither see nor switch it. | Critical alarm "… meldet keinen Zustand mehr" after about a minute. |
| A controller restarts | Its outputs start switched off. The server sees it return and sends all values at once. | A dip of a few seconds in the output history. |
| The mode switch is not on AUTO, or MQTT write is disabled for an output | The controller ignores commands. The server notices as soon as the reported state differs from what it commanded. | Critical alarm "… folgt dem Sollwert nicht" about a minute after the first command that is not followed. It stays until the controller follows a command again. |
| A controller's alive timeout is not set | Nothing, until the day the server is unreachable. | Only by running the watchdog test. |

### Sensors

| What fails | What happens | How you learn of it |
|---|---|---|
| A sensor stops responding | The firmware keeps publishing its last values with a growing age. The server ignores them once they are older than two minutes. The room continues on its other sensors. | Warning "Sensor … liefert keine Daten" after 3 minutes. |
| All sensors of a quantity fail | The room has no value. Functions switch to their [fallback](control.md#without-a-valid-reading). | The same alarm turns into "keine Messwerte für …", critical if the quantity is controlled, and is announced again. |
| A sensor reports nonsense | Values outside the physical range are discarded like missing ones. | As above. |
| A quantity is controlled but no sensor for it is assigned to the room | The function runs in its fallback. | Critical alarm "keine Messwerte für …" after 3 minutes. |
| A sensor drifts | With three or more sensors the median ignores it. | Warning "Sensoren weichen voneinander ab" when the spread exceeds 2 K, 8 % or 300 ppm for 10 minutes. |

### Climate and equipment

| What fails | What happens | How you learn of it |
|---|---|---|
| A value passes its alarm limit | Control keeps trying. | Critical alarm after the room's delay, 15 minutes by default, repeated every 4 hours until acknowledged. |
| The humidifier runs without effect | It pauses after its maximum run time and tries again. | Warning "Befeuchter erreicht die Maximallaufzeit". |
| Somebody enters a wrong value | Inconsistent bands are rejected. Every accepted change is in the logbook with the previous value. | Logbook. |
| An override is forgotten | Overrides end by themselves unless set to permanent. | A hand symbol on the actuator. |
| An output is unassigned, or its room deleted, while it is on | It is switched off, and that is repeated until the controller confirms. A manual override on it ends. | Logbook; an entry "… ließ sich beim Freigeben nicht abschalten" if the controller never confirms. |

## What the interface never does

The interface shows a value as current only while it is current. When the browser loses the server, a banner
says so and the live values are dimmed. A sensor whose reading is too old shows its age and a warning, not the
old number as if nothing had happened.

## Where the protection ends

- **A controller without alive timeout** keeps its last state when the server disappears.
- **The reported state of an output is the command, not the device.** A fan with a broken motor still reports
  "on". Only the climate alarms reveal that it does nothing.
- **The position of the mode switch is not reported.** A switch left on OFF is noticed the first time the server
  wants something to run, a switch on FIX the first time it wants something off. Until then the room looks
  healthy. Check the switches after any work on a controller.
- **A single sensor that lies plausibly** cannot be detected. A humidity sensor soaked by condensation reads
  100 % for hours. Use two sensors per room and take the spread warning seriously.
- **A dead server cannot send an alarm.** Without the external heartbeat nobody is told.
- **A wrong clock** on the server shifts the light schedule. Durations and delays are measured independently of
  the clock and are not affected.
- **Two servers on the same broker** would send contradicting commands. Both use the same MQTT client id, so
  each connection throws the other one out and both keep trying. Never run two.
- **The alive timeout only acts on AUTO.** If the server is lost while the mode switch is in another position,
  the firmware lets the timeout pass without effect. Moving the switch back to AUTO then resumes the last
  commanded values with no watchdog until the server is back.
- **An alive timeout below about ten seconds** makes outputs drop out between two heartbeats. The watchdog test
  reports such a timeout as too short.
