---
name: douyin-cli
description: >-
  Read-only Douyin (抖音) video and comment reader/downloader powered by f2.
  Use when the user shares a Douyin URL or share text (douyin.com, v.douyin.com),
  or asks to read Douyin video metadata (title, description, hashtags, OCR text,
  author, stats), fetch comments, download watermark-free videos/images, or
  install, configure cookies for, troubleshoot, or uninstall this tool.
  Strictly read-only: never post, like, comment, follow, or send messages.
---

# douyin-cli

Lightweight, read-only Douyin reader and watermark-free downloader built on [`f2`](https://github.com/Johnserf-Seed/f2).
The bundled script `scripts/douyin.py` wraps `f2` and prints clean JSON to `stdout` so agent context stays uncluttered.

## Quick Commands

Run from this skill's directory (or pass the resolved path to `scripts/douyin.py`):

```bash
# 1. Check environment and cookie status
uv run scripts/douyin.py doctor

# 2. One-shot read: metadata + OCR text + top 20 comments
uv run scripts/douyin.py read "<douyin-url-or-share-text>" --comments 20

# 3. Metadata only (title/desc, hashtags, OCR, author, stats, media URLs)
uv run scripts/douyin.py info "<douyin-url-or-share-text>"

# 4. Comments only (supports pagination via --cursor and --limit)
uv run scripts/douyin.py comments "<douyin-url-or-share-text>" --limit 20

# 5. Download watermark-free video / image gallery
uv run scripts/douyin.py download "<douyin-url-or-share-text>" -o ./downloads
```

## Progressive Reference Routing

Load only the reference file needed for the current situation:

| Situation | Read |
|---|---|
| First-time setup, `uv` / Python version issues, upgrade, or uninstall | [references/install.md](references/install.md) |
| `MISSING_COOKIE`, expired session, or configuring browser cookies | [references/cookie.md](references/cookie.md) |
| Full flags, JSON schema, spoken-word transcription, or batch `f2 dy` modes | [references/usage.md](references/usage.md) |
| `AUTH_OR_BLOCKED`, empty responses, rate limits, or `a_bogus` errors | [references/troubleshooting.md](references/troubleshooting.md) |

## Error Handling Contract

All commands return JSON with `ok: true` or `ok: false`. When `ok: false`, follow `error.code`:

- `DEPENDENCY_ERROR` -> Read [references/install.md](references/install.md).
- `MISSING_COOKIE` / `COOKIE_NOT_FOUND` -> Read [references/cookie.md](references/cookie.md).
- `AUTH_OR_BLOCKED` / `FETCH_FAILED` -> Stop retrying immediately; read [references/troubleshooting.md](references/troubleshooting.md).
- `INVALID_URL` -> Ask the user for a valid Douyin share link, video URL, or numeric `aweme_id`.

## Guardrails

- **Read-only only**: Never perform write actions (liking, commenting, following, uploading, messaging).
- **Protect credentials**: Never echo, log, or print raw cookie values in responses, and never commit `conf.yaml` to git.
- **No brute-force retries**: On `AUTH_OR_BLOCKED` or rate limits, stop and report the cause rather than looping requests.
- **Keep CWD clean**: Always prefer `scripts/douyin.py` over raw `f2` when reading single posts, as `scripts/douyin.py` prevents `f2` from creating a `logs/` folder in the active workspace.
