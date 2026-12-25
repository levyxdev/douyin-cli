"""Exercise CLI JSON offline with a Playwright page replaying sanitized browser traffic."""

from __future__ import annotations

import inspect
import json
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from playwright.async_api import BrowserType
from test_cli import SECRET, cookie, exported, write_profile_cookies

from conftest import fixture, load_douyin

WEB = "https://www.douyin.com/aweme/v1/web/"
PID = "7000000000000000001"


def response(path, body, status=200):
    return SimpleNamespace(
        url=path if path.startswith("https") else WEB + path, json=AsyncMock(return_value=body), status=status, ok=status == 200
    )


class Replay:
    def __init__(self):
        self.pages = [self]
        self.main_frame = self
        self.visited = []
        self.events = {}
        self.initial = []
        self.scrolls = []
        self.mouse = SimpleNamespace(move=AsyncMock(), wheel=self.wheel)
        self.close = AsyncMock()
        self.cookies = AsyncMock(return_value=[{"name": "sessionid", "value": "test"}])
        self.title = AsyncMock(return_value="抖音")

    def on(self, name, callback):
        assert name not in self.events, f'duplicate listener for {name}'
        self.events[name] = callback

    def remove_listener(self, name, callback):
        assert self.events.pop(name) == callback

    async def deliver(self, responses):
        for r in responses:
            for _ in range(getattr(r, "history_updates", 0)):
                self.events["framenavigated"](self)
            r.request = SimpleNamespace(frame=self, url=r.url, resource_type="fetch")
            self.events["request"](r.request)
            result = self.events["response"](r)
            if inspect.isawaitable(result):
                await result

    async def goto(self, url, **kwargs):
        self.url = url
        self.visited.append(url)
        self.events["framenavigated"](self)
        await self.deliver(self.initial)

    async def wheel(self, x, y):
        await self.deliver(self.scrolls.pop(0))


def replay_cli(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    browser = Replay()
    monkeypatch.setattr(BrowserType, "launch_persistent_context", AsyncMock(return_value=browser))
    douyin = load_douyin()
    monkeypatch.setattr(douyin, "PAGE_GAP_S", 0)
    monkeypatch.setattr(douyin, "BATCH_GAP_S", 0)

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["douyin.py", *args])
        with pytest.raises(SystemExit):
            douyin.main(persistent=False)
        return json.loads(capsys.readouterr().out)

    run.douyin = douyin
    return browser, run


@pytest.fixture
def cli(monkeypatch, tmp_path, capsys):
    write_profile_cookies(tmp_path, name="sessionid", expires=datetime.now(UTC) + timedelta(days=1))
    return replay_cli(monkeypatch, tmp_path, capsys)


@pytest.mark.parametrize(
    ("command", "tab", "path"),
    [
        ("likes", "like", "aweme/favorite/"),
        ("favorites", "favorite_collection", "aweme/listcollection/"),
        ("recommendations", "recommend", "familiar/recommend/feed/"),
        ("posts", "post", "aweme/post/"),
    ],
)
def test_only_the_requested_tab_supplies_summaries(cli, command, tab, path):
    browser, run = cli
    unrelated = {"aweme_list": [fixture("detail_gallery.json")["aweme_detail"]], "has_more": 0}
    video = fixture("detail_video.json")["aweme_detail"]
    browser.initial = [
        response("https://www.douyin.com/aweme/v2/web/module/feed/", unrelated),
        response("aweme/post/" if command != "posts" else "aweme/favorite/", unrelated),
        response(path, {"aweme_list": [video], "max_cursor": 18, "has_more": 1}),
    ]
    out = run(command)
    assert out["ok"], out
    data = out["data"]
    assert browser.visited == ["https://www.douyin.com/user/self?showTab=" + tab]
    assert data["returned"] == 1 and data["has_more"] is True
    (post,) = data["posts"]
    assert post["post_id"] == PID
    assert set(post) == {"post_id", "url", "type", "title", "desc", "author", "stats", "create_time", "duration_ms", "hashtags"}


