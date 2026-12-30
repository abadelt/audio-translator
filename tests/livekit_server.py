"""A real LiveKit server for tests (the binary from scripts/fetch-livekit-server.sh).

Tests that need it use the ``livekit`` fixture; without the binary they are skipped with a
hint (the factory's install step fetches it).
"""

from __future__ import annotations

import os
import random
import shutil
import signal
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from helpers import REPO

VERSION = "1.14.1"
TEST_KEY = "testkey"
TEST_SECRET = "test-secret-that-is-long-enough-for-hs256-0123456789"


def find_binary() -> Path | None:
    env = os.environ.get("LIVEKIT_SERVER_BIN")
    candidates = [Path(env)] if env else []
    candidates.append(REPO / ".cache" / "livekit-server" / VERSION / "livekit-server")
    which = shutil.which("livekit-server")
    if which:
        candidates.append(Path(which))
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


class LiveKitServer:
    """One server on free ports; can be killed (outage) and started again on the same ports."""

    def __init__(self, binary: Path, log_dir: Path, *, dev_keys: bool = True) -> None:
        self.binary = binary
        self.log_dir = log_dir
        self.port = free_port()
        self.tcp_port = free_port()
        self.udp_start = random.randrange(40000, 59000, 50)
        self.key, self.secret = ("devkey", "secret") if dev_keys else (TEST_KEY, TEST_SECRET)
        self._dev_keys = dev_keys
        self.proc: subprocess.Popen[bytes] | None = None
        self.starts = 0

    @property
    def url(self) -> str:
        return f"ws://localhost:{self.port}"

    def env(self) -> dict[str, str]:
        return {
            "LIVEKIT_URL": self.url,
            "LIVEKIT_API_KEY": self.key,
            "LIVEKIT_API_SECRET": self.secret,
        }

    def start(self) -> None:
        """Start and wait until it answers. The first start picks new ports if the server
        does not come up (e.g. a port was taken meanwhile); restarts keep the ports."""
        attempts = 3 if self.starts == 0 else 1
        for attempt in range(attempts):
            if attempt:
                self.port, self.tcp_port = free_port(), free_port()
                self.udp_start = random.randrange(40000, 59000, 50)
            if self._start_once():
                return
            self.kill()
        log = self.log_dir / f"livekit-{self.port}-{self.starts}.log"
        tail = log.read_text(errors="replace")[-2000:] if log.exists() else ""
        raise RuntimeError(f"LiveKit server did not start:\n{tail}")

    def _start_once(self) -> bool:
        args = [
            str(self.binary),
            "--dev",
            "--bind",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--rtc.tcp_port",
            str(self.tcp_port),
            "--rtc.port_range_start",
            str(self.udp_start),
            "--rtc.port_range_end",
            str(self.udp_start + 40),
        ]
        if not self._dev_keys:
            args += ["--keys", f"{self.key}: {self.secret}"]
        self.starts += 1
        log = (self.log_dir / f"livekit-{self.port}-{self.starts}.log").open("wb")
        self.proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                return False
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=1):
                    return True
            except OSError:
                time.sleep(0.1)
        return False

    def kill(self) -> None:
        """Crash (SIGKILL): no graceful drain, like a failing server."""
        if self.proc is not None and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGKILL)
            self.proc.wait(10)
        self.proc = None

    def stop(self) -> None:
        self.kill()
