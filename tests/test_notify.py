"""ntfy delivery over real HTTP against a local stand-in server."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from woodwideweb.alerts import Notifier
from woodwideweb.models import Notify


class FakeNtfy:
    def __init__(self, statuses: list[int] | None = None):
        self.requests: list[dict] = []
        self.statuses = statuses or []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                status = outer.statuses.pop(0) if outer.statuses else 200
                outer.requests.append(
                    {
                        "path": self.path,
                        "status": status,
                        "auth": self.headers.get("Authorization"),
                        "type": self.headers.get("Content-Type"),
                        "body": json.loads(body),
                    }
                )
                self.send_response(status)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def ntfy():
    server = FakeNtfy()
    yield server
    server.close()


def deliver(notifier: Notifier, seconds: float = 2.0) -> None:
    async def run():
        task = asyncio.create_task(notifier.run())
        deadline = asyncio.get_running_loop().time() + seconds
        while notifier._queue and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run())


def test_alarm_is_published_as_json_with_priority_tags_and_link(ntfy):
    settings = Notify(enabled=True, server=ntfy.url, topic="pilze-geheim", token="tk_abc")
    notifier = Notifier(lambda: settings, "http://farm.local:8080")
    notifier.notify("critical", "Kulturraum 1: Temperatur zu hoch", "Aktuell 19,4 °C, Alarmgrenze 18,0 °C.", room_id=2)
    notifier.notify("warning", "Befeuchter erreicht die Maximallaufzeit", "…")
    notifier.notify("critical", "Behoben: Kulturraum 1", "wieder in Ordnung", tag="resolved")
    deliver(notifier)
    first, second, third = (r["body"] for r in ntfy.requests)
    assert ntfy.requests[0]["path"] == "/" and ntfy.requests[0]["auth"] == "Bearer tk_abc"
    assert ntfy.requests[0]["type"] == "application/json"
    assert first == {
        "topic": "pilze-geheim",
        "title": "Kulturraum 1: Temperatur zu hoch",
        "message": "Aktuell 19,4 °C, Alarmgrenze 18,0 °C.",
        "priority": 5,
        "tags": ["rotating_light"],
        "click": "http://farm.local:8080/#/room/2",
    }
    assert (second["priority"], second["tags"], second["click"]) == (3, ["warning"], "http://farm.local:8080")
    assert (third["tags"], third["priority"]) == (["white_check_mark"], 3), "an all-clear is not urgent"
    assert notifier.sent == 3 and notifier.last_error is None


def test_nothing_is_sent_when_disabled_or_below_the_threshold(ntfy):
    settings = Notify(enabled=False, server=ntfy.url, topic="t")
    notifier = Notifier(lambda: settings)
    notifier.notify("critical", "a", "b")
    settings = Notify(enabled=True, server=ntfy.url, topic="t", min_severity="critical")
    notifier = Notifier(lambda: settings)
    notifier.notify("warning", "a", "b")
    notifier.notify("info", "a", "b")
    deliver(notifier, 0.3)
    assert ntfy.requests == []


def test_failed_delivery_is_retried_and_rejected_messages_are_dropped(ntfy, monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr("woodwideweb.alerts.asyncio.sleep", lambda seconds: real_sleep(0.01))
    ntfy.statuses = [503, 200, 403, 200]
    settings = Notify(enabled=True, server=ntfy.url, topic="t")
    notifier = Notifier(lambda: settings)
    for title in ("first", "second", "third"):
        notifier.notify("critical", title, "m")
    deliver(notifier, 3.0)
    assert [(r["body"]["title"], r["status"]) for r in ntfy.requests] == [
        ("first", 503),
        ("first", 200),
        ("second", 403),
        ("third", 200),
    ]
    assert notifier.sent == 2 and not notifier._queue


def test_test_message_reports_the_reason_for_a_failure(ntfy):
    settings = Notify(enabled=True, server=ntfy.url, topic="t")
    notifier = Notifier(lambda: settings)
    assert asyncio.run(notifier.test("de")) is None
    assert ntfy.requests[-1]["body"]["title"] == "Testnachricht"
    ntfy.statuses = [401]
    assert "401" in asyncio.run(notifier.test("de"))
    assert asyncio.run(Notifier(lambda: Notify(enabled=True, topic="")).test("de")) == "no topic configured"
