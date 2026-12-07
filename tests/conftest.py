from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "douyin-cli" / "scripts" / "douyin.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_douyin():
    spec = importlib.util.spec_from_file_location("douyin", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))
