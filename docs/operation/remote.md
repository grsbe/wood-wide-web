# Remote access

## Keep the control loop local

The server can run anywhere a controller can reach it, including a rented server on the internet. But consider
what each choice makes the control loop depend on:

| Server location | Control keeps working when the internet is down | Reachable from outside |
|---|---|---|
| In the building | yes | through a VPN or tunnel |
| On the internet | no: the controllers lose the server and switch off after their alive timeout | directly |

For a system that keeps a crop alive, the first row is the right one. Run the server on site and solve remote
access separately.

## Access from outside: a VPN

The simplest safe way to reach an on-site server is a private network between your devices and the server:
[WireGuard](https://www.wireguard.com), or a service built on it such as [Tailscale](https://tailscale.com).
Nothing is exposed to the internet, no ports are opened in the router, and the interface is used exactly as at
home, at the server's VPN address.

Notifications do not need this. They are sent outwards by the server and reach your phone anywhere.

## Access from outside: HTTPS

If the interface must be reachable in a normal browser without a VPN, put a reverse proxy with TLS in front of
it and never expose port 8080 directly. Set a strong `WEB_PASSWORD` first.

With [Caddy](https://caddyserver.com), which obtains certificates by itself, a minimal setup is a file
`compose.override.yaml` next to `compose.yaml`:

```yaml
services:
  app:
    ports: !reset []
    environment:
      FORWARDED_ALLOW_IPS: "*"
  caddy:
    image: caddy:2
    restart: unless-stopped
    ports: ["80:80", "443:443"]
    command: caddy reverse-proxy --from pilze.example.org --to app:8080
    volumes:
      - caddy_data:/data
volumes:
  caddy_data:
```

and `PUBLIC_URL=https://pilze.example.org` in `.env`.

!!! note "Not part of the tested setup"
    This example is given as a starting point. It has not been tested as part of this project, and it needs a
    domain name pointing at the server.

The live display uses a long-lived HTTP connection (server-sent events). Proxies that buffer responses delay it;
the server sends the `X-Accel-Buffering: no` header to prevent that in nginx.

## The broker on the internet

If controllers must reach the broker across the internet, the firmware supports TLS: enter the broker URI as
`mqtts://host:8883`. It validates the server certificate against the public certificate authorities built into
the ESP32, so the broker needs a certificate from one of them, for example Let's Encrypt, and a listener
configured for it in `mosquitto/mosquitto.conf`. Always combine this with `MQTT_USERNAME` and `MQTT_PASSWORD`.

Never expose port 1883 to the internet: it is unencrypted, and whoever can publish to the broker can switch the
outputs.

## What the passwords protect

| Secret | Protects | If missing |
|---|---|---|
| `WEB_PASSWORD` | settings, manual switching, all data | anyone who can reach port 8080 has full control |
| `MQTT_PASSWORD` | the command channel to the controllers | anyone who can reach port 1883 can switch outputs |

Inside a private network without guests, running without them is a choice. Anywhere else it is not.

The web interface of the controllers themselves has no password at all. Keep the controllers in a network that
only trusted devices can join.
