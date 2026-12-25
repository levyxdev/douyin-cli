"""Gaps, the per-command cap and the daily limit, shared by commands through usage.json."""

import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_native_pages import PID, cli, response  # noqa: F401 - `cli` is a fixture

LISTS = {"likes": "aweme/favorite/", "posts": "aweme/post/"}


def batch(command, n, more=True):
    row = {"aweme_id": str(int(PID) + n), "aweme_type": 0, "desc": str(n)}
    return response(LISTS[command], {"aweme_list": [row], "has_more": more, "max_cursor": n})


@pytest.fixture
def usage(cli, tmp_path):  # noqa: F811
    path = tmp_path / ".config/douyin-cli/usage.json"

    def write(count, *, age=60.0, last=0.0):
        path.write_text(json.dumps({"loads": [time.time() - age] * count, "last": last, "challenged_at": None}))

    return SimpleNamespace(path=path, write=write, read=lambda: json.loads(path.read_text()))


def test_loads_wait_their_turn_across_commands_and_batches(cli, usage, monkeypatch):  # noqa: F811
    browser, run = cli
    sleep = AsyncMock()
    monkeypatch.setattr(run.douyin, "PAGE_GAP_S", 200)
    monkeypatch.setattr(run.douyin, "BATCH_GAP_S", 100)
    monkeypatch.setattr(run.douyin, "wait_turn", sleep)
    browser.initial = [batch("likes", 1)]
    browser.scrolls = [[batch("likes", 2)], [batch("likes", 3)]]
    assert run("likes", "--page", "1-3")["data"]["returned"] == 3
    assert [call.args[0] for call in sleep.await_args_list] == [200, 100, 100]
    assert len(usage.read()["loads"]) == 3


@pytest.mark.parametrize(("elapsed", "expected"), [(0.5, 1.5), (5, None), (-3600, 2)])
def test_gap_is_measured_from_the_last_load(cli, usage, monkeypatch, elapsed, expected):  # noqa: F811
    import asyncio

    _, run = cli
    now = time.time()
    monkeypatch.setattr(run.douyin.time, "time", lambda: now)
    usage.write(0, last=now - elapsed)  # a clock set back never makes a read wait longer than the gap
    sleep = AsyncMock()
    monkeypatch.setattr(run.douyin.asyncio, "sleep", sleep)
    asyncio.run(run.douyin.wait_turn(2))
    if expected is None:
        sleep.assert_not_awaited()
    else:
        assert sleep.await_args.args[0] == pytest.approx(expected)


def test_prefetched_batches_are_free(cli, usage):  # noqa: F811
    browser, run = cli
    browser.initial = [batch("likes", 1), batch("likes", 2, more=False)]
    assert run("likes", "--page", "1-2")["data"]["returned"] == 2
    assert run("status")["data"]["usage"] == {"loads_24h": 1, "limit": 1000, "resets_at": None}


def test_daily_limit_stops_new_reads_but_not_my_posts(cli, usage):  # noqa: F811
    browser, run = cli
    usage.write(1000)
    for args in (["likes"], ["read", PID], ["comments", PID], ["download", PID]):
        out = run(*args)
        assert out["error"]["code"] == "BUDGET_REACHED"
        assert run("status")["data"]["usage"]["resets_at"] in out["error"]["message"]
    assert browser.visited == []
    browser.initial = [batch("posts", 1)]
    browser.scrolls = [[batch("posts", 2, more=False)]]
    assert run("posts", "--page", "1-2")["data"]["returned"] == 2
    assert len(usage.read()["loads"]) == 1000
    usage.write(1000, age=86_401)
    browser.initial = [batch("likes", 1)]
    assert run("likes")["ok"]


def test_a_started_command_finishes_past_the_limit(cli, usage):  # noqa: F811
    browser, run = cli
    usage.write(999)
    browser.initial = [batch("likes", 1)]
    browser.scrolls = [[batch("likes", 2, more=False)]]
    assert run("likes", "--page", "1-2")["data"]["returned"] == 2
    assert run("likes")["error"]["code"] == "BUDGET_REACHED"


@pytest.mark.parametrize("args", [["likes", "--page", "51"], ["posts", "--page", "1-51"], ["comments", PID, "--page", "51"]])
def test_too_many_new_batches_are_refused_before_opening_douyin(cli, args):  # noqa: F811
    browser, run = cli
    assert run(*args)["error"]["code"] == "TOO_MANY_PAGES"
    assert browser.visited == []


@pytest.mark.parametrize("content", ["", "[]", "null", '{"loads": 1}'])
def test_damaged_usage_starts_counting_again(cli, usage, content):  # noqa: F811
    browser, run = cli
    usage.path.write_text(content)
    browser.initial = [batch("likes", 1)]
    assert run("likes")["ok"]
    assert len(usage.read()["loads"]) == 1


def test_a_list_continues_past_the_cap_from_loaded_batches(cli, usage, monkeypatch):  # noqa: F811
    import asyncio

    replay, run = cli
    monkeypatch.setattr(run.douyin, "MAX_NEW_BATCHES", 2)
    replay.initial = [batch("likes", 1)]
    replay.scrolls = [[batch("likes", n, more=n < 4)] for n in (2, 3, 4)]
    parse = run.douyin.build_parser().parse_args

    async def consecutive():
        browser = run.douyin.ProfileBrowser()
        try:
            await browser.run(parse(["likes", "--page", "1-2"]))
            with pytest.raises(run.douyin.CliError, match="needs 3 new batches"):
                await browser.run(parse(["likes", "--page", "3-5"]))
            return await browser.run(parse(["likes", "--page", "3-4"]))
        finally:
            await browser.close()

    assert [post["desc"] for post in asyncio.run(consecutive())["posts"]] == ["3", "4"]
    assert len(replay.visited) == 1
