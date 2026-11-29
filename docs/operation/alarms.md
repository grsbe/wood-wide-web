# Alarms and notifications

## How an alarm lives

```mermaid
stateDiagram-v2
  [*] --> Pending: condition appears
  Pending --> [*]: condition gone before the delay
  Pending --> Active: delay elapsed, notification sent
  Active --> Active: reminder every 4 h while not acknowledged
  Active --> Active: becomes more severe, announced again
  Active --> [*]: condition gone for 60 s, all-clear sent
```

Every alarm has a **delay**. A door that stands open for five minutes does not wake anyone; a room that is too
warm for fifteen does. When the cause disappears the alarm ends by itself and an all-clear is sent. An alarm you
end yourself, by pausing the alarms of a room, taking the room out of service or switching a limit off, ends
without an all-clear: nothing was resolved.

**Acknowledging** an alarm says "I have seen it". It stops the reminders and records your name. It does not end
the alarm. If an acknowledged warning later becomes critical, it is announced again and the acknowledgement is
cleared. A critical alarm that eases is shown as a warning after a minute, so that a second worsening is
announced as well.

**One cause, one alarm.** A room has a single alarm for its sensors, which lists the sensors concerned and
changes its title as more of them fail. A controller that is offline raises one alarm that names its rooms, not
one per missing reading. Outputs that do not follow are reported once per controller.

Alarms survive a restart of the server without being announced a second time.

## The alarms

| Alarm | Severity | Delay | Usual causes |
|---|---|---|---|
| **… zu hoch / zu niedrig** – a value is beyond its alarm limit | critical | per room, 15 min by default | Climate out of control: equipment failure, door open, setting wrong. |
| **Sensor … liefert keine Daten**, **… Sensoren liefern keine Daten** | warning | 3 min | Sensors failed or were unplugged; the room continues on the others. |
| **keine Messwerte für …** – a room has no valid reading for a quantity | critical if that quantity is controlled in the room, otherwise warning | 3 min, or at once when it grows out of the alarm above | All sensors of that kind failed. Control of the quantity runs in fallback mode. |
| **Sensoren weichen voneinander ab** | warning | 10 min | A sensor drifts, is wet, or hangs in a different air stream. |
| **Controller … ist offline** | critical | 2 min | No power, no Wi-Fi, wrong broker address. |
| **Controller …: Verbindung instabil** | warning; critical once offline for 10 of the last 30 min | none, from the third dropout in 30 min | Weak Wi-Fi or an unreliable power supply. The outputs drop out through the alive timeout each time. |
| **… folgt dem Sollwert nicht**, **… Ausgänge folgen dem Sollwert nicht** | critical | about 1 min | Mode switch on the controller not on AUTO, or MQTT write disabled for the output. Only visible once the server commands something the controller does not do. Ends with the first command the controller follows again; switching the output by hand once proves it. |
| **… meldet keinen Zustand mehr** | critical | about 1 min | The output was renamed on the controller or its "MQTT sichtbar" switched off. The server can no longer see or switch it. |
| **gespeicherte Einstellungen ungültig** | critical | none | The settings of a room cannot be read, for example after restoring an old backup. Its outputs are off until the settings are saved again. |
| **Befeuchter erreicht die Maximallaufzeit** | warning | none | Water supply empty, nozzle blocked, humidity reading wrong. |
| **Regelungsfehler** | critical | none | A software fault in the control of one room; its outputs are off. Please report it. |
| **MQTT-Broker nicht erreichbar** | critical | 1 min | The broker container is not running. |
| **Datenbank-Schreibfehler**, **Speicherplatz wird knapp** | warning | none | Disk full or failing. |
| **Benachrichtigungen werden nicht zugestellt** | warning | 10 min | ntfy unreachable, or topic or token wrong. Shown in the interface only, for obvious reasons. |
| **Interner Fehler im Server** | critical | none | A step of the control cycle keeps failing. Please report it. |
| **Backup fehlgeschlagen** | warning | none | Backup folder not writable or disk full. |
| **Datenbank wurde wiederhergestellt** | critical | none | The database was damaged and replaced by a backup at start. Check your settings. |
| **Phase … hat die geplante Dauer erreicht** | notice | none | A reminder, not a fault. |

The limits for the first row are set per room, together with the delay. The thresholds for sensor freshness,
controller timeout and sensor disagreement are under *System → Daten und Backup*.

Climate alarms can be switched off per room, and paused for a while with *Alarme pausieren*. Technical alarms
cannot: a failed sensor is reported in any room that is in service. A room that is out of service raises no
alarms at all.

## Notifications with ntfy

[ntfy](https://ntfy.sh) delivers push messages to phones without an account.

1. Install the ntfy app (Android, iOS) or open the web app.
2. Subscribe to a topic with a name nobody can guess, for example `pilze-x7Kq2mVw9`. Everyone who knows the name
   can read the messages.
3. In *System → Benachrichtigungen* switch notifications on, enter the same topic, save, and press
   *Testnachricht senden*.

| Setting | Meaning |
|---|---|
| ntfy-Server | `https://ntfy.sh`, or the address of your own ntfy server. |
| Thema | The topic. |
| Zugangstoken | Only for topics protected by access control. |
| Senden | Everything, warnings and alarms, or alarms only. |
| Priorität | ntfy priorities 1 to 5 for alarms and for warnings. Priority 5 can be set in the app to sound even when the phone is muted. |
| Erinnerung | How often an unacknowledged alarm is repeated. 0 switches reminders off. |
| Entwarnung | Whether a message is sent when an alarm ends. |

Set `PUBLIC_URL` in `.env` to make a tap on a notification open the room concerned.

Notifications need the internet, unless you run your own ntfy server in the local network. Messages that cannot
be delivered wait in a queue and are retried, at growing intervals up to 15 minutes.

## When the server itself dies

A server that has crashed, lost power or lost its network cannot send an alarm. The controllers protect the
equipment in that case, through their alive timeout, but nobody is told.

The remedy is a watcher outside the building. Services such as [healthchecks.io](https://healthchecks.io) give
you an address and alert you when it has **not** been called for a while. Put that address into `.env`:

```ini
HEARTBEAT_URL=https://hc-ping.com/your-check-id
```

The server then calls it once a minute, but only while its control loop is running, its notifications are being
delivered and its control cycle reports no internal error. The outside watcher therefore also covers a broken
alarm path. Configure the service to alert after a few missed minutes, by e-mail or through its own ntfy
integration.
