# Development

## Layout of the repository

```text
compose.yaml              the stack: broker, application, optional simulator
Dockerfile                image of the application
mosquitto/                broker configuration
src/woodwideweb/
  protocol.py             MQTT contract with the firmware: parse and build messages
  models.py               settings and API payloads, with validation
  control.py              the control logic, pure functions
  engine.py               live state, the control tick, commands, alarm conditions
  alerts.py               alarm life cycle and ntfy delivery
  admin.py                operator actions: validate, store, log, apply
  history.py              samples, rollups, series queries, export
  db.py, backup.py        SQLite access, schema, backup and restore
  api.py, auth.py         HTTP API, sessions
  mqtt.py                 MQTT client
  seed.py                 the seven rooms and the two profiles of a new installation
  i18n.py                 texts the server writes: notifications, logbook
  simulator.py            software twin of a controller with a simple room model
  static/                 the web interface
tests/                    unit tests and scenarios in virtual time
docs/                     this documentation
```

## How the code is organised

```mermaid
flowchart TB
  api["api.py<br>HTTP"] --> admin["admin.py<br>operator actions"]
  admin --> engine["engine.py<br>runtime"]
  mqtt["mqtt.py"] --> engine
  engine --> control["control.py<br>decisions"]
  engine --> alerts["alerts.py"]
  engine --> history["history.py"]
  engine --> protocol["protocol.py"]
  admin --> db["db.py"]
  alerts --> db
  history --> db
```

A few rules keep it predictable:

- **`control.py` decides, `engine.py` acts.** The decision for a room is a function of settings, readings and
  time. It does not know about MQTT, the database or other rooms.
- **The engine owns the state.** Configuration is loaded into memory at start. The control tick never reads the
  database, so a slow or failing disk cannot stall control.
- **Every change goes through `admin.py`**, which validates it, writes it and its logbook entry in one
  transaction, and only then applies it to the running engine.
- **One thread writes to the database.** Reads for the interface use separate read-only connections.
- **Time is injected.** The engine takes a clock object, and durations use a monotonic clock. Tests replace it.

## Set up

The project uses [uv](https://docs.astral.sh/uv/).

```sh
uv sync --all-groups        # creates .venv with runtime, test and documentation tools
uv run pytest               # tests
uv run ruff check .         # lint
uv run ruff format .        # format
```

## Tests

| File | What it covers |
|---|---|
| `test_protocol.py` | Messages exactly as the firmware sends and expects them. |
| `test_control.py` | The control logic: switching points, intervals, schedules, fallbacks. |
| `test_engine.py` | Whole scenarios: the engine against simulated controllers. |
| `test_api.py` | The HTTP API including login. |
| `test_frontend.py` | The interface texts are complete in both languages; no external resources. |

`test_process.py` starts the real process and stops it with the signal Docker sends, to make sure the outputs
are switched off and the database is closed properly. It needs POSIX signals and is skipped on Windows.

The scenario tests connect the engine and the simulator through an in-memory broker and drive both with a fake
clock. Three hours of a fruiting room run in about a second, and failures are scripted: frozen sensors, a
controller going offline, the mode switch moved, the server stopping.

```python
def test_outputs_fail_safe_when_the_server_stops(harness):
    device = harness.add_device(2, alive_timeout=30.0)
    harness.run(5 * MINUTE)
    harness.run(35, ticking=False)  # the server is silent
    assert all(o.value == 0 for o in device.outputs)
```

### Browser smoke test

`tests/e2e/smoke.js` clicks through the main flows in a real browser against a running demo stack: overview,
manual override, settings with validation, phase change, notes, history, profiles, device assignment, backup,
language switch and the phone layout. It drives an installed Chrome or Edge and downloads nothing but one npm
package.

```sh
docker compose --profile sim up -d --build
cd tests/e2e
npm install
node smoke.js                 # BASE=http://localhost:8080, BROWSER=chrome or msedge
```

Run it after changes to the interface. It restores the room it uses, but it does leave entries in the logbook,
so point it at a demo stack, not at the farm.

## Run it without Docker

Start a broker, then the application and the simulator from source:

```sh
docker compose up -d mosquitto
WWW_DATA_DIR=./data uv run python -m woodwideweb
uv run python -m woodwideweb.simulator --rooms 1,2,3
```

The interface is served from `src/woodwideweb/static` without a build step: edit a file and reload the browser.

## The simulator

`simulator.py` reproduces the firmware's MQTT behaviour: topics and payload formats, the mode switch, write
flags and the alive timeout. Behind each simulated controller is a small model of a room in which temperature,
humidity and CO₂ respond to the outputs. It is not a physical simulation; it is good enough to make the control
loops do something visible.

Each simulated controller listens on `<prefix>/sim` for JSON commands:

| Command | Effect |
|---|---|
| `{"freeze": "SCD41_BUS0"}`, `{"freeze": "*"}` | A sensor stops measuring; its values stay and age. |
| `{"unfreeze": "*"}` | Sensors measure again. |
| `{"mode": "off"}`, `"fix"`, `"auto"` | Position of the mode switch. |
| `{"offline": 600}` | No messages for that many seconds. |
| `{"alive_timeout": 0}` | Change the alive timeout, in seconds. |
| `{"room": {"temperature": 25, "env_temperature": 24}}` | Set values of the room model. |

Options are set with environment variables or command line arguments: `SIM_ROOMS` (which rooms),
`SIM_SPEED` (time lapse of the room model), `SIM_PREFIX`, `SIM_INTERVAL`, `SIM_ALIVE_TIMEOUT`.

## The web interface

Plain ES modules, no bundler. [Preact](https://preactjs.com) with [htm](https://github.com/developit/htm) for
components, [uPlot](https://github.com/leeoniya/uPlot) for charts, icons from [Lucide](https://lucide.dev). All
three are vendored in `static/vendor` so the interface works without internet access.

| File | Contents |
|---|---|
| `js/main.js` | Shell, navigation, routing, login. |
| `js/store.js` | Live state from the event stream, API calls. |
| `js/lib.js` | Language, number and time formatting, small helpers. |
| `js/climate.js` | Value tiles, band meter, actuator chips, floor plan. |
| `js/chart.js` | Time charts, range picker, actuator strips. |
| `js/settings-form.js` | The settings form, shared by rooms and profile phases. |
| `js/pages/*.js` | One file per page. |
| `js/i18n/de.js`, `en.js` | Interface texts. Both must contain the same keys; a test checks that. |

Chart colours follow a fixed order of eight hues that was checked for colour vision deficiencies in the light and
the dark theme. A series keeps its colour when others are hidden.

## Adding an actuator function

1. Add the name to `OUTPUT_ROLES` and `OutputRole` in `models.py`.
2. Return a decision for it from `decide()` in `control.py`, with a reason code.
3. Add `role.<name>` and `reason.<code>` to both language files, and an icon to `ROLE_ICON` in `climate.js`.
4. If it needs settings, add a model to `RoomSettings` and a section to `settings-form.js`.
5. Write a test in `test_control.py`.

## Documentation

The documentation is built with [Zensical](https://zensical.org) from the `docs` folder.

```sh
uv run zensical serve        # preview at http://localhost:8000
uv run zensical build --strict
```

The workflow `.github/workflows/docs.yml` builds it on every push to `main` and publishes it to GitHub Pages. To
enable that, choose *GitHub Actions* as the source under *Settings → Pages* in the repository once.
