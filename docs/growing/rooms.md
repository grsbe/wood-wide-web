# Rooms and profiles

## The building

The farm has seven rooms. The server creates them at first start, with their positions taken from the floor plan
so that the overview page looks like the building.

| No. | Room | Size | Phase it starts with |
|---|---|---|---|
| 1 | Durchwachsraum | 4.4 × 8.35 m | Spawn run (*Durchwachsphase*) |
| 2 | Kulturraum 1 | 4.4 × 4.1 m | Fruit body growth (*Fruchtkörperwachstum*) |
| 3 | Kulturraum 2 | 4.4 × 4.1 m | Fruit body growth |
| 4 | Vorfruchtraum | 2.8 × 6.5 m | Primordia formation (*Fruchtkörperbildung*) |
| 5 | Ernteraum | 2.8 × 5.9 m | Harvest (*Erntephase*) |
| 6 | Kühlhaus/Lager | 2.8 × 4.2 m | Storage (*Lagerung*) |
| 7 | Gang/Vortemperierung | 1.5 × 17 m | none: monitored only |

```mermaid
flowchart LR
  R1["1 Durchwachsraum<br>spawn run"] --> R4["4 Vorfruchtraum<br>primordia"]
  R4 --> R2["2 Kulturraum 1<br>growth"]
  R4 --> R3["3 Kulturraum 2<br>growth"]
  R2 --> R5["5 Ernteraum<br>harvest"]
  R3 --> R5
  R5 --> R6["6 Kühlhaus<br>storage"]
  R7["7 Gang<br>pre-tempered supply air"] -.-> R1 & R2 & R3 & R4 & R5
```

The assignment of a phase to each room is a starting assumption derived from the room names, on the idea that a
batch moves through the building. If you run a whole culture in one room instead, step that room through the
phases of the profile. Either way works; a room simply has the settings you give it.

The corridor has no target bands and raises no climate alarms. Its sensors are still worth assigning: the
corridor is where the supply air is pre-tempered, and its temperature explains much of what happens in the
rooms.

## What a profile is

A profile holds the settings of a crop phase by phase. Two come with the system:

| Profile | Phases | Source |
|---|---|---|
| **Kräuterseitling (Groos)** | Durchwachsphase, Fruchtkörperbildung, Fruchtkörperwachstum, Erntephase, Lagerung | [Phase guide](index.md) |
| **Kräuterseitling Tagesplan (Kynast)** | seven phases covering days 1 to 18 | [Day-by-day plan](daily-plan.md) |

Applying a phase to a room **copies** the phase's settings into the room and starts the room's day counter. From
then on the room has its own copy:

- you can adjust the room without touching the profile, and the room is then marked as *angepasst* (adjusted);
- changing the profile later does not change rooms that are already running.

Both the application of a phase and every later adjustment are written to the logbook with all changed values.

## Values of the Groos profile

Target bands are the figures of the guide. Alarm limits and a few values the guide leaves open are starting
values chosen for this system; they are marked with an asterisk and repeated in the notes of each phase.

| Phase | Temperature band / alarm | Humidity band / alarm | CO₂ band / alarm | Light | Planned days |
|---|---|---|---|---|---|
| Durchwachsphase | 19–23 °C* / 17, 26* | 70–80 % / 60*, 90* | not controlled | off | 24 |
| Fruchtkörperbildung | 12–17 °C / 11*, 18* | 90–95 % / below 85* | 600–800 ppm / above 1000 | 12 h | 10 |
| Fruchtkörperwachstum | 12–20 °C / 10*, 22* | 85–95 % / below 80* | 600–1000 ppm / above 1200* | 12 h | 6* |
| Erntephase | 14–17 °C / 12*, 19* | 70–90 % / 65*, 95* | 600–1000 ppm / above 1200* | 12 h | 3* |
| Lagerung | 1–2 °C / 0*, 4* | not controlled | not controlled | off | – |

Some of these deserve a comment:

- **Spawn run temperature.** The guide only says the air must be at least 17 °C and the substrate at most 28 °C.
  The band of 19–23 °C keeps a margin on both sides, because the inside of a colonising block is warmer than the
  air around it. Measure your substrate and adjust.
- **Spawn run ventilation.** CO₂ is not controlled in this phase. The profile runs the fans for five minutes
  every hour to carry heat away. That interval is a placeholder.
- **Lower edge of the CO₂ band.** "Below 1000 ppm" has no lower end, but the band needs one to place the
  switching points: with 600–1000 ppm the fans start above 900 ppm and stop at 800 ppm.
- **Light hours.** The guide says "up to 12 hours". The profile uses 08:00 to 20:00.

## Making your own profile

Open *Profile*, copy an existing profile or start a new one, name the phases and set their values. A phase has
the same settings as a room. Other mushrooms need other values; the system makes no assumption about the
species beyond the two profiles it ships.
