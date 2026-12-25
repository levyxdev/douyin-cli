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
- Listing alone never opens detail pages or downloads files. If a task needs more information, choose the relevant Post ID and run a separate `read` or `download`.

### Favorites Folders (收藏夹)

```bash
uv run <skill-dir>/scripts/douyin.py favorites --folders
uv run <skill-dir>/scripts/douyin.py favorites --folder 7100000000000000001 --page 1-2 --full
uv run <skill-dir>/scripts/douyin.py favorites --folder 7100000000000000001 --page 2 --download
```

Plain `favorites` reads all Favorites together. Choose one of these options to narrow the view.

- `--folders` lists folders in Douyin's order. It accepts `--page` and `--refresh`. The result has `returned`, `has_more` and `folders`. Each folder has a string `folder_id`, a `name` and Douyin's reported `total` for the whole folder. The total does not tell you how many public Posts a page will return.
- `--folder ID` looks up that ID across the account's folder list. Use the exact ID even if two names match. All usual Post options apply. Here `--page` selects batches of Posts within that folder. Reads and downloads include the selected folder in `data.folder`.

An empty list or empty folder returns zero entries. An unknown ID returns `FOLDER_NOT_FOUND` after the last folder batch. A failed load returns `FETCH_FAILED`. Use `--refresh` to discard prefetched folder data.

## Download Selection

```bash
uv run <skill-dir>/scripts/douyin.py likes --page 1-3
uv run <skill-dir>/scripts/douyin.py likes --page 1-3 --download --only 7000000000000000001,7000000000000000003 -o ./research
uv run <skill-dir>/scripts/douyin.py favorites --page 2 --download
uv run <skill-dir>/scripts/douyin.py recommendations --download --no-media --desc
uv run <skill-dir>/scripts/douyin.py posts --since 2026-12-01 --page 1-3 --download --cover
```

Add `--download` to an account list of Posts to save public Posts from the selected pages using the Media supplied by that list. `--full` is optional. Use `--only` with comma-separated Post IDs from the list when the user wants specific Posts. Keep the same page range and date filter. If the order changes, the CLI still matches by ID and reports missing IDs. It never extends the range or opens extra detail pages.

Check the batch JSON even when `ok` is true.

- `data.summary` counts Posts by status and files by `new` and `reused`. Check `data.missing_ids` for requested IDs absent from these pages.
- `data.results` follows source order. Each result includes the available `post_id` and `aweme_type`. A `skipped` entry has a `reason`. For attempted Posts inspect `download.files` (new), `download.reused` (verified) and `download.failed` (with reasons).
- `complete` means every requested file is present. `partial` means some are present and others failed. `failed` means no requested file could be saved or verified. A missing Article body counts as a failure even when a requested cover was saved.
- On `NOT_SIGNED_IN` or `VERIFICATION_REQUIRED`, the command stops with `ok: false`. Report the results already in `data` before following the [login guide](login.md). Unseen pages may still contain missing IDs.

Both download commands resolve `-o/--out` (default `./downloads`) from the current invocation's working directory. Each directory has a shared `.douyin-downloads.json` record of successful files. A repeat checks size and SHA-256 for each requested file and fills gaps. Picture numbers refer to original positions, even when an earlier picture couldn't be saved. An explicit `download <target>` can fill a gap using fresh Media from a detail read.

Modified and unrecognized files are protected. Use `--overwrite` to request complete replacements. If the record is damaged, preserve the directory and restore the record from a backup or use a new destination.

## Browser lifetime

```bash
uv run <skill-dir>/scripts/douyin.py likes --refresh
uv run <skill-dir>/scripts/douyin.py close
```

Account lists, `read`, `comments` and downloads share the Profile browser. Subsequent requests for the current list can use prefetched Native Batches. Switching lists or opening a Post clears that page's data. Use `--refresh` on a list for a fresh view. A change of proxy, visibility or Session starts a fresh browser.

The browser closes two minutes after the last command finishes. `close` releases an idle browser sooner and retains the Session. Login can also take over an idle Profile. Wait for active commands, including file transfers, to finish before starting another one. If a command is interrupted, inspect the results before running a new command. The CLI never replays it automatically.

## Pace and limits

Commands wait where needed to leave 2 seconds between page opens and 1 second between scrolls for another batch. This holds across commands and agent sessions.

- One command loads at most 50 new batches (`TOO_MANY_PAGES`). Batches already loaded are free: after `likes --page 1-50`, `likes --page 51-100` continues while the browser is open. Comments start from the first batch every time.
- The Profile has 1,000 page and batch loads in any 24 hours (`BUDGET_REACHED`). `posts` never counts. A command that has started can finish over the limit.
- After `VERIFICATION_REQUIRED`, reads are refused for 30 minutes or until the user [resolves it](login.md#sign-in-or-resolve-verification).

`status` shows `usage` (`loads_24h`, `limit`, and `resets_at` once the limit is reached) and `reads_paused_until`, all without contacting Douyin.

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

Files are named `<post_id>.mp4`, `<post_id>_01.webp` … for gallery images or an article's pictures, `<post_id>_article.md` for an article's text, `<post_id>_cover.jpg`, `<post_id>_music.m4a`, and `<post_id>_desc.txt`; extensions follow what the CDN actually served. For an article, the default download is its text and pictures (`--no-media` skips them); its background music comes only with `--music`. `data.download` holds `files` (`kind`: `video`, `image`, `article`, `cover`, `music` or `desc`; `path`; `bytes`) plus `reused` (same fields) and `failed` (`kind`, `name`, `error`). When the CDN refuses a link, the file is fetched again through the Profile's browser session before it counts as failed.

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
