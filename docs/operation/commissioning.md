# Connect a controller

This is the procedure for putting a Climatronic controller into operation. Work through it once per controller.
Until step 5 the server only watches: it never sends a command to a controller that has nothing assigned.

## 1. Point the controller at the broker

Open the web interface of the controller and its tab **MQTT konfigurieren**:

| Field | Value |
|---|---|
| Broker URI | `mqtt://<address-of-the-server>:1883` |
| Broker Username, Broker User Passwort | `MQTT_USERNAME` and `MQTT_PASSWORD` from the server's `.env`. Tick *Anonyme Anmeldung* only if the server has no MQTT password. |
| Topic Prefix | A name that is unique to this controller, for example `raum2`. Letters, digits and underscore, at most 31 characters. The default `climacontrol` must not be used by two controllers. |
| Publish Interval (ms) | `2000` |
| Output Alive Timeout (ms) | `30000`, see step 3 |

After saving, the controller shows up under *System → Geräte und Zuordnung* within a few seconds, with all
sensors and outputs it publishes.

## 2. Name sensors and outputs

The names come from the controller. `OUT3` and `BME280_BUS4` work, but `Befeuchter` and `Zuluft` are easier to
live with, and the server guesses functions from names it recognises. Set them in the controller's sensor and
output tabs:

- at most 24 characters, no `/`;
- **MQTT sichtbar** must be ticked for everything the server should see;
- **MQTT write** must be ticked for every output the server should switch.

A renamed sensor or output appears as a new one on the server. Rename first, assign afterwards. Restart the
controller after renaming an output or ticking **MQTT write**: it only subscribes to its command topics when it
connects. Do not name an output `alive`; that name belongs to the heartbeat.

You can also leave the names as they are and give each sensor and output a label on the server instead.

## 3. Set the alive timeout

Set **Output Alive Timeout** to `30000` ms. The controller then switches all its outputs off when it has not
heard from the server for 30 seconds.

The default is 0, which disables this. With 0, a controller that loses the server leaves everything as it was:
a humidifier that was on stays on. The server sends a heartbeat every 4 seconds, so 30 seconds tolerates a
restart of the server but not a failure. Do not go below 15 seconds: a short timeout makes the outputs drop out
between two heartbeats.

## 4. Set the mode switch to AUTO

The switch on the controller has three positions. Only in **AUTO** does the controller accept commands. In the
other two it forces all outputs off or to their fixed default values, whatever the server sends. The server
cannot read the switch; it notices that the outputs do not follow and raises an alarm.

## 5. Assign sensors and outputs

Open the controller under *System → Geräte und Zuordnung*.

- **Sensors:** choose the room and the use. *Raumklima* for sensors in the room, *Zuluft* for the sensor in the
  supply air, *Außen* for the outside sensor. The current readings are shown next to each sensor: breathe on a
  sensor and watch which line reacts to find out which is which.
- **Outputs:** choose the room and the function. For outputs with speed control choose *Stufenlos* and the level
  they should run at.
- **Alles einem Raum zuordnen** assigns everything to one room and guesses the uses and functions from the names.
  Check the result.

From the moment an output has a room and a function, the server controls it.

## 6. Test the watchdog

Still on that page, with at least one assigned output switched on, press **Watchdog testen**. The server stops
talking to this controller for up to 75 seconds and watches its outputs.

- *Alive-Timeout aktiv: die Ausgänge fielen nach 30 s ab* means step 3 worked.
- *Kein Alive-Timeout eingestellt* means it did not. Go back to step 3.
- *Alive-Timeout zu kurz* means the outputs dropped within a few seconds. Set a longer timeout.

Repeat the test whenever a controller was reconfigured or replaced.

## 7. Check every output and sensor

1. Use the **Test** buttons in the output table to switch each output on and off. Each test ends by itself after
   five minutes. Confirm with your eyes and ears that the right device responds.
2. Open the room page. Every actuator shows what it is doing and why. Every sensor shows its readings and their
   age, which should stay at a few seconds.
3. Compare the sensors of the room with each other and with a reference instrument. If one reads clearly
   differently, exclude it from the room value for that quantity (the checkboxes in the sensor table).

## 8. Set the climate

On the room page choose a profile and phase, or open *Einstellungen* and set the bands yourself. Then set up
[notifications](alarms.md).

## Checklist

- [ ] Unique topic prefix
- [ ] Alive timeout 30 000 ms, proven by the watchdog test
- [ ] Mode switch on AUTO
- [ ] Every output tested by hand
- [ ] Every sensor identified and plausible
- [ ] Profile or bands set, alarm limits checked
- [ ] Test notification received on the phone

## Testing with a bare controller

A controller without sensors and without anything wired to its outputs is enough to test most of this. It
publishes its eight outputs, and the server can switch them.

- Assign an output to a room as *Licht* and watch it follow the schedule, or switch it by hand.
- Run the watchdog test.
- Move the mode switch away from AUTO and wait for the alarm.
- Pull the power and wait for the offline alarm.

To see the control loops work on real outputs without real sensors, combine it with the simulator: set
`SIM_ROOMS=2` in `.env`, start with `docker compose --profile sim up -d`, then assign an output of the real
controller to *Kulturraum 1* as *Befeuchter*. The real output now switches by the simulated humidity. A room can
be served by several controllers at once; the server does not care where a sensor or an output lives.

## Replacing a controller

Give the new controller the same topic prefix and the same sensor and output names as the old one. The server
then treats it as the same controller and all assignments continue to apply.

To remove a controller for good, delete it under *System → Geräte und Zuordnung*. Its outputs are switched off
and its sensor history is deleted; the history of the rooms stays.
