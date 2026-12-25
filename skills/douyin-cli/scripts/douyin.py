#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "httpx>=0.27.0",
#   "playwright>=1.49",
#   "segno>=1.6",
#   "tzdata",
# ]
# ///
"""Read-only Douyin reader for AI agents.

Opens Douyin's own pages in a real Chrome on a dedicated Profile, keeps the JSON
those pages fetch, and prints clean JSON to stdout (see docs/adr/0001).
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import gzip
import hashlib
import json
import multiprocessing
import os
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Iterator
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path
from typing import Any, NamedTuple, NoReturn
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import httpx

PROFILE_DIR = Path.home() / ".config" / "douyin-cli" / "browser-profile"
DOUYIN_HOME = "https://www.douyin.com/"
URL_RE = re.compile(r"https?://[^\s<>\"'\]）)》】]+")
POST_ID_RE = re.compile(r"^\d{15,22}$")
URL_PATHS = {"video": "video", "gallery": "note", "article": "article"}  # where douyin.com shows each kind of Post
POST_PATH_RE = re.compile(r"/(?:video|note|article)/(\d{15,22})")
SESSION_COOKIES = ("sessionid", "sessionid_ss")
SESSION_ENV = "DOUYIN_CLI_SESSION"  # a Session exported from another machine's Profile (docs/adr/0002)
FROM_ENV_MARKER = PROFILE_DIR / "douyin-cli-session-from-env"  # present while the Profile's Session came from SESSION_ENV
ACCOUNT_TABS = {
    "likes": ("like", "aweme/favorite", "Posts you liked"),
    "favorites": ("favorite_collection", "aweme/listcollection", "Posts you saved"),
    "recommendations": ("recommend", "familiar/recommend/feed", "Posts you recommended to others"),
    "posts": ("post", "aweme/post", "Posts you published"),
}
VIDEO_TYPE = 0
GALLERY_TYPE = 68
ARTICLE_TYPE = 163
MAX_COMMENTS = 200
PAGE_TIMEOUT_MS = 45_000
DETAIL_WAIT_S = 20.0
EMBED_AFTER_S = 1.5  # look for embedded data once the API has had a moment to answer
COMMENT_TAB_WAIT_MS = 8_000
COMMENT_TAB_RE = re.compile(r"^评论\s*[(（]\d+[)）]$")
LOGIN_TIMEOUT_S = 900
LOGIN_DIR = PROFILE_DIR.parent / "login"  # where `login --qr` writes its QR codes
QR_DIALOG_WAIT_S = 15  # the sign-in dialog opens by itself; if no code by then, click 登录
FACE_CHECK_LABEL = "手机刷脸验证"
FACE_OPTION_WAIT_S = 15
FACE_CODE_WAIT_S = 20
QR_STALE_AFTER_S = 20  # an expired code the page has not replaced by then gets a reload
QR_VERIFY_ERROR = 2046  # check_qrconnect: scanned, but Douyin wants 身份验证 before it signs in
XVFB_START_S = 10.0
# Douyin publishes no thresholds: these are guesses at a relaxed pace, not known safe values (docs/adr/0006).
USAGE = PROFILE_DIR.parent / "usage.json"  # beside the Profile, so every command and agent session shares it
PAGE_GAP_S = 2.0
BATCH_GAP_S = 1.0
MAX_NEW_BATCHES = 50
DAY_S = 86_400
DAILY_LOADS = 1000
CHALLENGE_PAUSE_S = 1800
SCREEN = (1280, 900)  # the browser's viewport, and the virtual screen it sits on


# --------------------------------------------------------------------------- output


def emit_json(payload: dict[str, Any], exit_code: int = 0) -> NoReturn:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


class CliError(Exception):
    """An error with a stable `error.code` for the JSON contract."""

    def __init__(self, code: str, message: str, hint: str) -> None:
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint
        self.data: dict | None = None


def emit_error(command: str, err: CliError) -> NoReturn:
    emit_json(
        {"ok": False, "command": command, **error_payload(err)},
        exit_code=1,
    )


def not_signed_in() -> CliError:
    if FROM_ENV_MARKER.is_file() and os.environ.get(SESSION_ENV, "").strip():
        return env_session_failed("no longer works")
    return CliError(
        "NOT_SIGNED_IN",
        "The douyin-cli Profile has no Douyin session.",
        "Run `login` in the user's own terminal; the user signs in in the window it opens. On a machine with no "
        "screen, run `login --qr` and relay its QR codes. See references/login.md.",
    )


def env_session_failed(reason: str) -> CliError:
    """NOT_SIGNED_IN for a Session that came from SESSION_ENV: only the user can replace the variable."""
    return CliError(
        "NOT_SIGNED_IN",
        f"The Douyin session from {SESSION_ENV} {reason}.",
        "Sign in again with `login --qr` (relay its QR codes to the user), then run `session export --out <file>` and ask "
        f"the user to replace {SESSION_ENV} in the environment settings with that file's contents. Never print the "
        "file; douyin-cli never writes the variable. See references/login.md.",
    )


def verification_required() -> CliError:
    return CliError(
        "VERIFICATION_REQUIRED",
        "Douyin showed a verification page.",
        "Stop retrying. Run `login` in the user's own terminal; the user completes the verification in the window, "
        "closes it, then retry once. See references/login.md.",
    )


# --------------------------------------------------------------------------- pace


def read_usage() -> dict[str, Any]:
    """Loads in the last 24 hours, the latest Load, and when Douyin last asked for Verification."""
    now = time.time()
    try:
        raw = json.loads(USAGE.read_bytes())
        challenged_at = raw["challenged_at"]
        return {
            "loads": [float(at) for at in raw["loads"] if now - DAY_S < at <= now],
            "last": min(float(raw["last"]), now),
            "challenged_at": None if challenged_at is None else float(challenged_at),
        }
    except (OSError, ValueError, TypeError, KeyError):  # missing or damaged: start counting again
        return {"loads": [], "last": 0.0, "challenged_at": None}


def save_usage(**changes: Any) -> None:
    write_json(USAGE, {**read_usage(), **changes})


async def wait_turn(gap: float) -> None:
    delay = read_usage()["last"] + gap - time.time()
    if delay > 0:
        await asyncio.sleep(delay)


def record_load(*, counted: bool = True) -> None:
    now = time.time()
    save_usage(last=now, **({"loads": [*read_usage()["loads"], now]} if counted else {}))


def iso_time(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds")


def budget_resets_at(loads: list[float]) -> str | None:
    """When the next Load is allowed, or None if one is allowed now."""
    return iso_time(loads[-DAILY_LOADS] + DAY_S) if len(loads) >= DAILY_LOADS else None


def check_budget() -> None:
    """Checked before a command's first Load, so a command that has started can finish."""
    if resets_at := budget_resets_at(read_usage()["loads"]):
        raise CliError(
            "BUDGET_REACHED",
            f"douyin-cli has reached its limit of {DAILY_LOADS} page and batch loads in 24 hours. Reads resume at {resets_at}.",
            "Stop and tell the user when reads resume. `posts` still works. Never work around the limit.",
        )


def check_new_batches(count: int) -> None:
    if count > MAX_NEW_BATCHES:
        raise CliError(
            "TOO_MANY_PAGES",
            f"This --page needs {count} new batches; one command loads at most {MAX_NEW_BATCHES}.",
            "Request fewer pages. An account list can continue from the pages it has already loaded: run the earlier range "
            "first, then the next one before the browser closes.",
        )


def reads_paused_until() -> str | None:
    at = read_usage()["challenged_at"]
    return iso_time(at + CHALLENGE_PAUSE_S) if at is not None and 0 <= time.time() - at < CHALLENGE_PAUSE_S else None


# --------------------------------------------------------------------------- input


PageRange = tuple[int, int]
PAGE_HELP = "Native batch N or inclusive A-B, starting at 1 (default 1)."


def page_range(raw: str) -> PageRange:
    if re.fullmatch(r"[1-9][0-9]*(?:-[1-9][0-9]*)?", raw):
        start, _, end = raw.partition("-")
        if int(start) <= int(end or start):
            return int(start), int(end or start)
    raise argparse.ArgumentTypeError(PAGE_HELP)


def beijing_midnight(raw: str) -> float:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        raise argparse.ArgumentTypeError("Expected YYYY-MM-DD")
    return datetime.fromisoformat(raw).replace(tzinfo=ZoneInfo("Asia/Shanghai")).timestamp()


def extract_target(raw_input: str) -> tuple[str | None, str | None]:
    """Return (url, post_id) from Share Text, a URL, or a bare Post ID."""
    text = raw_input.strip()
    if POST_ID_RE.match(text):
        return None, text
    match = URL_RE.search(text)
    if not match:
        return None, None
    url = match.group(0).rstrip(".,;!?，。；！？")
    return url, post_id_from_url(url)


def post_id_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    m = POST_PATH_RE.search(parsed.path)
    if m:
        return m.group(1)
    modal = parse_qs(parsed.query).get("modal_id", [""])[0]
    return modal if POST_ID_RE.match(modal) else None


def resolve_target(raw_input: str) -> tuple[str, str | None]:
    """Return (url to open, post_id if already known), or raise INVALID_URL."""
    url, post_id = extract_target(raw_input)
    if post_id:
        return f"https://www.douyin.com/video/{post_id}", post_id
    if url and "douyin.com" in (urlparse(url).hostname or ""):
        return url, None  # a v.douyin.com short link: the redirect names the Post
    raise CliError(
        "INVALID_URL",
        f"No Douyin link or Post ID found in: {raw_input[:80]!r}",
        "Ask the user for a Douyin share link (https://v.douyin.com/...), a douyin.com/video/ URL, or a 19-digit Post ID.",
    )


# --------------------------------------------------------------------------- parsing (pure)


def _iso(ts: Any) -> str | None:
    if isinstance(ts, (int, float)) and 0 < ts < 253402300800:  # before year 10000
        return datetime.fromtimestamp(int(ts), tz=UTC).isoformat()
    return None


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _rows(value: Any) -> list:
    return value if isinstance(value, list) else []


def _nonnegative_int(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _best_video(video: dict[str, Any]) -> dict[str, Any] | None:
    """The highest-resolution H.264 rendition, falling back to play_addr."""
    candidates = [
        b for b in _rows(video.get("bit_rate"))
        if isinstance(b, dict) and not b.get("is_h265") and _urls(b.get("play_addr"))
    ]
    if candidates:

        def sharpness(b: dict[str, Any]) -> tuple[int, int]:
            pa = b.get("play_addr") or {}
            short_side = min(_nonnegative_int(pa.get(key)) or 0 for key in ("width", "height"))
            return short_side, _nonnegative_int(b.get("bit_rate")) or 0

        best = max(candidates, key=sharpness)
        addr = best["play_addr"]
    else:
        addr = video.get("play_addr") or {}
    urls = _urls(addr)
    if not urls:
        return None
    return {
        "urls": urls,
        "width": _nonnegative_int(addr.get("width")) or _nonnegative_int(video.get("width")),
        "height": _nonnegative_int(addr.get("height")) or _nonnegative_int(video.get("height")),
        "bytes": addr.get("data_size"),
    }


# Douyin spaces an Article's paragraphs with a lone <br/> line; it goes, with the blank line before it.
BR_SPACER_RE = re.compile(r"(?:\n\n)?^<br/>$", re.MULTILINE)


def _urls(addr: Any) -> list[str]:
    if not isinstance(addr, dict):
        return []
    return [u for u in _rows(addr.get("url_list")) if isinstance(u, str) and u]


def _json_field(raw: Any) -> dict[str, Any]:
    """article_info packs its parts as JSON strings."""
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw) if isinstance(raw, str) and raw else {}
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _article(a: dict[str, Any], *, partial: bool = False) -> dict[str, Any] | None:
    """An Article's title, body, poster and pictures; None for any other Post."""
    info = a.get("article_info")
    if a.get("aweme_type") in (VIDEO_TYPE, GALLERY_TYPE):
        return None
    if not isinstance(info, dict):
        if not partial or a.get("aweme_type") != ARTICLE_TYPE:
            return None
        info = {}
    markdown = _json_field(info.get("article_content")).get("markdown")
    if not isinstance(markdown, str) and a.get("aweme_type") != ARTICLE_TYPE:
        return None
    page_extras = _json_field(info.get("fe_data"))
    return {
        "title": info.get("article_title") or "",
        "markdown": BR_SPACER_RE.sub("", markdown) if isinstance(markdown, str) else None,
        "read_time_s": page_extras.get("read_time_second"),
        "poster": _urls(page_extras.get("head_poster_list")),
        # Unconfirmed against a real Article with pictures; assumed shaped like its poster.
        "pictures": page_extras.get("image_list") or [],
    }


