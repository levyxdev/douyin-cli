# Installation, Upgrade, and Uninstall

## Prerequisites

- **[`uv`](https://docs.astral.sh/uv/)**: runs the script with its dependencies (Playwright, httpx) in an isolated cache.
- **Google Chrome**: douyin-cli drives the installed Chrome. Without it, it falls back to Playwright's bundled Chromium if that is installed.

## First run

```bash
uv run <skill-dir>/scripts/douyin.py status
```

The first run downloads Python and Playwright into `uv`'s cache (up to a minute); later runs reuse it. Then sign in once with `login` ([login.md](login.md)).

If `uv` is missing:

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Homebrew (macOS)
brew install uv
```

## `BROWSER_MISSING`

Neither Chrome nor a bundled Chromium was found. Ask the user to install Google Chrome from https://www.google.com/chrome/ (recommended). Alternatively install Playwright's Chromium (about 150 MB):

```bash
uv run --with playwright playwright install chromium
```

## `DEPENDENCY_ERROR`

The script ran outside `uv run`, so Playwright or httpx is missing. Run it through `uv run` as above.

## Upgrade

Refresh the cached packages once:

```bash
uv run --upgrade <skill-dir>/scripts/douyin.py status
```

## Uninstall

Uninstalling deletes the Profile, and with it the user's Douyin sign-in, for good. As the agent, list the steps below and run each one only after the user confirms it.

1. Remove the skill (if installed via `npx skills`):
   ```bash
   npx skills remove douyin-cli
   ```
2. Remove the Profile and any config left by older versions:
   ```bash
   rm -rf ~/.config/douyin-cli ~/.cache/douyin-cli
   ```
