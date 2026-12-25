# Troubleshooting

## Error Codes

| `error.code` | Cause | Action |
|---|---|---|
| `NOT_SIGNED_IN` | The Profile has no live Session, or the one from `DOUYIN_CLI_SESSION` no longer works (the message names the variable) | [Sign in](login.md#sign-in-or-resolve-verification); for the variable, [renew it](login.md#carry-the-session-to-the-next-cloud-container-douyin_cli_session). |
| `NO_DISPLAY` | `login` needs a window, but this Linux machine has no screen | [Sign in with `login --qr`](login.md#sign-in-with-no-screen-login---qr). |
| `VERIFICATION_REQUIRED` | Douyin showed a challenge, or did recently and reads are still paused (the message says until when) | [Check for Verification](login.md#sign-in-or-resolve-verification). |
| `PROFILE_BUSY` | Another douyin-cli command or the `login` window is using the Profile | Wait for it to finish (or ask the user to close the window), then retry. Run commands one at a time. |
| `BUDGET_REACHED` | The Profile reached 1,000 page and batch loads in 24 hours | Tell the user when reads resume. `posts` still works. |
| `TOO_MANY_PAGES` | `--page` needs more than 50 new batches | Request fewer pages. For an account list, read the earlier range first and continue before the browser closes. |
| `POST_UNAVAILABLE` | The post is private, deleted, region-restricted, or the link led elsewhere | Tell the user. Retrying will not help. |
| `FOLDER_NOT_FOUND` | The signed-in account's folder list ended without that Folder ID | Check `favorites --folders --refresh` and later pages for the current ID. |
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
`total` counts replies and folded comments too; `has_more: false` means no later batch is indicated. A page range can omit earlier comments.

### A page contains fewer Posts than expected
Douyin chooses each batch size. Look at `skipped` for excluded Posts and at each returned Post's `error` for missing data. A timeout while waiting for a requested batch raises `FETCH_FAILED`. An empty selection can also mean the range starts beyond the end or no Posts match `--since`.

### Comments come back empty though `comment_count > 0`
The author may have restricted comments, or the session is flagged. Check `status`. If signed in, follow the [live test steps](login.md#live-tests) to inspect the comment response.

### `read` is slow
The first command starts Chrome. Each `read` still opens the Post page, even with a warm browser. Commands also leave 2 s between page opens and 1 s between batches. Comments add about 3 s per 10. Use `--comments 0` when only metadata is needed.

### Old `conf.yaml` / `DOUYIN_COOKIE`
Versions before the Profile stored a cookie in `~/.config/douyin-cli/conf.yaml` or read `DOUYIN_COOKIE`. Neither is used any more; the file can be deleted once the user confirms.