def favorite(*posts, cursor=10, more=True):
    return response("aweme/listcollection/", {"aweme_list": list(posts), "cursor": cursor, "has_more": more})


@pytest.mark.parametrize(
    ("selection", "types", "more"),
    [
        ([], ["video"], True),
        (["--page", "2-3"], ["gallery", "article"], False),
        (["--page", "3"], [], False),
    ],
)
def test_native_pages_use_prefetch_once_and_stop_at_the_short_final_page(cli, selection, types, more):
    browser, run = cli
    video, gallery, article = [fixture(f"detail_{kind}.json")["aweme_detail"] for kind in ("video", "gallery", "article")]
    browser.initial = [favorite(video), favorite(video), favorite(video, gallery, article, cursor=13, more=False)]
    data = run("favorites", "--full", *selection)["data"]
    assert [post["type"] for post in data["posts"]] == types
    assert data["has_more"] is more
    if "article" in types:
        assert data["posts"][0]["media"]["images"]
        assert data["posts"][1]["article"]["markdown"].startswith("事实证明")
    assert len(browser.visited) == 1


def test_wait_for_a_new_batch_after_scrolling_and_ignore_repeat_deliveries(cli):
    browser, run = cli
    video = fixture("detail_video.json")["aweme_detail"]
    gallery = fixture("detail_gallery.json")["aweme_detail"]
    browser.initial = [favorite(video)]
    browser.scrolls = [[favorite(video), favorite(gallery, cursor=11, more=False)]]
    data = run("favorites", "--page", "2-3")["data"]
    assert [p["type"] for p in data["posts"]] == ["gallery"]
    assert data["has_more"] is False
    assert len(browser.visited) == 1


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        ("http", "FETCH_FAILED"),
        ("missing", "FETCH_FAILED"),
        ("status", "FETCH_FAILED"),
        ("login", "NOT_SIGNED_IN"),
        ("challenge", "VERIFICATION_REQUIRED"),
    ],
)
def test_failed_load_does_not_look_like_a_short_final_page(cli, failure, code):
    browser, run = cli
    browser.initial = [favorite(fixture("detail_video.json")["aweme_detail"])]
    failed = favorite(cursor=20, more=False)
    if failure == "http":
        failed.status, failed.ok = 503, False
    elif failure == "missing":
        failed.json.side_effect = TimeoutError()
    elif failure == "status":
        failed.json.return_value = {"status_code": 1, "has_more": 0}
    elif failure == "login":
        failed.json.return_value = {"status_code": 8, "status_msg": "请先登录"}
    else:
        browser.title.return_value = "验证码中间页"
    browser.scrolls = [[failed]]
    out = run("favorites", "--page", "2")
    assert out["error"]["code"] == code


@pytest.fixture
def env_cli(monkeypatch, tmp_path, capsys):
    """The CLI on a Profile with no Session and DOUYIN_CLI_SESSION set; Douyin rejects the Session on page 2."""
    browser, run = replay_cli(monkeypatch, tmp_path, capsys)
    monkeypatch.setenv("DOUYIN_CLI_SESSION", exported([cookie("sessionid", SECRET)]))
    # The replayed browser stands in for Chrome writing the imported cookies to the Profile.
    browser.add_cookies = AsyncMock(
        side_effect=lambda cookies: write_profile_cookies(tmp_path, name="sessionid", expires=datetime.now(UTC) + timedelta(days=60))
    )
    browser.initial = [favorite(fixture("detail_video.json")["aweme_detail"])]
    rejected = favorite(cursor=20, more=False)
    rejected.json.return_value = {"status_code": 8, "status_msg": "请先登录"}
    browser.scrolls = [[rejected]]
    return run


def test_douyin_rejecting_a_session_from_the_environment_asks_for_a_new_export(env_cli):
    out = env_cli("favorites", "--page", "2")

    assert out["error"]["code"] == "NOT_SIGNED_IN"
    assert "session export" in out["error"]["hint"] and "DOUYIN_CLI_SESSION" in out["error"]["hint"]


