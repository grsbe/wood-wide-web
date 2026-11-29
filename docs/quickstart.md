# Try it

You need [Docker](https://docs.docker.com/get-docker/) with the Compose plugin. Nothing else, and no hardware:
the repository contains simulated controllers.

## Start the demo

```sh
git clone https://github.com/grsbe/wood-wide-web.git
cd wood-wide-web
docker compose --profile sim up -d --build
```

Open <http://localhost:8080>.

Seven simulated Climatronic controllers connect to the broker, one per room. Their MQTT prefix starts with
`sim`, which is why the server assigns them to rooms by itself; real controllers are never assigned
automatically. Within a few seconds the rooms show readings, and the server starts switching the simulated
humidifiers, fans and lights.

![A room page with live values, actuators and their reasons](assets/room.png)

## Things to try

Change something
:   Open a room, choose *Einstellungen* (settings), move the humidity band and save with a comment. The room
    follows within seconds and the change shows up in the logbook with the old and the new value.

Switch by hand
:   On the room page, set an actuator to *Ein* or *Aus*. The override ends by itself after the time selected
    above the list.

Break something
:   The simulator accepts fault commands over MQTT. Each of these raises an alarm after its delay:

    ```sh
    # all sensors of room 2 freeze: readings stay, their age grows
    docker compose exec mosquitto mosquitto_pub -t sim_raum2/sim -m '{"freeze":"*"}'

    # the mode switch on the controller of room 3 is moved away from AUTO
    docker compose exec mosquitto mosquitto_pub -t sim_raum3/sim -m '{"mode":"off"}'

    # the controller of room 4 loses its network for ten minutes
    docker compose exec mosquitto mosquitto_pub -t sim_raum4/sim -m '{"offline":600}'

    # room 5 heats up
    docker compose exec mosquitto mosquitto_pub -t sim_raum5/sim -m '{"room":{"env_temperature":25}}'
    ```

    Undo them with `{"unfreeze":"*"}`, `{"mode":"auto"}` and `{"room":{"env_temperature":15}}`.

Stop the server
:   `docker compose stop app`. After 30 seconds without a heartbeat the simulated controllers switch all their
    outputs off, exactly as a real one does when its alive timeout is set.

## Stop the demo

```sh
docker compose --profile sim down        # stop, keep the data
docker compose --profile sim down -v     # stop and delete the recorded data
```

To continue with real controllers, see [Install and configure](operation/install.md).
