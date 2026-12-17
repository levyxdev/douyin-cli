"""Seam 2: turning the JSON Douyin's pages fetch into Posts and Comments."""

from __future__ import annotations

import copy
import json

import pytest

from conftest import fixture, load_douyin

douyin = load_douyin()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("8.23 复制 https://v.douyin.com/e4vzgnTHbG4/ 打开Dou音", ("https://v.douyin.com/e4vzgnTHbG4/", None)),
        ("https://www.douyin.com/note/7101967861656112418", (None, "7101967861656112418")),
        ("https://www.douyin.com/article/7694504675588001062", (None, "7694504675588001062")),
        ("https://www.douyin.com/jingxuan?modal_id=7702774431202267850", (None, "7702774431202267850")),
        ("7702774431202267850", (None, "7702774431202267850")),
    ],
)
def test_targets_resolve_to_a_page_and_a_post_id_when_known(text: str, expected: tuple) -> None:
    url, post_id = douyin.resolve_target(text)

    assert (url if expected[0] else None, post_id) == expected
    if post_id:
        assert url == f"https://www.douyin.com/video/{post_id}"


def test_the_article_page_a_short_link_lands_on_yields_its_post_id() -> None:
    url = "https://www.douyin.com/article/7694504675588001062?previous_page=app_code_link"

    assert douyin.post_id_from_url(url) == "7694504675588001062"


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


# Articles (抖音文章) arrive as an aweme/detail whose video holds only the background music.


def test_an_article_post_carries_its_title_and_markdown_body() -> None:
    post = douyin.parse_post(fixture("detail_article.json"), "7000000000000000004")

    assert post["type"] == "article"
    assert post["url"] == "https://www.douyin.com/article/7000000000000000004"
    assert post["title"] == "事实证明，倒买倒卖是最快的赚钱捷径了！"
    assert post["article"] == {
        "markdown": "事实证明，倒买倒卖是最快的赚钱捷径了！\n\n**1.AI工具搬国内知识付费**\n\n一套指令卖99元。"
        "\n\n**2.海外资料订阅翻译成中文卖**\n\n149元/年。",
        "read_time_s": 140,
    }
    assert post["duration_ms"] is None


def test_an_article_has_no_video_and_offers_its_background_audio_as_music() -> None:
    post = douyin.parse_post(fixture("detail_article.json"), "7000000000000000004")

    assert post["media"]["video"] is None
    assert post["media"]["music"] == {"title": "于人于物 细水长流 弥足珍贵", "urls": ["https://cdn.example/bgm/0"]}
    assert post["media"]["cover"] == ["https://cdn.example/poster/0", "https://cdn.example/poster/1"]
    assert post["media"]["images"] == []


def test_an_article_lists_its_pictures_as_images() -> None:
    detail = copy.deepcopy(fixture("detail_article.json"))
    info = detail["aweme_detail"]["article_info"]
    fe = json.loads(info["fe_data"])
    fe["image_list"] = [{"uri": "a", "url_list": ["https://cdn.example/pic/0"], "width": 800, "height": 600}, {"uri": "b"}]
    info["fe_data"] = json.dumps(fe)

    post = douyin.parse_post(detail, "7000000000000000004")

    assert post["type"] == "article"
    assert post["media"]["images"] == [{"urls": ["https://cdn.example/pic/0"], "width": 800, "height": 600}]


def test_a_post_that_is_no_video_gallery_or_article_is_unsupported_rather_than_misread() -> None:
    detail = copy.deepcopy(fixture("detail_article.json"))
    del detail["aweme_detail"]["article_info"]

    with pytest.raises(douyin.CliError) as err:
        douyin.parse_post(detail, "7000000000000000004")
    assert err.value.code == "UNSUPPORTED_POST"
    assert "aweme_type 163" in err.value.message


def test_only_the_lone_br_spacer_lines_leave_an_article_body() -> None:
    detail = copy.deepcopy(fixture("detail_article.json"))
    info = detail["aweme_detail"]["article_info"]
    info["article_content"] = json.dumps({"markdown": "  缩进\n\n<br/>\n\n行内<br/>换行\n\n\n\n```\n代码\n```\n\n<br/>"})

    post = douyin.parse_post(detail, "7000000000000000004")

    assert post["article"]["markdown"] == "  缩进\n\n行内<br/>换行\n\n\n\n```\n代码\n```"


