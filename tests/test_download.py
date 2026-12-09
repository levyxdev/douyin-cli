"""Seam 2: download_media against a local HTTP server standing in for Douyin's CDN."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import load_douyin

douyin = load_douyin()

# path -> (status, content type, body, declared Content-Length or None for the real length)
ROUTES: dict[str, tuple[int, str, bytes, int | None]] = {
    "/gone": (404, "text/plain", b"not found", None),
    "/truncated": (200, "video/mp4", b"only part of a video", 100_000),
    "/photo": (200, "image/webp", b"RIFF....WEBP", None),
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        status, ctype, body, declared = ROUTES[self.path]
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(declared if declared is not None else len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture(scope="module")
def cdn() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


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
