from __future__ import annotations

import asyncio
import csv
import io
import json
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, backup, history
from .admin import Admin, NotFound, Rejected
from .auth import COOKIE, LIFETIME_S, Sessions
from .engine import Engine
from .models import (
    OUTPUT_ROLES,
    ROOM_KINDS,
    SENSOR_ROLES,
    ApplyProfile,
    DevicePatch,
    Login,
    Note,
    OutputMode,
    OutputPatch,
    ProfileIn,
    RoomCreate,
    RoomPatch,
    RoomSettings,
    SensorPatch,
    SettingsUpdate,
    Snooze,
    SystemSettings,
)

STATIC = Path(__file__).parent / "static"
OPEN_PATHS = {"/api/health", "/api/session", "/api/login", "/api/logout"}
CSRF_HEADER = "woodwideweb"
MAX_EXPORT_ROWS = 1_000_000
SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
    (
        b"content-security-policy",
        b"default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
    ),
]


class Guard:
    """Session check, CSRF header check and response headers as plain ASGI middleware."""

    def __init__(self, app, sessions: Sessions):
        self.app = app
        self.sessions = sessions

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = scope["path"], scope["method"]
        headers = {key.decode("latin-1"): value.decode("latin-1") for key, value in scope["headers"]}
        is_api = path.startswith("/api/")
        if is_api:
            if method not in ("GET", "HEAD") and headers.get("x-requested-with") != CSRF_HEADER:
                return await JSONResponse({"detail": "missing request header"}, 403)(scope, receive, send)
            if path not in OPEN_PATHS:
                cookie = SimpleCookie(headers.get("cookie", "")).get(COOKIE)
                if not self.sessions.valid(cookie.value if cookie else None):
                    return await JSONResponse({"detail": "login required"}, 401)(scope, receive, send)
        cache = b"no-store" if is_api else b"no-cache"

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *SECURITY_HEADERS, (b"cache-control", cache)]
            await send(message)

        await self.app(scope, receive, send_with_headers)


def actor_of(request: Request) -> str | None:
    name = unquote(request.headers.get("x-actor", "")).strip()[:40]
    return name or None


def _items(raw: str) -> list[tuple[str, int, str]]:
    items = []
    for part in raw.split(","):
        pieces = part.strip().split(":")
        if len(pieces) != 3 or pieces[0] not in history.KINDS or not pieces[1].isdigit():
            raise HTTPException(422, f"invalid series item: {part}")
        if pieces[2] not in history.KINDS[pieces[0]][3]:
            raise HTTPException(422, f"invalid metric: {part}")
        items.append((pieces[0], int(pieces[1]), pieces[2]))
    if not items or len(items) > 40:
        raise HTTPException(422, "between 1 and 40 series items are required")
    return items


