#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = [
#   "f2>=0.0.1.7",
#   "httpx>=0.27.0",
#   "pyyaml>=6.0",
# ]
# ///
"""Lightweight, read-only Douyin CLI wrapper around `f2` designed for AI agents.

Outputs clean JSON to stdout while keeping f2 logs out of agent context.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

CACHE_DIR = Path.home() / ".cache" / "douyin-cli"
DEFAULT_CONFIG_PATHS = [
    Path.home() / ".config" / "douyin-cli" / "conf.yaml",
    Path.home() / ".f2" / "conf.yaml",
]
COOKIE_PLACEHOLDER = "PASTE_YOUR_DOUYIN_COOKIE_HERE"
URL_RE = re.compile(r"https?://[^\s<>\"'\]）)》】]+")
AWEME_ID_RE = re.compile(r"^\d{15,22}$")
SUPPORTED_BROWSERS = (
    "chrome",
    "firefox",
    "edge",
    "opera",
    "opera_gx",
    "safari",
    "chromium",
    "brave",
    "vivaldi",
    "librewolf",
)


def emit_json(payload: dict[str, Any], exit_code: int = 0) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


def emit_error(command: str, code: str, message: str, hint: str) -> None:
    emit_json(
        {
            "ok": False,
            "command": command,
            "error": {
                "code": code,
                "message": message,
                "hint": hint,
            },
        },
        exit_code=1,
    )


def _import_f2() -> dict[str, Any]:
    """Import f2 without creating a `logs/` directory in the caller's CWD."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    orig_cwd = os.getcwd()
    try:
        os.chdir(CACHE_DIR)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            import f2
            from f2.apps.douyin.crawler import DouyinCrawler
            from f2.apps.douyin.handler import DouyinHandler
            from f2.apps.douyin.model import PostComment
            from f2.apps.douyin.utils import AwemeIdFetcher, ClientConfManager
            from f2.utils.utils import get_cookie_from_browser
    finally:
        os.chdir(orig_cwd)

    return {
        "f2": f2,
        "DouyinCrawler": DouyinCrawler,
        "DouyinHandler": DouyinHandler,
        "PostComment": PostComment,
        "AwemeIdFetcher": AwemeIdFetcher,
        "ClientConfManager": ClientConfManager,
        "get_cookie_from_browser": get_cookie_from_browser,
    }


def extract_target(raw_input: str) -> tuple[str | None, str | None]:
    """Return (url, aweme_id) from raw share text, URL, or bare aweme_id."""
    text = raw_input.strip()
    if AWEME_ID_RE.match(text):
        return None, text
    match = URL_RE.search(text)
    if match:
        return match.group(0).rstrip(".,;!?，。；！？"), None
    return None, None


