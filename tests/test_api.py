from __future__ import annotations

import asyncio
import gzip
import sqlite3

import httpx
import pytest

from woodwideweb.api import create_app
from woodwideweb.auth import Sessions

HEADERS = {"X-Requested-With": "woodwideweb"}


class Client:
    def __init__(self, harness, password: str = ""):
        self.app = create_app(harness.engine, harness.admin, Sessions(password, "test-secret"))
        self.cookies = httpx.Cookies()

    def request(self, method: str, path: str, headers: dict | None = None, **kwargs) -> httpx.Response:
        async def run():
            transport = httpx.ASGITransport(app=self.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test", cookies=self.cookies) as client:
                response = await client.request(method, path, headers=HEADERS if headers is None else headers, **kwargs)
                self.cookies.update(response.cookies)
                return response

        return asyncio.run(run())

    def get(self, path: str, **kwargs) -> httpx.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs) -> httpx.Response:
        return self.request("POST", path, **kwargs)


@pytest.fixture
def client(harness):
    harness.add_device(2)
    harness.run(60)
    return Client(harness)


def test_state_lists_the_seeded_rooms_with_live_values(client):
    state = client.get("/api/state").json()
    assert [room["name"] for room in state["rooms"]][:3] == ["Durchwachsraum", "Kulturraum 1", "Kulturraum 2"]
    room = state["rooms"][1]
    assert 80 < room["metrics"]["humidity"]["value"] < 100 and room["phase"]["phase"] == "Fruchtkörperwachstum"
    assert state["system"]["ok"] and state["devices"][0]["online"]
    assert client.get("/api/health").json()["ok"] is True
    assert client.get("/api/rooms/2").json()["settings"]["co2"]["high"] == 1000
    assert client.get("/api/rooms/99").status_code == 404


def test_writes_need_the_request_header(client):
    response = client.post("/api/logbook", json={"text": "hi"}, headers={})
    assert response.status_code == 403
    assert client.post("/api/logbook", json={"text": "hi"}).status_code == 200


def test_password_protects_the_api(harness):
    client = Client(harness, password="geheim")
    assert client.get("/api/session").json() == {
        "required": True,
        "authenticated": False,
        "version": "0.1.0",
        "language": "de",
    }
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/health").status_code in (200, 503)
    assert client.post("/api/login", json={"password": "falsch"}).status_code == 401
    assert client.post("/api/login", json={"password": "geheim"}).status_code == 200
    assert client.get("/api/state").status_code == 200
    assert client.get("/api/session").json()["authenticated"] is True
    client.cookies = httpx.Cookies({"www_session": "1999999999.abcd.deadbeef"})
    assert client.get("/api/state").status_code == 401


def test_repeated_wrong_passwords_lock_the_login(harness):
    client = Client(harness, password="geheim")
    codes = [client.post("/api/login", json={"password": "x"}).status_code for _ in range(6)]
    assert codes == [401, 401, 401, 401, 429, 429]
    assert client.post("/api/login", json={"password": "geheim"}).status_code == 429


def test_settings_are_validated_and_logged_with_the_actor(client, harness):
    settings = client.get("/api/rooms/2").json()["settings"]
    settings["temperature"]["high"] = 5
    bad = client.request("PUT", "/api/rooms/2/settings", json={"settings": settings})
    assert bad.status_code == 422 and "high must be" in bad.text
    settings["temperature"]["high"] = 19
    ok = client.request(
        "PUT",
        "/api/rooms/2/settings",
        json={"settings": settings, "comment": "kühler"},
        headers={**HEADERS, "X-Actor": "J%C3%B6rg"},
    )
    assert ok.status_code == 200 and ok.json()["changes"] == [{"path": "temperature.high", "old": 20.0, "new": 19.0}]
    entry = client.get("/api/logbook?room=2&category=settings").json()[0]
    assert entry["actor"] == "Jörg" and entry["details"]["comment"] == "kühler"
    assert harness.engine.rooms[2].settings.temperature.high == 19


