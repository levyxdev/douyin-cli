"""Independent CLI invocations against an offline, dedicated Profile."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_cli import write_profile_cookies

from conftest import SCRIPT


@pytest.fixture
def cli(tmp_path):
    write_profile_cookies(tmp_path, name="sessionid", expires=datetime.now(UTC) + timedelta(days=1))
    env = dict(
        os.environ, DISPLAY=":42", HOME=str(tmp_path), USERPROFILE=str(tmp_path), PYTHONPATH=str(Path(__file__).parent / "browser_double")
    )

    def run(*args, cwd=tmp_path, extra=None):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=cwd, env={**env, **(extra or {})}, capture_output=True, text=True, timeout=10
        )
        assert proc.stdout, proc.stderr
        data = json.loads(proc.stdout)
        assert proc.returncode == int(not data["ok"])
        return data

    run.env = env
    yield run
    run("close")


def test_same_browser_across_commands_and_directories(cli, tmp_path):
    assert cli("likes")["ok"]
    other = tmp_path / "other"
    other.mkdir()
    out = cli("likes", "--page", "2", "--download", "--no-media", "--desc", cwd=other)
    assert out["ok"], out
    assert (other / "downloads/7000000000000000002_desc.txt").read_text() == "2"
    assert (tmp_path / "events").read_text().count("like") == 1
    for command in ("recommendations", "favorites", "posts"):
        assert cli(command)["ok"]
    assert cli("posts", "--refresh")["ok"]
    assert cli("close")["ok"]
    lines = (tmp_path / "events").read_text().splitlines()
    assert sum(line.startswith("launch ") for line in lines) == 1
    assert lines.count("close") == 1 and lines.count("post") == 2
    assert {"like", "recommend", "favorite_collection"} <= set(lines)


def wait_for(predicate):
    import time

    deadline = time.monotonic() + 4
    while not predicate():
        assert time.monotonic() < deadline
        time.sleep(0.05)


@pytest.mark.parametrize("headed", [False, True])
def test_verification_returns_without_replaying_and_releases_browser(cli, tmp_path, headed):
    events = tmp_path / "events"
    (tmp_path / "challenge").touch()
    out = cli(*(["--headed"] if headed else []), "likes")
    assert out["error"]["code"] == "VERIFICATION_REQUIRED"
    if headed:
        assert "15 minutes" in out["error"]["hint"]
        (tmp_path / "clock").write_text("850")
        assert "close" not in events.read_text()
        (tmp_path / "clock").write_text("901")
    else:
        assert "login" in out["error"]["hint"]
    wait_for(lambda: "close" in events.read_text())
    assert events.read_text().count("like") == 1


def test_verification_pauses_reads_until_the_user_completes_login(cli, tmp_path):
    events = tmp_path / "events"
    (tmp_path / "challenge").touch()
    assert cli("likes")["error"]["code"] == "VERIFICATION_REQUIRED"
    (tmp_path / "challenge").unlink()
    paused = cli("status")["data"]["reads_paused_until"]
    out = cli("favorites")
    assert out["error"]["code"] == "VERIFICATION_REQUIRED"
    assert paused in out["error"]["message"]
    assert cli("status")["data"]["reads_paused_until"] == paused  # a refused read does not extend the pause
    assert cli("login", "--qr")["ok"]  # QR Login cannot resolve a read challenge
    assert cli("favorites")["error"]["code"] == "VERIFICATION_REQUIRED"
    assert "favorite_collection" not in events.read_text()

    usage = tmp_path / ".config/douyin-cli/usage.json"
    state = json.loads(usage.read_text())
    usage.write_text(json.dumps({**state, "challenged_at": state["challenged_at"] - 1801}))
    assert cli("status")["data"]["reads_paused_until"] is None
    assert cli("favorites")["ok"]


@pytest.mark.parametrize("following", [["--headed", "likes"], ["likes"]])
def test_open_challenge_window_survives_until_solved_then_reads_resume(cli, tmp_path, following):
    events = tmp_path / "events"
    (tmp_path / "challenge").touch()
    assert cli("--headed", "likes")["error"]["code"] == "VERIFICATION_REQUIRED"
    assert cli(*following)["error"]["code"] == "VERIFICATION_REQUIRED"
    assert "close" not in events.read_text()
    (tmp_path / "challenge").unlink()
    assert cli(*following)["ok"]
    assert cli("status")["data"]["reads_paused_until"] is None


def test_closing_the_challenge_window_resumes_reads(cli, tmp_path):
    (tmp_path / "challenge").touch()
    assert cli("--headed", "likes")["error"]["code"] == "VERIFICATION_REQUIRED"
    (tmp_path / "challenge").unlink()
    (tmp_path / "manual").touch()
    wait_for(lambda: "close" in (tmp_path / "events").read_text())
    assert cli("likes")["ok"]


def test_completing_window_login_resumes_reads(cli, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    events = tmp_path / "events"
    (tmp_path / "challenge").touch()
    assert cli("likes")["error"]["code"] == "VERIFICATION_REQUIRED"
    (tmp_path / "challenge").unlink()
    with ThreadPoolExecutor() as pool:
        login = pool.submit(cli, "login", "--timeout", "8")
        wait_for(lambda: "login" in events.read_text())
        (tmp_path / "manual").touch()  # the user closes the window
        assert login.result()["ok"]
    assert cli("likes")["ok"]


def test_owner_crash_does_not_replay(cli, tmp_path):
    crash = tmp_path / "crash"
    crash.touch()
    assert cli("likes")["error"]["code"] == "FETCH_FAILED"
    crash.unlink()
    assert cli("favorites")["ok"]
    assert (tmp_path / "events").read_text().count("like") == 1


def test_fresh_context_on_session_proxy_visibility_and_manual_exit(cli, tmp_path):
    assert cli("likes")["ok"]
    (tmp_path / "changed").touch()
    assert cli("likes")["ok"]
    assert cli("--proxy", "http://localhost:1234", "likes")["ok"]
    assert cli("--headed", "likes")["ok"]
    (tmp_path / "manual").touch()
    assert cli("--headed", "likes")["ok"]
    assert cli("status")["data"]["signed_in"]
    assert cli("session", "export", "--out", "session.txt")["ok"]
    assert (tmp_path / "session.txt").is_file()
    events = (tmp_path / "events").read_text()
    assert events.count("close") == events.count("launch") == 6
    assert events.count("like") == 5


def test_exclusive_until_command_completion_then_two_idle_minutes(cli, tmp_path, cdn):
    from concurrent.futures import ThreadPoolExecutor

    events = tmp_path / "events"
    stall = tmp_path / "stall"
    stall.write_text(cdn + "/gone")
    clock = tmp_path / "clock"
    with ThreadPoolExecutor() as pool:
        active = pool.submit(cli, "likes", "--download")
        wait_for(lambda: events.exists() and "transfer" in events.read_text())
        try:
            clock.write_text("180")
            for command in (["close"], ["favorites"], ["login", "--qr"]):
                assert cli(*command)["error"]["code"] == "PROFILE_BUSY"
        finally:
            stall.unlink()
        assert active.result()["ok"]
    clock.write_text("290")
    assert cli("status")["ok"]
    assert "close" not in events.read_text()
    clock.write_text("301")
    wait_for(lambda: "close" in events.read_text())
    assert cli("close")["data"]["closed"] is False


def test_refresh_discards_late_response_from_previous_navigation(cli, tmp_path):
    assert cli("likes")["ok"]
    (tmp_path / "late").touch()
    assert cli("likes", "--refresh")["data"]["posts"][0]["post_id"] == "7000000000000000001"


def test_detail_commands_keep_browser_and_login_takes_it_over(cli, tmp_path):
    pid = "7000000000000000001"
    assert cli("likes")["ok"]
    assert cli("read", pid)["data"]["post"]["post_id"] == pid
    assert cli("comments", pid)["data"]["returned"] == 0
    assert cli("download", pid, "--no-media", "--desc")["ok"]
    assert cli("login", "--qr")["ok"]
    events = (tmp_path / "events").read_text().splitlines()
    assert events.count("detail") == 3
    assert events.index("close") < events.index("login")
    assert sum(line.startswith("launch ") for line in events) == 2
    assert cli("close", extra={"DOUYIN_CLI_SESSION": "invalid"})["ok"]


def test_interrupt_cancels_file_transfer_and_never_publishes_partial_file(cli, tmp_path, cdn):
    stall = tmp_path / "stall"
    stall.write_text(cdn + "/gone")
    events = tmp_path / "events"
    with subprocess.Popen([sys.executable, str(SCRIPT), "likes", "--download"], cwd=tmp_path, env=cli.env) as proc:
        try:
            wait_for(lambda: events.exists() and "transfer" in events.read_text())
        finally:
            proc.terminate()
    try:
        wait_for(lambda: "close" in events.read_text())
        assert not list((tmp_path / "downloads").iterdir())
    finally:
        stall.unlink()


def test_close_skips_import_and_idle_browser_yields_to_first_import(cli, tmp_path):
    from test_cli import cookie, exported

    env = {"DOUYIN_CLI_SESSION": exported([cookie("sessionid", "other")])}
    db = tmp_path / ".config/douyin-cli/browser-profile/Default/Cookies"
    backup = db.with_suffix(".bak")
    db.rename(backup)
    assert cli("close", extra=env)["ok"]
    assert not (tmp_path / "events").exists()
    backup.rename(db)
    assert cli("likes")["ok"]
    db.rename(backup)
    assert cli("status", extra=env)["data"]["session_source"] == "env"
    events = (tmp_path / "events").read_text().splitlines()
    assert events.index("like") < events.index("close") < events.index("import")


def test_two_profiles_use_separate_browsers_and_page_data(cli, tmp_path):
    other = tmp_path / "second"
    write_profile_cookies(other, name="sessionid", expires=datetime.now(UTC) + timedelta(days=1))
    second = {"HOME": str(other), "USERPROFILE": str(other)}
    assert cli("likes")["ok"]
    try:
        assert cli("likes", extra=second)["ok"]
        assert cli("close")["data"]["closed"]
        assert "close" not in (other / "events").read_text()
        assert cli("likes", "--page", "2", extra=second)["data"]["posts"][0]["desc"] == "2"
        assert (other / "events").read_text().count("like") == 1
    finally:
        cli("close", extra=second)


def test_challenge_while_idle_is_reported_before_navigating_away(cli, tmp_path):
    assert cli("likes")["ok"]
    (tmp_path / "challenge").touch()
    assert cli("favorites")["error"]["code"] == "VERIFICATION_REQUIRED"
    assert "favorite_collection" not in (tmp_path / "events").read_text()


def test_folder_prefetch_stays_with_selected_id_until_refresh(cli, tmp_path):
    first = "7100000000000000001"
    other = "7100000000000000002"
    assert cli("favorites", "--folders")["data"]["returned"] == 2
    (tmp_path / "renamed").touch()
    assert cli("favorites", "--folder", other)["data"]["posts"][0]["desc"] == "other"
    assert cli("favorites", "--folder", first)["data"]["has_more"]
    assert cli("favorites", "--folder", first, "--page", "2")["data"]["posts"][0]["desc"] == "next"
    assert cli("favorites", "--folder", other)["data"]["posts"][0]["desc"] == "other"
    assert cli("favorites", "--folders")["data"]["folders"][0]["name"] == "旅行"
    assert cli("favorites", "--folders", "--refresh")["data"]["folders"][0]["name"] == "旅行日记"
    assert cli("favorites", "--folder", other)["data"]["posts"][0]["desc"] == "updated"
    assert cli("favorites")["data"]["posts"][0]["desc"] == "1"


def test_folder_download_selects_only_requested_page_and_post(cli, tmp_path):
    first = "7100000000000000001"
    pid = "7000000000000000003"
    result = cli("favorites", "--folder", first, "--page", "2", "--download", "--only", pid, "--no-media", "--desc")
    assert result["ok"], result
    assert result["data"]["folder"]["folder_id"] == first
    assert result["data"]["missing_ids"] == []
    assert (tmp_path / "downloads" / f"{pid}_desc.txt").read_text() == "next"