def test_once_the_variable_is_gone_a_rejected_session_asks_for_an_ordinary_login(env_cli, monkeypatch):
    env_cli("status")  # imports the variable
    monkeypatch.delenv("DOUYIN_CLI_SESSION")

    out = env_cli("favorites", "--page", "2")

    assert out["error"]["code"] == "NOT_SIGNED_IN"
    assert "DOUYIN_CLI_SESSION" not in out["error"]["hint"]


def test_only_my_posts_can_report_verified_plays_and_filter_at_beijing_midnight(cli):
    browser, run = cli
    video = fixture("detail_video.json")["aweme_detail"]
    counts = [20, 0, None, -1, "3", 45]
    rows = [
        {
            **video,
            "aweme_id": str(int(PID) + i),
            "create_time": 1796054399 + i,
            "statistics": {"play_count": count} if count is not None else {},
        }
        for i, count in enumerate(counts)
    ]
    rows.append({**video, "create_time": None, "aweme_id": "7000000000000000100"})
    browser.initial = [response("aweme/post/", {"aweme_list": rows, "has_more": True})]
    data = run("posts", "--since", "2026-12-01")["data"]

    assert data["posts"][0]["create_time"] == "2026-11-30T16:00:00+00:00"
    assert [p["stats"]["play_count"] for p in data["posts"]] == [0, None, None, None, 45]
    assert data["has_more"] is True
    browser.initial = [favorite(*rows)]
    assert "play_count" not in run("favorites")["data"]["posts"][0]["stats"]


def comments_response(body, pid=PID):
    return response(f"comment/list/?aweme_id={pid}", body)


@pytest.mark.parametrize(
    ("command", "args", "count", "start"),
    [
        ("read", [], 5, "评论 0"),
        ("comments", [], 5, "评论 0"),
        ("comments", ["--page", "2-3"], 10, "评论 5"),
        ("comments", ["--limit", "12"], 12, "评论 0"),
        ("read", ["--comments", "6"], 6, "评论 0"),
        ("read", ["--comments", "0"], 0, None),
    ],
)
def test_comments_by_native_page_or_explicit_count(cli, command, args, count, start):
    browser, run = cli
    first, final, other = fixture("comment_pages.json")
    final["has_more"] = 0
    browser.initial = [
        response(f"aweme/detail/?aweme_id={PID}", fixture("detail_video.json")),
        comments_response(other, "7000000000000000003"),
        comments_response(first),
        comments_response(first),
    ]
    if count > 5:
        browser.scrolls = [[comments_response(final)]]
    data = run(command, PID, *args)["data"]
    if count == 0:
        assert "comments" not in data
        return
    result = data["comments"] if command == "read" else data
    assert result["returned"] == count
    assert result["comments"][0]["text"] == start
    assert result["has_more"] is (start != "评论 5")


def embedded_with_prefetch(browser, *, at_end=False):
    pid = "7000000000000000003"
    detail = fixture("detail_gallery.json")
    detail["aweme_detail"]["aweme_id"] = pid
    chunks = fixture("embedded_gallery.json")
    if at_end:
        chunks = [s.replace(r"\"total\": 62", r"\"total\": 20") for s in chunks]
    browser.evaluate = AsyncMock(return_value=chunks)
    final = fixture("comment_pages.json")[2]
    final["has_more"] = 0
    browser.initial = [
        response(f"aweme/detail/?aweme_id={pid}", detail),
        comments_response(final, pid),
    ]
    return pid


def test_embedded_first_comments_lead_even_with_prefetched_api_detail(cli):
    browser, run = cli
    pid = embedded_with_prefetch(browser)
    data = run("read", pid)["data"]["comments"]
    assert data["returned"] == 18
    assert data["comments"][0]["text"] == "嵌入评论 0"
    assert data["has_more"] is True


def test_embedded_comments_count_later_batches_already_received(cli):
    browser, run = cli
    pid = embedded_with_prefetch(browser, at_end=True)
    data = run("comments", pid, "--page", "2")["data"]
    assert data["returned"] == 10
    assert data["has_more"] is False


