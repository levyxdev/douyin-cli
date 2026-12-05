# douyin-cli

A lightweight, read-only Douyin (抖音) Agent Skill and JSON CLI wrapper powered by [`f2`](https://github.com/Johnserf-Seed/f2).

Designed for AI coding agents (**Claude Code**, **Codex**, **Antigravity**, and any [Agent Skills](https://agentskills.io)-compatible client) with progressive context disclosure and clean JSON output.

## Features

- **Read video & note metadata**: title/caption (`desc`), hashtags, built-in OCR text (`ocr_text`), author info, stats, and watermark-free media URLs.
- **Fetch comments**: paginated top-level comments with author, likes, reply count, timestamp, and IP region label.
- **Download watermark-free media**: single videos, image galleries, cover images, audio tracks, and description files.
- **Agent-friendly JSON contract**: every command outputs structured JSON (`ok`, `data`, or `error.code` + `hint`), suppressing `f2`'s verbose logs and preventing `logs/` directory pollution in your workspace.
- **Zero-install execution**: uses PEP 723 inline script metadata with `uv run` (automatically selecting Python 3.10–3.13 to avoid `pydantic-core` build issues on Python 3.14+).
- **Progressive context management**: compact `SKILL.md` entry point with dedicated `references/` loaded only when needed (`install.md`, `cookie.md`, `usage.md`, `troubleshooting.md`).
- **Strictly read-only**: no liking, commenting, following, posting, or messaging.

## Install as an Agent Skill

```bash
npx skills add levyxdev/douyin-cli
```

Compatible with Claude Code, Codex, Antigravity, Cursor, and other clients supported by `npx skills`.

## Run the CLI

The skill ships its CLI as one self-contained script; [`uv`](https://docs.astral.sh/uv/) is the only prerequisite. Pick whichever path fits:

```bash
# Installed as a skill (global install path shown; a project install lives in ./.agents/skills)
DOUYIN=~/.agents/skills/douyin-cli/scripts/douyin.py

# Or run straight from GitHub without installing anything
DOUYIN=https://raw.githubusercontent.com/levyxdev/douyin-cli/main/skills/douyin-cli/scripts/douyin.py
```

### 1. Verify environment

```bash
uv run "$DOUYIN" doctor
```

### 2. Configure Douyin Cookie

Log in to `https://www.douyin.com` in your browser, close the browser, and import cookies into `~/.config/douyin-cli/conf.yaml` (`0600` permissions). Re-run it any time to refresh an expired cookie:

```bash
uv run "$DOUYIN" cookie-init --browser chrome
```

Or create a template and paste your cookie manually (the template never overwrites an existing config):

```bash
uv run "$DOUYIN" cookie-init
```

For a one-off run at your own terminal you can also pass `--cookie "<raw cookie>"` before the subcommand. It lands in your shell history, so prefer `conf.yaml` or `DOUYIN_COOKIE`. The skill never has agents use this flag.

### 3. Read a Douyin Video & Comments

```bash
# One-shot read: metadata + OCR + top 20 comments
uv run "$DOUYIN" read "https://v.douyin.com/xxxx/" --comments 20

# Metadata only
uv run "$DOUYIN" info "https://v.douyin.com/xxxx/"

# Comments only
uv run "$DOUYIN" comments "https://v.douyin.com/xxxx/" --limit 20

# Download watermark-free video (unsaved items are listed under "failed")
uv run "$DOUYIN" download "https://v.douyin.com/xxxx/" -o ./downloads
```

## Development

Tests run offline against the CLI's JSON output and a local stand-in for Douyin's CDN:

```bash
uv run --no-project --python 3.12 --with pytest --with f2 pytest tests
```

## Repository Structure

```text
douyin-cli/
├── README.md
├── LICENSE
├── tests/                                # Offline tests (not shipped with the skill)
└── skills/
    └── douyin-cli/
        ├── SKILL.md                      # Compact agent entry point & routing
        ├── references/
        │   ├── install.md                # Setup, uv / Python version notes, upgrade, uninstall
        │   ├── cookie.md                 # Browser import, manual conf.yaml, security rules
        │   ├── usage.md                  # Full subcommands, JSON schema, transcription tips, f2 dy
        │   └── troubleshooting.md        # Error codes, rate limits, signature updates
        └── scripts/
            └── douyin.py                 # Self-contained PEP 723 JSON CLI wrapper
```

## Disclaimer

This project is intended for personal, read-only research, archival, and agent workflow automation. Please respect Douyin's Terms of Service and content creators' copyrights.

## License

[MIT](LICENSE)