def create_app(engine: Engine, admin: Admin, sessions: Sessions) -> FastAPI:
    app = FastAPI(
        title="Wood Wide Web", version=__version__, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json"
    )
    api = APIRouter(prefix="/api")
    cache = {"tick": -1, "json": "{}"}

    def snapshot_json() -> str:
        if cache["tick"] != engine.ticks:
            cache["tick"], cache["json"] = engine.ticks, json.dumps(engine.snapshot, separators=(",", ":"))
        return cache["json"]

    @app.exception_handler(NotFound)
    async def _not_found(request: Request, error: NotFound):
        return JSONResponse({"detail": f"not found: {error}"}, 404)

    @app.exception_handler(Rejected)
    async def _rejected(request: Request, error: Rejected):
        return JSONResponse({"detail": str(error)}, 409)

    # ---- session ----------------------------------------------------------------------------

    @api.get("/health")
    async def health(response: Response):
        status = engine.health()
        if not status["ok"]:
            response.status_code = 503
        return {"ok": status["ok"], "tick_age_s": status["tick_age_s"], "mqtt": status["mqtt"]}

    @api.get("/session")
    async def session(request: Request):
        return {
            "required": sessions.required,
            "authenticated": sessions.valid(request.cookies.get(COOKIE)),
            "version": __version__,
            "language": engine.lang,
        }

    @api.post("/login")
    async def login(data: Login, request: Request, response: Response):
        if not sessions.required:
            return {"ok": True}
        if not sessions.check(data.password):
            wait = sessions.locked_for()
            raise HTTPException(429 if wait else 401, f"locked for {wait:.0f} s" if wait else "wrong password")
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        response.set_cookie(COOKIE, sessions.issue(), max_age=LIFETIME_S, httponly=True, samesite="lax", secure=secure)
        return {"ok": True}

    @api.post("/logout")
    async def logout(response: Response):
        response.delete_cookie(COOKIE)
        return {"ok": True}

    # ---- live state -------------------------------------------------------------------------

    @api.get("/state")
    async def state():
        return Response(snapshot_json(), media_type="application/json")

    @api.get("/events")
    async def events():
        async def stream():
            last, idle = -1, 0
            yield "retry: 3000\n\n"
            while True:
                if engine.ticks != last:
                    last, idle = engine.ticks, 0
                    yield f"data: {snapshot_json()}\n\n"
                else:
                    idle += 1
                    if idle >= 60:
                        idle = 0
                        yield ": keepalive\n\n"
                await asyncio.sleep(0.25)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @api.get("/meta")
    async def meta():
        return {
            "version": __version__,
            "output_roles": OUTPUT_ROLES,
            "sensor_roles": SENSOR_ROLES,
            "room_kinds": ROOM_KINDS,
            "default_settings": RoomSettings().model_dump(),
        }

    # ---- rooms ------------------------------------------------------------------------------

    @api.post("/rooms")
    async def create_room(data: RoomCreate, request: Request):
        return {"id": await admin.create_room(data, actor_of(request))}

    @api.get("/rooms/{room_id}")
    async def room(room_id: int):
        return admin.room_detail(room_id)

    @api.patch("/rooms/{room_id}")
    async def patch_room(room_id: int, data: RoomPatch, request: Request):
        await admin.update_room(room_id, data, actor_of(request))
        return admin.room_detail(room_id)

    @api.delete("/rooms/{room_id}")
    async def delete_room(room_id: int, request: Request):
        await admin.delete_room(room_id, actor_of(request))
        return {"ok": True}

    @api.put("/rooms/{room_id}/settings")
    async def put_settings(room_id: int, data: SettingsUpdate, request: Request):
        changes = await admin.set_settings(room_id, data.settings, data.comment, actor_of(request))
        return {"changes": changes, **admin.room_detail(room_id)}

    @api.post("/rooms/{room_id}/profile")
    async def apply_profile(room_id: int, data: ApplyProfile, request: Request):
        await admin.apply_profile(room_id, data, actor_of(request))
        return admin.room_detail(room_id)

    @api.post("/rooms/{room_id}/snooze")
    async def snooze(room_id: int, data: Snooze, request: Request):
        await admin.snooze(room_id, data.minutes, actor_of(request))
        return {"ok": True}

    # ---- profiles ---------------------------------------------------------------------------

    @api.get("/profiles")
    async def profiles():
        return admin.profiles()

    @api.post("/profiles")
    async def create_profile(data: ProfileIn, request: Request):
        return {"id": await admin.save_profile(None, data, actor_of(request))}

    @api.put("/profiles/{profile_id}")
    async def update_profile(profile_id: int, data: ProfileIn, request: Request):
        return {"id": await admin.save_profile(profile_id, data, actor_of(request))}

    @api.delete("/profiles/{profile_id}")
    async def delete_profile(profile_id: int, request: Request):
        await admin.delete_profile(profile_id, actor_of(request))
        return {"ok": True}

    # ---- devices ----------------------------------------------------------------------------

    @api.patch("/devices/{device_id}")
    async def patch_device(device_id: int, data: DevicePatch):
        await admin.patch_device(device_id, data)
        return {"ok": True}

    @api.delete("/devices/{device_id}")
    async def delete_device(device_id: int, request: Request):
        await admin.delete_device(device_id, actor_of(request))
        return {"ok": True}

    @api.post("/devices/{device_id}/assign/{room_id}")
    async def assign_device(device_id: int, room_id: int, request: Request):
        await admin.auto_assign(device_id, room_id, actor_of(request))
        return {"ok": True}

    @api.post("/devices/{device_id}/watchdog-test")
    async def watchdog_test(device_id: int):
        admin.watchdog_test(device_id)
        return {"ok": True}

    @api.patch("/sensors/{sensor_id}")
    async def patch_sensor(sensor_id: int, data: SensorPatch, request: Request):
        await admin.patch_sensor(sensor_id, data, actor_of(request))
        return {"ok": True}

    @api.patch("/outputs/{output_id}")
    async def patch_output(output_id: int, data: OutputPatch, request: Request):
        await admin.patch_output(output_id, data, actor_of(request))
        return {"ok": True}

    @api.post("/outputs/{output_id}/mode")
    async def output_mode(output_id: int, data: OutputMode, request: Request):
        await admin.set_output_mode(output_id, data, actor_of(request))
        return {"ok": True}

    # ---- history ----------------------------------------------------------------------------

    @api.get("/series")
    async def series(
        items: str,
        start: int | None = Query(None, alias="from"),
        end: int | None = Query(None, alias="to"),
        points: int = Query(600, ge=10, le=history.MAX_POINTS),
    ):
        end = int(time.time()) if end is None else end
        start = end - 86400 if start is None else start
        if start >= end:
            raise HTTPException(422, "from must be before to")
        return await admin.series(_items(items), start, end, points)

    @api.get("/export.csv")
    async def export(
        kind: str,
        ids: str,
        start: int = Query(alias="from"),
        end: int = Query(alias="to"),
        source: str = "raw",
    ):
        if kind not in history.KINDS or source not in ("raw", "rollup"):
            raise HTTPException(422, "invalid kind or source")
        id_list = [int(part) for part in ids.split(",") if part.strip().isdigit()][:40]

        def read(conn):
            buffer = io.StringIO()
            writer = csv.writer(buffer, lineterminator="\n")
            for count, row in enumerate(history.export_rows(conn, kind, id_list, start, end, source)):
                if count > MAX_EXPORT_ROWS:
                    raise Rejected("too many rows, narrow the time range or use the 5 minute source")
                writer.writerow(row)
            return buffer.getvalue()

        text = await admin.db.query(read)
        name = f"woodwideweb-{kind}-{source}-{time.strftime('%Y%m%d-%H%M%S')}.csv"
        return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    # ---- logbook and alerts -----------------------------------------------------------------

    @api.get("/logbook")
    async def logbook(
        room: int | None = None,
        category: str | None = None,
        q: str | None = Query(None, max_length=100),
        before: int | None = None,
        after: int | None = None,
        limit: int = Query(100, ge=1, le=500),
    ):
        return await admin.logbook(room, category, q, before, after, limit)

    @api.post("/logbook")
    async def add_note(data: Note, request: Request):
        return {"id": await admin.add_note(data.room_id, data.text, actor_of(request))}

    @api.get("/alerts")
    async def alerts(limit: int = Query(100, ge=1, le=500)):
        return await admin.alert_history(limit)

    @api.post("/alerts/{alert_id}/ack")
    async def ack_alert(alert_id: int, request: Request):
        await admin.ack_alert(alert_id, actor_of(request))
        return {"ok": True}

    # ---- system -----------------------------------------------------------------------------

    @api.get("/system")
    async def system():
        cfg = engine.cfg
        return {
            "health": engine.health(),
            "settings": admin.system_settings(),
            "storage": await admin.storage_info(),
            "config": {
                "mqtt_host": cfg.mqtt_host,
                "mqtt_port": cfg.mqtt_port,
                "mqtt_auth": bool(cfg.mqtt_username and cfg.mqtt_password),
                "web_auth": sessions.required,
                "control_interval_s": cfg.control_interval_s,
                "alive_interval_s": cfg.alive_interval_s,
                "refresh_interval_s": cfg.refresh_interval_s,
                "sample_interval_s": cfg.sample_interval_s,
                "shutdown_outputs": cfg.shutdown_outputs,
                "auto_assign_prefix": cfg.auto_assign_prefix,
                "heartbeat": bool(cfg.heartbeat_url),
                "backup_hour": cfg.backup_hour,
                "backup_keep": cfg.backup_keep,
                "public_url": cfg.public_url,
            },
        }

    @api.put("/system/settings")
    async def put_system(data: SystemSettings, request: Request):
        await admin.set_system(data, actor_of(request))
        return admin.system_settings()

    @api.post("/system/notify-test")
    async def notify_test():
        error = await admin.test_notify()
        return {"ok": error is None, "error": error}

    @api.post("/system/backup")
    async def make_backup():
        try:
            return {"name": await engine.make_backup()}
        except Exception as error:
            raise HTTPException(500, f"backup failed: {error}") from error

    @api.get("/system/backups/{name}")
    async def download_backup(name: str):
        path = engine.cfg.backup_dir / name
        if not backup.PATTERN.match(name) or not path.is_file():
            raise HTTPException(404, "no such backup")
        return FileResponse(path, filename=name, media_type="application/gzip")

    app.include_router(api)
    if STATIC.is_dir():
        app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    app.add_middleware(Guard, sessions=sessions)
    return app