@pytest.mark.parametrize("args", [[], ["--page", "2"]])
def test_a_final_list_batch_ends_collection_even_with_later_traffic(cli, args):
    browser, run = cli
    browser.initial = [
        favorite(fixture("detail_video.json")["aweme_detail"], more=False),
        favorite(fixture("detail_gallery.json")["aweme_detail"], cursor=11),
        response("aweme/listcollection/", {}, status=503),
    ]
    data = run("favorites", *args)["data"]
    assert data["has_more"] is False
    assert [post["post_id"] for post in data["posts"]] == ([] if args else [PID])


def test_explicit_comment_counts_ignore_empty_entries_and_fail_on_a_broken_next_batch(cli):
    browser, run = cli
    first, final, _ = fixture("comment_pages.json")
    first["comments"].insert(0, None)
    final["has_more"] = 0
    browser.initial = [
        response(f"aweme/detail/?aweme_id={PID}", fixture("detail_video.json")),
        comments_response(first),
    ]
    browser.scrolls = [[comments_response(final)]]
    assert run("comments", PID, "--limit", "6")["data"]["returned"] == 6
    browser.scrolls = [[response(f"comment/list/?aweme_id={PID}", {}, status=502)]]
    assert run("comments", PID, "--page", "2")["error"]["code"] == "FETCH_FAILED"


@pytest.mark.parametrize(("command", "endpoint"), [
    ("likes", "aweme/favorite/"), ("posts", "aweme/post/"),
    ("recommendations", "familiar/recommend/feed/"), ("favorites", "aweme/listcollection/"),
])
def test_list_download_keeps_first_occurrence_page_and_id_selection(cli, tmp_path, command, endpoint):
    browser, run = cli
    def row(n, date=1796054400):
        return {"aweme_id": str(int(PID) + n), "aweme_type": 0, "desc": str(n), "create_time": date}

    def batch(*rows, more=True):
        return response(endpoint, {"aweme_list": list(rows), "has_more": more})

    browser.initial = [batch(row(0)), batch(row(3, 1700000000), row(2), row(0), row(1), row(4)), batch(row(5), more=False)]
    ids = [str(int(PID) + i) for i in [0, 1, 2, 3, 5]]
    args = ["--since", "2026-12-01"] if command == "posts" else []
    out = run(command, "--page", "2", "--only", ",".join(ids), "--download", "--no-media", "--desc", "-o", str(tmp_path), *args)
    assert out["ok"], out
    data = out["data"]
    assert data["missing_ids"] == [PID, ids[-1]]
    assert [post["post_id"] for post in data["results"]] == [ids[3], ids[2], ids[1]]
    assert data["summary"]["complete"] == (2 if args else 3)
    assert sorted(f.read_text() for f in tmp_path.glob("*.txt")) == (["1", "2"] if args else ["1", "2", "3"])
    assert len(browser.visited) == 1


def test_mixed_download_keeps_image_numbers_and_single_download_fills_gaps(cli, tmp_path, cdn):
    browser, run = cli
    def row(n, kind, **fields):
        return {"aweme_id": str(int(PID) + n), "aweme_type": kind, **fields}

    def addr(name):
        return {"url_list": [cdn + "/" + name]}

    gallery = row(1, 68, images=[addr("photo"), None, addr("photo")])
    article = fixture("detail_article.json")["aweme_detail"]
    browser.initial = [favorite(
        row(0, 0, video={"play_addr": addr("clip")}), gallery, article, row(2, 163), row(4, 991, duration=1),
        row(5, 0, status={"private_status": 1}), row(6, 0, video={"play_addr": addr("gone")}),
        row(7, 0, video={"play_addr": addr("truncated")}), row(8, 101), row(9, 0), more=False,
    )]
    out = run("favorites", "--download", "-o", str(tmp_path))
    assert out["ok"], out
    results = out["data"]["results"]
    assert [r["status"] for r in results] == [
        "complete", "partial", "complete", "failed", "skipped", "skipped", "failed", "failed", "skipped", "failed",
    ]
    assert "text" in results[3]["download"]["failed"][0]["error"]
    assert results[4]["reason"] == "UNSUPPORTED_POST"
    assert results[5]["reason"] == "private"
    assert (tmp_path / "7000000000000000002_03.webp").exists()
    assert len(browser.visited) == 1

    gid = gallery["aweme_id"]
    gallery["images"][1] = addr("photo")
    browser.initial = [response(f"aweme/detail/?aweme_id={gid}", {"aweme_detail": gallery})]
    dl = run("download", gid, "-o", str(tmp_path))["data"]["download"]
    assert len(dl["reused"]) == 2 and len(dl["files"]) == 1
    assert dl["files"][0]["path"].endswith("_02.webp")
    assert browser.visited[-1].endswith("/video/" + gid)


