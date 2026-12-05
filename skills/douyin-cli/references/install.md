# Installation, Upgrade, and Uninstall

## Prerequisites

- **[`uv`](https://docs.astral.sh/uv/)** (recommended) — manages isolated Python environments automatically with zero system pollution.
- **Python 3.10–3.13**: `f2` currently pins `pydantic==2.9.2` (`pydantic-core==2.23.4`), which does not have prebuilt wheels for Python 3.14+ and fails to compile with older PyO3. `scripts/douyin.py` declares `requires-python = ">=3.10,<3.14"` in its PEP 723 header so `uv run` automatically picks a compatible Python.

## Option A: Zero-Install via `uv run` (Recommended)

No manual virtual environment or `pip install` is required. Simply run:

```bash
uv run <skill-dir>/scripts/douyin.py doctor
```

On the first run, `uv` downloads a compatible Python (if needed) and prebuilt wheels into its cache, which can take up to a minute; later runs reuse the cache. It prints a JSON health report:

```json
{
  "ok": true,
  "command": "doctor",
  "data": {
    "python_version": "3.12.x",
    "f2_version": "0.0.1.7",
    "cookie_configured": false,
    "cookie_source": "none",
    "default_config_path": "/Users/<you>/.config/douyin-cli/conf.yaml",
    "ffmpeg_available": true
  }
}
```

If `uv` is not installed yet:

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Homebrew (macOS)
brew install uv
```

## Option B: Install Standalone `f2` CLI (Optional)

Install the upstream `f2` CLI globally in an isolated tool environment if you also want batch profile, collection, or live-stream downloads:

```bash
uv tool install --python 3.12 f2
f2 dy --help
```

## Upgrade

- If using `uv run <skill-dir>/scripts/douyin.py`, pass `--upgrade` once to refresh cached packages:
  ```bash
  uv run --upgrade <skill-dir>/scripts/douyin.py doctor
  ```
- If you installed the standalone `f2` CLI:
  ```bash
  uv tool upgrade f2
  ```

## Uninstall

Uninstalling deletes the skill, `f2`, and the saved cookie for good. As the agent, list the steps below and run each one only after the user confirms it.

1. Remove the skill (if installed via `npx skills`):
   ```bash
   npx skills remove douyin-cli
   ```
2. Remove the standalone `f2` tool (if installed):
   ```bash
   uv tool uninstall f2
   ```
3. Remove local configuration and cache directories:
   ```bash
   rm -rf ~/.config/douyin-cli ~/.cache/douyin-cli
   ```