def load_cookie_from_yaml(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""
    # Support both `douyin: {cookie: ...}` (f2 format) and top-level `cookie: ...`
    douyin_cfg = data.get("douyin")
    if isinstance(douyin_cfg, dict) and douyin_cfg.get("cookie"):
        cookie = str(douyin_cfg["cookie"]).strip()
    else:
        cookie = str(data.get("cookie") or "").strip()
    # The `cookie-init` template placeholder is not a cookie.
    return "" if cookie == COOKIE_PLACEHOLDER else cookie


def resolve_cookie(
    explicit_cookie: str | None,
    config_path: str | None,
    auto_browser: str | None,
    f2_mods: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Resolve cookie and return (cookie_value, source_label)."""
    if explicit_cookie:
        return explicit_cookie.strip(), "cli-flag"

    env_cookie = os.environ.get("DOUYIN_COOKIE", "").strip()
    if env_cookie:
        return env_cookie, "env:DOUYIN_COOKIE"

    if config_path:
        p = Path(config_path).expanduser()
        val = load_cookie_from_yaml(p)
        if val:
            return val, f"config:{p}"

    for p in DEFAULT_CONFIG_PATHS:
        val = load_cookie_from_yaml(p)
        if val:
            return val, f"config:{p}"

    if auto_browser and f2_mods is not None:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cookie_val = f2_mods["get_cookie_from_browser"](auto_browser, "douyin.com")
        if cookie_val:
            return str(cookie_val).strip(), f"browser:{auto_browser}"

    return "", "none"


def import_f2_or_exit(command: str) -> dict[str, Any]:
    try:
        return _import_f2()
    except Exception as exc:
        emit_error(
            command,
            "DEPENDENCY_ERROR",
            f"Failed to import f2: {exc}",
            "Read references/install.md to install f2 with Python 3.10-3.13.",
        )


def resolve_cookie_or_exit(command: str, args: argparse.Namespace, f2_mods: dict[str, Any]) -> tuple[str, str]:
    try:
        return resolve_cookie(args.cookie, args.config, args.auto_cookie, f2_mods)
    except Exception as exc:
        # Only the --auto-cookie browser read can raise here.
        emit_error(
            command,
            "COOKIE_IMPORT_FAILED",
            f"Could not read Douyin cookies from {args.auto_cookie}: {exc}",
            "Close the browser and retry, or configure conf.yaml as in references/cookie.md.",
        )


def write_private_file(path: Path, text: str) -> None:
    """Write text to path readable only by the owner, with no world-readable window."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)  # an existing file keeps its old mode otherwise
    except OSError:
        pass
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def build_f2_kwargs(cookie: str, f2_mods: dict[str, Any], proxies: str | None = None) -> dict[str, Any]:
    client_conf = f2_mods["ClientConfManager"]
    headers = dict(client_conf.headers())
    headers.setdefault(
        "User-Agent",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    )
    headers.setdefault("Referer", "https://www.douyin.com/")

    proxy_dict = {"http://": None, "https://": None}
    if proxies:
        proxy_dict = {"http://": proxies, "https://": proxies}

    return {
        "headers": headers,
        "proxies": proxy_dict,
        "cookie": cookie,
        "timeout": 15,
        "max_retries": 3,
        "max_connections": 5,
        "max_tasks": 5,
        "page_counts": 20,
        "max_counts": 0,
        "languages": "en_US",
    }


def _safe_prop(obj: Any, attr: str, default: Any = None) -> Any:
    try:
        val = getattr(obj, attr)
        return default if val is None else val
    except Exception:
        return default


def _format_ts(ts: Any) -> str | None:
    if ts is None or ts == "":
        return None
    if isinstance(ts, (int, float)):
        try:
            return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
        except Exception:
            return str(ts)
    return str(ts)


async def resolve_aweme_id(raw_input: str, f2_mods: dict[str, Any]) -> str:
    url, bare_id = extract_target(raw_input)
    if bare_id:
        return bare_id
    if not url:
        raise ValueError("No valid Douyin URL or aweme_id found in input.")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        aweme_id = await f2_mods["AwemeIdFetcher"].get_aweme_id(url)
    if not aweme_id:
        raise ValueError(f"Could not extract aweme_id from URL: {url}")
    return str(aweme_id)


async def fetch_info_data(aweme_id: str, kwargs: dict[str, Any], f2_mods: dict[str, Any]) -> dict[str, Any]:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        handler = f2_mods["DouyinHandler"](kwargs)
        detail = await handler.fetch_one_video(aweme_id)

    resolved_id = _safe_prop(detail, "aweme_id")
    if not resolved_id:
        raise RuntimeError(
            "Douyin returned empty video metadata. Cookie may be missing/expired or request was rate-limited."
        )

    video_addrs = _safe_prop(detail, "video_play_addr", [])
    if isinstance(video_addrs, str):
        video_addrs = [video_addrs] if video_addrs else []

    images = _safe_prop(detail, "images", [])
    if isinstance(images, str):
        images = [images] if images else []

    hashtags = _safe_prop(detail, "hashtag_names", [])
    if isinstance(hashtags, str):
        hashtags = [hashtags] if hashtags else []

    return {
        "aweme_id": str(resolved_id),
        "url": f"https://www.douyin.com/video/{resolved_id}",
        "desc": _safe_prop(detail, "desc_raw") or _safe_prop(detail, "desc") or "",
        "hashtags": hashtags,
        "ocr_text": _safe_prop(detail, "seo_ocr_content") or "",
        "create_time": _format_ts(_safe_prop(detail, "create_time")),
        "duration_ms": _safe_prop(detail, "duration"),
        "media_type": _safe_prop(detail, "media_type"),
        "aweme_type": _safe_prop(detail, "aweme_type"),
        "region": _safe_prop(detail, "region") or "",
        "author": {
            "nickname": _safe_prop(detail, "nickname_raw") or _safe_prop(detail, "nickname") or "",
            "uid": str(_safe_prop(detail, "uid") or ""),
            "sec_user_id": _safe_prop(detail, "sec_user_id") or "",
            "unique_id": _safe_prop(detail, "unique_id") or "",
            "short_id": _safe_prop(detail, "short_id") or "",
        },
        "stats": {
            "digg_count": _safe_prop(detail, "digg_count", 0),
            "comment_count": _safe_prop(detail, "comment_count", 0),
            "collect_count": _safe_prop(detail, "collect_count", 0),
            "share_count": _safe_prop(detail, "share_count", 0),
            "admire_count": _safe_prop(detail, "admire_count", 0),
        },
        "mix": {
            "mix_id": _safe_prop(detail, "mix_id") or "",
            "mix_name": _safe_prop(detail, "mix_name") or "",
        },
        "media": {
            "video_urls": video_addrs,
            "images": images,
            "cover": _safe_prop(detail, "cover") or "",
            "music_url": _safe_prop(detail, "music_play_url") or "",
        },
    }


async def fetch_comments_data(
    aweme_id: str,
    kwargs: dict[str, Any],
    f2_mods: dict[str, Any],
    limit: int = 20,
    cursor: int = 0,
) -> dict[str, Any]:
    comments: list[dict[str, Any]] = []
    has_more = False
    next_cursor = cursor
    total = None

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        async with f2_mods["DouyinCrawler"](kwargs) as crawler:
            while len(comments) < limit:
                page_size = min(20, limit - len(comments))
                params = f2_mods["PostComment"](
                    aweme_id=aweme_id,
                    cursor=next_cursor,
                    count=page_size,
                )
                resp = await crawler.fetch_post_comment(params)
                if not isinstance(resp, dict):
                    break

                if total is None and resp.get("total") is not None:
                    total = resp.get("total")

                raw_list = resp.get("comments") or []
                if not raw_list:
                    has_more = False
                    break

                for item in raw_list:
                    if not isinstance(item, dict):
                        continue
                    user = item.get("user") or {}
                    comments.append(
                        {
                            "cid": str(item.get("cid") or ""),
                            "text": item.get("text") or "",
                            "author": user.get("nickname") or "",
                            "author_uid": str(user.get("uid") or ""),
                            "digg_count": item.get("digg_count", 0),
                            "reply_count": item.get("reply_comment_total", 0),
                            "create_time": _format_ts(item.get("create_time")),
                            "ip_label": item.get("ip_label") or "",
                        }
                    )
                    if len(comments) >= limit:
                        break

                has_more = bool(resp.get("has_more"))
                new_cursor = resp.get("cursor")
                if not has_more or new_cursor is None or new_cursor == next_cursor:
                    break
                next_cursor = int(new_cursor)

    return {
        "aweme_id": aweme_id,
        "total": total,
        "returned": len(comments),
        "has_more": has_more,
        "next_cursor": next_cursor,
        "comments": comments,
    }


# Douyin's CDN serves images as webp/jpeg/heic and audio as mp3/m4a; name files after what arrived.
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


def _ext_for(content_type: str | None, default_ext: str) -> str:
    mime = (content_type or "").split(";")[0].strip().lower()
    return CONTENT_TYPE_EXTS.get(mime, default_ext)


async def download_media(
    info: dict[str, Any],
    out_dir: Path,
    headers: dict[str, Any],
    *,
    save_video: bool = True,
    save_cover: bool = False,
    save_music: bool = False,
    save_desc: bool = False,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    aweme_id = info["aweme_id"]
    saved: dict[str, Any] = {"output_dir": str(out_dir.resolve()), "files": [], "failed": []}

    req_headers = {
        "User-Agent": headers.get("User-Agent", "Mozilla/5.0"),
        "Referer": headers.get("Referer", "https://www.douyin.com/"),
    }

    async with httpx.AsyncClient(headers=req_headers, follow_redirects=True, timeout=60.0) as client:
        async def _save_url(urls: list[str], stem: str, default_ext: str, kind: str) -> bool:
            last_error = "no URL available"
            # Stream into a .part file so a broken transfer never leaves a
            # truncated file under the final name.
            part = out_dir / f"{stem}.part"
            for u in urls:
                if not u:
                    continue
                try:
                    async with client.stream("GET", u) as r:
                        if r.status_code != 200:
                            last_error = f"HTTP {r.status_code}"
                            continue
                        dest = out_dir / f"{stem}{_ext_for(r.headers.get('content-type'), default_ext)}"
                        with part.open("wb") as f:
                            async for chunk in r.aiter_bytes(chunk_size=65536):
                                f.write(chunk)
                    part.replace(dest)
                    saved["files"].append(
                        {"kind": kind, "path": str(dest.resolve()), "bytes": dest.stat().st_size}
                    )
                    return True
                except Exception as exc:
                    part.unlink(missing_ok=True)
                    last_error = f"{type(exc).__name__}: {exc}"
                    continue
            saved["failed"].append({"kind": kind, "name": f"{stem}{default_ext}", "error": last_error})
            return False

        if save_video:
            images = info["media"].get("images") or []
            video_urls = info["media"].get("video_urls") or []
            if images:
                for idx, img_url in enumerate(images, start=1):
                    url_list = img_url if isinstance(img_url, list) else [img_url]
                    await _save_url(url_list, f"{aweme_id}_img_{idx:02d}", ".jpg", "image")
            elif video_urls:
                await _save_url(video_urls, aweme_id, ".mp4", "video")

        if save_cover and info["media"].get("cover"):
            cover_val = info["media"]["cover"]
            cover_urls = cover_val if isinstance(cover_val, list) else [cover_val]
            await _save_url(cover_urls, f"{aweme_id}_cover", ".jpg", "cover")

        if save_music and info["media"].get("music_url"):
            music_val = info["media"]["music_url"]
            music_urls = music_val if isinstance(music_val, list) else [music_val]
            await _save_url(music_urls, f"{aweme_id}_music", ".mp3", "music")

    if save_desc:
        desc_path = out_dir / f"{aweme_id}_desc.txt"
        desc_path.write_text(info.get("desc", ""), encoding="utf-8")
        saved["files"].append(
            {"kind": "desc", "path": str(desc_path.resolve()), "bytes": desc_path.stat().st_size}
        )

    return saved


def cmd_doctor(args: argparse.Namespace) -> None:
    f2_mods = import_f2_or_exit("doctor")
    f2_version = getattr(f2_mods["f2"], "__version__", "unknown")
    cookie_val, cookie_source = resolve_cookie_or_exit("doctor", args, f2_mods)
    emit_json(
        {
            "ok": True,
            "command": "doctor",
            "data": {
                "python_version": sys.version.split()[0],
                "f2_version": f2_version,
                "cookie_configured": bool(cookie_val),
                "cookie_source": cookie_source,
                "default_config_path": str(DEFAULT_CONFIG_PATHS[0]),
                "ffmpeg_available": shutil.which("ffmpeg") is not None,
            },
        }
    )


def cmd_cookie_init(args: argparse.Namespace) -> None:
    f2_mods = import_f2_or_exit("cookie-init")
    target = Path(args.out).expanduser()
    # A browser import refreshes the cookie on purpose; a bare template must not
    # replace a config that may already hold a working cookie.
    if not args.browser and target.exists():
        emit_error(
            "cookie-init",
            "CONFIG_EXISTS",
            f"Config already exists: {target}",
            "Edit that file to change the cookie, or run `cookie-init --browser <name>` to refresh it. "
            "See references/cookie.md.",
        )
    target.parent.mkdir(parents=True, exist_ok=True)

    cookie_val = ""
    source = "template"
    if args.browser:
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                cookie_val = str(f2_mods["get_cookie_from_browser"](args.browser, "douyin.com") or "").strip()
            source = f"browser:{args.browser}"
        except Exception as exc:
            emit_error(
                "cookie-init",
                "COOKIE_IMPORT_FAILED",
                f"Could not read Douyin cookies from {args.browser}: {exc}",
                "Close the browser and retry, or follow manual steps in references/cookie.md.",
            )
        if not cookie_val:
            emit_error(
                "cookie-init",
                "COOKIE_NOT_FOUND",
                f"No douyin.com cookies found in {args.browser}.",
                "Log in to https://www.douyin.com in that browser first, then retry. See references/cookie.md.",
            )

    cfg = {
        "douyin": {
            "cookie": cookie_val or COOKIE_PLACEHOLDER,
            "languages": "en_US",
        }
    }
    write_private_file(target, yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True))

    emit_json(
        {
            "ok": True,
            "command": "cookie-init",
            "data": {
                "config_path": str(target.resolve()),
                "cookie_populated": bool(cookie_val),
                "source": source,
            },
        }
    )


async def _run_async_command(args: argparse.Namespace) -> None:
    cmd = args.command
    f2_mods = import_f2_or_exit(cmd)
    cookie_val, cookie_source = resolve_cookie_or_exit(cmd, args, f2_mods)
    if not cookie_val:
        emit_error(
            cmd,
            "MISSING_COOKIE",
            "No Douyin cookie found.",
            "Configure a Douyin cookie via `cookie-init --browser chrome`, `DOUYIN_COOKIE`, or `~/.config/douyin-cli/conf.yaml`. See references/cookie.md.",
        )

    try:
        aweme_id = await resolve_aweme_id(args.target, f2_mods)
    except ValueError as exc:
        emit_error(
            cmd,
            "INVALID_URL",
            str(exc),
            "Pass a valid Douyin share link (https://v.douyin.com/...), video URL, or numeric aweme_id.",
        )

    kwargs = build_f2_kwargs(cookie_val, f2_mods, proxies=args.proxy)

    try:
        if cmd == "info":
            info = await fetch_info_data(aweme_id, kwargs, f2_mods)
            emit_json({"ok": True, "command": cmd, "cookie_source": cookie_source, "data": info})

        elif cmd == "comments":
            comments = await fetch_comments_data(
                aweme_id, kwargs, f2_mods, limit=args.limit, cursor=args.cursor
            )
            emit_json({"ok": True, "command": cmd, "cookie_source": cookie_source, "data": comments})

        elif cmd == "download":
            info = await fetch_info_data(aweme_id, kwargs, f2_mods)
            dl = await download_media(
                info,
                Path(args.out).expanduser(),
                kwargs["headers"],
                save_video=not args.no_video,
                save_cover=args.cover,
                save_music=args.music,
                save_desc=args.desc,
            )
            emit_json(
                {
                    "ok": True,
                    "command": cmd,
                    "cookie_source": cookie_source,
                    "data": {"aweme_id": info["aweme_id"], "desc": info["desc"], "download": dl},
                }
            )

        elif cmd == "read":
            info = await fetch_info_data(aweme_id, kwargs, f2_mods)
            result: dict[str, Any] = {"info": info}
            if args.comments > 0:
                result["comments"] = await fetch_comments_data(
                    aweme_id, kwargs, f2_mods, limit=args.comments, cursor=0
                )
            if args.download:
                result["download"] = await download_media(
                    info,
                    Path(args.out).expanduser(),
                    kwargs["headers"],
                    save_video=True,
                    save_cover=args.cover,
                    save_music=args.music,
                    save_desc=args.desc,
                )
            emit_json({"ok": True, "command": cmd, "cookie_source": cookie_source, "data": result})

    except Exception as exc:
        msg = str(exc)
        code = "FETCH_FAILED"
        hint = "Check references/troubleshooting.md. If data is empty or 403, refresh your Douyin cookie (references/cookie.md)."
        if "403" in msg or "cookie" in msg.lower() or "empty" in msg.lower():
            code = "AUTH_OR_BLOCKED"
        emit_error(cmd, code, msg, hint)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="douyin.py",
        description="Read-only Douyin CLI wrapper around f2 with structured JSON output for AI agents.",
    )
    parser.add_argument("-c", "--config", help="Path to conf.yaml containing Douyin cookie.")
    parser.add_argument("-k", "--cookie", help="Raw Douyin cookie string (prefer conf.yaml or DOUYIN_COOKIE).")
    parser.add_argument(
        "--auto-cookie",
        choices=SUPPORTED_BROWSERS,
        help="Read Douyin cookies directly from a local browser.",
    )
    parser.add_argument("--proxy", help="Optional HTTP/HTTPS proxy URL (e.g. http://127.0.0.1:7890).")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Check Python, f2, cookie status, and ffmpeg.")

    p_init = sub.add_parser("cookie-init", help="Create ~/.config/douyin-cli/conf.yaml (optionally import from browser).")
    p_init.add_argument("--browser", choices=SUPPORTED_BROWSERS, help="Browser to import douyin.com cookies from.")
    p_init.add_argument("--out", default=str(DEFAULT_CONFIG_PATHS[0]), help="Target config file path.")

    p_info = sub.add_parser("info", help="Fetch video/note metadata, OCR text, stats, and watermark-free URLs.")
    p_info.add_argument("target", help="Douyin share text, URL, or numeric aweme_id.")

    p_comments = sub.add_parser("comments", help="Fetch top-level comments for a Douyin video.")
    p_comments.add_argument("target", help="Douyin share text, URL, or numeric aweme_id.")
    p_comments.add_argument("--limit", type=int, default=20, help="Max comments to fetch (default: 20).")
    p_comments.add_argument("--cursor", type=int, default=0, help="Pagination cursor (default: 0).")

    p_dl = sub.add_parser("download", help="Download watermark-free video or image gallery.")
    p_dl.add_argument("target", help="Douyin share text, URL, or numeric aweme_id.")
    p_dl.add_argument("-o", "--out", default="./downloads", help="Output directory (default: ./downloads).")
    p_dl.add_argument("--no-video", action="store_true", help="Skip downloading video/images.")
    p_dl.add_argument("--cover", action="store_true", help="Also save cover image.")
    p_dl.add_argument("--music", action="store_true", help="Also save audio track.")
    p_dl.add_argument("--desc", action="store_true", help="Also save description text file.")

    p_read = sub.add_parser("read", help="One-shot agent command: info + optional comments + optional download.")
    p_read.add_argument("target", help="Douyin share text, URL, or numeric aweme_id.")
    p_read.add_argument("--comments", type=int, default=20, help="Number of comments to fetch (0 to skip, default: 20).")
    p_read.add_argument("--download", action="store_true", help="Also download watermark-free media.")
    p_read.add_argument("-o", "--out", default="./downloads", help="Output directory when --download is set.")
    p_read.add_argument("--cover", action="store_true", help="Also save cover when --download is set.")
    p_read.add_argument("--music", action="store_true", help="Also save audio track when --download is set.")
    p_read.add_argument("--desc", action="store_true", help="Also save description text when --download is set.")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "doctor":
        cmd_doctor(args)
    elif args.command == "cookie-init":
        cmd_cookie_init(args)
    else:
        asyncio.run(_run_async_command(args))


if __name__ == "__main__":
    main()
