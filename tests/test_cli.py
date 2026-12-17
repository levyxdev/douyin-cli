"""Seam 1: the douyin.py CLI as a subprocess, judged by its JSON output.

Runs offline: no case contacts Douyin. Most finish before a browser starts; those marked `needs_chrome` start a
headless Chrome only to move a Session between a Profile and DOUYIN_CLI_SESSION.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from conftest import SCRIPT, load_douyin

needs_chrome = pytest.mark.skipif(load_douyin().find_chrome() is None, reason="needs Google Chrome or Chromium installed")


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


def test_status_says_a_session_signed_in_on_this_profile_came_from_the_profile(home: Path) -> None:
    write_profile_cookies(home, name="sessionid", expires=datetime.now(UTC) + timedelta(days=30))

    assert run_cli(home, "status")["data"]["session_source"] == "profile"


def test_status_with_no_session_and_no_variable_has_no_session_source(home: Path) -> None:
    out = run_cli(home, "status", env={"DOUYIN_CLI_SESSION": None})

    assert out["data"]["session_source"] is None


def cookie(name: str, value: str, domain: str = ".douyin.com", *, expires: datetime | None = None) -> dict:
    """A cookie as Playwright's storageState writes it."""
    when = (expires or datetime.now(UTC) + timedelta(days=60)).timestamp()
    return {"name": name, "value": value, "domain": domain, "path": "/", "expires": when, "httpOnly": True, "secure": True,
            "sameSite": "None"}


def exported(cookies: list[dict]) -> str:
    """A Session as `session export` writes it: a storageState, gzip, base64, one line."""
    state = json.dumps({"cookies": cookies, "origins": []}).encode()
    return base64.b64encode(gzip.compress(state)).decode()


def unpack(value: str) -> dict:
    return json.loads(gzip.decompress(base64.b64decode(value)))


SECRET = "s3cr3t-session-value-0123456789abcdef"


@needs_chrome
def test_a_session_in_the_environment_signs_in_a_fresh_profile(home: Path) -> None:
    value = exported([cookie("sessionid", SECRET), cookie("sessionid_ss", SECRET), cookie("ttwid", "abc", ".www.douyin.com")])

    out = run_cli(home, "status", env={"DOUYIN_CLI_SESSION": value})

    assert out["data"]["signed_in"] is True
    assert out["data"]["session_source"] == "env"
    # The Profile keeps it: later commands need no variable.
    later = run_cli(home, "status", env={"DOUYIN_CLI_SESSION": None})
    assert later["data"]["signed_in"] is True
    assert later["data"]["session_source"] == "env"


@pytest.mark.parametrize(
    "value",
    [
        exported([cookie("sessionid", SECRET, expires=datetime.now(UTC) - timedelta(days=1))]),
        exported([cookie("ttwid", "abc")]),
        "not a session",
    ],
    ids=["expired", "no-session-cookie", "unreadable"],
)
def test_a_stale_session_in_the_environment_asks_for_a_new_export(home: Path, value: str) -> None:
    out = run_cli(home, "read", "7123456789012345678", env={"DOUYIN_CLI_SESSION": value})

    assert out["error"]["code"] == "NOT_SIGNED_IN"
    assert "DOUYIN_CLI_SESSION" in out["error"]["message"]
    hint = out["error"]["hint"]
    assert "login --qr" in hint and "session export" in hint and "DOUYIN_CLI_SESSION" in hint


@needs_chrome
def test_session_export_writes_the_douyin_cookies_to_a_private_file_and_never_prints_them(home: Path) -> None:
    value = exported([cookie("sessionid", SECRET), cookie("ttwid", "abc", ".www.douyin.com"), cookie("other", "x", ".example.com")])
    run_cli(home, "status", env={"DOUYIN_CLI_SESSION": value})
    out_file = home / "session.txt"

    proc_out = run_cli(home, "session", "export", "--out", str(out_file), env={"DOUYIN_CLI_SESSION": None})

    assert proc_out["ok"] is True, proc_out
    assert proc_out["command"] == "session export"
    text = out_file.read_text()
    assert proc_out["data"] == {"path": str(out_file), "length": len(text.strip())}
    assert SECRET not in json.dumps(proc_out)
    assert out_file.stat().st_mode & 0o777 == 0o600
    assert text.strip().count("\n") == 0
    cookies = {(c["name"], c["value"], c["domain"]) for c in unpack(text)["cookies"]}
    assert ("sessionid", SECRET, ".douyin.com") in cookies
    assert ("ttwid", "abc", ".www.douyin.com") in cookies
    assert not any(domain.endswith("example.com") for _, _, domain in cookies)


@needs_chrome
def test_an_exported_session_signs_in_another_machine(home: Path, tmp_path: Path) -> None:
    run_cli(home, "status", env={"DOUYIN_CLI_SESSION": exported([cookie("sessionid", SECRET)])})
    run_cli(home, "session", "export", "--out", str(home / "session.txt"), env={"DOUYIN_CLI_SESSION": None})
    other = tmp_path / "other"
    other.mkdir()

    out = run_cli(other, "status", env={"DOUYIN_CLI_SESSION": (home / "session.txt").read_text()})

    assert out["data"]["signed_in"] is True and out["data"]["session_source"] == "env"


def test_session_export_without_a_session_asks_for_login(home: Path) -> None:
    out = run_cli(home, "session", "export", "--out", str(home / "session.txt"), env={"DOUYIN_CLI_SESSION": None})

    assert out["error"]["code"] == "NOT_SIGNED_IN"
    assert not (home / "session.txt").exists()


@pytest.mark.parametrize("selection", ["", "bad", "7000000000000000001,", ",7000000000000000001"])
def test_invalid_download_selection_cannot_expand_to_all_posts(home, selection):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "likes", "--download", "--only", selection],
        env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)}, capture_output=True, text=True,
    )
    assert proc.returncode == 2 and "Post ID" in proc.stderr


@pytest.mark.parametrize("options", [
    ["--folder", ""], ["--folder", "旅行"], ["--folders", "--folder", "123"],
    ["--folders", "--full"], ["--folders", "--download"], ["--folders", "--cover"], ["--folders", "-o", "./downloads"],
])
def test_invalid_folder_options_are_rejected_before_login(home, options):
    proc = subprocess.run([sys.executable, str(SCRIPT), "favorites", *options], cwd=home,
                          env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)}, capture_output=True, text=True)
    assert proc.returncode == 2 and "usage:" in proc.stderr
