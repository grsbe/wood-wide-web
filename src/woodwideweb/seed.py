"""First-start content: the seven rooms of the farm and the king oyster cultivation profiles."""

from __future__ import annotations

import json
import sqlite3
import time

from .models import ProfileIn, RoomSettings

OFF = {"enabled": False}
LIGHT_12H = {"mode": "schedule", "on_time": "08:00", "hours": 12}


def _settings(**sections) -> dict:
    return RoomSettings.model_validate(sections).model_dump()


def _climate(temperature, humidity, co2=None, light=None, ventilation=None) -> dict:
    t_low, t_high, t_alarm_low, t_alarm_high = temperature
    sections = {"temperature": {"low": t_low, "high": t_high, "alarm_low": t_alarm_low, "alarm_high": t_alarm_high}}
    if humidity:
        h_low, h_high, h_alarm_low, h_alarm_high = humidity
        sections["humidity"] = {"low": h_low, "high": h_high, "alarm_low": h_alarm_low, "alarm_high": h_alarm_high}
    else:
        sections["humidity"] = {"enabled": False, "mode": "off", "alarm_low": None}
    if co2:
        c_low, c_high, c_alarm_high = co2
        sections["co2"] = {"low": c_low, "high": c_high, "alarm_high": c_alarm_high}
    else:
        sections["co2"] = {"enabled": False, "control": False, "alarm_high": None}
    sections["light"] = light or {"mode": "off"}
    if ventilation:
        sections["ventilation"] = ventilation
    return _settings(**sections)


GROOS = {
    "name": "Kräuterseitling (Groos)",
    "species": "Pleurotus eryngii",
    "description": (
        "Klimawerte nach der Kulturanleitung von Ulrich Groos, Stand November 2020. Zielbereiche stammen aus "
        "der Anleitung. Alarmgrenzen, Lüftungsintervalle und die Lufttemperatur der Durchwachsphase nennt sie "
        "nicht; das sind Startwerte, die an die Anlage angepasst werden müssen."
    ),
    "phases": [
        {
            "name": "Durchwachsphase",
            "days": 24,
            "notes": (
                "3–4 Wochen. Kein Licht: der Raum muss absolut dunkel sein, Personal arbeitet mit Rotlicht. "
                "Luftfeuchte 70–80 %; trockener fördert Austrocknung, feuchter erhöht die Infektionsgefahr. "
                "Lufttemperatur ≥ 17 °C, Substrattemperatur ≤ 28 °C. Luftmenge 20–30 m³/h/t, höchstens 10 "
                "Umwälzungen je Stunde. Abgeschlossen eine Woche nach vollständiger Besiedlung."
            ),
            "settings": _climate(
                (19, 23, 17, 26),
                (70, 80, 60, 90),
                ventilation={"interval_enabled": True, "interval_on_min": 5, "interval_every_min": 60},
            ),
        },
        {
            "name": "Fruchtkörperbildung",
            "days": 10,
            "notes": (
                "Einleitung durch Kratzen, Kühlen und Belichten. Licht 100–200 Lux, bis 12 h je Tag; viel "
                "Blaulicht fördert die Anzahl der Fruchtkörper. Luftfeuchte 90–95 %. CO₂ 600–800 ppm, unter "
                "1.000 ppm; 2.000 ppm ergibt dicken Stiel und kleinen Hut. Temperatur 12–17 °C: ab 19 °C "
                "sterben Primordien ab, unter 10 °C kann die Fruchtkörperbildung stoppen. Die Alarmgrenzen "
                "liegen deshalb je 1 K davor. Luftgeschwindigkeit möglichst gering. Nach etwa 10 Tagen, bei "
                "Primordien von 10–15 mm, den Beutel öffnen."
            ),
            "settings": _climate((12, 17, 11, 18), (90, 95, 85, None), (600, 800, 1000), LIGHT_12H),
        },
        {
            "name": "Fruchtkörperwachstum",
            "days": 6,
            "notes": (
                "Licht 100–200 Lux, bis 12 h je Tag. Luftfeuchte 85–95 %. CO₂ unter 1.000 ppm. Temperatur "
                "12–20 °C. Luftgeschwindigkeit gering und gleichmäßig, höchstens 0,10 m/s an der "
                "Substratoberfläche. Luftmenge 50–100 m³/h/t, 5–7 Umwälzungen je Stunde. Hohe Luftfeuchte "
                "durch intervallartiges Vernebeln; Fruchtkörper nicht direkt benetzen."
            ),
            "settings": _climate((12, 20, 10, 22), (85, 95, 80, None), (600, 1000, 1200), LIGHT_12H),
        },
        {
            "name": "Erntephase",
            "days": 3,
            "notes": (
                "Ernte 2–3 Wochen nach dem Kratzen, eine Erntewelle. Licht 100–200 Lux, bis 12 h je Tag. "
                "Luftfeuchte 70–90 %. CO₂ unter 1.000 ppm. Lufttemperatur 14–17 °C, Substrattemperatur unter "
                "20 °C; niedrige Temperaturen erhöhen Trockensubstanz, Qualität und Haltbarkeit. Luftmenge "
                "100–200 m³/h/t, 7–10 Umwälzungen je Stunde."
            ),
            "settings": _climate((14, 17, 12, 19), (70, 90, 65, 95), (600, 1000, 1200), LIGHT_12H),
        },
        {
            "name": "Lagerung",
            "days": None,
            "notes": "Gekühlt bei 1–2 °C bis zu 3 Wochen haltbar; innerhalb einer Woche vermarkten.",
            "settings": _climate((1, 2, 0, 4), None),
        },
    ],
}

