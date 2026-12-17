# Usage Guide

## Accepted Inputs

`read`, `comments` and `download` take any of these as `<target>`:

- Share text copied from the Douyin app (the link inside is used)
- Short link: `https://v.douyin.com/xxxxxxxx/`
- Web URL: `https://www.douyin.com/video/<id>`, `/note/<id>`, `/article/<id>`, or any URL with `?modal_id=<id>`
- Bare 19-digit Post ID

## Account lists

```bash
uv run <skill-dir>/scripts/douyin.py likes
uv run <skill-dir>/scripts/douyin.py favorites --page 2
uv run <skill-dir>/scripts/douyin.py recommendations --page 1-2 --full
uv run <skill-dir>/scripts/douyin.py posts --since 2026-12-01 --page 1-3
```

All four commands require a signed-in Profile. They read public Posts the user liked, saved, recommended to others (喜欢 → 推荐 on their own profile), or published, respectively. The personalized home feed is outside these lists.

`--page N` selects a single native batch. `--page A-B` selects an inclusive range starting at 1 or higher. The default is page 1. Douyin controls batch size and order. The CLI traverses earlier batches as needed, counts a repeated delivery only once and keeps each ID in its first batch. Ranges stop at the last available batch. A range beyond the end returns no items. A load failure raises `FETCH_FAILED`. Lists have no `--limit`.

Only `posts` accepts `--since YYYY-MM-DD`. It filters the selected pages by publication time from midnight in Asia/Shanghai, inclusive. It never scans extra pages to fill the results. Timestamps in the output stay in UTC. They do not say when the user liked, saved or recommended a Post.

- `data.returned` counts the entries in `data.posts`. `has_more` reflects Douyin's pagination signal and later batches already received, even if filters remove every match.
- Each summary has `post_id`, `url`, `type`, `title`, `desc`, `author`, `stats`, `create_time`, `duration_ms` and `hashtags`. Only `posts` includes `stats.play_count`. A verified zero stays zero. Unknown counts are `null`.
- `--full` adds the fields from `read` below, including available Media and Article text. A partial or unknown entry keeps useful fields, with `null` for missing data, `aweme_type` for the source type and an item-level `error`. Check `data.skipped` for reasons such as private, deleted or unavailable Posts.
- Listing never opens detail pages or downloads files. If a task needs more information, choose the relevant Post ID and run a separate `read` or `download`.

## `read`: metadata + comments

```bash
uv run <skill-dir>/scripts/douyin.py read "<target>"                # first native batch of comments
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

By default, `data.comments` contains the first native batch in the shape below. `--comments 0` omits it.

## `comments`

```bash
uv run <skill-dir>/scripts/douyin.py comments "<target>"
uv run <skill-dir>/scripts/douyin.py comments "<target>" --page 2-3
uv run <skill-dir>/scripts/douyin.py comments "<target>" --limit 100
uv run <skill-dir>/scripts/douyin.py read "<target>" --comments 10
```

Both commands default to the first native batch of top-level comments, including an embedded batch when present. `comments --page` uses the account list page rules above. To request a count instead, use `comments --limit N` or `read --comments N` (up to 200). `--page` and `--limit` are mutually exclusive.

The result contains `post_id`, `total`, `returned`, `has_more`, and `comments` in Douyin's order, deduplicated by `cid`. Each comment has `cid`, `text`, `author`, `author_uid`, `digg_count`, `reply_count`, `create_time` and `ip_label`. `total` counts replies and folded comments too, so `returned` can stay below it with `has_more: false`.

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
