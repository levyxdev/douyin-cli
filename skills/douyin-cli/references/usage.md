# Usage Guide

## Accepted Inputs

`read`, `comments` and `download` take any of these as `<target>`:

- Share text copied from the Douyin app (the link inside is used)
- Short link: `https://v.douyin.com/xxxxxxxx/`
- Web URL: `https://www.douyin.com/video/<id>`, `/note/<id>`, `/article/<id>`, or any URL with `?modal_id=<id>`
- Bare 19-digit Post ID

## `read`: metadata + comments

```bash
uv run <skill-dir>/scripts/douyin.py read "<target>"                # + first 20 comments
uv run <skill-dir>/scripts/douyin.py read "<target>" --comments 0   # metadata only
```

`data.post`:

- `post_id`, `url`, `type` (`video`, `gallery`, or `article` for 抖音文章)
- `title` (Douyin's title field; often empty, especially for galleries; an article's title), `desc` (the full caption, always present), `hashtags`
- `article`: `markdown` (the article's full text) and `read_time_s`, or `null` for videos and galleries
- `ocr_text`: Douyin's own on-screen text recognition, when it provides one (often empty)
- `create_time` (ISO 8601, UTC), `duration_ms` (videos), `region`
- `author`: `nickname`, `uid`, `sec_uid`, `unique_id`
- `stats`: `digg_count`, `comment_count`, `collect_count`, `share_count`
- `mix`: `{id, name}` of the collection it belongs to, or `null`
- `media`: `video` (`urls`, `width`, `height`, `bytes` of the sharpest H.264 rendition, or `null` for galleries and articles), `images` (each `urls`, `width`, `height`: gallery images, or an article's pictures), `cover` (URLs; an article's header image), `music` (`title`, `urls`, or `null`; an article's background music)

Media URLs are watermark-free and expire within hours; use `download` rather than storing them.

`data.comments` (when `--comments` > 0) has the shape below.

## `comments`

```bash
uv run <skill-dir>/scripts/douyin.py comments "<target>" --limit 100
```

Returns the first `--limit` top-level comments (default 20, max 200) in Douyin's order (hot first): `post_id`, `total`, `returned`, `has_more`, and `comments`, each with `cid`, `text`, `author`, `author_uid`, `digg_count`, `reply_count`, `create_time`, `ip_label`. There is no cursor: to see more, ask for a larger `--limit`. `total` also counts replies and folded comments, so `returned` can stay below it with `has_more: false`. Larger limits take longer, since the page loads about 10 comments per scroll.

## `download`

```bash
uv run <skill-dir>/scripts/douyin.py download "<target>" -o ./downloads
uv run <skill-dir>/scripts/douyin.py download "<target>" -o ./downloads --cover --music --desc
uv run <skill-dir>/scripts/douyin.py download "<target>" -o ./downloads --no-media --music   # audio only
```

Files are named `<post_id>.mp4`, `<post_id>_01.webp` … for gallery images or an article's pictures, `<post_id>_article.md` for an article's text, `<post_id>_cover.jpg`, `<post_id>_music.m4a`, and `<post_id>_desc.txt`; extensions follow what the CDN actually served. For an article, the default download is its text and pictures (`--no-media` skips them); its background music comes only with `--music`. `data.download` holds `files` (`kind`: `video`, `image`, `article`, `cover`, `music` or `desc`; `path`; `bytes`) and `failed` (`kind`, `name`, `error`). When the CDN refuses a link, the file is fetched again through the Profile's browser session before it counts as failed.

## Spoken content (transcript)

1. Check `desc` and `ocr_text` first.
2. For the spoken words, download the video (or `--no-media --music`) and pass the saved file to a local speech-to-text tool such as `voxx`, `whisper`, or `faster-whisper`.

## Global options

Place them before the subcommand:

```bash
uv run <skill-dir>/scripts/douyin.py --proxy http://127.0.0.1:7890 read "<target>"
```

- `--proxy <url>`: route Chrome and downloads through a proxy.
- `--headed`: show the browser window while reading (debugging only). On Linux with no display it runs on its own Xvfb ([install.md](install.md#linux-server--cloud-agent)).
