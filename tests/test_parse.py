"""Seam 2: turning the JSON Douyin's pages fetch into Posts and Comments."""

from __future__ import annotations

import copy

import pytest

from conftest import fixture, load_douyin

douyin = load_douyin()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("8.23 复制 https://v.douyin.com/e4vzgnTHbG4/ 打开Dou音", ("https://v.douyin.com/e4vzgnTHbG4/", None)),
        ("https://www.douyin.com/note/7101967861656112418", (None, "7101967861656112418")),
        ("https://www.douyin.com/jingxuan?modal_id=7702774431202267850", (None, "7702774431202267850")),
        ("7702774431202267850", (None, "7702774431202267850")),
    ],
)
def test_targets_resolve_to_a_page_and_a_post_id_when_known(text: str, expected: tuple) -> None:
    url, post_id = douyin.resolve_target(text)

    assert (url if expected[0] else None, post_id) == expected
    if post_id:
        assert url == f"https://www.douyin.com/video/{post_id}"


def test_a_video_post_keeps_the_sharpest_h264_rendition() -> None:
    post = douyin.parse_post(fixture("detail_video.json"), "7000000000000000001")

    assert post["type"] == "video"
    assert post["url"].endswith("/video/7000000000000000001")
    assert (post["media"]["video"]["width"], post["media"]["video"]["height"]) == (1080, 1920)
    assert post["media"]["video"]["urls"][0].startswith("https://cdn.example/normal_1080_0/")
    assert post["media"]["images"] == []
    assert post["hashtags"] == ["agent工程", "大模型开源", "大模型agent开发", "大模型高效用法", "github"]
    assert post["ocr_text"] == "屏幕上的字幕"
    assert post["mix"]["name"]
    assert post["create_time"].endswith("+00:00")


def test_a_gallery_post_lists_its_images_and_no_video() -> None:
    post = douyin.parse_post(fixture("detail_gallery.json"), "7000000000000000002")

    assert post["type"] == "gallery"
    assert post["url"].endswith("/note/7000000000000000002")
    assert len(post["media"]["images"]) == 5
    assert post["media"]["video"] is None
    assert post["duration_ms"] is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(aweme_detail=None),
        lambda d: d["aweme_detail"]["status"].update(is_delete=True),
        lambda d: d["aweme_detail"]["status"].update(private_status=1),
    ],
)
def test_missing_deleted_or_private_posts_are_unavailable(mutate) -> None:
    detail = copy.deepcopy(fixture("detail_video.json"))
    mutate(detail)

    with pytest.raises(douyin.CliError) as err:
        douyin.parse_post(detail, "7000000000000000001")
    assert err.value.code == "POST_UNAVAILABLE"


def test_comments_stop_at_the_limit_and_say_more_remain() -> None:
    pages = fixture("comment_pages.json")  # 5 + 10 + 10 comments

    got = douyin.parse_comments(pages, "7000000000000000001", limit=12)

    assert got["returned"] == 12
    assert got["has_more"] is True
    assert got["total"] == pages[0]["total"]
    assert [c["text"] for c in got["comments"][:2]] == ["评论 0", "评论 1"]


def test_a_page_seen_twice_does_not_repeat_comments() -> None:
    pages = fixture("comment_pages.json")

    got = douyin.parse_comments([pages[0], pages[0], pages[1]], "7000000000000000001", limit=100)

    assert got["returned"] == 15
    assert len({c["cid"] for c in got["comments"]}) == 15


# Posts opened under /note/ arrive embedded in the page as RSC chunks instead of an aweme/detail response.


def embedded_node(post_id: str = "7000000000000000003"):
    return douyin.find_embedded_node(fixture("embedded_gallery.json"), post_id)


def test_an_embedded_post_is_found_among_the_page_chunks() -> None:
    assert embedded_node()["awemeId"] == "7000000000000000003"
    assert embedded_node("7999999999999999999") is None


def test_an_embedded_gallery_parses_like_an_api_response() -> None:
    post = douyin.parse_post(douyin.embedded_detail(embedded_node()), "7000000000000000003")

    assert post["type"] == "gallery"
    assert post["media"]["images"] == [
        {"urls": ["https://cdn.example/img0/0", "https://cdn.example/img0/1"], "width": 1020, "height": 1314}
    ]
    assert post["hashtags"] == ["ai工具", "ai技能", "aiskill", "aiagent", "ai技巧"]
    assert post["author"]["unique_id"] == ""  # "$undefined" placeholders read as empty
    assert post["region"] == ""
    assert post["mix"] is None
    assert post["stats"]["comment_count"] == 65
    assert post["media"]["music"]["urls"] == ["https://cdn.example/music/0"]


def test_an_embedded_post_douyin_withholds_is_unavailable() -> None:
    node = embedded_node()
    node["aweme"]["detail"] = None

    with pytest.raises(douyin.CliError) as err:
        douyin.parse_post(douyin.embedded_detail(node), "7000000000000000003")
    assert err.value.code == "POST_UNAVAILABLE"


def test_the_embedded_first_comment_page_leads_and_says_more_remain() -> None:
    first = douyin.embedded_comment_page(embedded_node())

    got = douyin.parse_comments([first], "7000000000000000003", limit=5)

    assert first["has_more"] is True  # cursor 20 of 62, though the page itself says hasMore false
    assert got["returned"] == 5
    assert got["comments"][0]["text"] == "嵌入评论 0"
    assert got["comments"][0]["reply_count"] == 2