def test_resume_twenty_videos_with_three_simultaneous_transfers(cli, cdn, server, tmp_path):
    browser, run = cli
    rows = [{"aweme_id": str(int(PID) + i), "aweme_type": 0, "video": {"play_addr": {"url_list": [cdn + "/slow"]}}}
            for i in range(20)]
    browser.initial = [favorite(*rows[:15], more=False)]
    assert run("favorites", "--download", "-o", str(tmp_path))["data"]["summary"]["complete"] == 15
    browser.initial = [favorite(*reversed(rows), more=False)]
    data = run("favorites", "--download", "-o", str(tmp_path))["data"]
    assert data["summary"] == {"complete": 20, "partial": 0, "failed": 0, "skipped": 0, "new": 5, "reused": 15}
    assert server.peak == 3


@pytest.mark.parametrize(("status", "code"), [(401, "NOT_SIGNED_IN"), (200, "VERIFICATION_REQUIRED")])
def test_challenge_on_next_page_keeps_only_completed_downloads(cli, tmp_path, status, code):
    browser, run = cli
    browser.initial = [favorite(fixture("detail_article.json")["aweme_detail"])]
    browser.scrolls = [[response("aweme/listcollection/", {"status_msg": "验证"}, status)]]
    out = run("favorites", "--page", "1-2", "--download", "-o", str(tmp_path))
    assert out["error"]["code"] == code
    assert out["data"]["summary"]["complete"] == 1
    assert len(list(tmp_path.glob("*.md"))) == 1


def test_timeout_names_missing_list_response_and_batch(cli):
    browser, run = cli
    broken = favorite(cursor=20, more=False)
    broken.json.side_effect = TimeoutError()
    browser.initial = [favorite(fixture("detail_video.json")["aweme_detail"]), broken]
    out = run("favorites", "--page", "2")
    assert out["error"]["code"] == "FETCH_FAILED"
    assert "aweme/listcollection" in out["error"]["message"] and "batch 2" in out["error"]["message"]


def test_verification_during_transfer_reports_only_finished_files(cli, tmp_path, cdn):
    browser, run = cli
    gallery = {"aweme_id": PID, "aweme_type": 68, "images": [{"url_list": [cdn + "/photo"]}] * 4}
    browser.initial = [favorite(gallery, fixture("detail_article.json")["aweme_detail"], more=False)]
    browser.title.side_effect = lambda: "验证码" if list(tmp_path.glob("*.webp")) else "抖音"
    out = run("favorites", "--download", "-o", str(tmp_path))
    assert out["error"]["code"] == "VERIFICATION_REQUIRED"
    (result,) = out["data"]["results"]
    assert result["status"] == "partial"
    assert len(result["download"]["files"]) == 3
    assert not list(tmp_path.glob("*.md"))


@pytest.mark.parametrize(("body", "code"), [
    ({"status_msg": "请先登录"}, "NOT_SIGNED_IN"),
    ({"verify_center_decision_conf": {"type": 1}}, "VERIFICATION_REQUIRED"),
])
def test_detail_access_failure_is_not_an_unavailable_post(cli, body, code):
    browser, run = cli
    browser.initial = [response(f"aweme/detail/?aweme_id={PID}", body)]
    assert run("read", PID)["error"]["code"] == code