_KYNAST_HIGH_CO2 = (2500, 3500, 5000)

KYNAST = {
    "name": "Kräuterseitling Tagesplan (Kynast)",
    "species": "Pleurotus eryngii",
    "description": (
        "Führung Tag für Tag nach Jürgen Kynast, Substratproduktion Kynast-Löcke, 27.10.2020. Grundsatz: "
        "möglichst geringe Luftbewegung. Wo die Anleitung keinen Zahlenwert nennt, steht das in den Notizen "
        "der Phase; diese Werte sind Platzhalter."
    ),
    "phases": [
        {
            "name": "Tag 1 · Kälteschock",
            "days": 1,
            "notes": (
                "Raum auf 12 °C abkühlen; der Substratkern soll innerhalb von 24 Stunden 14 °C "
                "unterschreiten. Die Blöcke sind rund eine Woche nach vollständiger Besiedlung reif. "
                "Luftfeuchte und CO₂ nennt die Anleitung erst ab Tag 2; hier sind die Werte von Tag 2 gesetzt."
            ),
            "settings": _climate((11, 13, 9, 15), (90, 95, 85, None), _KYNAST_HIGH_CO2),
        },
        {
            "name": "Tag 2 · Kratzen",
            "days": 1,
            "notes": (
                "Raumtemperatur langsam auf 15–17 °C anheben. Beutelfahne bleibt oben und weitgehend "
                "geschlossen; Substratoberfläche mit der Beutelfahne aufrauen. Luftfeuchte über 90 %, CO₂ "
                "etwa 3.000 ppm, also möglichst wenig lüften. Erst abkühlen, dann kratzen, sonst trocknet "
                "die gekratzte Oberfläche ab."
            ),
            "settings": _climate((15, 17, 12, 19), (90, 95, 85, None), _KYNAST_HIGH_CO2),
        },
        {
            "name": "Tag 3 · Belichten",
            "days": 1,
            "notes": "100 Lux an der Substratoberfläche. Feuchte, Temperatur und CO₂ konstant halten.",
            "settings": _climate((15, 17, 12, 19), (90, 95, 85, None), _KYNAST_HIGH_CO2, LIGHT_12H),
        },
        {
            "name": "Tag 4–8 · Regeneration und Primordien",
            "days": 5,
            "notes": (
                "Tag 4: die gekratzte Oberfläche wird wieder weiß. Fingerprobe: rau, hart oder stachelig "
                "bedeutet zu trocken, ein Fingerabdruck ist richtig, Tropfen sind etwas zu feucht. CO₂ "
                "zwischen 2.000 und 3.000 ppm. Licht kann laut einer chinesischen Anleitung bis Tag 9 aus "
                "bleiben; im Zweifel jeden Tag belichten, deshalb ist es hier an. Tag 5: klare bis "
                "bernsteinfarbene Tropfen, dunkle oder trübe deuten auf Infektion. Tag 6: erste Primordien. "
                "Tag 8: Tropfenbildung endet, Beutelfahne entfernen."
            ),
            "settings": _climate((15, 17, 12, 19), (90, 95, 85, None), (2000, 3000, 4000), LIGHT_12H),
        },
        {
            "name": "Tag 9–12 · Formgebung",
            "days": 4,
            "notes": (
                "Tag 9: CO₂ absenken führt zu dickeren Primordien. Ab Tag 10 steuert die CO₂-Konzentration "
                "die Form: viel CO₂ ergibt lange Stiele und gehemmten Hut. Ab Tag 11 Licht für die "
                "Hutfärbung. Tag 11 und 12 sind die wichtigsten Tage für die Formgebung. Die Anleitung "
                "nennt hier keinen CO₂-Wert: das Band 1.000–2.000 ppm ist ein Platzhalter und nach "
                "gewünschter Form einzustellen."
            ),
            "settings": _climate((15, 17, 12, 19), (90, 95, 85, None), (1000, 2000, 3000), LIGHT_12H),
        },
        {
            "name": "Tag 13–15 · Selektion und Stiel",
            "days": 3,
            "notes": (
                "Tag 13 und 14: Selektion, nur wenn wenige große Pilze gewünscht sind; je Block 2–3 Pilze "
                "stehen lassen. Tag 15: Boden gründlich reinigen, Luftfeuchte hoch halten. Stiellänge "
                "optional über CO₂: Lüftung 24 Stunden aus, CO₂ steigt auf 12.000–15.000 ppm, danach um "
                "2.000 ppm je Stunde auf 4.000–5.000 ppm senken. Das von Hand über die Übersteuerung der "
                "Lüftung fahren und den Raum vor dem Betreten lüften. Für beste Qualität ab Tag 15 die "
                "Temperatur um 2 °C je Tag auf 12 °C senken. CO₂-Band wie in der Phase davor."
            ),
            "settings": _climate((15, 17, 12, 19), (90, 95, 85, None), (1000, 2000, 3000), LIGHT_12H),
        },
        {
            "name": "Tag 16–18 · Ernte",
            "days": 3,
            "notes": (
                "Tag 16 Vorernte, Tag 17 und 18 Haupt- und Nachernte. 12 °C zusammen mit 600–700 ppm CO₂ "
                "ergeben dickfleischige, schwere, schön ausgeformte Hüte. Die Luftfeuchte nennt die "
                "Anleitung hier nicht; gesetzt sind 85–95 %."
            ),
            "settings": _climate((11, 13, 9, 16), (85, 95, 80, None), (600, 700, 1000), LIGHT_12H),
        },
    ],
}

