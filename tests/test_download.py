"""Seam 2: download_media against a local HTTP server standing in for Douyin's CDN."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from conftest import load_douyin

douyin = load_douyin()


def make_post(*, video_urls: list[str] | None = None, images: list[str] | None = None, article: str | None = None) -> dict:
    return {
        "post_id": "7000000000000000001",
        "desc": "",
        "article": {"markdown": article, "read_time_s": 1} if article is not None else None,
        "media": {
            "video": {"urls": video_urls} if video_urls else None,
            "images": [{"urls": [u]} for u in images or []],
            "cover": [],
            "music": None,
        },
    }


def download(post: dict, out_dir: Path, **kw) -> dict:
    return asyncio.run(douyin.download_media(post, out_dir, **kw))


def test_a_video_that_cannot_be_fetched_is_reported_as_failed(cdn: str, tmp_path: Path) -> None:
    result = download(make_post(video_urls=[f"{cdn}/gone"]), tmp_path)

    assert result["files"] == []
    assert [f["kind"] for f in result["failed"]] == ["video"]
    assert list(tmp_path.iterdir()) == []


def test_a_download_cut_off_midway_leaves_no_partial_file(cdn: str, tmp_path: Path) -> None:
    result = download(make_post(video_urls=[f"{cdn}/truncated"]), tmp_path)

    assert result["files"] == []
    assert [f["kind"] for f in result["failed"]] == ["video"]
    assert list(tmp_path.iterdir()) == []


def test_a_gallery_image_is_named_after_the_format_the_cdn_sent(cdn: str, tmp_path: Path) -> None:
    result = download(make_post(images=[f"{cdn}/photo"]), tmp_path)

    assert [Path(f["path"]).name for f in result["files"]] == ["7000000000000000001_01.webp"]


def test_a_link_the_cdn_refuses_is_fetched_through_the_browser_session(cdn: str, tmp_path: Path) -> None:
    asked: list[str] = []

    async def browser(url: str) -> tuple[int, str, bytes]:
        asked.append(url)
        return 200, "video/mp4", b"video bytes"

    result = download(make_post(video_urls=[f"{cdn}/gone"]), tmp_path, fallback=browser)

    assert asked == [f"{cdn}/gone"]
    assert [Path(f["path"]).name for f in result["files"]] == ["7000000000000000001.mp4"]
    assert result["failed"] == []


def test_an_article_is_saved_as_markdown_beside_its_pictures(cdn: str, tmp_path: Path) -> None:
    result = download(make_post(article="# 标题\n\n正文", images=[f"{cdn}/photo"]), tmp_path)

    assert [(f["kind"], Path(f["path"]).name) for f in result["files"]] == [
        ("article", "7000000000000000001_article.md"),
        ("image", "7000000000000000001_01.webp"),
    ]
    assert (tmp_path / "7000000000000000001_article.md").read_text(encoding="utf-8") == "# 标题\n\n正文\n"
    assert result["failed"] == []


def test_an_article_without_pictures_is_not_a_failed_video(tmp_path: Path) -> None:
    result = download(make_post(article="正文"), tmp_path)

    assert [f["kind"] for f in result["files"]] == ["article"]
    assert result["failed"] == []


def test_reuse_verified_files_and_protect_changed_or_unrecognized_files(cdn, tmp_path):
    post = make_post(images=[f"{cdn}/photo"] * 3)
    files = download(post, tmp_path)["files"]
    first, second, third = [Path(f["path"]) for f in files]
    record = (tmp_path / ".douyin-downloads.json").read_text()
    assert cdn not in record
    entry = next(row for row in json.loads(record).values() if row["filename"] == third.name)
    assert entry["position"] == 3 and len(entry["sha256"]) == 64
    second.write_bytes(b"edited photo")
    third.unlink()
    result = download(post, tmp_path)
    assert [f["path"] for f in result["reused"]] == [str(first)]
    assert [f["path"] for f in result["files"]] == [str(third)]
    assert "modified" in result["failed"][0]["error"]
    assert second.read_bytes() == b"edited photo"
    other = tmp_path / "other"
    other.mkdir()
    (other / first.name).write_text("untracked")
    assert len(download(post, other)["files"]) == 2
    assert (other / first.name).read_text() == "untracked"


def test_overwrite_waits_for_complete_transfer_and_refuses_damaged_record(cdn, tmp_path):
    post = make_post(images=[f"{cdn}/gone", f"{cdn}/photo"])
    post["media"]["images"][0]["urls"].append(f"{cdn}/photo")
    first = Path(download(post, tmp_path)["files"][0]["path"])
    first.write_bytes(b"my photo")
    failed = download(make_post(images=[f"{cdn}/truncated"]), tmp_path, overwrite=True)
    assert failed["failed"] and first.read_bytes() == b"my photo"
    assert len(download(post, tmp_path, overwrite=True)["files"]) == 2
    assert first.read_bytes() == b"RIFF....WEBP"

    record = tmp_path / ".douyin-downloads.json"
    for bad in ["{", "[]", '{"7000000000000000001_01":{"filename":"../other"}}']:
        record.write_text(bad)
        result = download(post, tmp_path)
        assert "damaged" in result["failed"][0]["error"]
        assert record.read_text() == bad and not result["files"]


def test_expired_video_returning_html_cannot_replace_a_valid_file(cdn, tmp_path):
    post = make_post(video_urls=[f"{cdn}/clip"])
    video = Path(download(post, tmp_path)["files"][0]["path"])
    result = download(make_post(video_urls=[f"{cdn}/expired"]), tmp_path, overwrite=True)
    assert result["failed"] and video.read_bytes() == b"video"


def test_failed_record_update_rolls_back_new_and_replaced_files(cdn, tmp_path, monkeypatch):
    import os

    post = make_post(article="first")
    original = Path(download(post, tmp_path)["files"][0]["path"])
    replace = os.replace

    def refuse_record(src, dest):
        if Path(dest).name == ".douyin-downloads.json":
            raise OSError("disk error")
        return replace(src, dest)

    monkeypatch.setattr(os, "replace", refuse_record)
    out = download(make_post(article="second", images=[f"{cdn}/photo"]), tmp_path, overwrite=True)
    assert len(out["failed"]) == 2
    assert original.read_text() == "first\n"
    assert not list(tmp_path.glob("*.webp"))
    assert download(post, tmp_path)["reused"]
