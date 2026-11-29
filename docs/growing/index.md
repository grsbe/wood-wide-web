# King oyster, phase by phase

The defaults of this system are built for the king oyster mushroom (*Pleurotus eryngii*, German
*Kräuterseitling*). This page breaks the cultivation down into its phases and says what each phase asks of the
room climate.

The figures come from the cultivation guide by Ulrich Groos (Pilzbauberatung, November 2020). The guide itself
notes that it is given without guarantee and makes no claim to completeness; treat the numbers as a well-founded
starting point, not as a recipe.

## The crop in one picture

```mermaid
flowchart LR
  P["Substrate<br>mix, sterilise,<br>inoculate"] --> I["Spawn run<br><i>Durchwachsphase</i><br>3–4 weeks"]
  I --> F["Primordia formation<br><i>Fruchtkörperbildung</i><br>about 10 days"]
  F --> G["Fruit body growth<br><i>Fruchtkörperwachstum</i><br>about a week"]
  G --> H["Harvest<br><i>Erntephase</i><br>a few days"]
  H --> S["Storage<br><i>Lagerung</i><br>1–2 °C"]
```

A whole culture takes six to seven weeks: three to four weeks of spawn run, then two and a half to three weeks
from the start of fruiting to the end of the harvest. One flush is harvested.

What the climate control can influence is the **air** in the room: its temperature, humidity and CO₂ content,
plus light. It cannot see into the substrate. Substrate temperature and moisture remain a matter for the grower.

## Climate by phase

| | Spawn run | Primordia formation | Fruit body growth | Harvest |
|---|---|---|---|---|
| **Light** | none, absolute darkness | 100–200 lux, up to 12 h/day | 100–200 lux, up to 12 h/day | 100–200 lux, up to 12 h/day |
| **Humidity** | 70–80 % | 90–95 % | 85–95 % | 70–90 % |
| **CO₂** | not specified | 600–800 ppm, below 1000 | below 1000 ppm | below 1000 ppm |
| **Air temperature** | ≥ 17 °C | 12–17 °C | 12–20 °C | 14–17 °C |
| **Substrate temperature** | ≤ 28 °C | – | – | < 20 °C |
| **Air speed** | not critical | as low as possible | ≤ 0.10 m/s at the surface | – |
| **Air volume** (m³/h per tonne) | 20–30 | – | 50–100 | 100–200 |
| **Air changes per hour** (max) | 10 | – | 5–7 | 7–10 |

Air volume and air changes describe how the ventilation should be sized. The server does not measure air flow;
it switches fans by CO₂ and by time. Use these rows to choose fan sizes and fan power.

## Phase 1: spawn run

The inoculated substrate stands in bags with a filter or micro-perforation while the mycelium grows through it.

- **Darkness.** Light can trigger fruiting once the substrate is colonised, so the room must be completely
  dark. Staff work with red light. In the profile the light is off.
- **Moderate humidity, 70–80 %.** Drier air dries the substrate out; more humid air raises the risk of
  contamination.
- **Warmth, but not too much.** The air should be at least 17 °C; how much more depends on how warm the
  substrate gets by itself. The growing mycelium produces heat, and the substrate must stay below 28 °C.
  Removing that heat is the main job of the ventilation in this phase, which is why the air must move evenly
  and quickly enough even though its speed does not matter to the protected mycelium.

The spawn run is finished one week after the substrate is completely colonised.

## Phase 2: primordia formation

Fruiting is started by three stimuli: **scratching** the surface of the substrate, **cooling**, and **light**.
The surface is roughened through the closed bag so that the primordia, the pin-sized beginnings of mushrooms,
form in the still sterile bag. After about ten days the primordia are 10–15 mm tall, and if there are enough of
them the bag is opened.

- **High humidity, 90–95 %.** The fresh surface must not dry out.
- **CO₂ 600–800 ppm.** CO₂ is the tool that shapes the mushroom. Around 2000 ppm the stems grow thick and long
  and the caps stay small, the form preferred in Asia. Much more leads to deformed fruit bodies.
- **Cool, 12–17 °C.** From 19 °C upwards the primordia die. Below 10 °C fruiting can stop. A short warm spell of
  up to 22 °C can be compensated by a cool period around 12 °C afterwards.
- **Light, 100–200 lux for up to twelve hours.** Much blue light and low temperatures increase the number of
  primordia, and the more there are, the smaller the mushrooms become.
- **Hardly any air movement.**

!!! note "Alarm limits in the built-in profile"
    The profile raises the temperature alarm at 18 °C and 11 °C, one degree before the critical values of the
    guide, so that there is time to react.

## Phase 3: fruit body growth

The mushrooms grow to size. Conditions relax slightly: 85–95 % humidity, 12–20 °C, CO₂ below 1000 ppm, the same
light. Air should move slowly and evenly across the substrate.

The high humidity is produced by misting or steam **at intervals**. The fruit bodies themselves must not get wet:
water on the caps causes stains, waterlogged tissue and bacterial infection. This is the reason for the
humidifier's interval mode and for the circulation function that can run together with it.

## Phase 4: harvest

The harvest falls two to three weeks after scratching. Humidity may drop to 70–90 %, the air stays at 14–17 °C
and the substrate below 20 °C. Lower temperatures slow the growth, raise the dry matter content and with it
quality and shelf life.

The mushrooms are cut individually, stem included; single ones can be cut out of a cluster while the rest grows
on. The guide expects one flush with a yield of 22–25 % of the substrate weight, 20–30 % overall, and considers
a second flush uneconomic after a good first one.

## Storage

Chilled to 1–2 °C the king oyster keeps for up to three weeks; it should be sold within one.

## Before the climate matters: substrate and inoculation

This part of the process happens before a block enters a climate-controlled room, but it decides how the rest
goes.

Substrate
:   Sawdust, wood chips or wood fibre of beech, birch, maple, oak or alder, or chopped wheat or rye straw, with
    protein-rich supplements such as bran, cereal or maize meal, soy or rapeseed meal, and lime. Moisture 60–70 %,
    saturated but without free water; pH at least 6.

Treatment
:   Sterilisation in an autoclave, at least 30 minutes with a core temperature above 100 °C and ideally 121 °C,
    either in bulk or in heat-resistant filter bags. Alternatively pasteurisation with steam at 60–70 °C for 6
    to 24 hours.

Containers
:   Bags of 1.7–2.5 kg, up to 7 kg for straw, or wide-neck polypropylene bottles of 850–1400 ml. Gas exchange
    matters.

Inoculation
:   Under sterile conditions in a clean room, with grain or liquid spawn: 0.2–1 % for sterile sawdust substrate,
    more for pasteurised substrate, up to 7 % for straw.

## Hygiene

The king oyster is attacked by moulds (*Verticillium*, *Dactylium*, *Trichoderma*), by bacteria and by cap
warts, and there is no approved plant protection product for it in Germany. Production therefore relies on
sterile technique, hygiene and a short culture time. Three points concern the climate directly:

- **Avoid condensation.** It promotes *Trichoderma*. Watch the upper end of the humidity band and the
  temperature difference between inflow air and room.
- **Never spray the mushrooms directly.**
- **One room per batch.** Separate rooms keep an infection from travelling, and they are what makes a separate
  climate per phase possible in the first place.
