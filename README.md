# douyin-cli

A lightweight, read-only Douyin (抖音) Agent Skill and JSON CLI. It reads Douyin through your installed Chrome on a dedicated, signed-in profile, so Douyin's own web app does the request signing ([why](docs/adr/0001-read-douyin-through-a-real-browser.md)).

Designed for AI coding agents (**Claude Code**, **Codex**, **Antigravity**, and any [Agent Skills](https://agentskills.io)-compatible client) with progressive context disclosure and clean JSON output.

## Features

- **Read posts**: caption, hashtags, author, stats, collection, and watermark-free media URLs for videos and image galleries, and the full text of articles (抖音文章).
- **Browse your account** with `likes`, `favorites`, `recommendations` (Posts you recommended to others) and `posts`.
- **Fetch comments** by native page or by count (up to 200) with author, likes, reply count, timestamp, and IP region label.
- **Download watermark-free media**: the sharpest H.264 video, gallery images, article text as markdown, cover, audio track, and caption text.
- **Agent-friendly JSON contract**: each valid invocation prints `ok` + `data`, or `error.code` + `hint`.
- **Sign in once**: `login` opens a window on a dedicated Chrome profile; your everyday browser is never read. On a server or cloud agent with no screen, `login --qr` relays Douyin's QR codes for you to scan with the Douyin app, and `session export` lets the next cloud container start signed in from the `DOUYIN_CLI_SESSION` environment variable.
- **Zero-install execution**: PEP 723 inline metadata with `uv run`.
- **Strictly read-only**: no liking, commenting, following, posting, or messaging.

## Account risk

douyin-cli reads with your own signed-in account. Automated reads may break [Douyin's rules](https://www.douyin.com/rule/policy) and could get the account restricted. The CLI spaces out its reads, limits them to 1,000 page and batch loads in 24 hours (your own `posts` don't count), and pauses after a verification challenge. These numbers are guesses, because Douyin publishes no thresholds. They reduce the volume but don't remove the risk ([why](docs/adr/0006-pace-reads-and-pause-after-verification.md)).

## Install as an Agent Skill

```bash
npx skills add levyxdev/douyin-cli
```

Compatible with Claude Code, Codex, Antigravity, Cursor, and other clients supported by `npx skills`.

## Run the CLI

The skill ships its CLI as one self-contained script; it needs [`uv`](https://docs.astral.sh/uv/) and Google Chrome. Pick whichever path fits:

```bash
# Installed as a skill (global install path shown; a project install lives in ./.agents/skills)
DOUYIN=~/.agents/skills/douyin-cli/scripts/douyin.py

# Or run straight from GitHub without installing anything
DOUYIN=https://raw.githubusercontent.com/levyxdev/douyin-cli/main/skills/douyin-cli/scripts/douyin.py
```

### 1. Sign in once

```bash
uv run "$DOUYIN" login
```

A Chrome window opens on a dedicated profile (`~/.config/douyin-cli/browser-profile`). Sign in to Douyin, complete any verification, and close the window. With no screen (a server or cloud agent), run `login --qr` and scan the QR codes it writes with the Douyin app ([details](skills/douyin-cli/references/login.md)). Check with:

```bash
uv run "$DOUYIN" status
```

### 2. Read a post

```bash
# Metadata + the first batch of comments
uv run "$DOUYIN" read "https://v.douyin.com/xxxx/"

# Select native pages or request a count (up to 200)
uv run "$DOUYIN" comments "https://v.douyin.com/xxxx/" --page 2-3
uv run "$DOUYIN" comments "https://v.douyin.com/xxxx/" --limit 100

# Download the watermark-free video or gallery (unsaved items are listed under "failed")
uv run "$DOUYIN" download "https://v.douyin.com/xxxx/" -o ./downloads
```

### 3. Browse your account

```bash
uv run "$DOUYIN" likes
uv run "$DOUYIN" favorites --page 2
uv run "$DOUYIN" favorites --folders
uv run "$DOUYIN" favorites --folder 7100000000000000001 --page 1-2
uv run "$DOUYIN" recommendations --page 1-2 --full
uv run "$DOUYIN" posts --since 2026-12-01
```

Each command reads the first batch by default. Douyin chooses the batch size. Use `--full` for available Media and Article content, and `--since` on `posts` to filter the selected pages by publication date in Beijing. Listing alone never opens individual Posts or starts downloads.

Use `favorites --folders` to list your 收藏夹. Pass a returned `folder_id` to `favorites --folder` to browse that folder or add `--download` to save a selection. Plain `favorites` still shows all Favorites together.

### 4. Download a selection

```bash
uv run "$DOUYIN" likes --page 1-3 --download --only 7000000000000000001,7000000000000000003 -o ./research
uv run "$DOUYIN" favorites --page 2 --download
uv run "$DOUYIN" close
```

Use IDs from your list. The CLI saves only matches on the selected pages. Repeat the command to verify saved files and fill gaps. Each output directory has its own `.douyin-downloads.json` record.

Consecutive commands can reuse Chrome and prefetched list pages. Use `--refresh` on a list to fetch current results. Chrome closes after two idle minutes or on `close`, keeping you signed in. See the [usage guide](skills/douyin-cli/references/usage.md).

## Development

Tests run offline against the CLI's JSON output, recorded Douyin responses (`tests/fixtures/`), and a local stand-in for Douyin's CDN:

```bash
uv run --no-project --python 3.12 --with pytest --with httpx --with playwright --with tzdata pytest tests
```

Lint with the rules pinned in `ruff.toml`:

```bash
uvx ruff check .
```

## Repository Structure

```text
douyin-cli/
├── README.md
├── LICENSE
├── GLOSSARY.md                           # Domain terms: Post, Profile, Session, Verification
├── docs/adr/                             # Architecture decisions
├── tests/                                # Offline tests (not shipped with the skill)
└── skills/
    └── douyin-cli/
        ├── SKILL.md                      # Compact agent entry point & routing
        ├── references/
        │   ├── install.md                # Setup, Chrome, Linux servers, upgrade, uninstall
        │   ├── login.md                  # Signing in, the Profile, verification pages
        │   ├── usage.md                  # Full subcommands, JSON fields, transcription tips
        │   └── troubleshooting.md        # Error codes and common issues
        └── scripts/
            └── douyin.py                 # Self-contained PEP 723 JSON CLI (Playwright)
```

## Disclaimer

This project is intended for personal, read-only research, archival, and agent workflow automation. Please respect Douyin's Terms of Service and content creators' copyrights.

## License

[MIT](LICENSE)