def test_output_mode_and_mapping_endpoints(client, harness):
    light = harness.output(2, "light")
    assert client.post(f"/api/outputs/{light['id']}/mode", json={"mode": "off", "minutes": 15}).status_code == 200
    harness.run(6)
    assert harness.sim_output(2, "Licht").value == 0
    spare = next(o for o in harness.engine.outputs.values() if o.name == "OUT8")
    assert client.post(f"/api/outputs/{spare.id}/mode", json={"mode": "on"}).status_code == 409
    patch = client.request("PATCH", f"/api/outputs/{spare.id}", json={"room_id": 2, "role": "circulation"})
    assert patch.status_code == 200 and spare.managed
    assert client.request("PATCH", f"/api/outputs/{spare.id}", json={"room_id": 999}).status_code == 404
    assert client.request("PATCH", f"/api/outputs/{spare.id}", json={"role": "laser"}).status_code == 422


def test_profiles_can_be_created_applied_and_deleted(client, harness):
    profiles = client.get("/api/profiles").json()
    assert len(profiles) == 2 and profiles[0]["rooms"]
    draft = {"name": "Shiitake", "species": "Lentinula edodes", "phases": [{"name": "Fruchtung", "days": 7}]}
    created = client.post("/api/profiles", json=draft).json()["id"]
    applied = client.post("/api/rooms/3/profile", json={"profile_id": created, "phase_index": 0})
    assert applied.status_code == 200 and applied.json()["phase"]["profile"] == "Shiitake"
    assert client.post("/api/rooms/3/profile", json={"profile_id": created, "phase_index": 4}).status_code == 404
    assert client.request("DELETE", f"/api/profiles/{created}").status_code == 200
    assert harness.engine.rooms[3].profile_id is None


def test_series_export_and_backup(client, harness):
    harness.run(600)
    harness.db.drain()
    now = int(harness.clock.time())
    items = f"room:2:temperature,output:{harness.output(2, 'light')['id']}:value"
    series = client.get(f"/api/series?items={items}&from={now - 600}&to={now}")
    assert series.status_code == 200 and len(series.json()["series"]) == 2
    assert client.get("/api/series?items=room:2:lux").status_code == 422
    assert client.get("/api/series?items=bogus").status_code == 422
    sensor = next(iter(harness.engine.sensors.values()))
    export = client.get(f"/api/export.csv?kind=sensor&ids={sensor.id}&from={now - 600}&to={now}")
    lines = export.text.strip().splitlines()
    assert lines[0] == "time_utc,epoch,id,name,temperature,humidity,co2,pressure" and len(lines) > 30
    assert lines[1].split(",")[3] == sensor.name

    name = client.post("/api/system/backup").json()["name"]
    download = client.get(f"/api/system/backups/{name}")
    assert download.status_code == 200
    restored = harness.cfg.data_dir / "restored.sqlite"
    restored.write_bytes(gzip.decompress(download.content))
    with sqlite3.connect(restored) as conn:
        assert conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] == 7
    assert client.get("/api/system/backups/..%2Fwoodwideweb.sqlite").status_code == 404
    assert client.get("/api/system").json()["storage"]["backups"][0]["name"] == name


def test_notification_settings_hide_the_token(client, harness):
    settings = client.get("/api/system").json()["settings"]
    settings["notify"].update(enabled=True, topic="pilze-geheim", token="tk_secret")
    saved = client.request("PUT", "/api/system/settings", json=settings).json()
    assert saved["notify"]["token"] == "********" and harness.engine.system.notify.token == "tk_secret"
    saved["fresh_s"] = 90
    client.request("PUT", "/api/system/settings", json=saved)
    assert harness.engine.system.notify.token == "tk_secret" and harness.engine.system.fresh_s == 90
    harness.restart()
    assert harness.engine.system.notify.topic == "pilze-geheim"
