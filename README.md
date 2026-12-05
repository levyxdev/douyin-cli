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

## Quick Start

### 1. Verify environment

```bash
uv run skills/douyin-cli/scripts/douyin.py doctor
```

### 2. Configure Douyin Cookie

Log in to `https://www.douyin.com` in your browser, close the browser, and import cookies into `~/.config/douyin-cli/conf.yaml` (`0600` permissions):

```bash
uv run skills/douyin-cli/scripts/douyin.py cookie-init --browser chrome
```

Or create a template and paste your cookie manually:

```bash
uv run skills/douyin-cli/scripts/douyin.py cookie-init
```

### 3. Read a Douyin Video & Comments

```bash
# One-shot read: metadata + OCR + top 20 comments
uv run skills/douyin-cli/scripts/douyin.py read "https://v.douyin.com/xxxx/" --comments 20

# Metadata only
uv run skills/douyin-cli/scripts/douyin.py info "https://v.douyin.com/xxxx/"

# Comments only
uv run skills/douyin-cli/scripts/douyin.py comments "https://v.douyin.com/xxxx/" --limit 20

# Download watermark-free video
uv run skills/douyin-cli/scripts/douyin.py download "https://v.douyin.com/xxxx/" -o ./downloads
```

## Repository Structure

```text
douyin-cli/
├── README.md
├── LICENSE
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
