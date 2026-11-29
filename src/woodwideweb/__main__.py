from __future__ import annotations

import asyncio
import logging
import os
import signal
import threading
import time

import uvicorn

from . import __version__
from .admin import Admin
from .api import create_app
from .auth import Sessions, load_secret
from .config import Config
from .db import Database
from .engine import Engine
from .mqtt import MqttTransport

log = logging.getLogger("woodwideweb")
STALL_LIMIT_S = 90.0


def _watchdog(engine: Engine) -> None:
    """Last line of defence: a stalled control loop ends the process so the supervisor restarts it."""
    while True:
        time.sleep(10)
        last = engine.tick_mono if engine.tick_mono is not None else engine.started_mono
        stalled = time.monotonic() - last
        if stalled > STALL_LIMIT_S:
            log.critical("control loop stalled for %.0f s, exiting", stalled)
            logging.shutdown()
            os._exit(70)


def _drop_privileges(cfg: Config) -> None:
    """In the container the process starts as root only to take ownership of the mounted directories."""
    user = os.environ.get("WWW_RUN_AS")
    if not user or not hasattr(os, "geteuid") or os.geteuid() != 0:
        return
    import pwd

    entry = pwd.getpwnam(user)
    for directory in (cfg.data_dir, cfg.backup_dir):
        directory.mkdir(parents=True, exist_ok=True)
        for path in (directory, *directory.iterdir()):
            try:
                os.chown(path, entry.pw_uid, entry.pw_gid)
            except OSError:
                pass
    os.setgroups([])
    os.setgid(entry.pw_gid)
    os.setuid(entry.pw_uid)


async def serve(cfg: Config) -> None:
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(cfg.db_path)
    db.open(cfg.backup_dir)
    transport = MqttTransport(cfg, cfg.mqtt_client_id)
    engine = Engine(cfg, db, transport)
    engine.load()
    transport.on_message, transport.on_connection = engine.on_message, engine.on_connection
    sessions = Sessions(cfg.web_password, db.call(load_secret))
    app = create_app(engine, Admin(engine), sessions)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=cfg.http_host,
            port=cfg.http_port,
            log_level="warning",
            access_log=False,
            timeout_graceful_shutdown=3,
        )
    )
    if not cfg.web_password:
        log.warning("WWW_PASSWORD is not set: the web interface is open to everyone who can reach it")
    if not (cfg.mqtt_username and cfg.mqtt_password):
        log.warning("WWW_MQTT_PASSWORD is not set: the broker accepts anyone who can reach it")
    log.info(
        "Wood Wide Web %s: web on %s:%s, broker %s:%s, data in %s",
        __version__,
        cfg.http_host,
        cfg.http_port,
        cfg.mqtt_host,
        cfg.mqtt_port,
        cfg.data_dir.resolve(),
    )

    transport.start(asyncio.get_running_loop())
    runner = asyncio.create_task(engine.run())

    def engine_stopped(task: asyncio.Task) -> None:
        if not task.cancelled():
            log.critical("engine stopped unexpectedly: %r", task.exception())
            server.should_exit = True

    runner.add_done_callback(engine_stopped)
    threading.Thread(target=_watchdog, args=(engine,), daemon=True, name="watchdog").start()

    def request_stop(signum, frame) -> None:
        server.should_exit = True

    # uvicorn re-raises the signal that stopped it once it has shut down. With the default handler
    # that would end the process right there, before the outputs are switched off below.
    for name in ("SIGINT", "SIGTERM"):
        signal.signal(getattr(signal, name), request_stop)
    try:
        await server.serve()
    finally:
        log.info("stopping")
        runner.remove_done_callback(engine_stopped)
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
        for step in (engine.shutdown, transport.stop, db.close):
            try:
                result = step()
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                log.exception("shutdown step %s failed", step.__name__)
        log.info("stopped")


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("WWW_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )
    cfg = Config.from_env()
    _drop_privileges(cfg)
    asyncio.run(serve(cfg))


if __name__ == "__main__":
    main()
