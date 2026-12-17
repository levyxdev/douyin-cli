# Installation, Upgrade, and Uninstall

## Prerequisites

- **[`uv`](https://docs.astral.sh/uv/)**: runs the script with its dependencies (Playwright, httpx) in an isolated cache.
- **Google Chrome**: douyin-cli drives the installed Chrome. Without it, it falls back to Playwright's bundled Chromium if that is installed.

## First run

```bash
uv run <skill-dir>/scripts/douyin.py status
```

The first run downloads Python and Playwright into `uv`'s cache (up to a minute); later runs reuse it. Then sign in once with `login`, or `login --qr` on a machine with no screen ([login.md](login.md)).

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

## `XVFB_MISSING`

A command needed a browser window (`--headed`) on Linux with no display, and Xvfb is not installed. Ask the user to install it, then retry:

```bash
apt-get install -y xvfb
```

## Linux server / cloud agent

douyin-cli runs on a Linux machine with no screen (a server, or a cloud agent's container) once these system packages are there:

- **Chrome or Chromium.** douyin-cli looks for `/opt/google/chrome/chrome`, `/usr/bin/google-chrome`, `/usr/bin/chromium` and `/usr/bin/chromium-browser`, in that order, then falls back to Playwright's bundled Chromium. `status` reports the one it found under `chrome` (`null`: bundled Chromium, or none).
- **`xvfb`.** `login --qr` and `--headed` reads start their own Xvfb when `DISPLAY` is unset and stop it when the browser closes; nobody sets `DISPLAY`. Headless reads don't use it.
- **Fonts with CJK glyphs** (`fonts-noto-cjk`), so Douyin's pages render Chinese.

On Debian or Ubuntu (x86_64), as root:

```bash
curl -fsSLO https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
apt-get install -y ./google-chrome-stable_current_amd64.deb xvfb fonts-noto-cjk
```

Google Chrome has no Linux arm64 build: there, use Debian's `chromium` package or Playwright's Chromium. On Ubuntu, the `chromium-browser` package installs a snap, which most containers can't run.

Chrome can't use its sandbox as root, so douyin-cli turns the sandbox off when it runs as root on Linux (usual in containers). Run it as a regular user to keep the sandbox.

A cloud container starts signed out each time. To keep the Session from one to the next, see [`DOUYIN_CLI_SESSION`](login.md#carry-the-session-to-the-next-cloud-container-douyin_cli_session).

### Network

If the environment only reaches an allowlist of hosts, allow:

- `www.douyin.com`, `sso.douyin.com`, `v.douyin.com`
- `*.douyinpic.com`, `*.douyinvod.com`, `*.douyinstatic.com`
- `*.zijieapi.com`, `*.yhgfb-cn-static.com`, `*.bytescm.com`
- `verify.snssdk.com`, `rmc.bytedance.com`

Full network access is simpler: the CDN hosts Douyin serves from vary. No proxy was needed from a cloud IP in testing (December 2026).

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
