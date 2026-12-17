from __future__ import annotations

import importlib.util
import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "douyin-cli" / "scripts" / "douyin.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_douyin():
    spec = importlib.util.spec_from_file_location("douyin", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def no_session_from_this_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    """A machine set up for douyin-cli may hold a real Session in DOUYIN_CLI_SESSION: tests never import it."""
    monkeypatch.delenv("DOUYIN_CLI_SESSION", raising=False)


# path -> (status, content type, body, declared Content-Length or None for the real length)
ROUTES: dict[str, tuple[int, str, bytes, int | None]] = {
    "/clip": (200, "video/mp4", b"video", None),
    "/expired": (200, "text/html", b"expired", None),
    "/gone": (404, "text/plain", b"not found", None),
    "/truncated": (200, "video/mp4", b"only part of a video", 100_000),
    "/photo": (200, "image/webp", b"RIFF....WEBP", None),
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/slow":
            with self.server.lock:
                self.server.active += 1
                self.server.peak = max(self.server.peak, self.server.active)
            time.sleep(0.05)
            with self.server.lock:
                self.server.active -= 1
        status, ctype, body, declared = ROUTES["/clip" if self.path == "/slow" else self.path]
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(declared if declared is not None else len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture(scope="module")
def server() -> Iterator[ThreadingHTTPServer]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.active = server.peak = 0
    server.lock = threading.Lock()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def cdn(server) -> str:
    return f"http://127.0.0.1:{server.server_port}"