def post_unavailable(post_id: str, reason: str) -> CliError:
    return CliError(
        "POST_UNAVAILABLE",
        f"Post {post_id} is unavailable: {reason}.",
        "Tell the user; the post is private, deleted, or restricted. Retrying will not help.",
    )


def parse_post(detail: dict[str, Any], post_id: str, *, for_download: bool = False) -> dict[str, Any]:
    """Turn an aweme/detail response into the Post shape, or raise POST_UNAVAILABLE."""
    a = detail.get("aweme_detail")
    if not isinstance(a, dict) or not a.get("aweme_id"):
        reason = ((detail.get("filter_detail") or {}).get("filter_reason")) or "Douyin returned no post"
        raise post_unavailable(post_id, str(reason))
    reason = unavailable_reason(a, listing=False)
    if reason:
        raise post_unavailable(post_id, reason)
    return post_fields(a, partial=False, for_download=for_download)


def unavailable_reason(a: dict, *, listing: bool = True) -> str | None:
    status = _mapping(a.get("status"))
    if status.get("is_delete"):
        return "deleted"
    if status.get("private_status"):
        return "private"
    if not listing:
        return None
    if any(status.get(k) for k in ("is_private", "self_see", "part_see")):
        return "private"
    if (
        not a
        or status.get("is_prohibited")
        or status.get("is_unavailable")
        or a.get("is_unavailable")
        or a.get("filter_detail")
        or a.get("is_available") is False
    ):
        return "unavailable"
    return None


def post_fields(a: dict, *, partial: bool, for_download: bool = False) -> dict[str, Any]:
    """Use the same allowlist for details and sparse list entries."""
    article = _article(a, partial=partial or for_download)
    images = [
        {"urls": _urls(img), "width": _mapping(img).get("width"), "height": _mapping(img).get("height")}
        for img in _rows(article["pictures"] if article else a.get("images"))
        if for_download or _urls(img)
    ]
    video = _mapping(a.get("video"))
    duration = a.get("duration") or video.get("duration")
    source = a.get("aweme_type")
    kind = None
    if article:
        kind = "article"
    elif (images and source != VIDEO_TYPE) or ((partial or for_download) and source == GALLERY_TYPE):
        kind = "gallery"
    elif video.get("bit_rate") or duration or ((partial or for_download) and source == VIDEO_TYPE):
        kind = "video"
    elif not partial:
        # Neither a gallery nor an Article, and no video stream: a kind of Post this tool does not know yet.
        raise CliError(
            "UNSUPPORTED_POST",
            f"Post {a['aweme_id']} is a kind this tool cannot read yet (aweme_type {a.get('aweme_type')}).",
            "Tell the user this kind of post is not supported, and suggest reporting it with the post's link.",
        )
    if kind == "video":
        images = []
    music = _mapping(a.get("music"))
    music_urls = _urls(music.get("play_url"))
    if article and not music_urls:
        music_urls = _urls(video.get("play_addr"))  # an Article's "video" is only its background music
    cover = (article and article["poster"]) or _urls(video.get("origin_cover") or video.get("cover"))
    mix = _mapping(a.get("mix_info"))
    author = _mapping(a.get("author"))
    stats = _mapping(a.get("statistics"))

    post_id = str(a["aweme_id"]) if a.get("aweme_id") else None

    def text_value(data: dict, key: str) -> str | None:
        return data.get(key) if partial else data.get(key) or ""

    post: dict[str, Any] = {
        "post_id": post_id,
        "url": f"https://www.douyin.com/{URL_PATHS[kind]}/{post_id}" if kind and post_id else None,
        "type": kind,
        "title": (article and article["title"]) or text_value(a, "item_title"),
        "desc": text_value(a, "desc"),
        "hashtags": [t["hashtag_name"] for t in _rows(a.get("text_extra")) if isinstance(t, dict) and t.get("hashtag_name")]
        if not partial or "text_extra" in a
        else None,
        "ocr_text": text_value(_mapping(a.get("seo_info")), "ocr_content"),
        "create_time": _iso(a.get("create_time")),
        "duration_ms": duration if kind == "video" else None,
        "region": text_value(a, "region"),
        "author": {
            "nickname": text_value(author, "nickname"),
            "uid": str(author["uid"]) if author.get("uid") else (None if partial else ""),
            "sec_uid": text_value(author, "sec_uid"),
            "unique_id": text_value(author, "unique_id"),
        }
        if author or not partial
        else None,
        "stats": {
            "digg_count": stats.get("digg_count", None if partial else 0),
            "comment_count": stats.get("comment_count", None if partial else 0),
            "collect_count": stats.get("collect_count", None if partial else 0),
            "share_count": stats.get("share_count", None if partial else 0),
        },
        "article": {"markdown": article["markdown"], "read_time_s": article["read_time_s"]} if article else None,
        "mix": {"id": mix.get("mix_id") or "", "name": mix.get("mix_name") or ""} if mix.get("mix_id") else None,
        "media": {
            "video": _best_video(video) if kind == "video" else None,
            "images": images,
            "cover": cover,
            "music": {"title": music.get("title") or "", "urls": music_urls} if music_urls else None,
        },
    }
    if partial:
        missing = [name for name in ("post_id", "author", "create_time", "desc", "title", "hashtags") if post[name] is None]
        if any(count is None for count in post["stats"].values()):
            missing.append("statistics")
        if kind == "video" and not duration:
            missing.append("duration")
        if kind == "video" and not post["media"]["video"]:
            missing.append("video")
        if kind == "gallery" and not images:
            missing.append("images")
        if article and not article["markdown"]:
            missing.append("article text")
        if not kind or missing:
            post["aweme_type"] = source
            post["error"] = (
                {"code": "INCOMPLETE_POST", "message": "Missing " + ", ".join(missing)}
                if kind
                else {"code": "UNSUPPORTED_POST", "message": "Unknown Post type"}
            )
    return post


SUMMARY_FIELDS = ("post_id", "url", "type", "title", "desc", "author", "stats", "create_time", "duration_ms", "hashtags")


def selected_items(pages: list[dict], selection: PageRange, field: str, id_field: str) -> Iterator[dict]:
    """Count IDs from earlier batches without moving any later item into their place."""
    first, last = selection
    seen: set[str] = set()
    for index, batch in enumerate(pages[:last], 1):
        for item in batch.get(field) or []:
            item = item if isinstance(item, dict) else {}
            key = str(item.get(id_field) or "")
            if key:
                if key in seen:
                    continue
                seen.add(key)
            if index >= first:
                yield item


def more_after(pages: list[dict], last: int) -> bool:
    return len(pages) > last or bool(pages and pages[-1].get("has_more"))


def valid_folder_id(value: Any) -> bool:
    return isinstance(value, str) and value.isascii() and value.isdecimal()


def selected_folders(pages: list[dict], selection: PageRange) -> Iterator[dict]:
    for row in selected_items(pages, selection, "collects_list", "collects_id_str"):
        if not valid_folder_id(row.get("collects_id_str")) or not isinstance(row.get("collects_name"), str):
            raise CliError("FETCH_FAILED", "Invalid folder in collects/list.", "Retry with --refresh.")
        yield {"folder_id": row["collects_id_str"], "name": row["collects_name"], "total": _nonnegative_int(row.get("total_number"))}


def exclusion(item: dict, since: float | None) -> str | None:
    reason = unavailable_reason(item)
    if reason or since is None:
        return reason
    created = item.get("create_time")
    if created is None or _iso(created) is None:
        return "missing publication time"
    return "before --since" if created < since else None


def parse_list(
    pages: list[dict], selection: PageRange = (1, 1), *, full: bool = False, my_posts: bool = False, since: float | None = None
) -> dict:
    posts, skipped = [], []
    for item in selected_items(pages, selection, "aweme_list", "aweme_id"):
        reason = exclusion(item, since)
        if reason:
            if reason != "before --since":
                skipped.append({"post_id": str(item["aweme_id"]) if item.get("aweme_id") else None, "reason": reason})
            continue
        post = post_fields(item, partial=True)
        if my_posts:
            plays = _mapping(item.get("statistics")).get("play_count")
            post["stats"]["play_count"] = _nonnegative_int(plays)
        posts.append(post if full else {k: post[k] for k in (*SUMMARY_FIELDS, "aweme_type", "error") if k in post})
    return {"returned": len(posts), "posts": posts, "has_more": more_after(pages, selection[1]), "skipped": skipped}


def parse_comments(pages: list[dict], post_id: str, limit: int | None = None, selection: PageRange = (1, 1)) -> dict[str, Any]:
    """Select complete batches by default, or a count across batches when explicitly requested."""
    if limit is not None:
        selection = (1, len(pages))
    comments = []
    total = next((p["total"] for p in pages if p.get("total") is not None), None)
    for item in selected_items(pages, selection, "comments", "cid"):
        cid = str(item.get("cid") or "")
        if not cid:
            continue
        user = item.get("user") or {}
        comments.append(
            {
                "cid": cid,
                "text": item.get("text") or "",
                "author": user.get("nickname") or "",
                "author_uid": str(user.get("uid") or ""),
                "digg_count": item.get("digg_count", 0),
                "reply_count": item.get("reply_comment_total", 0),
                "create_time": _iso(item.get("create_time")),
                "ip_label": item.get("ip_label") or "",
            }
        )
    returned = comments[:limit]
    return {
        "post_id": post_id,
        "total": total,
        "returned": len(returned),
        "has_more": more_after(pages, selection[1]) or len(comments) > len(returned),
        "comments": returned,
    }


# --------------------------------------------------------------------------- embedded page data (pure)
#
# Pages opened under /note/ (and sometimes others) fetch no aweme/detail: the Post arrives embedded in
# the HTML as React Server Component chunks, `self.__pace_f.push([1, "<id>:<json>"])`, in camelCase.
# These helpers turn that into the same shape as the API responses, so one parser serves both.

EMBED_PREFIX = "self.__pace_f.push("
RSC_UNDEFINED = "$undefined"


def _d(v: Any) -> Any:
    return None if v == RSC_UNDEFINED else v


def _src_list(addr: Any) -> list[str]:
    """URLs from any of the embedded forms: {"urlList": [...]}, [{"src": ...}], or [str]."""
    if isinstance(addr, dict):
        addr = addr.get("urlList") or []
    if not isinstance(addr, list):
        return []
    urls = [x.get("src") if isinstance(x, dict) else x for x in addr]
    return [u for u in urls if isinstance(u, str) and u.startswith("http")]


def find_embedded_node(chunks: list[str], post_id: str) -> dict[str, Any] | None:
    """The RSC props object that carries this Post (`{"awemeId": post_id, "aweme": {...}, "comment": {...}}`)."""

    def walk(o: Any) -> dict[str, Any] | None:
        if isinstance(o, dict):
            if o.get("awemeId") == post_id and isinstance(o.get("aweme"), dict):
                return o
            o = list(o.values())
        if isinstance(o, list):
            for item in o:
                found = walk(item)
                if found:
                    return found
        return None

    for text in chunks:
        text = text.strip().rstrip(";")
        if not (text.startswith(EMBED_PREFIX) and text.endswith(")")):
            continue
        try:
            arg = json.loads(text[len(EMBED_PREFIX):-1])
        except ValueError:
            continue
        if not (isinstance(arg, list) and len(arg) > 1 and isinstance(arg[1], str)):
            continue
        for line in arg[1].splitlines():
            _, _, body = line.partition(":")
            try:
                found = walk(json.loads(body))
            except ValueError:
                continue
            if found:
                return found
    return None


