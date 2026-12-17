"""Seam 1: the douyin.py CLI as a subprocess, judged by its JSON output.

Runs offline: every case here finishes before a browser starts.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from conftest import SCRIPT


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    return h


def run_cli(home: Path, *args: str, env: dict[str, str | None] | None = None) -> dict:
    """Run the CLI with HOME at `home`; `env` overrides variables, None removes one."""
    env = {k: v for k, v in {**os.environ, "HOME": str(home), "USERPROFILE": str(home), **(env or {})}.items() if v is not None}
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args], env=env, cwd=home, capture_output=True, text=True, timeout=120
    )
    assert proc.stdout, f"no JSON on stdout; stderr:\n{proc.stderr}"
    return json.loads(proc.stdout)


def chrome_time(dt: datetime) -> int:
    return int((dt.timestamp() + 11_644_473_600) * 1_000_000)


def write_profile_cookies(home: Path, *, name: str, expires: datetime) -> None:
    db = home / ".config" / "douyin-cli" / "browser-profile" / "Default" / "Cookies"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, encrypted_value BLOB, expires_utc INTEGER, has_expires INTEGER)")
    con.execute("INSERT INTO cookies VALUES ('.douyin.com', ?, x'00', ?, 1)", (name, chrome_time(expires)))
    con.commit()
    con.close()


def test_status_on_a_fresh_machine_reports_no_session(home: Path) -> None:
    out = run_cli(home, "status")

    assert out["ok"] is True
    assert out["data"]["profile_exists"] is False
    assert out["data"]["signed_in"] is False


def test_status_sees_a_live_session_in_the_profile(home: Path) -> None:
    write_profile_cookies(home, name="sessionid", expires=datetime.now(UTC) + timedelta(days=30))

    out = run_cli(home, "status")

    assert out["data"]["signed_in"] is True
    assert out["data"]["expires"]


def test_an_expired_session_does_not_count(home: Path) -> None:
    write_profile_cookies(home, name="sessionid", expires=datetime.now(UTC) - timedelta(days=1))

    assert run_cli(home, "status")["data"]["signed_in"] is False


def test_reading_without_a_session_asks_for_login(home: Path) -> None:
    out = run_cli(home, "read", "7123456789012345678")

    assert out["ok"] is False
    assert out["error"]["code"] == "NOT_SIGNED_IN"
    assert "login" in out["error"]["hint"]


def test_text_without_a_douyin_link_is_rejected_before_anything_runs(home: Path) -> None:
    out = run_cli(home, "comments", "see https://example.com/video/1")

    assert out["error"]["code"] == "INVALID_URL"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Xvfb stands in for a screen only on Linux")
def test_a_headed_read_with_no_screen_and_no_xvfb_says_how_to_install_it(home: Path, tmp_path: Path) -> None:
    write_profile_cookies(home, name="sessionid", expires=datetime.now(UTC) + timedelta(days=30))
    bare_path = tmp_path / "bin"  # a PATH with no Xvfb on it
    bare_path.mkdir()

    out = run_cli(home, "--headed", "read", "7123456789012345678", env={"DISPLAY": None, "PATH": str(bare_path)})

    assert out["ok"] is False
    assert out["error"]["code"] == "XVFB_MISSING"
    assert "apt-get install -y xvfb" in out["error"]["hint"]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="only Linux runs with no screen")
def test_login_with_no_screen_points_to_scanning_qr_codes(home: Path) -> None:
    out = run_cli(home, "login", env={"DISPLAY": None})

    assert out["ok"] is False
    assert out["error"]["code"] == "NO_DISPLAY"
    assert "login --qr" in out["error"]["hint"]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Xvfb stands in for a screen only on Linux")
def test_login_by_qr_code_with_no_screen_and_no_xvfb_says_how_to_install_it(home: Path, tmp_path: Path) -> None:
    bare_path = tmp_path / "bin"
    bare_path.mkdir()

    out = run_cli(home, "login", "--qr", env={"DISPLAY": None, "PATH": str(bare_path)})

    assert out["ok"] is False
    assert out["error"]["code"] == "XVFB_MISSING"


@pytest.mark.parametrize("command", ["likes", "favorites", "recommendations", "posts"])
def test_account_lists_require_a_session(home: Path, command: str) -> None:
    out = run_cli(home, command, "--page", "2-3", "--full")

    assert out["command"] == command
    assert out["error"]["code"] == "NOT_SIGNED_IN"


@pytest.mark.parametrize(
    "args",
    [
        ["likes", "--page", "0"],
        ["posts", "--page", "3-2"],
        ["favorites", "--page", "-2"],
        ["likes", "--limit", "5"],
        ["recommendations", "--since", "2026-12-01"],
        ["posts", "--since", "2026-02-29"],
        ["posts", "--since", "20261201"],
        ["comments", "7000000000000000001", "--page", "2", "--limit", "10"],
    ],
)
def test_invalid_page_and_count_options_are_rejected(home: Path, args: list[str]) -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=home,
        env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 2
    assert "usage:" in proc.stderr
