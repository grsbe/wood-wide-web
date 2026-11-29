"""The real process, started and stopped the way Docker does it."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def wait_for(url: str, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=1).close()
            return
        except urllib.error.HTTPError:
            return
        except OSError:
            time.sleep(0.2)
    raise AssertionError(f"{url} did not come up")


@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX signals")
def test_sigterm_runs_the_whole_shutdown_sequence(tmp_path):
    port = free_port()
    env = {
        **os.environ,
        "WWW_DATA_DIR": str(tmp_path),
        "WWW_HTTP_HOST": "127.0.0.1",
        "WWW_HTTP_PORT": str(port),
        "WWW_MQTT_PORT": str(free_port()),
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "woodwideweb"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    try:
        wait_for(f"http://127.0.0.1:{port}/api/health", 30)
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=30)
    finally:
        process.kill()
    assert "woodwideweb: stopped" in output, output
    assert process.returncode == 0, output
    wal = tmp_path / "woodwideweb.sqlite-wal"
    assert not wal.exists() or wal.stat().st_size == 0, "the database must be checkpointed on a clean stop"