def embedded_detail(node: dict[str, Any]) -> dict[str, Any]:
    """An embedded Post in the shape of an aweme/detail response."""
    aweme = node.get("aweme") or {}
    det = aweme.get("detail")
    if not isinstance(det, dict) or not _d(det.get("awemeId")):
        reason = _d((aweme.get("filterDetail") or {}).get("filterReason"))
        return {"aweme_detail": None, "filter_detail": {"filter_reason": reason}}
    video = det.get("video") or {}
    status = det.get("status") or {}
    author = det.get("authorInfo") or {}
    stats = det.get("stats") or {}
    mix = det.get("mixInfo") or {}
    music = det.get("music") or {}

    def addr(urls: Any, width: Any, height: Any, size: Any = None) -> dict[str, Any]:
        return {"url_list": _src_list(urls), "width": _d(width), "height": _d(height), "data_size": _d(size)}

    return {
        "aweme_detail": {
            "aweme_id": det["awemeId"],
            "desc": _d(det.get("desc")) or "",
            "item_title": _d(det.get("itemTitle")) or "",
            "create_time": _d(det.get("createTime")),
            "duration": _d(video.get("duration")) or _d(det.get("duration")),
            "region": _d(det.get("region")) or "",
            "text_extra": [{"hashtag_name": _d(t.get("hashtagName"))} for t in det.get("textExtra") or [] if isinstance(t, dict)],
            "seo_info": {"ocr_content": _d((det.get("seoInfo") or {}).get("ocrContent")) or ""},
            "author": {
                "nickname": _d(author.get("nickname")),
                "uid": _d(author.get("uid")),
                "sec_uid": _d(author.get("secUid")),
                "unique_id": _d(author.get("uniqueId")),
            },
            "statistics": {
                "digg_count": stats.get("diggCount", 0),
                "comment_count": stats.get("commentCount", 0),
                "collect_count": stats.get("collectCount", 0),
                "share_count": stats.get("shareCount", 0),
            },
            "status": {
                "is_delete": bool(status.get("isDelete")),
                "private_status": status.get("privateStatus") or (1 if det.get("isPrivate") is True else 0),
            },
            "mix_info": {"mix_id": _d(mix.get("mixId")), "mix_name": _d(mix.get("mixName"))},
            "music": {"title": _d(music.get("title")), "play_url": {"url_list": _src_list(music.get("playUrl"))}},
            "images": [
                {"url_list": _src_list(im.get("urlList")), "width": _d(im.get("width")), "height": _d(im.get("height"))}
                for im in map(_mapping, det.get("images") or [])
            ],
            "video": {
                "width": _d(video.get("width")),
                "height": _d(video.get("height")),
                "play_addr": addr(video.get("playAddr"), video.get("width"), video.get("height"), video.get("dataSize")),
                "bit_rate": [
                    {
                        "bit_rate": _d(b.get("bitRate")),
                        "is_h265": _d(b.get("isH265")),
                        "play_addr": addr(b.get("playAddr"), b.get("width"), b.get("height"), b.get("dataSize")),
                    }
                    for b in video.get("bitRateList") or []
                    if isinstance(b, dict)
                ],
                "origin_cover": {"url_list": _src_list(video.get("originCoverUrlList") or video.get("coverUrlList"))},
            },
        }
    }


def embedded_comment_page(node: dict[str, Any]) -> dict[str, Any] | None:
    """The first comment page embedded beside the Post, in the shape of a comment/list response."""
    c = node.get("comment")
    if not isinstance(c, dict) or not isinstance(c.get("comments"), list):
        return None
    total = _d(c.get("total"))
    cursor = _d(c.get("cursor"))
    return {
        "comments": [
            {
                "cid": _d(x.get("cid")),
                "text": _d(x.get("text")) or "",
                "user": {"nickname": _d((x.get("user") or {}).get("nickname")), "uid": _d((x.get("user") or {}).get("uid"))},
                "digg_count": _d(x.get("diggCount")) or 0,
                "reply_comment_total": _d(x.get("replyCommentTotal")) or _d(x.get("replyTotal")) or 0,
                "create_time": _d(x.get("createTime")),
                "ip_label": _d(x.get("ipLabel")) or "",
            }
            for x in c["comments"]
            if isinstance(x, dict)
        ],
        # The embedded page reports hasMore false even when the scroll API serves more.
        "has_more": bool(_d(c.get("hasMore"))) or (isinstance(total, int) and isinstance(cursor, int) and cursor < total),
        "cursor": cursor,
        "total": total,
    }


# --------------------------------------------------------------------------- session


def _chrome_time_now() -> int:
    """Now, in Chrome's cookie clock: microseconds since 1601-01-01."""
    return int((datetime.now(UTC).timestamp() + 11_644_473_600) * 1_000_000)


