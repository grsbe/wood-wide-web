# Install and configure

## Where to run it

Run the server **in the building**, on a machine in the same network as the controllers. Control then depends
on nothing outside: not on the internet connection, not on a cloud service. For access from elsewhere see
[Remote access](remote.md).

Any machine that runs Docker will do. A mini PC or a Raspberry Pi 4 or newer with an SSD is plenty; the software
needs well under 1 GB of memory. Two things matter more than performance:

- **A stable address.** The controllers connect to the server by address. Give it a fixed IP or a DHCP
  reservation in the router.
- **Storage that survives.** Avoid SD cards for the data; they wear out under a database. Put the machine on a
  small UPS if you can: after a power cut it should be the first thing back.

Set the operating system to start Docker at boot. The containers then come back by themselves, also after a
power cut.

- **Linux:** `sudo systemctl enable docker`. This is the recommended base for the permanent installation.
- **Docker Desktop on Windows or macOS** only runs while a user is signed in. Switch on *Start Docker Desktop
  when you sign in* in its settings and let the machine sign in automatically, otherwise nothing runs after a
  reboot until somebody logs in.

## Install

```sh
git clone https://github.com/grsbe/wood-wide-web.git
cd wood-wide-web
cp .env.example .env
```

Edit `.env` and set at least the two passwords:

```ini
WEB_PASSWORD=choose-one
MQTT_USERNAME=pilz
MQTT_PASSWORD=choose-another
```

Then start it:

```sh
docker compose up -d --build
```

The web interface is at `http://<address-of-the-server>:8080`, the broker at port 1883. Check that everything is
up with `docker compose ps`; both services should be `healthy`.

## Configuration

All configuration of the installation is in `.env`. Everything about rooms, controllers and alarms is set in the
web interface instead and stored in the database.

| Variable | Default | Meaning |
|---|---|---|
| `WEB_PASSWORD` | empty | Password for the web interface. Empty means no login at all. |
| `MQTT_USERNAME`, `MQTT_PASSWORD` | `pilz`, empty | Credentials of the broker, used by the server and entered on every controller. At most 31 characters each, a limit of the firmware. If either is empty the broker accepts anyone. |
| `WEB_PORT` | `8080` | Port of the web interface on the host. `127.0.0.1:8080` limits it to the machine itself. |
| `MQTT_PORT` | `1883` | Port of the broker on the host. |
| `PUBLIC_URL` | empty | Address people use to open the interface, for example `http://192.168.1.20:8080`. Makes notifications clickable. |
| `TZ` | `Europe/Berlin` | Time zone for light schedules, the daily backup and all displayed times. |
| `SERVER_LANGUAGE` | `de` | Language of notifications and of logbook texts written by the server: `de` or `en`. The interface language is chosen per browser. |
| `SHUTDOWN_OUTPUTS` | `off` | What the server does with its outputs when it is stopped on purpose. `off` switches them off; `keep` leaves them to the controller's alive timeout. |
| `HEARTBEAT_URL` | empty | An address requested once a minute while the control loop is healthy. See [Alarms](alarms.md#when-the-server-itself-dies). |
| `SAMPLE_INTERVAL_S` | `15` | Seconds between stored samples. |
| `BACKUP_HOUR`, `BACKUP_KEEP` | `3`, `7` | Hour of the daily backup and how many backups to keep. |
| `BACKUP_DIR` | `./backups` | Folder on the host that receives the backups. Point it at another disk or a mounted network share. |
| `AUTO_ASSIGN_PREFIX` | `sim` | Controllers whose prefix starts with this are assigned to rooms automatically. Meant for the simulator; set it to an empty value to switch the feature off. |
| `LOG_LEVEL` | `INFO` | Detail of the application log. |

After changing `.env`, apply it with `docker compose up -d`.

!!! warning "Passwords"
    Without `WEB_PASSWORD` everyone in the network can change settings and switch outputs. Without
    `MQTT_PASSWORD` everyone in the network can send commands to the controllers directly. The server logs a
    warning for each at start, and the *System → Info* page shows both.

The login is a single shared password. Who did what is recorded by the name each person enters in their own
browser (top right); that name is a convenience for the logbook, not an authentication.

## Where things are

| What | Where |
|---|---|
| Database | Docker volume `wood-wide-web_data`, file `woodwideweb.sqlite` |
| Backups | folder `backups/` next to `compose.yaml` |
| Broker settings | `mosquitto/mosquitto.conf` |
| Logs | `docker compose logs -f app`, limited to 50 MB per service |

The database is kept in a Docker volume and not in a plain folder on purpose: on Windows and macOS a database on
a shared folder is slow and unsafe. The backups are plain files you can copy anywhere.

## Update

```sh
git pull
docker compose up -d --build
```

The application restarts within a few seconds. With the default `SHUTDOWN_OUTPUTS=off` the outputs are off
during that time and come back according to the current readings. Database changes between versions are applied
automatically at start.

## Stop

```sh
docker compose down
```

The outputs are switched off first. The data stays in its volume; `docker compose down -v` would delete it.

## The clock

Light schedules run by the server's clock. A machine without a battery-backed clock, such as a Raspberry Pi,
starts with a wrong time after a power cut until it reaches a time server. Make sure it can.