PROFILES = [GROOS, KYNAST]

_MONITOR_ONLY = _settings(
    temperature={"enabled": False, "low": 5, "high": 25, "alarm_low": None, "alarm_high": None},
    humidity={"enabled": False, "mode": "off", "alarm_low": None},
    co2={"enabled": False, "control": False, "alarm_high": None},
    alarms={"enabled": False},
)

# name, kind, phase index in the Groos profile, x, y, width, height (mm, from the floor plan)
ROOMS = [
    ("Durchwachsraum", "incubation", 0, 0, 8600, 4400, 8350),
    ("Kulturraum 1", "fruiting", 2, 0, 4325, 4400, 4125),
    ("Kulturraum 2", "fruiting", 2, 0, 50, 4400, 4125),
    ("Vorfruchtraum", "pinning", 1, 6200, 50, 2800, 6500),
    ("Ernteraum", "harvest", 3, 6200, 6700, 2800, 5900),
    ("Kühlhaus/Lager", "storage", 4, 6200, 12750, 2800, 4200),
    ("Gang/Vortemperierung", "corridor", None, 4550, 0, 1500, 17000),
]


def seed(conn: sqlite3.Connection) -> None:
    now = int(time.time())
    if conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] == 0:
        for profile in PROFILES:
            data = ProfileIn.model_validate(profile).model_dump()
            conn.execute(
                "INSERT INTO profiles(name, species, description, phases, builtin, updated_at) VALUES(?,?,?,?,1,?)",
                (data["name"], data["species"], data["description"], json.dumps(data["phases"]), now),
            )
    if conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] == 0:
        groos = conn.execute("SELECT id, phases FROM profiles WHERE name=?", (GROOS["name"],)).fetchone()
        phases = json.loads(groos["phases"]) if groos else []
        for sort, (name, kind, phase, x, y, w, h) in enumerate(ROOMS, start=1):
            has_phase = phase is not None and phase < len(phases)
            settings = phases[phase]["settings"] if has_phase else _MONITOR_ONLY
            conn.execute(
                "INSERT INTO rooms(id, name, kind, sort, active, x, y, w, h, settings, profile_id, phase_index) "
                "VALUES(?,?,?,?,1,?,?,?,?,?,?,?)",
                (
                    sort,
                    name,
                    kind,
                    sort,
                    x,
                    y,
                    w,
                    h,
                    json.dumps(settings),
                    groos["id"] if has_phase else None,
                    phase if has_phase else None,
                ),
            )
