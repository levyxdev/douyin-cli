"""Seam 1: the douyin.py CLI as a subprocess, judged by its JSON output.

Runs offline: every case here fails or finishes before any request to Douyin.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "douyin-cli" / "scripts" / "douyin.py"
PLACEHOLDER_CONFIG = 'douyin:\n  cookie: PASTE_YOUR_DOUYIN_COOKIE_HERE\n  languages: en_US\n'


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    return h


def run_cli(home: Path, *args: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "DOUYIN_COOKIE"}
    env["HOME"] = str(home)
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env,
        cwd=home,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.stdout, f"no JSON on stdout; stderr:\n{proc.stderr}"
    return json.loads(proc.stdout)


def write_default_config(home: Path, text: str) -> Path:
    cfg = home / ".config" / "douyin-cli" / "conf.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(text, encoding="utf-8")
    return cfg


def test_doctor_does_not_count_the_template_placeholder_as_a_cookie(home: Path) -> None:
    write_default_config(home, PLACEHOLDER_CONFIG)

    out = run_cli(home, "doctor")

    assert out["ok"] is True
    assert out["data"]["cookie_configured"] is False


def test_reading_with_only_the_placeholder_reports_missing_cookie(home: Path) -> None:
    write_default_config(home, PLACEHOLDER_CONFIG)

    out = run_cli(home, "info", "7123456789012345678")

    assert out["ok"] is False
    assert out["error"]["code"] == "MISSING_COOKIE"


def test_cookie_init_template_keeps_an_existing_config(home: Path) -> None:
    existing = 'douyin:\n  cookie: "sessionid=real"\n'
    cfg = write_default_config(home, existing)

    out = run_cli(home, "cookie-init")

    assert out["ok"] is False
    assert out["error"]["code"] == "CONFIG_EXISTS"
    assert cfg.read_text(encoding="utf-8") == existing