def test_an_article_poster_in_an_unexpected_shape_falls_back_to_the_video_cover() -> None:
    detail = copy.deepcopy(fixture("detail_article.json"))
    info = detail["aweme_detail"]["article_info"]
    fe = json.loads(info["fe_data"])
    fe["head_poster_list"] = [{"url_list": ["https://cdn.example/poster/0"]}]
    info["fe_data"] = json.dumps(fe)

    post = douyin.parse_post(detail, "7000000000000000004")

    assert post["media"]["cover"] == ["https://cdn.example/video_cover/0"]


def test_lists_skip_restricted_posts_and_retain_partial_entries_without_raw_payloads() -> None:
    video = fixture("detail_video.json")["aweme_detail"]
    article = fixture("detail_article.json")["aweme_detail"]
    del article["article_info"]["article_content"]
    unknown = {"aweme_id": "7000000000000000005", "aweme_type": 999, "desc": "caption", "secret": "do not print"}
    incomplete = {"aweme_id": "7000000000000000006", "aweme_type": 0, "duration": 1234}
    restricted = [
        {"aweme_id": str(index), "status": status}
        for index, status in enumerate([{"private_status": 1}, {"is_delete": True}, {"is_prohibited": True}], 1)
    ]
    rows = [*restricted, None, unknown, article, incomplete, video]
    data = douyin.parse_list([{"aweme_list": rows, "has_more": False}], full=True)

    assert data["returned"] == 4
    assert [s["reason"] for s in data["skipped"]] == ["private", "deleted", "unavailable", "unavailable"]
    other, partial, clip, good = data["posts"]
    assert other["post_id"] == "7000000000000000005" and other["aweme_type"] == 999
    assert other["desc"] == "caption" and other["type"] is None
    assert other["error"]["code"] == "UNSUPPORTED_POST" and other["stats"]["digg_count"] is None
    assert "do not print" not in json.dumps(data)
    assert partial["type"] == "article" and partial["title"] == "事实证明，倒买倒卖是最快的赚钱捷径了！"
    assert partial["article"]["markdown"] is None and partial["media"]["video"] is None
    assert partial["error"]["code"] == "INCOMPLETE_POST"
    assert clip["author"] is None and clip["media"]["video"] is None and clip["duration_ms"] == 1234
    assert clip["error"]["code"] == "INCOMPLETE_POST"
    assert good["media"]["video"]["urls"] and "error" not in good


def test_comments_default_to_one_native_batch_and_do_not_repack_overlapping_pages() -> None:
    pages = fixture("comment_pages.json")
    pages[1]["comments"].insert(0, pages[0]["comments"][0])
    pages[1]["has_more"] = 0
    first = douyin.parse_comments(pages[:2], "7000000000000000001")
    assert first["returned"] == 5 and first["has_more"] is True
    second = douyin.parse_comments(pages[:2], "7000000000000000001", selection=(2, 3))
    assert second["returned"] == 10 and second["has_more"] is False
    assert second["comments"][0]["text"] == "评论 5"


def test_damaged_list_fields_do_not_drop_the_next_post_or_invent_a_play_count() -> None:
    video = fixture("detail_video.json")["aweme_detail"]
    damaged = {
        **video,
        "aweme_id": "7000000000000000020",
        "create_time": 10**20,
        "statistics": "hidden",
        "video": {"bit_rate": [None]},
    }
    data = douyin.parse_list([{"aweme_list": [damaged, video], "has_more": 0}], my_posts=True, full=True)
    partial, good = data["posts"]
    assert partial["post_id"] == "7000000000000000020"
    assert partial["desc"] == video["desc"]
    assert partial["create_time"] is None and partial["stats"]["play_count"] is None
    assert partial["error"]["code"] == "INCOMPLETE_POST"
    assert good["post_id"] == "7000000000000000001"


def test_missing_fields_are_reported_even_when_media_and_some_statistics_are_present() -> None:
    video = fixture("detail_video.json")["aweme_detail"]
    del video["statistics"]["share_count"]
    del video["item_title"]
    (post,) = douyin.parse_list([{"aweme_list": [video], "has_more": 0}])["posts"]
    assert post["title"] is None and post["stats"]["share_count"] is None
    assert post["aweme_type"] == 0 and post["error"]["code"] == "INCOMPLETE_POST"


def test_an_invalid_rendition_does_not_break_the_list() -> None:
    video = fixture("detail_video.json")["aweme_detail"]
    video["video"]["bit_rate"].append({"play_addr": {"width": "?", "height": 720, "url_list": ["https://cdn.example/unknown"]}})
    (post,) = douyin.parse_list([{"aweme_list": [video], "has_more": 0}], full=True)["posts"]
    assert post["media"]["video"]["width"] == 1080
