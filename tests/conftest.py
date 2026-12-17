from __future__ import annotations

import importlib.util
import json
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
