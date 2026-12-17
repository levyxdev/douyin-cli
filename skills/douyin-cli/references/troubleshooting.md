# Troubleshooting

## Error Codes

| `error.code` | Cause | Action |
|---|---|---|
| `NOT_SIGNED_IN` | The Profile has no live Douyin session (never signed in, or it expired), or a `login` ended before sign-in | Run `login` in the user's terminal, or `login --qr` with no screen ([login.md](login.md)), then retry. |
| `NO_DISPLAY` | `login` needs a window, but this Linux machine has no screen | Run `login --qr` ([login.md](login.md)). |
| `VERIFICATION_REQUIRED` | Douyin showed a verification page instead of the post, or asked `login --qr` for a check other than the face check | Stop retrying. Run `login`; the user completes the verification in the window; retry once. From `login --qr`: show the user the screenshot its message names, and stop. |
| `PROFILE_BUSY` | Another douyin-cli command or the `login` window is using the Profile | Wait for it to finish (or ask the user to close the window), then retry. Run commands one at a time. |
| `POST_UNAVAILABLE` | The post is private, deleted, region-restricted, or the link led elsewhere | Tell the user. Retrying will not help. |
| `UNSUPPORTED_POST` | The post is neither a video, a gallery nor an article; the message names its `aweme_type` | Tell the user this kind of post is not supported yet. Retrying will not help. |
| `INVALID_URL` | No Douyin link or Post ID in the input | Ask for a `v.douyin.com` / `douyin.com` link or a 19-digit Post ID. |
| `BROWSER_MISSING` | No Google Chrome and no Playwright Chromium | See [install.md](install.md). |
| `XVFB_MISSING` | A command needed a browser window on Linux with no display, and Xvfb is not installed | Ask the user to run `apt-get install -y xvfb`, then retry. See [install.md](install.md). |
| `XVFB_FAILED` | Xvfb is installed but did not start; the message says how it failed | Retry once. If it repeats, tell the user; `Xvfb -displayfd 1` shows why it fails. |
| `DEPENDENCY_ERROR` | Script run outside `uv run` | See [install.md](install.md). |
| `INTERRUPTED` | The command was stopped with Ctrl-C (`login` instead reports the session if the user is signed in) | Run it again when ready. |
| `FETCH_FAILED` | Network or proxy failure, or Douyin changed its web app | Retry once. If it repeats, check connectivity or `--proxy`, then report it to the user. |

## Common Issues

### Fewer comments than `total`
`total` counts replies and folded comments too; `has_more: false` means every visible top-level comment was returned.

### Comments come back empty though `comment_count > 0`
The author may have restricted comments, or the session is flagged. Check `status`; if signed in, open the post with `--headed` to see what the page shows.

### `read` is slow
Each command starts Chrome and loads the post page (about 10–15 s). Comments add about 3 s per 10. Use `--comments 0` when only metadata is needed.

### Old `conf.yaml` / `DOUYIN_COOKIE`
Versions before the Profile stored a cookie in `~/.config/douyin-cli/conf.yaml` or read `DOUYIN_COOKIE`. Neither is used any more; the file can be deleted once the user confirms.
