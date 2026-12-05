# Cookie Configuration

Douyin's web endpoints (especially video detail and comment list endpoints) enforce `a_bogus` request signing and a valid browser session cookie. Without a cookie, requests typically return empty payloads or HTTP 403.

## Cookie Resolution Order

`scripts/douyin.py` resolves cookies in this priority order:

1. `--cookie "<raw>"` CLI flag (one-off use only; avoid in shell history)
2. `DOUYIN_COOKIE` environment variable
3. `--config /path/to/conf.yaml`
4. `~/.config/douyin-cli/conf.yaml` (default)
5. `~/.f2/conf.yaml` (fallback if you already use `f2`)
6. `--auto-cookie <browser>` (on-demand browser cookie read)

## Method 1: Import from a Local Browser (Recommended)

1. Make sure you are signed in to `https://www.douyin.com` in Chrome, Edge, Firefox, Safari, or Brave.
2. Close the browser (some OS/browser combinations lock the cookie SQLite database while running).
3. Run:
   ```bash
   uv run <skill-dir>/scripts/douyin.py cookie-init --browser chrome
   ```
   Supported browsers: `chrome`, `firefox`, `edge`, `opera`, `opera_gx`, `safari`, `chromium`, `brave`, `vivaldi`, `librewolf`.

This writes `~/.config/douyin-cli/conf.yaml` with `0600` permissions and never prints the cookie value to `stdout`. Re-running it replaces the stored cookie, which is how you refresh one.

`COOKIE_IMPORT_FAILED` means the browser's cookie store was locked or the OS Keychain denied access: quit the browser completely and retry, or use Method 2. `COOKIE_NOT_FOUND` means that browser has no `douyin.com` session: log in first.

## Method 2: Manual Setup (`conf.yaml`)

1. Generate a template file:
   ```bash
   uv run <skill-dir>/scripts/douyin.py cookie-init
   ```
   The template never replaces an existing config: if one is there you get `CONFIG_EXISTS`, and you edit that file instead.
2. Open `https://www.douyin.com` in your browser and log in.
3. Open DevTools (`F12`) -> **Network** -> filter for `aweme/v1/web/`.
4. Click any request -> copy the `Cookie` request header value.
5. Paste it into `~/.config/douyin-cli/conf.yaml`:
   ```yaml
   douyin:
     cookie: "PASTE_YOUR_DOUYIN_COOKIE_HERE"
     languages: en_US
   ```
6. Restrict permissions:
   ```bash
   chmod 600 ~/.config/douyin-cli/conf.yaml
   ```

## Method 3: Environment Variable

```bash
export DOUYIN_COOKIE="..."
uv run <skill-dir>/scripts/douyin.py doctor
```

## Refreshing Expired Cookies

Douyin web cookies expire periodically or when risk control triggers. Re-run `cookie-init --browser <browser>` (or replace the value in `~/.config/douyin-cli/conf.yaml`) and verify with `doctor`.

## Security Rules for Agents

- Never ask the user to paste credentials into public issues, PRs, or committed files.
- Never print, echo, or summarize the contents of `conf.yaml` or `DOUYIN_COOKIE`.
- Only verify presence via `uv run <skill-dir>/scripts/douyin.py doctor` (`cookie_configured: true`).