def test_prefetched_challenge_stops_before_first_transfer(cli, tmp_path):
    browser, run = cli
    browser.initial = [favorite(fixture("detail_article.json")["aweme_detail"]),
                       response("aweme/listcollection/", {"status_msg": "验证"})]
    out = run("favorites", "--download", "-o", str(tmp_path))
    assert out["error"]["code"] == "VERIFICATION_REQUIRED"
    assert not list(tmp_path.glob("*.md"))


def test_unknown_gallery_length_cannot_be_completed_by_an_old_first_picture(cli, tmp_path, cdn):
    browser, run = cli
    sparse = {"aweme_id": PID, "aweme_type": 68}
    browser.initial = [favorite({**sparse, "images": [{"url_list": [cdn + "/photo"]}, None]}, more=False)]
    assert run("favorites", "--download", "-o", str(tmp_path))["data"]["summary"]["partial"] == 1
    browser.initial = [favorite(sparse, more=False)]
    data = run("favorites", "--download", "-o", str(tmp_path))["data"]
    assert data["summary"]["failed"] == 1
    assert "missing" in data["results"][0]["download"]["failed"][0]["error"]


def test_empty_article_info_does_not_hide_a_video(cli, tmp_path, cdn):
    browser, run = cli
    browser.initial = [favorite({"aweme_id": PID, "aweme_type": 0, "article_info": {},
                                 "video": {"play_addr": {"url_list": [cdn + "/clip"]}}}, more=False)]
    data = run("favorites", "--download", "-o", str(tmp_path))["data"]
    assert data["results"][0]["type"] == "video"
    assert (tmp_path / (PID + ".mp4")).read_bytes() == b"video"


def test_history_updates_on_the_same_document_keep_prefetched_batches(cli):
    browser, run = cli
    first = favorite(fixture("detail_video.json")["aweme_detail"])
    second = favorite(fixture("detail_gallery.json")["aweme_detail"], cursor=11, more=False)

    second.history_updates = 3
    browser.initial = [first, second]
    out = run("favorites", "--page", "2")
    assert out["ok"] and out["data"]["posts"][0]["type"] == "gallery"


def folder_list(*rows, more=False):
    return response("collects/list/", {"collects_list": list(rows), "cursor": len(rows), "has_more": more, "total_number": len(rows)})


def test_empty_folder_list(cli):
    browser, run = cli
    browser.initial = [folder_list()]
    assert run("favorites", "--folders")["data"] == {"returned": 0, "folders": [], "has_more": False}


FID = "7100000000000000001"
OTHER = "7100000000000000002"


def folder(fid, total=2):
    return {"collects_id_str": fid, "collects_id": int(fid), "collects_name": "旅行", "total_number": total, "user_info": {}}


def test_folder_pages_preserve_first_occurrence_and_reported_totals(cli):
    browser, run = cli
    browser.initial = [folder_list(folder(OTHER), more=True)]
    browser.scrolls = [[folder_list(folder(OTHER), folder(FID, 0))]]
    assert run("favorites", "--folders", "--page", "2")["data"] == {
        "returned": 1, "folders": [{"folder_id": FID, "name": "旅行", "total": 0}], "has_more": False,
    }


def folder_posts(fid, *posts, more=0):
    return response(f"collects/video/list/?collects_id={fid}", {"aweme_list": list(posts), "cursor": 10 if more else 0, "has_more": more})


def test_selected_folder_only_returns_its_public_posts(cli):
    browser, run = cli
    video = fixture("detail_video.json")["aweme_detail"]
    gallery = fixture("detail_gallery.json")["aweme_detail"]
    browser.initial = [folder_list(folder(OTHER), more=True), favorite(gallery), folder_posts(OTHER, gallery)]
    browser.scrolls = [[folder_list(folder(FID)), folder_posts(FID, video, {**gallery, "status": {"private_status": 1}})]]
    data = run("favorites", "--folder", FID, "--full")["data"]
    assert data["folder"] == {"folder_id": FID, "name": "旅行", "total": 2}
    assert data["returned"] == 1 and data["posts"][0]["media"]["video"]
    assert data["skipped"] == [{"post_id": gallery["aweme_id"], "reason": "private"}]


