# Wood Wide Web

Climate control server for a mushroom farm. It talks MQTT to
[Climatronic](https://github.com/TronicPunk/climatronic) ESP32 controllers, keeps every growing room inside its
target bands for temperature, humidity and CO₂, records everything, and raises alarms when something is wrong.

![Overview page](docs/assets/overview.png)

- **Overview** of all rooms on a floor plan, live
- **Control** of humidifiers, ventilation, light, UV and more from target bands and schedules
- **History** charts from one hour to years, CSV export
- **Logbook** of every setting change with old value, new value, author and comment
- **Profiles** per mushroom and cultivation phase; king oyster (*Kräuterseitling*) included
- **Alarms** as push notifications through [ntfy](https://ntfy.sh)
- **One command** to run: Docker Compose with a MQTT broker and the application
- **Simulator** included: try and test everything without hardware

## Try it

```sh
docker compose --profile sim up -d --build
```

Open <http://localhost:8080>. Seven simulated controllers appear and the rooms come to life.
Stop with `docker compose --profile sim down`.

## Run it for real

```sh
cp .env.example .env        # set WEB_PASSWORD and MQTT_PASSWORD
docker compose up -d --build
```

Then point each controller at `mqtt://<this-machine>:1883`, set its **Output Alive Timeout** to 30000 ms, and
assign its sensors and outputs to rooms in the browser.

> [!IMPORTANT]
> This software switches real equipment. Without the alive timeout a controller keeps its outputs in their last
> state when the server disappears. Read *Connect a controller* in the documentation before relying on it.

## Documentation

The documentation is in [`docs/`](docs/index.md) and is published with GitHub Pages:

| | |
|---|---|
| [The main ideas](docs/structure/index.md) | how the parts fit together |
| [How control works](docs/structure/control.md) | from a target band to a switching output |
| [What happens when things fail](docs/structure/safety.md) | failure by failure |
| [King oyster, phase by phase](docs/growing/index.md) | the cultivation the defaults are built for |
| [Install and configure](docs/operation/install.md) · [Connect a controller](docs/operation/commissioning.md) | putting it into operation |
| [Development](docs/development.md) | code layout, tests, simulator |

## Development

```sh
uv sync --all-groups
uv run pytest
uv run ruff check .
uv run zensical serve       # documentation preview
```

Python 3.12 or newer. The web interface needs no build step.
