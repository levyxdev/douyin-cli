# Troubleshooting

## Error Codes

| `error.code` | Likely Cause | Action |
|---|---|---|
| `DEPENDENCY_ERROR` | `f2` failed to import or incompatible Python version | Follow [install.md](install.md) and ensure Python 3.10–3.13 (`uv run` handles this automatically). |
| `MISSING_COOKIE` | No cookie in CLI flags, `DOUYIN_COOKIE`, or `conf.yaml` | Follow [cookie.md](cookie.md) to run `cookie-init` or configure `conf.yaml`. |
| `COOKIE_IMPORT_FAILED` | Browser cookie database is locked or OS Keychain denied access | Close the target browser completely and retry `cookie-init --browser <name>`, or use Method 2 (manual copy) in [cookie.md](cookie.md). |
| `CONFIG_EXISTS` | `cookie-init` without `--browser` found a config already in place | Edit that file, or refresh it with `cookie-init --browser <name>`. The template never overwrites. |
| `COOKIE_NOT_FOUND` | Browser has no `douyin.com` session | Log in to `https://www.douyin.com` in that browser first, then retry. |
| `INVALID_URL` | Input has no recognizable Douyin link or numeric `aweme_id` | Ask the user for a full `v.douyin.com` / `douyin.com` URL or 19-digit `aweme_id`. |
| `AUTH_OR_BLOCKED` | Cookie expired, Douyin captcha/risk control triggered, or video is private/deleted | Do not loop retries. Ask the user to open `douyin.com` in their browser to verify the video is accessible and refresh the cookie. |
| `FETCH_FAILED` | Network timeout, proxy issue, or upstream Douyin API change | Check connectivity/proxy, or upgrade `f2` (`uv run --upgrade <skill-dir>/scripts/douyin.py doctor`). |

## Common Issues

### 1. `pydantic-core` fails to build with Rust / PyO3 error
- **Cause**: Running with Python 3.14+. `f2` pins `pydantic==2.9.2` (`pydantic-core==2.23.4`), whose PyO3 version supports up to Python 3.13.
- **Fix**: Use `uv run <skill-dir>/scripts/douyin.py ...` (which reads `requires-python = ">=3.10,<3.14"`) or explicitly pass `--python 3.12`.

### 2. Empty comments list even when `comment_count > 0`
- **Cause**: Douyin hides comments from unauthenticated or flagged sessions, or the video creator restricted comments.
- **Fix**: Refresh your logged-in `douyin.com` cookie in `~/.config/douyin-cli/conf.yaml`.

### 3. `a_bogus` signature rejected after a Douyin update
- **Cause**: Douyin periodically updates web request signing.
- **Fix**: Upgrade `f2` to the latest release:
  ```bash
  uv run --upgrade <skill-dir>/scripts/douyin.py doctor
  ```

### 4. A download returns `ok: true` but some media is missing
- `data.download.failed` lists each item that could not be saved, with the HTTP status or error. Media URLs are short-lived: re-run `download` to fetch fresh ones. Nothing half-written is left behind.

### 5. `f2` creates a `logs/` folder in the current directory
- `scripts/douyin.py` avoids this automatically by initializing `f2` inside `~/.cache/douyin-cli`.
- If you run raw `f2 dy` commands directly, run them from a dedicated download folder so `logs/` stays out of your git repositories.
