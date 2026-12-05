# Cookie Configuration

Douyin's web endpoints (especially video detail and comment list endpoints) enforce `a_bogus` request signing and a valid browser session cookie. Without a cookie, requests typically return empty payloads or HTTP 403.

## Cookie Resolution Order

`scripts/douyin.py` resolves cookies in this priority order:

1. `DOUYIN_COOKIE` environment variable
2. `--config /path/to/conf.yaml`
3. `~/.config/douyin-cli/conf.yaml` (default)
4. `~/.f2/conf.yaml` (fallback if you already use `f2`)
5. `--auto-cookie <browser>` (on-demand browser cookie read)

The script reads the cookie itself, so the raw value stays out of every command an agent runs.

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

The user does these steps themselves; as the agent, show them the steps and wait for them to say it is done.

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

Also for the user to set in their own shell profile or terminal:

```bash
export DOUYIN_COOKIE="..."
uv run <skill-dir>/scripts/douyin.py doctor
```

## Refreshing Expired Cookies

Douyin web cookies expire periodically or when risk control triggers. Re-run `cookie-init --browser <browser>` (or replace the value in `~/.config/douyin-cli/conf.yaml`) and verify with `doctor`.

## Security Rules for Agents

- Keep raw cookie values out of chat, commands, issues, PRs, and committed files: the user enters them only into `conf.yaml` or their own `DOUYIN_COOKIE`.
- Never print, echo, or summarize the contents of `conf.yaml` or `DOUYIN_COOKIE`.
- Only verify presence via `uv run <skill-dir>/scripts/douyin.py doctor` (`cookie_configured: true`).
