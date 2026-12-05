# Usage Guide

## Accepted Inputs

Every read/download subcommand accepts any of the following as `<target>`:

- Raw share text copied from the Douyin app (the script automatically extracts the embedded URL)
- Short share link: `https://v.douyin.com/xxxxxxxx/`
- Full web URL: `https://www.douyin.com/video/7123456789012345678` or `/note/...` or `?modal_id=...`
- Bare numeric `aweme_id`: `7123456789012345678`

## Subcommands

### 1. One-Shot Read (`read`) — Best Default for Agents

Fetches metadata, OCR text, stats, and top comments in a single JSON response, with optional media download:

```bash
# Metadata + top 20 comments (no download)
uv run <skill-dir>/scripts/douyin.py read "https://v.douyin.com/xxxx/" --comments 20

# Metadata + top 50 comments + download watermark-free video
uv run <skill-dir>/scripts/douyin.py read "https://v.douyin.com/xxxx/" --comments 50 --download -o ./downloads

# Metadata only via read
uv run <skill-dir>/scripts/douyin.py read "https://v.douyin.com/xxxx/" --comments 0
```

### 2. Metadata Only (`info`)

```bash
uv run <skill-dir>/scripts/douyin.py info "https://v.douyin.com/xxxx/"
```

Key fields in `data`:
- `aweme_id`, `url`, `desc` (title + caption + tags), `hashtags`, `ocr_text` (Douyin's built-in on-screen OCR text), `create_time`, `duration_ms`, `media_type`, `region`
- `author`: `nickname`, `uid`, `sec_user_id`, `unique_id`
- `stats`: `digg_count`, `comment_count`, `collect_count`, `share_count`
- `mix`: `mix_id`, `mix_name`
- `media`: `video_urls` (watermark-free direct URLs), `images` (for photo notes), `cover`, `music_url`

### 3. Comments (`comments`)

```bash
# First 20 comments
uv run <skill-dir>/scripts/douyin.py comments "https://v.douyin.com/xxxx/" --limit 20

# Next page using next_cursor from previous output
uv run <skill-dir>/scripts/douyin.py comments "https://v.douyin.com/xxxx/" --limit 20 --cursor 20
```

Each comment entry contains: `cid`, `text`, `author`, `author_uid`, `digg_count`, `reply_count`, `create_time`, `ip_label`.

### 4. Download (`download`)

```bash
# Watermark-free video or image gallery
uv run <skill-dir>/scripts/douyin.py download "https://v.douyin.com/xxxx/" -o ./downloads

# Include cover image, audio track, and description text file
uv run <skill-dir>/scripts/douyin.py download "https://v.douyin.com/xxxx/" -o ./downloads --cover --music --desc

# Audio only (skip video)
uv run <skill-dir>/scripts/douyin.py download "https://v.douyin.com/xxxx/" -o ./downloads --no-video --music
```

The result's `download` object holds `files` (each saved `path`, `kind`, `bytes`) and `failed` (each item that could not be saved, with its `error`). File extensions follow the format the CDN actually served (for example `.webp` images or `.m4a` audio).

### 5. Reading Spoken Content (Transcript)

1. First check `data.ocr_text` and `data.desc` from `info` / `read` — many Douyin videos already have on-screen captions captured in `ocr_text`.
2. If you need a full spoken-word transcript, download the video (or `--music` track) and pass the saved local file path to a local speech-to-text tool (such as `voxx`, `whisper`, or `faster-whisper`).

### 6. Global Options

Place global options **before** the subcommand:

```bash
uv run <skill-dir>/scripts/douyin.py --config /path/to/conf.yaml --proxy http://127.0.0.1:7890 info "<url>"
```

## Advanced Batch Modes (Native `f2 dy` CLI)

For bulk downloads (author profiles, likes, collections, mixes, live streams), install `f2` (`uv tool install --python 3.12 f2`) and run `f2 dy` directly:

```bash
# Download an author's posts (limit to 10)
f2 dy -c ~/.config/douyin-cli/conf.yaml -M post -u "https://www.douyin.com/user/<sec_user_id>" -o 10 -p ./downloads

# Download a mix/collection
f2 dy -c ~/.config/douyin-cli/conf.yaml -M mix -u "<mix-or-video-url>" -p ./downloads
```