@pytest.mark.parametrize("broken", [False, True])
def test_folder_lookup_requires_an_exhausted_list_before_reporting_missing(cli, broken):
    browser, run = cli
    browser.initial = [folder_list(folder(OTHER), more=True)]
    browser.scrolls = [[response("collects/list/", {"status_code": 1}) if broken else folder_list()]]
    out = run("favorites", "--folder", FID)
    assert out["error"]["code"] == ("FETCH_FAILED" if broken else "FOLDER_NOT_FOUND")


def test_invalid_folder_metadata_is_a_failed_load(cli):
    browser, run = cli
    browser.initial = [folder_list({**folder(FID), "collects_id_str": None})]
    assert run("favorites", "--folder", FID)["error"]["code"] == "FETCH_FAILED"


def test_folder_without_posts_needs_no_video_response(cli):
    browser, run = cli
    browser.initial = [folder_list(folder(FID, 0))]
    data = run("favorites", "--folder", FID)["data"]
    assert data["returned"] == 0 and data["posts"] == [] and not data["has_more"]


@pytest.mark.parametrize("after_end", [False, True])
def test_prefetched_folder_challenge_stops_before_download(cli, tmp_path, after_end):
    browser, run = cli
    browser.initial = [
        folder_list(folder(FID), folder(OTHER)),
        folder_posts(FID, fixture("detail_article.json")["aweme_detail"]),
    ]
    if after_end:
        browser.initial.append(folder_posts(OTHER))
    browser.initial.append(response(f"collects/video/list/?collects_id={OTHER}", {"status_msg": "验证"}))
    out = run("favorites", "--folder", FID, "--download", "-o", str(tmp_path))
    assert out["error"]["code"] == "VERIFICATION_REQUIRED"
    assert not list(tmp_path.glob("*.md"))


def test_empty_folder_failure_is_not_silently_treated_as_success(cli):
    browser, run = cli
    browser.initial = [folder_list(folder(FID, 0)), response(f"collects/video/list/?collects_id={FID}", {}, 503)]
    assert run("favorites", "--folder", FID)["error"]["code"] == "FETCH_FAILED"


def test_folder_challenge_during_prefetch_stops_the_index_read(cli):
    browser, run = cli
    posts = folder_posts(OTHER)
    browser.initial = [folder_list(folder(FID), folder(OTHER)), folder_posts(FID), posts]

    async def while_loading():
        await browser.deliver([response(f"collects/video/list/?collects_id={FID}", {"status_msg": "验证"})])
        return {"aweme_list": [], "has_more": 0}

    posts.json.side_effect = while_loading
    assert run("favorites", "--folders")["error"]["code"] == "VERIFICATION_REQUIRED"


def test_stalled_folder_preview_does_not_fail_the_folder_list(cli, monkeypatch):
    import asyncio

    browser, run = cli
    preview = folder_posts(FID)

    async def stalled_body():
        loop = asyncio.get_running_loop()
        now = loop.time
        monkeypatch.setattr(loop, "time", lambda: now() + 60)
        await asyncio.sleep(1)

    preview.json.side_effect = stalled_body
    browser.initial = [folder_list(folder(FID)), preview]
    assert run("favorites", "--folders")["data"]["returned"] == 1


def test_zero_total_does_not_hide_a_pending_preview_failure(cli):
    import asyncio

    browser, run = cli
    index = folder_list(folder(FID, 0))
    browser.initial = [index]

    async def delayed_failure():
        preview = response(f"collects/video/list/?collects_id={FID}", {}, 503)
        preview.request = SimpleNamespace(frame=browser, url=preview.url, resource_type="fetch")
        browser.events["request"](preview.request)
        asyncio.get_running_loop().call_later(0.01, browser.events["response"], preview)
        return index.json.return_value

    index.json.side_effect = delayed_failure
    assert run("favorites", "--folder", FID)["error"]["code"] == "FETCH_FAILED"