def session_state(profile: Path = PROFILE_DIR) -> dict[str, Any]:
    """Whether the Profile holds an unexpired Douyin Session; reads cookie names only, never values."""
    db = next((p for p in (profile / "Default" / "Cookies", profile / "Default" / "Network" / "Cookies") if p.is_file()), None)
    if db is None:
        return {"signed_in": False, "expires": None}
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
        try:
            rows = con.execute(
                "SELECT expires_utc, has_expires FROM cookies WHERE host_key LIKE '%douyin.com' AND name IN (?, ?)",
                SESSION_COOKIES,
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return {"signed_in": False, "expires": None}
    now = _chrome_time_now()
    live = [exp for exp, has_exp in rows if not has_exp or exp > now]
    if not live:
        return {"signed_in": False, "expires": None}
    latest = max(live)
    expires = datetime.fromtimestamp(latest / 1_000_000 - 11_644_473_600, tz=UTC).isoformat() if latest else None
    return {"signed_in": True, "expires": expires}


def session_source() -> str | None:
    """Where the Profile's live Session came from: "env" (imported from SESSION_ENV), "profile" (a Login), or None."""
    if not session_state()["signed_in"]:
        return None
    return "env" if FROM_ENV_MARKER.is_file() else "profile"


def is_douyin_cookie(c: dict[str, Any]) -> bool:
    domain = str(c.get("domain") or "").lstrip(".")
    return domain == "douyin.com" or domain.endswith(".douyin.com")


def encode_session(cookies: list[dict[str, Any]]) -> str:
    """The Douyin cookies as a Playwright storageState, gzip + base64 on one line: what SESSION_ENV holds."""
    state = {"cookies": [c for c in cookies if is_douyin_cookie(c)], "origins": []}
    return base64.b64encode(gzip.compress(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode())).decode()


def decode_session(value: str) -> list[dict[str, Any]]:
    """The Douyin cookies in an exported Session (a Playwright storageState, gzip + base64), or NOT_SIGNED_IN."""
    try:
        state = json.loads(gzip.decompress(base64.b64decode(value.strip(), validate=True)))
    except (ValueError, OSError, EOFError) as exc:  # bad base64, not gzip, or not JSON
        raise env_session_failed("could not be read") from exc
    cookies = state.get("cookies") if isinstance(state, dict) else None
    if not isinstance(cookies, list) or not all(
        isinstance(c, dict) and all(isinstance(c.get(k), str) for k in ("name", "value", "domain", "path")) for c in cookies
    ):
        raise env_session_failed("could not be read")
    return [c for c in cookies if is_douyin_cookie(c)]


def has_live_session(cookies: list[dict[str, Any]]) -> bool:
    """Like session_state, for a storageState's cookies: an expiry of -1 means none."""
    now = datetime.now(UTC).timestamp()
    def live(c: dict[str, Any]) -> bool:
        expires = c.get("expires")
        return isinstance(expires, int | float) and (expires == -1 or expires > now)

    return any(c["name"] in SESSION_COOKIES and c["value"] and live(c) for c in cookies)


CHROME_PATHS = {
    "darwin": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
    "linux": ["/opt/google/chrome/chrome", "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"],
    "win32": [
        os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ],
}


def find_chrome() -> str | None:
    for p in CHROME_PATHS.get(sys.platform, []):
        if Path(p).is_file():
            return p
    return None


# --------------------------------------------------------------------------- browser


def _browser_missing() -> CliError:
    return CliError(
        "BROWSER_MISSING",
        "Neither Google Chrome nor Playwright's bundled Chromium was found.",
        "Ask the user to install Google Chrome (recommended), or run "
        "`uv run --with playwright playwright install chromium`. See references/install.md.",
    )


def _xvfb_missing() -> CliError:
    return CliError(
        "XVFB_MISSING",
        "This command needs a browser window, but there is no display and Xvfb is not installed.",
        "Ask the user to install Xvfb (`apt-get install -y xvfb`) and retry. See references/install.md.",
    )


def no_display() -> CliError:
    return CliError(
        "NO_DISPLAY",
        "`login` opens a window for the user, but this machine has no screen.",
        "Run `login --qr` instead: the user signs in by scanning QR codes you send them. See references/login.md.",
    )


def _xvfb_failed(reason: str) -> CliError:
    return CliError(
        "XVFB_FAILED",
        f"Xvfb is installed but did not start: {reason}.",
        "Retry once. If it repeats, tell the user Xvfb fails on this machine (try `Xvfb -displayfd 1` to see why). "
        "See references/troubleshooting.md.",
    )


@contextlib.contextmanager
def virtual_display(*, headless: bool) -> Generator[str | None]:
    """The X display a headed Chrome should use: None when headless or a screen exists; else a private Xvfb's.

    On Linux with no DISPLAY (a server or cloud container), starts Xvfb on a free display number
    and stops it on exit.
    """
    if headless or not sys.platform.startswith("linux") or os.environ.get("DISPLAY"):
        yield None
        return
    xvfb = shutil.which("Xvfb")
    if not xvfb:
        raise _xvfb_missing()
    read_fd, write_fd = os.pipe()
    try:
        # -displayfd: Xvfb picks a free display number itself and writes it to the pipe once it is ready.
        proc = subprocess.Popen(
            [xvfb, "-displayfd", str(write_fd), "-screen", "0", f"{SCREEN[0]}x{SCREEN[1]}x24", "-nolisten", "tcp"],
            pass_fds=(write_fd,),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        os.close(write_fd)
    try:
        display_number = b""
        while not display_number.endswith(b"\n"):
            if not select.select([read_fd], [], [], XVFB_START_S)[0]:
                raise _xvfb_failed(f"no display within {XVFB_START_S:.0f}s")
            chunk = os.read(read_fd, 16)
            if not chunk:
                raise _xvfb_failed(f"it exited with code {proc.wait()}")
            display_number += chunk
        yield f":{display_number.decode().strip()}"
    finally:
        os.close(read_fd)
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _profile_busy() -> CliError:
    return CliError(
        "PROFILE_BUSY",
        "Another douyin-cli command (or its login window) is using the Profile.",
        "Wait for the other command to finish, or ask the user to close the login window, then retry. "
        "Run douyin-cli commands one at a time.",
    )


async def open_profile(pw: Any, *, headless: bool, proxy: str | None, display: str | None = None) -> Any:
    """Launch Chrome on the Profile, falling back to bundled Chromium; `display` is an X display to show it on."""
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    opts: dict[str, Any] = {
        "headless": headless,
        # Playwright turns Chrome's sandbox off unless asked; Chrome refuses to start sandboxed as root (containers).
        "chromium_sandbox": not (sys.platform.startswith("linux") and os.geteuid() == 0),
        "locale": "zh-CN",
        "viewport": {"width": SCREEN[0], "height": SCREEN[1]},
    }
    if proxy:
        opts["proxy"] = {"server": proxy}
    if display:
        opts["env"] = {**os.environ, "DISPLAY": display}
    chrome = find_chrome()
    # The installed Chrome first, at the path found (Playwright's own "chrome" channel knows only one path per OS).
    launches: list[dict[str, Any]] = [{"executable_path": chrome}, {}] if chrome else [{}, {"channel": "chrome"}]
    last: Exception | None = None
    for launch in launches:
        try:
            return await pw.chromium.launch_persistent_context(str(PROFILE_DIR), **launch, **opts)
        except Exception as exc:  # noqa: BLE001 - classify Playwright's launch failures below
            msg = str(exc)
            if "ProcessSingleton" in msg or "SingletonLock" in msg or "profile directory is already in use" in msg:
                raise _profile_busy() from exc
            last = exc
    raise _browser_missing() from last


@contextlib.asynccontextmanager
async def profile_context(*, headless: bool, proxy: str | None) -> AsyncGenerator[Any]:
    from playwright.async_api import async_playwright

    with virtual_display(headless=headless) as display:
        async with async_playwright() as pw:
            ctx = await open_profile(pw, headless=headless, proxy=proxy, display=display)
            try:
                yield ctx
            finally:
                await ctx.close()


def import_env_session() -> None:
    """Sign the Profile in with the Session in SESSION_ENV, if it is set and the Profile has no live Session."""
    value = os.environ.get(SESSION_ENV, "").strip()
    if not value or session_state()["signed_in"]:
        return
    cookies = decode_session(value)
    if not has_live_session(cookies):
        raise env_session_failed("has expired" if any(c["name"] in SESSION_COOKIES for c in cookies) else "holds no Douyin session")

    async def add_to_profile() -> None:
        async with profile_context(headless=True, proxy=None) as ctx:
            await ctx.add_cookies(cookies)  # closing the context writes them to the Profile

    asyncio.run(add_to_profile())
    FROM_ENV_MARKER.touch()
    if not session_state()["signed_in"]:
        raise env_session_failed("did not sign the Profile in")


async def check_access(page: Any) -> None:
    # Every page loads an invisible verification frame. Only check the page itself.
    title = await page.title()
    if "验证码" in title or "verifycenter" in page.url:
        raise verification_required()
    if urlparse(page.url).path.startswith("/login") or "登录抖音" in title:
        raise not_signed_in()


def check_response_access(body: dict) -> None:
    message = str(body.get("status_msg") or "")
    if "登录" in message or "login" in message.lower():
        raise not_signed_in()
    if "验证" in message or body.get("verify_center_decision_conf"):
        raise verification_required()


class BatchStream:
    """Queue responses at header arrival so asynchronous body reads keep the browser's order."""

    def __init__(self, field: str, id_field: str, endpoint: str = "comment/list", *, headed: bool = False) -> None:
        self.endpoint = endpoint
        self.headed = headed
        self.field = field
        self.id_field = id_field
        self.responses: asyncio.Queue[Any] = asyncio.Queue()
        self.pages: list[dict] = []
        self.seen: set[tuple] = set()
        self.ended = False
        self.unreadable = False
        self.page_streams: list[BatchStream] = []

    def capture(self, response: Any) -> None:
        if not self.ended or self.page_streams:
            self.responses.put_nowait(response)

    def mark_empty_if_idle(self) -> None:
        if not self.unreadable and self.responses.empty() and not self.pages:
            self.ended = True

    def append(self, body: dict, *, embedded: bool = False) -> None:
        ids = tuple(str(row.get(self.id_field) or "") for row in body.get(self.field) or [] if isinstance(row, dict))
        key = (body.get("cursor", body.get("max_cursor")), ids)
        if key not in self.seen:
            self.seen.add(key)
            self.pages.append(body)
            # Embedded comments may underreport has_more. An API end is definitive.
            self.ended = not embedded and not body["has_more"]

    def failure(self) -> CliError:
        return CliError(
            "FETCH_FAILED",
            f"Missing or invalid {self.endpoint} response for batch {len(self.pages) + 1} ({self.field}).",
            "Check the network or --proxy and retry once. See references/troubleshooting.md.",
        )

    async def receive(self, page: Any) -> None:
        while True:
            try:
                response = await asyncio.wait_for(self.responses.get(), 0.4)
                break
            except TimeoutError:
                await check_access(page)
                for other in self.page_streams:
                    if other is not self:
                        await other.drain_prefetch(page)
        if response.status == 401:
            raise not_signed_in()
        if not response.ok:
            raise self.failure()
        body = await response.json()
        if not isinstance(body, dict):
            raise self.failure()
        check_response_access(body)
        if self.ended:  # A late folder response can still carry a challenge, but never more entries.
            return
        if (
            body.get("status_code", 0) != 0
            or body.get("has_more") not in (0, 1)
            or self.field not in body
            or not isinstance(body[self.field], list | None)
        ):
            raise self.failure()
        if not self.unreadable:
            self.append(body)

    def needs_comment_tab(self, last: int, limit: int | None) -> bool:
        return self.responses.empty() and self.needs_more(last, limit)

    def needs_more(self, last: int, limit: int | None) -> bool:
        if self.ended:
            return False
        if not self.pages:
            return True
        if not self.pages[-1]["has_more"]:
            return False
        if limit is None:
            return len(self.pages) < last
        items = selected_items(self.pages, (1, len(self.pages)), self.field, self.id_field)
        return sum(1 for item in items if item.get(self.id_field)) < limit

    async def check_prefetch(self, page: Any) -> None:
        # One folder view prefetches multiple lists. A challenge on any of them stops the whole page.
        if not self.page_streams:
            await self.drain_prefetch(page)
            return
        while pending := [stream for stream in self.page_streams if not stream.responses.empty()]:
            for stream in pending:
                await stream.drain_prefetch(page)

    async def drain_prefetch(self, page: Any) -> None:
        # Never defer a challenge behind the requested page boundary. Other failures
        # matter only when the user asks for the missing batch.
        while not self.responses.empty() and (not self.ended or self.page_streams):
            try:
                async with asyncio.timeout(DETAIL_WAIT_S):
                    await self.receive(page)
            except CliError as exc:
                if exc.code in {"NOT_SIGNED_IN", "VERIFICATION_REQUIRED"}:
                    raise
                self.unreadable = True
            except Exception:  # noqa: BLE001 - a prefetched body can be truncated or evicted
                self.unreadable = True

    async def collect(self, page: Any, last: int, limit: int | None = None) -> list[dict]:
        while True:
            try:
                # Prefetched bodies have independent deadlines. A slow preview must not consume
                # the time allowed for a missing batch of the requested list.
                if self.field != "comments":
                    await self.check_prefetch(page)
                async with asyncio.timeout(DETAIL_WAIT_S):
                    if self.field == "comments":
                        while not self.ended and not self.responses.empty():
                            await self.receive(page)
                    await check_access(page)
                    if any(not stream.responses.empty() for stream in self.page_streams):
                        continue
                    if self.ended or not self.needs_more(last, limit):
                        return self.pages
                    if self.unreadable:
                        raise self.failure()
                    if not self.responses.empty():
                        continue
                    before = len(self.pages)
                    if before:
                        await wait_turn(BATCH_GAP_S)
                        if self.headed:
                            await asyncio.sleep(0.25)
                        if any(not stream.responses.empty() for stream in (self, *self.page_streams)):
                            continue
                        await page.mouse.move(1100 if self.field == "comments" else 640, 600)
                        if self.responses.empty():
                            record_load(counted=self.endpoint != ACCOUNT_TABS["posts"][1])
                            await page.mouse.wheel(0, 4000)
                    while not self.ended and len(self.pages) == before:
                        await self.receive(page)
            except Exception as exc:  # noqa: BLE001 - classify unreadable or missing browser responses
                await check_access(page)
                if isinstance(exc, CliError):
                    raise
                raise self.failure() from exc


class PageTraffic:
    """Only accept responses to requests issued by this navigation's main frame."""

    def __init__(self, page: Any, paths: set[str], receive: Callable[[Any], Any]) -> None:
        self.page = page
        self.paths = paths
        self.receive = receive
        self.pending: dict[int, Any] = {}
        self.documents = 0
        self.loading_document = True
        page.on("framenavigated", self.navigate)
        page.on("request", self.request)
        page.on("response", self.response)
        page.on("requestfailed", self.discard)

    def navigate(self, frame: Any) -> None:
        # Douyin updates history several times while mounting a single tab.
        # Playwright also emits framenavigated for those same-document changes.
        if frame == self.page.main_frame and self.loading_document:
            self.loading_document = False
            self.documents += 1
            self.pending.clear()

    def request(self, request: Any) -> None:
        if request.resource_type == "document":
            with contextlib.suppress(Exception):  # a navigation can precede frame creation
                if request.frame == self.page.main_frame:
                    self.loading_document = True
            return
        if self.loading_document or self.documents != 1:
            return
        url = urlparse(request.url)
        if url.hostname == "www.douyin.com" and url.path.rstrip("/") in self.paths:
            with contextlib.suppress(Exception):  # a service worker request has no frame
                if request.frame == self.page.main_frame:
                    self.pending[id(request)] = request

    def discard(self, request: Any) -> None:
        self.pending.pop(id(request), None)

    def pending_folder(self, folder_id: str) -> bool:
        return any(parse_qs(urlparse(request.url).query).get("collects_id") == [folder_id] for request in self.pending.values())

    def response(self, response: Any) -> Any:
        if self.pending.pop(id(response.request), None) is response.request:
            return self.receive(response)

    def detach(self) -> None:
        self.page.remove_listener("framenavigated", self.navigate)
        self.page.remove_listener("request", self.request)
        self.page.remove_listener("response", self.response)
        self.page.remove_listener("requestfailed", self.discard)
        self.pending.clear()


class PostPage:
    """One Post opened in the Profile; collects the JSON the page fetches for it."""

    def __init__(self, ctx: Any, post_id: str | None) -> None:
        self.ctx = ctx
        self.post_id = post_id
        self.details: dict[str, dict[str, Any]] = {}
        self.comments: dict[str, BatchStream] = defaultdict(lambda: BatchStream("comments", "cid"))
        self.page: Any = None
        self.traffic: PageTraffic | None = None

    async def _on_response(self, resp: Any) -> None:
        parsed = urlparse(resp.url)
        path = parsed.path
        aweme_id = parse_qs(parsed.query).get("aweme_id", [""])[0]
        if "/comment/list" in path:
            self.comments[aweme_id].capture(resp)
            return
        if resp.status == 401:
            self.details[aweme_id] = {"status_msg": "login"}
            return
        try:
            body = await resp.json()
        except Exception:  # noqa: BLE001 - the detail may instead be embedded in the page
            return
        if isinstance(body, dict):
            self.details.setdefault(aweme_id, body)

    async def open(self, url: str) -> dict[str, Any]:
        """Navigate and return the Post's aweme/detail response."""
        check_budget()
        await wait_turn(PAGE_GAP_S)
        record_load()
        self.page = self.ctx.pages[0] if self.ctx.pages else await self.ctx.new_page()
        self.traffic = PageTraffic(self.page, {"/aweme/v1/web/aweme/detail", "/aweme/v1/web/comment/list"}, self._on_response)
        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
        except Exception as exc:  # noqa: BLE001
            raise CliError(
                "FETCH_FAILED",
                f"Could not open {url}: {type(exc).__name__}",
                "Check the network or --proxy, then retry once. See references/troubleshooting.md.",
            ) from exc

        loop = asyncio.get_running_loop()
        start = loop.time()
        while loop.time() < start + DETAIL_WAIT_S:
            await check_access(self.page)
            self.post_id = self.post_id or post_id_from_url(self.page.url)
            if self.post_id and self.post_id in self.details:
                detail = self.details[self.post_id]
                check_response_access(detail)
                return detail
            if self.post_id and loop.time() > start + EMBED_AFTER_S:
                embedded = await self._embedded()
                if embedded:
                    return embedded
            await asyncio.sleep(0.25 if loop.time() < start + EMBED_AFTER_S else 1.0)

        await check_access(self.page)
        if not self.post_id:
            raise CliError(
                "POST_UNAVAILABLE",
                f"The link did not lead to a post (ended at {urlparse(self.page.url).path or '/'}).",
                "Ask the user to check the link opens a post in the Douyin app.",
            )
        raise CliError(
            "FETCH_FAILED",
            f"The post page loaded but never fetched post {self.post_id}.",
            "Retry once; if it repeats, Douyin may have changed its web app. See references/troubleshooting.md.",
        )

    async def _embedded(self) -> dict[str, Any] | None:
        """The Post as embedded in the page's HTML, in API shape; queues its first comment page."""
        try:
            chunks = await self.page.evaluate(
                """(pid) => Array.from(document.scripts, s => s.textContent || '')
                    .filter(t => t.startsWith('self.__pace_f.push(') && t.includes(pid) && t.includes('awemeId'))""",
                self.post_id,
            )
        except Exception:  # noqa: BLE001 - the page may still be navigating
            return None
        node = find_embedded_node(chunks, self.post_id or "")
        if not node:
            return None
        first = embedded_comment_page(node)
        if first and self.post_id:
            self.comments[self.post_id].append(first, embedded=True)
        return embedded_detail(node)

    async def collect_comments(self, limit: int | None, selection: PageRange, count: int | None) -> list[dict]:
        assert self.post_id and self.page
        stream = self.comments[self.post_id]
        if self.post_id in self.details:
            # A detail response and the embedded first batch can coexist.
            await self._embedded()
        last = selection[1]
        if stream.needs_comment_tab(last, limit):
            if count == 0 and not stream.pages:
                return []
            # Some layouts start on related Posts. Switch to 评论(N) only when necessary.
            from playwright.async_api import TimeoutError as PlaywrightTimeout

            tab = self.page.get_by_text(COMMENT_TAB_RE).first
            with contextlib.suppress(PlaywrightTimeout):
                await tab.wait_for(state="visible", timeout=COMMENT_TAB_WAIT_MS)
                if stream.needs_comment_tab(last, limit):
                    await tab.click(timeout=3000)
        return await stream.collect(self.page, last, limit)


async def fetch_post(
    url: str,
    post_id: str | None,
    *,
    comments: int | None,
    selection: PageRange = (1, 1),
    ctx: Any,
    then: Callable[[Any, dict[str, Any]], Awaitable[Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None, Any]:
    """Open the Post in the Profile; return (post, comments or None, result of `then`)."""
    page = PostPage(ctx, post_id)
    try:
        detail = await page.open(url)
        post = parse_post(detail, page.post_id or "", for_download=then is not None)
        got = None
        if comments != 0:
            count = (detail["aweme_detail"].get("statistics") or {}).get("comment_count")
            pages = await page.collect_comments(comments, selection, count)
            got = parse_comments(pages, post["post_id"], comments, selection)
        extra = await then(ctx, post) if then else None
        return post, got, extra
    finally:
        if page.traffic:
            page.traffic.detach()


# --------------------------------------------------------------------------- download

# Name downloads after the format the CDN actually served (Douyin mixes jpeg/webp/heic images
# and mp3/m4a audio); unknown types keep the caller's default extension.
CONTENT_TYPE_EXTS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/avif": ".avif",
    "video/mp4": ".mp4",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
}
DOWNLOAD_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": DOUYIN_HOME,
}

# A fallback fetcher: (url) -> (status, content type, body). The browser session supplies one.
Fallback = Callable[[str], Awaitable[tuple[int, str, bytes]]]


def _ext_for_content_type(content_type: str | None, default_ext: str) -> str:
    mime = (content_type or "").split(";")[0].strip().lower()
    if mime.startswith("text/") or mime in {"application/json", "application/xml"}:
        raise ValueError("unexpected response type " + mime)
    return CONTENT_TYPE_EXTS.get(mime, default_ext)


class MediaFile(NamedTuple):
    kind: str
    stem: str
    extension: str
    urls: list[str]
    position: int | None = None
    text: str | None = None


class FileSelection(NamedTuple):
    media: bool = True
    cover: bool = False
    music: bool = False
    desc: bool = False


def requested_files(post: dict, selection: FileSelection) -> Iterator[MediaFile]:
    pid, sources = post["post_id"], post["media"]
    if selection.media:
        article = post.get("article")
        if article:
            body = article.get("markdown")
            yield MediaFile("article", f"{pid}_article", ".md", [], text=body + "\n" if body and body.strip() else None)
        for n, image in enumerate(sources["images"], 1):
            yield MediaFile("image", f"{pid}_{n:02d}", ".jpg", image["urls"], n)
        if not article and not sources["images"]:
            if post.get("type") == "gallery":
                yield MediaFile("image", f"{pid}_images", "", [])
            else:
                yield MediaFile("video", pid, ".mp4", (sources["video"] or {}).get("urls", []))
    if selection.cover:
        yield MediaFile("cover", f"{pid}_cover", ".jpg", sources["cover"])
    if selection.music:
        yield MediaFile("music", f"{pid}_music", ".mp3", (sources["music"] or {}).get("urls", []))
    if selection.desc:
        caption = post.get("desc")
        yield MediaFile("desc", f"{pid}_desc", ".txt", [], text=caption if isinstance(caption, str) else None)


def checksum(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(path: Path, value: Any) -> None:
    """Publish a complete, private JSON file atomically in its destination directory."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete_on_close=False) as f:
        f.write(json.dumps(value, ensure_ascii=False).encode())
        f.close()
        Path(f.name).replace(path)


class DownloadDirectory:
    def __init__(self, path: Path, overwrite: bool):
        self.path = path.resolve()
        self.path.mkdir(parents=True, exist_ok=True)
        self.record = self.path / ".douyin-downloads.json"
        self.overwrite = overwrite
        try:
            entries = json.loads(self.record.read_text("utf-8")) if self.record.exists() else {}
            if self.record.is_symlink() or not isinstance(entries, dict) or not all(
                self.valid(stem, row) for stem, row in entries.items()
            ):
                raise ValueError
            self.entries = entries
        except (ValueError, OSError):
            self.entries = None

    @staticmethod
    def valid(stem: str, row: dict) -> bool:
        if not isinstance(row, dict) or not isinstance(row.get("post_id"), str) or not POST_ID_RE.fullmatch(row["post_id"]):
            return False
        position = _nonnegative_int(row.get("position"))
        suffixes = {"article": "_article", "desc": "_desc", "music": "_music", "cover": "_cover", "video": ""}
        if position:
            suffixes["image"] = f"_{position:02d}"
        kind = row.get("kind")
        return (
            isinstance(kind, str) and kind in suffixes and stem == row["post_id"] + suffixes[kind]
            and isinstance(row.get("filename"), str) and Path(row["filename"]).stem == stem
            and Path(row["filename"]).name == row["filename"]
            and Path(row["filename"]).suffix in {*CONTENT_TYPE_EXTS.values(), ".md", ".txt"}
            and _nonnegative_int(row.get("bytes")) is not None and isinstance(row.get("sha256"), str)
            and bool(re.fullmatch("[a-f0-9]{64}", row["sha256"]))
        )

    def existing(self, item: MediaFile) -> Path | None:
        if self.entries is None:
            raise ValueError("damaged .douyin-downloads.json")
        if self.overwrite:
            return None
        row = self.entries.get(item.stem)
        if row:
            dest = self.path / row["filename"]
            if dest.is_file() and not dest.is_symlink():
                if dest.stat().st_size != row["bytes"] or checksum(dest) != row["sha256"]:
                    raise ValueError("modified file")
                return dest
        if any(self.path.glob(item.stem + ".*")):
            raise ValueError("unrecognized file")
        return None

    def publish(self, item: MediaFile, part: Path, extension: str) -> Path:
        dest = self.path / (item.stem + extension)
        assert self.entries is not None
        row = {
            "post_id": item.stem.split("_")[0], "kind": item.kind, "position": item.position,
            "filename": dest.name, "bytes": part.stat().st_size, "sha256": checksum(part),
        }
        # Keep the old inode until the new record commits. Both operations are
        # synchronous so another transfer cannot publish against a stale record.
        backup = None
        if self.overwrite and dest.exists():
            backup = part.with_suffix(".previous")
            if not dest.is_file() or dest.is_symlink():
                raise ValueError("not a regular file")
            os.link(dest, backup)
        try:
            if self.overwrite:
                part.replace(dest)
            else:
                os.link(part, dest)  # fail atomically if another file appeared during the transfer
            try:
                write_json(self.record, {**self.entries, item.stem: row})
            except OSError:
                if backup:
                    original, backup = backup, None
                    original.replace(dest)
                else:
                    dest.unlink()
                raise
            self.entries[item.stem] = row
        finally:
            if backup:
                backup.unlink(missing_ok=True)
        return dest


async def transfer(item: MediaFile, part: Path, client: httpx.AsyncClient, fallback: Fallback | None) -> str:
    if item.text is not None:
        part.write_text(item.text, encoding="utf-8")
        return item.extension
    error = "missing text" if item.kind in ("article", "desc") else "no URL available"
    for url in item.urls:
        try:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    error = f"HTTP {response.status_code}"
                    continue
                with part.open("wb") as f:
                    async for chunk in response.aiter_bytes(chunk_size=65536):
                        f.write(chunk)
                if part.stat().st_size:
                    return _ext_for_content_type(response.headers.get("content-type"), item.extension)
                error = "empty response"
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            error = type(exc).__name__
    if fallback and item.urls:
        try:
            status, content_type, body = await fallback(item.urls[0])
            if status == 200 and body:
                part.write_bytes(body)
                return _ext_for_content_type(content_type, item.extension)
            error += f"; browser session: HTTP {status}"
        except CliError:
            raise
        except Exception as exc:  # noqa: BLE001 - keep individual browser transfer errors local to the file
            error += f"; browser session: {type(exc).__name__}"
    raise ValueError(error)


async def save_posts(
    posts: list[tuple[dict, dict]],
    out_dir: Path,
    *,
    selection: FileSelection,
    overwrite: bool = False,
    proxy: str | None = None,
    fallback: Fallback | None = None,
    page: Any = None,
    stream: BatchStream | None = None,
) -> None:
    if not posts:
        return

    async def guard() -> None:
        if page:
            await check_access(page)
        if stream:
            await stream.check_prefetch(page)

    directory = DownloadDirectory(out_dir, overwrite)

    jobs = []
    for post, saved in posts:
        if not POST_ID_RE.fullmatch(post["post_id"]):
            raise post_unavailable(post["post_id"], "invalid Post ID")
        for item in requested_files(post, selection):
            jobs.append((saved, item))

    async def save(item: MediaFile) -> tuple[str, dict]:
        try:
            if item.kind == "image" and item.position is None:
                raise ValueError("missing gallery picture list")
            dest = directory.existing(item)
            group = "reused" if dest else "files"
            if not dest:
                with tempfile.NamedTemporaryFile(dir=directory.path, suffix=".part", delete_on_close=False) as f:
                    f.close()
                    part = Path(f.name)
                    extension = await transfer(item, part, client, fallback)
                    dest = directory.publish(item, part, extension)
            return group, {"kind": item.kind, "path": str(dest), "bytes": dest.stat().st_size}
        except (OSError, ValueError) as exc:
            return "failed", {"kind": item.kind, "name": item.stem + item.extension, "error": str(exc)}

    async with httpx.AsyncClient(headers=DOWNLOAD_HEADERS, follow_redirects=True, timeout=60.0, proxy=proxy) as client:
        finished = 0
        try:
            for group in batched(jobs, 3):
                await guard()
                tasks = [asyncio.create_task(save(item)) for _, item in group]
                try:
                    pending = set(tasks)
                    while pending:
                        _, pending = await asyncio.wait(pending, timeout=0.4)
                        await guard()
                finally:
                    for task in tasks:
                        if not task.done():
                            task.cancel()
                    outcomes = await asyncio.gather(*tasks, return_exceptions=True)
                    for (saved, item), outcome in zip(group, outcomes, strict=True):
                        if not saved:
                            saved.update(output_dir=str(directory.path), files=[], reused=[], failed=[])
                        if isinstance(outcome, BaseException):
                            if not isinstance(outcome, asyncio.CancelledError):
                                raise outcome
                            saved["failed"].append({"kind": item.kind, "name": item.stem + item.extension, "error": "interrupted"})
                        else:
                            key, entry = outcome
                            saved[key].append(entry)
                    finished += len(group)
        except CliError as err:
            for saved, item in jobs[finished:]:
                if saved:
                    saved["failed"].append({"kind": item.kind, "name": item.stem + item.extension, "error": err.code})
            raise


async def download_media(
    post: dict, out_dir: Path, *, save_media: bool = True, save_cover: bool = False,
    save_music: bool = False, save_desc: bool = False, **options: Any,
) -> dict:
    options.setdefault("selection", FileSelection(save_media, save_cover, save_music, save_desc))
    saved = {"output_dir": str(out_dir.resolve()), "files": [], "reused": [], "failed": []}
    try:
        await save_posts([(post, saved)], out_dir, **options)
    except CliError as err:
        err.data = {"post_id": post["post_id"], "download": saved}
        raise
    return saved


def browser_fallback(ctx: Any) -> Fallback:
    async def fetch(url: str) -> tuple[int, str, bytes]:
        resp = await ctx.request.get(url, headers={"Referer": DOUYIN_HOME}, timeout=120_000)
        try:
            return resp.status, resp.headers.get("content-type", ""), await resp.body()
        finally:
            await resp.dispose()

    return fetch


# --------------------------------------------------------------------------- Login by scanning QR codes
#
# `login --qr` signs in on a machine with no screen: headed Chrome under Xvfb shows Douyin's sign-in
# dialog, and the user scans its QR codes with the Douyin app, relayed as PNGs by the agent (docs/adr/0002).


class QrRelay:
    """Turns the sign-in dialog's QR codes into PNGs at fixed paths, and announces each one.

    The login code arrives in passport responses. The face-check code does not: Douyin issues a ticket
    (`face_code_due`) and the page draws the code from it, so the caller hands over its picture (`show_face_code`).
    `announce(event, qr_url)` gets one JSON-able event per new code, plus the URL the code encodes (or None).
    `phase` is "scan" (the login code), "verify" (Douyin asked for 身份验证 after the scan) or "confirmed".
    """

    def __init__(self, out_dir: Path, announce: Callable[[dict[str, Any], str | None], None]) -> None:
        self.out_dir = out_dir
        self.announce = announce
        self.phase = "scan"
        self.showing: str | None = None  # which code is current, by the event that announced it: "qr" or "verify_qr"
        self.expire_time: int | None = None  # of the current code, if known; None once it has been scanned
        self.face_code_due = False

    def stale(self, now: float) -> bool:
        """Whether the current code expired and the page has not fetched the next one: time to reload it."""
        return self.phase != "confirmed" and self.expire_time is not None and now > self.expire_time + QR_STALE_AFTER_S

    def handle(self, path: str, body: dict[str, Any]) -> None:
        data = body.get("data")
        if not isinstance(data, dict):
            return
        # get_qrcode brings the first code; when one expires, check_qrconnect's answer carries the next.
        if isinstance(data.get("qrcode"), str) and isinstance(data.get("expire_time"), int):
            self._login_code(data)
        elif "check_qrconnect" in path and data.get("error_code") == QR_VERIFY_ERROR and self.phase == "scan":
            # The scanned login code is spent. The page may keep polling during the face check and repeat this.
            self.phase, self.showing, self.expire_time = "verify", None, None
        elif "get_auth_ticket" in path and self.phase == "verify" and data.get("auth_ticket"):
            self.face_code_due = True  # 手机刷脸验证 was chosen; the page draws its code from this ticket
        elif "check_qrconnect" in path and data.get("status") == "confirmed":
            self.phase = "confirmed"

    def show_face_code(self, png: bytes) -> None:
        """Publish the face-check code as drawn on the page. Its lifetime is in no response: expires_at is null."""
        self.face_code_due, self.showing, self.expire_time = False, "verify_qr", None
        self._publish(self.out_dir / "verify-qr.png", png, {"event": "verify_qr", "kind": "face", "expires_at": None}, None)

    def _login_code(self, data: dict[str, Any]) -> None:
        self.showing, self.expire_time = "qr", data["expire_time"]
        url = data.get("qrcode_index_url")
        event = {"event": "qr", "expires_at": _iso(data["expire_time"])}
        self._publish(self.out_dir / "qr.png", base64.b64decode(data["qrcode"]), event, url if isinstance(url, str) else None)

    def _publish(self, dest: Path, png: bytes, event: dict[str, Any], url: str | None) -> None:
        part = dest.with_suffix(".part")
        part.write_bytes(png)
        part.replace(dest)  # whoever reads the path never sees half a PNG
        self.announce({**event, "path": str(dest)}, url)


def announce_on_stderr(event: dict[str, Any], qr_url: str | None) -> None:
    """One JSON line for the agent; the code itself in block characters when a person watches the terminal."""
    print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)
    if qr_url and sys.stderr.isatty():
        with contextlib.suppress(ImportError):  # outside `uv run`: the PNG is still there
            import segno

            segno.make(qr_url, error="l").terminal(out=sys.stderr, compact=True)
            sys.stderr.flush()


def verification_not_relayed(page_shot: Path, reason: str) -> CliError:
    return CliError(
        "VERIFICATION_REQUIRED",
        f"{reason}. Screenshot: {page_shot}",
        "Stop and show the user the screenshot. douyin-cli relays only the face check, never an SMS code or "
        "password; the user can try `login --qr` again later. See references/login.md.",
    )


async def _session_token(ctx: Any) -> str | None:
    """The Session cookie's value, held in memory only to tell a new Session from the one the Profile had."""
    values = {c.get("name"): c.get("value") for c in await ctx.cookies(DOUYIN_HOME)}
    return next((values[name] for name in SESSION_COOKIES if values.get(name)), None)


async def _open_home(page: Any) -> None:
    try:
        await page.goto(DOUYIN_HOME, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
    except Exception as exc:  # noqa: BLE001
        raise CliError(
            "FETCH_FAILED",
            f"Could not open {DOUYIN_HOME}: {type(exc).__name__}",
            "Check the network or --proxy, then retry once. See references/troubleshooting.md.",
        ) from exc


# A mouse click at the row's coordinates does nothing; the click has to land on the row element itself,
# the nearest ancestor of the label that the page styles as clickable.
CLICK_ROW_JS = """(label) => {
    const el = [...document.querySelectorAll('body *')].find(e => !e.children.length && e.textContent.trim() === label);
    if (!el) return false;
    let row = el;
    while (row && getComputedStyle(row).cursor !== 'pointer') row = row.parentElement;
    (row || el).click();
    return true;
}"""


async def _choose_face_check(page: Any) -> bool:
    """Pick 手机刷脸验证 on the 身份验证 panel; False if the panel never offers it."""
    loop = asyncio.get_running_loop()
    until = loop.time() + FACE_OPTION_WAIT_S
    while loop.time() < until:
        for frame in page.frames:
            with contextlib.suppress(Exception):  # a frame may be navigating
                if await frame.evaluate(CLICK_ROW_JS, FACE_CHECK_LABEL):
                    return True
        await asyncio.sleep(0.5)
    return False


# The face-check panel is headed 手机刷脸验证, like the row that opened it; its code is the square image near it.
FIND_FACE_CODE_JS = """(label) => {
    const square = (e) => {
        const r = e.getBoundingClientRect();
        return r.width >= 100 && Math.abs(r.width - r.height) < 4 && (e.tagName !== 'IMG' || (e.complete && e.naturalWidth > 0));
    };
    const heading = [...document.querySelectorAll('body *')].find(e => !e.children.length && e.textContent.trim() === label);
    for (let box = heading && heading.parentElement; box; box = box.parentElement) {
        const code = [...box.querySelectorAll('img, canvas, svg')].find(square);
        if (code) return code;
    }
    return null;
}"""


async def _face_code_picture(page: Any) -> bytes | None:
    """The face-check QR code as the page shows it, or None while it is not drawn yet."""
    await asyncio.sleep(0.5)  # let the page draw the code from the ticket that just arrived
    for frame in page.frames:
        with contextlib.suppress(Exception):  # a frame may be navigating
            code = (await frame.evaluate_handle(FIND_FACE_CODE_JS, FACE_CHECK_LABEL)).as_element()
            if code:
                return await code.screenshot()
    return None


async def login_by_scanning(*, proxy: str | None, timeout: float) -> bool:
    """Relay the sign-in dialog's QR codes until Douyin gives the Profile a new Session (True), or `timeout`
    seconds pass (False); VERIFICATION_REQUIRED if Douyin asks for a check douyin-cli does not relay.

    A Profile whose Session Douyin still accepts gets no sign-in dialog: that is True as well."""
    from playwright.async_api import async_playwright

    LOGIN_DIR.mkdir(parents=True, exist_ok=True)
    shot = LOGIN_DIR / "verification.png"
    for old in (LOGIN_DIR / "qr.png", LOGIN_DIR / "verify-qr.png", shot):
        old.unlink(missing_ok=True)
    relay = QrRelay(LOGIN_DIR, announce_on_stderr)

    async def on_response(resp: Any) -> None:
        path = urlparse(resp.url).path
        if "/passport/" not in path:
            return
        try:
            body = await resp.json()
        except Exception:  # noqa: BLE001 - scripts and other bodies that are not JSON
            return
        if isinstance(body, dict):
            relay.handle(path, body)

    async def give_up(page: Any, reason: str) -> NoReturn:
        with contextlib.suppress(Exception):
            await page.screenshot(path=str(shot))
        raise verification_not_relayed(shot, reason)

    try:
        with virtual_display(headless=False) as display:
            async with async_playwright() as pw:
                ctx = await open_profile(pw, headless=False, proxy=proxy, display=display)
                try:
                    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
                    page.on("response", on_response)
                    await _open_home(page)
                    loop = asyncio.get_running_loop()
                    deadline = loop.time() + timeout
                    before = await _session_token(ctx)  # a revoked Session can linger in the Profile
                    opened, prompted, face_code_by = loop.time(), False, None
                    while loop.time() < deadline:
                        token = await _session_token(ctx)
                        if token and token != before:
                            FROM_ENV_MARKER.unlink(missing_ok=True)  # a Session of the Profile's own now
                            return True
                        if relay.face_code_due and (png := await _face_code_picture(page)):
                            relay.show_face_code(png)
                        elif relay.phase == "verify" and relay.showing is None:  # scanned; 身份验证 waits for a choice
                            if face_code_by is None:
                                if not await _choose_face_check(page):
                                    await give_up(page, "Douyin asked for 身份验证 without offering 手机刷脸验证")
                                face_code_by = loop.time() + FACE_CODE_WAIT_S
                            elif loop.time() > face_code_by:
                                await give_up(page, "手机刷脸验证 was chosen but no face-check QR code appeared")
                        elif relay.stale(datetime.now(UTC).timestamp()):
                            # The page stopped renewing the code (or the face-check code ran out): start over.
                            relay = QrRelay(LOGIN_DIR, announce_on_stderr)
                            await _open_home(page)
                            opened, prompted, face_code_by = loop.time(), False, None
                        elif relay.showing is None and not prompted and loop.time() > opened + QR_DIALOG_WAIT_S:
                            if before:
                                return True  # no sign-in dialog for a Profile Douyin still accepts
                            # The dialog usually opens by itself; if not, its button opens it.
                            prompted = True
                            with contextlib.suppress(Exception):
                                await page.get_by_text("登录", exact=True).first.click(timeout=3000)
                        await asyncio.sleep(1)
                    return False
                finally:
                    with contextlib.suppress(Exception):
                        await ctx.close()  # also writes the new cookies to the Profile
    finally:
        for png in (LOGIN_DIR / "qr.png", LOGIN_DIR / "verify-qr.png"):
            png.unlink(missing_ok=True)  # useless once the browser that made them is gone


# --------------------------------------------------------------------------- commands


def cmd_status(args: argparse.Namespace) -> dict[str, Any]:
    try:
        from importlib.metadata import version

        pw_version = version("playwright")
    except Exception:  # noqa: BLE001
        pw_version = None
    loads = read_usage()["loads"]
    return {
        "python_version": sys.version.split()[0],
        "playwright_version": pw_version,
        "chrome": find_chrome(),
        "profile_dir": str(PROFILE_DIR),
        "profile_exists": PROFILE_DIR.is_dir(),
        **session_state(),
        "session_source": session_source(),
        "usage": {"loads_24h": len(loads), "limit": DAILY_LOADS, "resets_at": budget_resets_at(loads)},
        "reads_paused_until": reads_paused_until(),
    }


async def cmd_session_export(args: argparse.Namespace) -> dict[str, Any]:
    """Write the Profile's Session to a file only the user can read; the value itself never reaches stdout."""
    require_session()
    async with profile_context(headless=True, proxy=None) as ctx:
        value = encode_session(await ctx.cookies())
    out = Path(args.out).expanduser()
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        os.fchmod(f.fileno(), 0o600)  # also when the file was already there
        f.write(value + "\n")
    return {"path": str(out.resolve()), "length": len(value)}


async def cmd_login(args: argparse.Namespace) -> dict[str, Any]:
    if args.qr:
        if not await login_by_scanning(proxy=args.proxy, timeout=args.timeout):
            raise CliError(
                "NOT_SIGNED_IN",
                "Login timed out.",
                "Run `login --qr` again and send the user a fresh code once they are ready to scan.",
            )
        return {"profile_dir": str(PROFILE_DIR), **session_state()}
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        raise no_display()
    timed_out = await window_login(proxy=args.proxy, timeout=args.timeout)
    state = session_state()
    if not state["signed_in"]:
        raise CliError(
            "NOT_SIGNED_IN",
            "Login timed out." if timed_out else "The login window closed without a Douyin session.",
            "Run `login` again and have the user sign in before closing the window.",
        )
    if not timed_out:
        save_usage(challenged_at=None)
    return {"profile_dir": str(PROFILE_DIR), **state}


async def window_login(*, proxy: str | None, timeout: float) -> bool:
    """Open a window on douyin.com and wait for the user to close it; True if it was still open at `timeout`."""
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        ctx = await open_profile(pw, headless=False, proxy=proxy)
        try:
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto(DOUYIN_HOME, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
            print(
                "Sign in to Douyin in the window that opened, finish any verification, then close the window.",
                file=sys.stderr,
                flush=True,
            )
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout
            before = token = await _session_token(ctx)
            # On macOS, closing the last window leaves Chrome running, so watch the pages, not the browser.
            while ctx.pages and loop.time() < deadline:
                with contextlib.suppress(Exception):  # the user may be quitting Chrome
                    token = await _session_token(ctx)
                await asyncio.sleep(0.5)
            if token != before:
                FROM_ENV_MARKER.unlink(missing_ok=True)  # the user signed in anew: a Session of the Profile's own
            return bool(ctx.pages)
        finally:
            with contextlib.suppress(Exception):  # the user may have quit Chrome outright
                await ctx.close()


def require_session() -> None:
    if not session_state()["signed_in"]:
        raise not_signed_in()


def download_arguments(args: argparse.Namespace, ctx: Any) -> dict[str, Any]:
    return dict(
        out_dir=Path(args.out).expanduser(),
        selection=FileSelection(media=not args.no_media, cover=args.cover, music=args.music, desc=args.desc),
        overwrite=args.overwrite, proxy=args.proxy,
        fallback=browser_fallback(ctx), page=ctx.pages[0],
    )


async def download_selection(args: argparse.Namespace, ctx: Any, stream: BatchStream, page: Any) -> dict:
    results: list[dict] = []
    summary = dict.fromkeys(("complete", "partial", "failed", "skipped", "new", "reused"), 0)
    missing = dict.fromkeys(args.only or [])

    def select(item: dict, pending: list) -> None:
        pid = str(item.get("aweme_id") or "")
        if args.only and pid not in missing:
            return
        missing.pop(pid, None)
        result: dict = {"post_id": pid or None, "aweme_type": item.get("aweme_type")}
        reason = exclusion(item, getattr(args, "since", None))
        if not reason:
            source = item.get("aweme_type")
            if source == 101:
                reason = "non-Post card"
            elif source not in (VIDEO_TYPE, GALLERY_TYPE, ARTICLE_TYPE, None):
                reason = "UNSUPPORTED_POST"
            elif not POST_ID_RE.fullmatch(pid):
                reason = "missing or invalid Post ID"
            elif args.no_media and not (args.cover or args.music or args.desc):
                reason = "no files requested"
        if reason:
            result.update(status="skipped", reason=reason)
        else:
            post = post_fields(item, partial=True, for_download=True)
            result.update(type=post["type"], download={})
            pending.append((post, result["download"]))
        results.append(result)

    stopped = None
    try:
        for number in range(args.page[0], args.page[1] + 1):
            pages = await stream.collect(page, number)
            pending = []
            for item in selected_items(pages, (number, number), "aweme_list", "aweme_id"):
                select(item, pending)
            await save_posts(pending, stream=stream, **download_arguments(args, ctx))
            if number >= len(pages) and stream.ended:
                break
    except CliError as exc:
        stopped = exc

    completed = []
    for result in results:
        if "download" in result and not result["download"]:
            continue
        if dl := result.get("download"):
            present = dl["files"] or dl["reused"]
            status = ("partial" if present else "failed") if dl["failed"] else "complete"
            result["status"] = status
            summary["new"] += len(dl["files"])
            summary["reused"] += len(dl["reused"])
        completed.append(result)
        summary[result["status"]] += 1
    data = {"summary": summary, "missing_ids": list(missing), "results": completed, "has_more": more_after(stream.pages, args.page[1])}
    if stopped:
        stopped.data = data
        raise stopped
    return data


class ProfileBrowser:
    """Own one persistent context and only the live list on its current page."""

    def __init__(self) -> None:
        self.stack = contextlib.AsyncExitStack()
        self.ctx: Any = None
        self.options: tuple[bool, str | None] | None = None
        self.challenge_until: float | None = None
        self.token = None
        self.listing: AccountPage | None = None

    def forget(self) -> None:
        if self.listing:
            self.listing.detach()
            self.listing = None

    def challenge_resolved(self) -> None:
        """The user cleared the challenge in the open window, or closed the window when done."""
        self.challenge_until = None
        save_usage(challenged_at=None)

    async def close(self) -> None:
        self.forget()
        if self.ctx and self.options and self.options[0] and self.ctx.pages:
            await asyncio.sleep(0.25)
        self.challenge_until = None
        self.ctx = None
        with contextlib.suppress(Exception):  # the user may have quit Chrome
            await self.stack.aclose()

    async def run(self, args: argparse.Namespace) -> dict:
        options = (args.headed, args.proxy)
        try:
            if self.ctx and self.challenge_until:
                if self.ctx.pages:
                    await check_access(self.ctx.pages[0])
                self.challenge_resolved()
            if self.ctx and (options != self.options or not self.ctx.pages or self.token != await _session_token(self.ctx)):
                await self.close()
            reusing = self.ctx is not None
            if not reusing:
                if until := reads_paused_until():
                    err = verification_required()
                    err.message = f"Douyin recently asked for Verification. Reads are paused until {until}, or until `login` completes."
                    raise err
                self.ctx = await self.stack.enter_async_context(profile_context(headless=not args.headed, proxy=args.proxy))
                self.token = await _session_token(self.ctx)
                self.options = options
            if reusing:
                page = self.ctx.pages[0]
                await check_access(page)
                if self.listing and self.listing.matches(page, self.listing.command):
                    await self.listing.batches.check_prefetch(page)
            if args.command not in ACCOUNT_TABS:
                self.forget()
            if args.headed:
                await asyncio.sleep(0.25)
            return await COMMANDS[args.command](args, self)
        except CliError as err:
            if err.code in {"BUDGET_REACHED", "TOO_MANY_PAGES"}:
                raise  # nothing was loaded, so the current list is still good
            self.forget()
            if err.code == "VERIFICATION_REQUIRED":
                if self.ctx:  # a fresh challenge, not a reminder of the last one
                    save_usage(challenged_at=time.time())
                if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
                    err.hint = "Stop here. Verification needs a visible screen. QR Login cannot resolve a read challenge."
                elif self.ctx and self.options and self.options[0]:
                    self.challenge_until = self.challenge_until or asyncio.get_running_loop().time() + LOGIN_TIMEOUT_S
                    err.hint = "Complete Verification in the open window within 15 minutes, then issue a new command."
                    raise
                await self.close()
            elif err.code == "NOT_SIGNED_IN":
                await self.close()
            raise
        except Exception:
            self.forget()
            raise


class AccountPage:
    def __init__(self, page: Any, command: str, *, headed: bool = False) -> None:
        self.page = page
        self.command = command
        self.open_folder: str | None = None
        self.folder_posts: dict[str, BatchStream] = defaultdict(self.folder_stream)
        if command == "folders":
            self.url = f"{DOUYIN_HOME}user/self?showSubTab=favorite_folder&showTab=favorite_collection"
            endpoint = "collects/list"
            self.batches = BatchStream("collects_list", "collects_id_str", endpoint, headed=headed)
            self.batches.page_streams.append(self.batches)
            self.traffic = PageTraffic(page, {"/aweme/v1/web/collects/list", "/aweme/v1/web/collects/video/list"}, self.capture_folder)
        else:
            tab, endpoint, _ = ACCOUNT_TABS[command]
            self.url = f"{DOUYIN_HOME}user/self?showTab={tab}"
            self.batches = BatchStream("aweme_list", "aweme_id", endpoint, headed=headed)
            self.traffic = PageTraffic(page, {f"/aweme/v1/web/{endpoint}"}, self.batches.capture)

    def folder_stream(self) -> BatchStream:
        stream = BatchStream("aweme_list", "aweme_id", "collects/video/list", headed=self.batches.headed)
        stream.page_streams = self.batches.page_streams
        stream.page_streams.append(stream)
        return stream

    def capture_folder(self, response: Any) -> None:
        url = urlparse(response.request.url)
        if url.path.rstrip("/").endswith("/collects/list"):
            self.batches.capture(response)
        elif ids := parse_qs(url.query).get("collects_id"):
            self.folder_posts[ids[0]].capture(response)

    def cached_folder(self, folder_id: str) -> tuple[int, dict] | None:
        pages = self.batches.pages
        for index, folder in enumerate(selected_folders(pages, (1, len(pages)))):
            if folder["folder_id"] == folder_id:
                return index, folder
        return None

    async def select_folder(self, folder_id: str, last: int) -> tuple[dict, BatchStream]:
        number = 1
        while True:
            pages = await self.batches.collect(self.page, number)
            if match := self.cached_folder(folder_id):
                break
            if self.batches.ended:
                raise CliError("FOLDER_NOT_FOUND", "Folder ID absent from this account.", "Check `favorites --folders --refresh`.")
            number = len(pages) + 1

        index, folder = match
        stream = self.folder_posts[folder_id]
        if folder["total"] == 0 and not self.traffic.pending_folder(folder_id):
            stream.mark_empty_if_idle()
        # Douyin prefetches the first batch of each folder. Only open a card to advance it.
        if last > 1 and self.open_folder is None:
            await stream.collect(self.page, 1)
            if stream.needs_more(last, None):
                await wait_turn(BATCH_GAP_S)
                record_load()
                card = self.page.locator('ul[data-e2e="scroll-list"] > li:visible').nth(index)
                try:
                    await card.get_by_text(folder["name"], exact=True).click(timeout=DETAIL_WAIT_S * 1000)
                except Exception as exc:  # noqa: BLE001 - classify page and locator failures
                    await check_access(self.page)
                    raise stream.failure() from exc
                self.open_folder = folder_id
        return folder, stream

    def needs_folder_index(self, folder_id: str | None, last: int) -> bool:
        # The folder detail replaces the cards without changing the URL. Cached batches remain valid,
        # but advancing a different list requires returning to the index before scrolling.
        if not self.open_folder or self.open_folder == folder_id:
            return False
        if not folder_id:
            return self.batches.needs_more(last, None)
        stream = self.folder_posts.get(folder_id)
        return not stream or stream.needs_more(last, None) or self.cached_folder(folder_id) is None

    def matches(self, page: Any, command: str) -> bool:
        return (
            self.command == command and self.page == page and self.url == page.url
            and self.traffic.documents == 1 and not self.traffic.loading_document
        )

    def detach(self) -> None:
        self.traffic.detach()


async def cmd_list(args: argparse.Namespace, browser: ProfileBrowser) -> dict[str, Any]:
    ctx = browser.ctx
    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
    current = browser.listing
    folder_id = getattr(args, "folder", None)
    command = "folders" if getattr(args, "folders", False) or folder_id else args.command
    last = args.page[1]
    fresh = args.refresh or not current or not current.matches(page, command) or current.needs_folder_index(folder_id, last)
    loaded = None if fresh else current.folder_posts.get(folder_id) if folder_id else current.batches
    own_posts = args.command == "posts"
    if not loaded or loaded.needs_more(last, None):
        check_new_batches(last - (len(loaded.pages) if loaded else 0))
        if not own_posts:
            check_budget()
    if fresh:
        browser.forget()
        await wait_turn(PAGE_GAP_S)
        record_load(counted=not own_posts)
        browser.listing = current = AccountPage(page, command, headed=args.headed)
        await page.goto(current.url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
    if command == "folders" and not folder_id:
        pages = await current.batches.collect(page, args.page[1])
        folders = list(selected_folders(pages, args.page))
        return {"returned": len(folders), "folders": folders, "has_more": more_after(pages, args.page[1])}
    folder, stream = await current.select_folder(folder_id, args.page[1]) if folder_id else (None, current.batches)
    if args.download:
        try:
            data = await download_selection(args, ctx, stream, page)
        except CliError as exc:
            if folder and exc.data is not None:
                exc.data["folder"] = folder
            raise
    else:
        pages = await stream.collect(page, args.page[1])
        data = parse_list(pages, args.page, full=args.full, my_posts=args.command == "posts", since=getattr(args, "since", None))
    if folder:
        data["folder"] = folder
    return data


async def cmd_read(args: argparse.Namespace, browser: ProfileBrowser) -> dict[str, Any]:
    url, post_id = resolve_target(args.target)
    limit = None if args.comments is None else max(0, min(args.comments, MAX_COMMENTS))
    post, comments, _ = await fetch_post(url, post_id, comments=limit, ctx=browser.ctx)
    return {"post": post, **({"comments": comments} if comments is not None else {})}


async def cmd_comments(args: argparse.Namespace, browser: ProfileBrowser) -> dict[str, Any]:
    url, post_id = resolve_target(args.target)
    limit = None if args.limit is None else max(1, min(args.limit, MAX_COMMENTS))
    check_new_batches(args.page[1])
    _, comments, _ = await fetch_post(url, post_id, comments=limit, selection=args.page, ctx=browser.ctx)
    return comments or parse_comments([], post_id or "", limit)


async def cmd_download(args: argparse.Namespace, browser: ProfileBrowser) -> dict[str, Any]:
    url, post_id = resolve_target(args.target)

    async def then(ctx: Any, post: dict[str, Any]) -> dict[str, Any]:
        return await download_media(post, **download_arguments(args, ctx))

    post, _, dl = await fetch_post(url, post_id, comments=0, ctx=browser.ctx, then=then)
    return {"post_id": post["post_id"], "type": post["type"], "title": post["title"], "download": dl}


COMMANDS: dict[str, Callable[..., Any]] = {
    "status": cmd_status,
    "login": cmd_login,
    **dict.fromkeys(ACCOUNT_TABS, cmd_list),
    "read": cmd_read,
    "comments": cmd_comments,
    "download": cmd_download,
    "session export": cmd_session_export,
}


def post_ids(raw: str) -> list[str]:
    ids = raw.split(",")
    if not all(POST_ID_RE.fullmatch(pid) and pid.isascii() for pid in ids):
        raise argparse.ArgumentTypeError("Expected comma-separated Post IDs")
    return list(dict.fromkeys(ids))


def download_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-o", "--out", default="./downloads", help="Output directory (default ./downloads).")
    parser.add_argument("--no-media", action="store_true", help="Skip video, images and Article text.")
    parser.add_argument("--cover", action="store_true", help="Also save the cover image.")
    parser.add_argument("--music", action="store_true", help="Also save the audio track.")
    parser.add_argument("--desc", action="store_true", help="Also save the description as a text file.")
    parser.add_argument("--overwrite", action="store_true", help="Replace files only after each replacement is complete.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="douyin.py",
        description="Read-only Douyin reader for AI agents: JSON on stdout, read through a dedicated Chrome Profile.",
    )
    parser.add_argument("--proxy", help="Proxy URL for Chrome and downloads (e.g. http://127.0.0.1:7890).")
    parser.add_argument("--headed", action="store_true", help="Debugging: show the browser window while reading.")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "status",
        help=f"Check Chrome, the Profile, and whether it holds a Douyin session (imported from {SESSION_ENV} if set). Offline.",
    )

    sub.add_parser("close", help="Release the idle Profile browser early (default 2 minutes). Keep the Session.")
    p_login = sub.add_parser("login", help="Open a window on the Profile for the user to sign in or pass verification.")
    p_login.add_argument(
        "--qr",
        action="store_true",
        help="No window: write each sign-in QR code to a PNG and announce it on stderr, for the user to scan with the "
        "Douyin app. For machines with no screen.",
    )
    p_login.add_argument(
        "--timeout",
        type=int,
        default=LOGIN_TIMEOUT_S,
        help="Seconds to wait for the window to close, or for the scan (default %(default)s).",
    )

    for name, (_, _, help_text) in ACCOUNT_TABS.items():
        listing = sub.add_parser(name, help=help_text, description=help_text)
        listing.add_argument("--page", type=page_range, default=(1, 1), metavar="N|A-B", help=PAGE_HELP)
        if name == "favorites":
            view = listing.add_mutually_exclusive_group()
            view.add_argument("--folders", action="store_true", help="List Favorites Folders (收藏夹).")
            view.add_argument("--folder", metavar="ID", help="Read public Posts in this Favorites Folder.")
        if name == "posts":
            listing.add_argument(
                "--since",
                type=beijing_midnight,
                metavar="YYYY-MM-DD",
                help="Only Posts published from midnight in Asia/Shanghai on the selected pages.",
            )
        listing.add_argument("--refresh", action="store_true", help="Discard the current list and fetch it again.")
        download_options(listing)
        if name == "favorites":
            listing.set_defaults(out=None)  # distinguish an explicit -o when listing folders
        listing.add_argument("--download", action="store_true", help="Download the selected public Posts using list Media.")
        listing.add_argument("--only", type=post_ids, metavar="ID,ID", help="Restrict --download to these Post IDs.")
        listing.add_argument("--full", action="store_true", help="Include available Media and Article content from the list.")

    p_session = sub.add_parser("session", help="Carry the Profile's Session to another machine.")
    session_sub = p_session.add_subparsers(dest="action", required=True)
    p_export = session_sub.add_parser(
        "export",
        help=f"Write the Session to a file (mode 600) for the user to paste into {SESSION_ENV}. Prints only its path "
        "and length, never the value.",
    )
    p_export.add_argument("--out", required=True, help="File to write the Session to.")

    target_help = "Douyin Share Text, URL, or 19-digit Post ID."
    p_read = sub.add_parser("read", help="Post metadata plus the first native batch of comments.")
    p_read.add_argument("target", help=target_help)
    p_read.add_argument("--comments", type=int, help=f"Count instead of the first native batch (0 to skip, max {MAX_COMMENTS}).")

    p_comments = sub.add_parser("comments", help="Top-level comments of a Post.")
    p_comments.add_argument("target", help=target_help)
    selection = p_comments.add_mutually_exclusive_group()
    selection.add_argument("--page", type=page_range, default=(1, 1), metavar="N|A-B", help=PAGE_HELP)
    selection.add_argument("--limit", type=int, help=f"Count instead of the first native batch (max {MAX_COMMENTS}).")

    p_dl = sub.add_parser("download", help="Download a video, gallery or Article from its detail page.")
    p_dl.add_argument("target", help=target_help)
    download_options(p_dl)
    return parser


# The CLI holds the command lock through the reply. Only an idle owner accepts a new command.
# A private local socket (Windows named pipe) carries JSON bytes, never pickle or a Chrome port.
OWNER = PROFILE_DIR.parent / "browser.json"
IDLE_SECONDS = 120


@contextlib.contextmanager
def command_lock() -> Generator[None]:
    OWNER.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (OWNER.parent / "command.lock").open("a+b") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise _profile_busy() from exc
        yield


def error_payload(err: CliError) -> dict:
    result: dict = {"error": {"code": err.code, "message": err.message, "hint": err.hint}}
    if err.data is not None:
        result["data"] = err.data
    return result


async def run_connected(conn: Any, browser: ProfileBrowser, args: argparse.Namespace) -> dict:
    task = asyncio.create_task(browser.run(args))
    try:
        while not task.done():
            await asyncio.wait([task], timeout=0.2)
            if conn.poll():  # the client sends a single request, so readability here signals disconnect
                raise EOFError("CLI disconnected")
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def serve(listener: Any) -> None:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def accept() -> None:
        while True:
            try:
                connection = listener.accept()
            except multiprocessing.AuthenticationError:
                continue
            except OSError:
                return
            loop.call_soon_threadsafe(queue.put_nowait, connection)

    threading.Thread(target=accept, daemon=True).start()
    browser = ProfileBrowser()
    deadline = loop.time() + IDLE_SECONDS
    try:
        while loop.time() < deadline:
            try:
                conn = await asyncio.wait_for(queue.get(), timeout=min(1, deadline - loop.time()))
            except TimeoutError:
                if browser.ctx and not browser.ctx.pages:
                    if browser.challenge_until:
                        browser.challenge_resolved()
                    return
                continue
            with conn:
                try:
                    if not conn.poll(5):
                        continue
                    args = argparse.Namespace(**json.loads(conn.recv_bytes()))
                    if args.command == "close":
                        await browser.close()
                        conn.send_bytes(b'{"data":{"closed":true}}')
                        return
                    try:
                        result = {"data": await run_connected(conn, browser, args)}
                    except EOFError:
                        return
                    except CliError as err:
                        result = error_payload(err)
                    except Exception as exc:  # noqa: BLE001 - report a failed command, never replay it
                        await browser.close()
                        result = error_payload(fetch_failure(exc))
                    conn.send_bytes(json.dumps(result).encode())
                except (EOFError, OSError):
                    return
            if not browser.ctx:
                return
            deadline = browser.challenge_until or loop.time() + IDLE_SECONDS
    finally:
        await browser.close()


def start_owner() -> None:
    from multiprocessing.connection import Listener

    key = os.urandom(32)
    with contextlib.ExitStack() as stack:
        if sys.platform == "win32":
            address = rf"\\.\pipe\douyin-{key.hex()[:16]}"
        else:
            directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="douyin-", dir="/tmp"))
            address = f"{directory}/socket"
        listener = stack.enter_context(Listener(address, authkey=key))
        write_json(OWNER, [address, key.hex()])
        try:
            asyncio.run(serve(listener))
        finally:
            if OWNER.exists() and json.loads(OWNER.read_bytes())[0] == address:
                OWNER.unlink(missing_ok=True)


def connect_owner() -> Any:
    from multiprocessing.connection import Client

    try:
        address, key = json.loads(OWNER.read_bytes())
        return Client(address, authkey=bytes.fromhex(key))
    except (FileNotFoundError, ConnectionRefusedError):
        return None


def request_owner(args: argparse.Namespace) -> dict:
    conn = connect_owner()
    if not conn:
        if args.command == "close":
            return {"closed": False}
        child = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--browser-owner"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
        deadline = time.monotonic() + 10
        while not conn:
            if child.poll() is not None or time.monotonic() >= deadline:
                raise CliError("FETCH_FAILED", "Could not start the Profile browser process.", "Check the installation.")
            time.sleep(0.03)
            conn = connect_owner()
    with conn:
        conn.send_bytes(json.dumps(vars(args)).encode())
        result = json.loads(conn.recv_bytes())
    if "error" in result:
        err = CliError(**result["error"])
        err.data = result.get("data")
        raise err
    return result["data"]


async def run_once(args: argparse.Namespace) -> dict:
    browser = ProfileBrowser()
    try:
        return await browser.run(args)
    finally:
        await browser.close()


def execute(cmd: str, args: argparse.Namespace, persistent: bool) -> dict:
    if cmd == "status" and (session_state()["signed_in"] or not os.environ.get(SESSION_ENV)):
        return cmd_status(args)
    with command_lock():
        if cmd == "close":
            return request_owner(args)
        needs_import = bool(os.environ.get(SESSION_ENV)) and not session_state()["signed_in"]
        if cmd in ("login", "session export") or needs_import:
            request_owner(argparse.Namespace(command="close"))
        if cmd != "login":
            import_env_session()
        if cmd == "status":
            return cmd_status(args)
        if cmd in ("login", "session export"):
            return asyncio.run(COMMANDS[cmd](args))
        if hasattr(args, "target"):
            resolve_target(args.target)
        require_session()
        if hasattr(args, "out"):
            args.out = str(Path(args.out).expanduser().resolve())
        return request_owner(args) if persistent else asyncio.run(run_once(args))


def fetch_failure(exc: Exception) -> CliError:
    return CliError(
        "FETCH_FAILED", f"{type(exc).__name__}: {exc}"[:300],
        "Retry once; if it repeats, see references/troubleshooting.md.",
    )


def main(*, persistent: bool = True) -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "favorites":
        if args.folder is not None and not valid_folder_id(args.folder):
            parser.error("--folder expects a numeric Folder ID from --folders")
        if args.folders and (args.out is not None or args.full or args.download or args.no_media or args.cover
                             or args.music or args.desc or args.overwrite or args.only):
            parser.error("--folders accepts only --page and --refresh after favorites")
        if args.out is None:
            args.out = "./downloads"
    if getattr(args, "only", None) and not args.download:
        parser.error("--only requires --download")
    cmd = " ".join(filter(None, (args.command, getattr(args, "action", None))))
    try:
        result = execute(cmd, args, persistent)
    except CliError as err:
        emit_error(cmd, err)
    except KeyboardInterrupt:
        # Ctrl-C is a fine way to end `login`: report the session as it stands.
        if cmd == "login" and session_state()["signed_in"]:
            emit_json({"ok": True, "command": cmd, "data": {"profile_dir": str(PROFILE_DIR), **session_state()}})
        emit_error(cmd, CliError("INTERRUPTED", "Stopped with Ctrl-C.", "Run the command again when ready."))
    except ImportError as exc:
        emit_error(
            cmd,
            CliError("DEPENDENCY_ERROR", f"Missing dependency: {exc}", "Run through `uv run`. See references/install.md."),
        )
    except Exception as exc:  # noqa: BLE001 - every failure still answers in JSON
        emit_error(cmd, fetch_failure(exc))
    emit_json({"ok": True, "command": cmd, "data": result})


if __name__ == "__main__":
    if sys.argv[1:] == ["--browser-owner"]:
        start_owner()
    else:
        main()
