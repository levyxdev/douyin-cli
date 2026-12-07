# Signing In

douyin-cli reads Douyin through its own Chrome **Profile** at `~/.config/douyin-cli/browser-profile`, separate from the user's everyday Chrome. The Profile keeps the user's Douyin session between runs, the way a browser stays signed in.

## Sign in (or renew)

```bash
uv run <skill-dir>/scripts/douyin.py login
```

1. A Chrome window opens on douyin.com. It shows Chrome's "controlled by automated test software" bar; that is expected.
2. The user signs in (QR code from the Douyin app, or phone number) and completes any verification Douyin shows.
3. The user closes the window (or presses Ctrl-C in the terminal). `login` then prints `signed_in: true` with the session's expiry, or `NOT_SIGNED_IN` if the window closed before sign-in finished.

**Agents:** `login` needs the user at a visible window, so run it in the user's own terminal (a terminal tab your harness drives); with no such tool, give the user the command and wait for them to say it is done. Tell them what to do in the window. Confirm with `status` afterwards. The other commands run headless from any shell.

`login --timeout <seconds>` changes how long it waits for the window to close (default 900).

## Check the session

`status` reads only the names and expiry dates of the Profile's cookies, never their values, and does not contact Douyin:

```json
{"ok": true, "command": "status", "data": {"chrome": "/Applications/Google Chrome.app/...", "profile_exists": true, "signed_in": true, "expires": "2027-02-05T17:10:00+00:00"}}
```

## Verification pages

Douyin sometimes shows a verification page (验证码中间页) instead of a post. The command then returns `VERIFICATION_REQUIRED`. Stop retrying, run `login` so the user can complete the verification in the window, then retry once.

## Sign out

Delete the Profile; this also removes every other trace of the session:

```bash
rm -rf ~/.config/douyin-cli/browser-profile
```

Confirm with the user first: they will have to sign in again.
