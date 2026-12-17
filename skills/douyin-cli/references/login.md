# Profile and sign-in

Account lists, `read`, `comments` and `download` use the **Session** saved in douyin-cli's dedicated Chrome **Profile**. Keep browser inspection inside that Profile. Never list the user's other tabs or inspect the foreground Chrome window to find it.

## Live tests

Use `--headed` before the subcommand to see the page. For related checks during development, call `open_profile()` from `scripts/douyin.py` once and reuse the same Playwright page. Observe only that page and its responses.

Check responses already received before scrolling or navigating. After each action, wait for the expected response or a visible page state. If the wait times out, report what was missing. In a visible window, pause briefly after the page settles before moving on or closing it. Close the context once after the last check, before starting another CLI command.

If a headless test encounters Verification, close its context and check the same page once with `headless=False` in the same Profile.

- Expected response arrives → continue the test.
- A challenge is visible → pause for the user to complete it in that window.
- Neither appears → report which response was missing.

## Sign in or resolve Verification

Run `login` in the user's terminal. If you cannot run it there, give the user the command and wait for them to finish.

```bash
uv run <skill-dir>/scripts/douyin.py login
```

Tell the user which action the Profile window needs.

- First login or `NOT_SIGNED_IN` → sign in by scanning the QR code with the Douyin app or using a phone number.
- `VERIFICATION_REQUIRED` → complete any challenge Douyin shows. A valid Session can still encounter Verification. If the home page loads normally, the user can simply close the window.

`login` waits for the window to close, even when the user is already signed in. Ask the user to close it when done. Check `status` for `signed_in: true` before retrying a failed command once. If it fails again, report the error and stop.

`login --timeout <seconds>` changes how long it waits for the window to close (default 900).

## Check the session

`status` reads only the names and expiry dates of the Profile's cookies, never their values, and does not contact Douyin:

```json
{"ok": true, "command": "status", "data": {"chrome": "/Applications/Google Chrome.app/...", "profile_exists": true, "signed_in": true, "expires": "2027-02-05T17:10:00+00:00"}}
```

## Sign out

Delete the Profile; this also removes every other trace of the session:

```bash
rm -rf ~/.config/douyin-cli/browser-profile
```

Confirm with the user first: they will have to sign in again.
