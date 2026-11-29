# Using the web interface

The interface is in German by default and can be switched to English under *System → Info*. It works on phones,
tablets and desktops, in a light and a dark theme. The German labels are used below.

![The overview on a phone, dark theme](../assets/phone.png){ width="240" align=right }

Enter your name once per device (top right). It is attached to every change you make and shown in the logbook.

Live values update every two seconds without reloading the page. If the connection to the server is lost, a
banner says so and the values are dimmed until it is back.

## Übersicht

![Overview](../assets/overview.png)

The start page answers one question: is everything all right?

- The **headline** summarises the farm: all good, rooms outside their band, or the number of active alarms.
- The **floor plan** shows every room in its place, coloured by state, with its current values and the actuators
  that are running.
- The **room cards** show the same in more detail. Each value has a bar: the green zone is the target band, the
  two marks are the alarm limits, the dot is the current value.

| State | Meaning |
|---|---|
| In Ordnung | All values inside their target bands. |
| Abweichung | A value is outside its band but inside the alarm limits, or there is a warning. |
| Keine Messwerte | A quantity that should be measured has no valid reading. |
| Alarm | A value is beyond its alarm limit, or there is a critical alarm. |
| Außer Betrieb | The room was taken out of service. |
| Nicht eingerichtet | No sensors are assigned yet. |

State is never shown by colour alone; every state has its own symbol and label.

## A room

![Room page](../assets/room.png)

The three values at the top
:   Temperature, humidity and CO₂ of the room with their bands, the number of sensors contributing and how far
    they are apart.

Aktoren
:   Every output with its state and the **reason** for it, for example *Läuft bis 92,5 % · aktuell 91,4 % ·
    eingeschaltet unter 91,3 %*. *Auto / Ein / Aus* switches by hand for the duration chosen above the list.
    A hand symbol marks an output under manual control.

Kulturphase
:   The profile and phase the room is in and the day of that phase. One click moves on to the next phase; a
    dialog shows what will change and asks for an optional comment.

Sensoren
:   Each sensor with its own readings and their age.

Verlauf
:   Charts of the room for the last hour to the last week, with the target band shaded and a strip per actuator
    showing when it ran. Drag across a chart to zoom in.

Logbuch
:   The latest entries for this room and a field for notes: batch moved in, scratched, kilograms harvested.

At the top of the page:

- **Alarme pausieren** suspends the climate alarms of the room for 30 minutes to 4 hours, for work with the
  door open.
- **Außer Betrieb nehmen** switches the room's outputs off and silences it, for empty rooms and cleaning.
- **Einstellungen** opens the settings.

## Einstellungen of a room

![Room settings](../assets/settings.png)

One section per topic. For temperature, humidity and CO₂ you enter four numbers: the target band and, outside
it, the alarm limits. Above them the page states the switching points that follow from the band.

Nothing is applied until you press *Speichern*. The bar at the bottom counts your changes, marks the changed
rows, and takes a comment for the logbook. Values that contradict each other, such as an alarm limit inside the
band, are refused with a message.

All settings are explained in [Room settings](../reference/settings.md).

## Verlauf

![History](../assets/history.png)

Charts for any room and any period, from one hour to 90 days.

- **Einzelne Sensoren** adds one line per sensor to the room value, to see which sensor deviates.
- **Alle Räume vergleichen** draws all rooms into one chart per quantity.
- The table symbol on each chart shows the same data as a table.
- **CSV** exports the selected period for a spreadsheet.

For long periods the line is the average per interval and the shaded area around it the range between minimum
and maximum, so short peaks stay visible.

## Logbuch

Every change, newest first: settings with old and new value, applied phases, manual overrides, assignments,
alarms, notes, system events. Filter by room and type, or search the text.

## Alarme

The active alarms with a button to acknowledge them, and the history of past ones. Acknowledging stops the
reminders; the alarm itself ends when its cause is gone. See [Alarms and notifications](alarms.md).

## Profile

The cultivation profiles and their phases. See [Rooms and profiles](../growing/rooms.md).

## System

| Tab | Contents |
|---|---|
| Geräte und Zuordnung | Controllers, their sensors and outputs, and which room and function each belongs to. Output tests and the watchdog test. New rooms. |
| Benachrichtigungen | The ntfy settings and a test message. |
| Daten und Backup | Backups, storage, how long data is kept, monitoring thresholds. |
| Info | Name, language and theme for this device; state of the server. |
