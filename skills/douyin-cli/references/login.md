# Profile and sign-in

Account lists, `read`, `comments` and `download` use the **Session** saved in douyin-cli's dedicated Chrome **Profile**. Keep browser inspection inside that Profile. Never list the user's other tabs or inspect the foreground Chrome window to find it.

## Live tests

Run the CLI headless for live tests and troubleshooting. Consecutive commands reuse the Profile browser. If the user explicitly asks to watch, put `--headed` before the subcommand.

For direct Playwright inspection, release the idle CLI browser with `close`, then call `open_profile()` once with `headless=True` and reuse its page. Check responses already received before scrolling or navigating. After each action, wait for the expected response or a terminal page state. On timeout, report what was missing. Close the context once when finished.

On `VERIFICATION_REQUIRED`, stop and report the challenge. Follow the [Verification steps](#sign-in-or-resolve-verification) before resuming.

## Sign in or resolve Verification

If a read returns `VERIFICATION_REQUIRED` with a window already visible, ask the user to complete the challenge there. The CLI leaves that window available for up to 15 minutes. Automation has stopped. Wait for the user and issue a new command to resume. A headless read releases the Profile on Verification.

Until the user completes the challenge in that window or finishes `login`, further reads return `VERIFICATION_REQUIRED` without opening Douyin. The pause ends by itself after 30 minutes (`reads_paused_until` in `status`).

On a desktop, tell the user that `login` opens a window. Run it in their terminal when they request sign-in or agree to complete a challenge. If the terminal is unavailable, give them the command and wait for them to finish.

```bash
uv run <skill-dir>/scripts/douyin.py login
```

Tell the user which action the Profile window needs.

- First login or `NOT_SIGNED_IN` → sign in by scanning the QR code with the Douyin app or using a phone number.
- `VERIFICATION_REQUIRED` → complete any challenge Douyin shows. A valid Session can still encounter Verification. If the home page loads normally, the user can simply close the window.

On a machine with no screen there is no window: for `NOT_SIGNED_IN`, sign in with `login --qr` below. A challenge (`VERIFICATION_REQUIRED`) can't be passed there, and `login --qr` doesn't pass one either: tell the user and stop.

`login` waits for the window to close, even when the user is already signed in. Ask the user to close it when done. Check `status` for `signed_in: true` before retrying a failed command once. If it fails again, report the error and stop.

`login --timeout <seconds>` changes how long it waits for the window to close (default 900).

On Linux with no screen (a server, or a cloud agent's container), `login` stops with `NO_DISPLAY`.

## Sign in with no screen: `login --qr`

The user signs in from their phone by scanning QR codes you send them; nobody touches the browser. It needs Xvfb on Linux ([install.md](install.md#linux-server--cloud-agent)). It works on a desktop too, where a Chrome window opens: leave it alone.

```bash
uv run <skill-dir>/scripts/douyin.py login --qr
```

It runs until the user is signed in (up to `--timeout`, default 900 s), so start it in the background and keep reading its stderr. Every new QR code is written to a fixed path and announced as one JSON line on stderr (other stderr lines are not for you):

```json
{"event": "qr", "path": "/home/me/.config/douyin-cli/login/qr.png", "expires_at": "2026-12-17T01:15:52+00:00"}
{"event": "verify_qr", "kind": "face", "path": "/home/me/.config/douyin-cli/login/verify-qr.png", "expires_at": null}
```

**Agents:**

1. Tell the user what is coming: they will scan a QR code with the Douyin app (扫一扫, top left of its home screen), and Douyin may then ask for a face check on the phone. Ask them to say when they are ready to scan.
2. Only then send them the PNG of the newest `qr` event, as an image, and only while it is fresh. Each code lives 60 seconds, and one more than a few seconds old by the time it reaches the phone often fails: if `expires_at` is less than about 50 seconds away, wait for the next event (at most a minute; douyin-cli writes each new code to the same path) and send that one straight away.
3. After the scan the user confirms on the phone. Douyin usually asks for 身份验证 next; douyin-cli picks 手机刷脸验证 and announces a `verify_qr` event. Send that PNG at once (Douyin doesn't say how long it lives, so `expires_at` is `null`): the user scans it in the Douyin app and does the face check on the phone.
4. If a code runs out before the user is through, douyin-cli may start over and announce a new `qr` event, even after a `verify_qr`. Send the newest event's code each time, with the same freshness check.
5. The command ends with the same JSON on stdout as `login`. Confirm with `status`. If the Profile is already signed in, Douyin shows no sign-in dialog and the command returns signed in after about 15 seconds.

douyin-cli never picks an SMS code or a password, and you never ask the user for one: either would pass a secret through the chat. If Douyin offers no face check, `login --qr` stops with `VERIFICATION_REQUIRED`; its message names a screenshot of the page. Show it to the user and stop; they can try again later.

The codes sign the Profile in to whichever account scans them, so send them to the user only. douyin-cli deletes them when the command ends. On a cloud container the Profile is thrown away with the container, and the next one starts signed out unless the Session travels in `DOUYIN_CLI_SESSION` (below).

## Carry the Session to the next cloud container: `DOUYIN_CLI_SESSION`

A cloud agent's container, and the Profile in it, is thrown away when the session ends. To skip the Login next time, the user keeps the Session in an environment variable of their cloud environment:

1. Sign in with `login --qr` (above), then write the Session to a file:

   ```bash
   uv run <skill-dir>/scripts/douyin.py session export --out /tmp/douyin-session.txt
   ```

   The file holds the Profile's Douyin cookies (a Playwright storageState, gzip + base64, one line of about 6 KB), readable only by its owner (mode 600). stdout gives only its path and length.
2. **Never print, `cat`, quote or summarise the file**, and never put its contents in a command line: whatever you print lands in the chat transcript. On a cloud container the only way to the user is to send the file as an attachment, the way you sent the QR codes. Tell them first that the attachment is a live credential that stays in the conversation, and send it only once they agree.
3. The user pastes its contents as the value of `DOUYIN_CLI_SESSION` in the settings of a **personal environment used only for douyin-cli**. In Claude Code on the web: the cloud environment menu in the session's title bar, then Edit, under environment variables (not network secrets: Chrome needs the cookies inside the container). A new session picks it up. douyin-cli never writes the variable itself.
4. Delete the file once the user has the value: `rm /tmp/douyin-session.txt`.

From then on, any command (except `login` and `close`) in a container whose Profile has no live Session imports the variable into the Profile first; nothing to run. `status` then says `"session_source": "env"`.

Tell the user, before they paste it:

- **The value is a live credential.** Anyone or anything that can read it is signed in as them on Douyin. Every session and every command in that environment can read it, which is why the environment should serve douyin-cli only.
- **Renew it about every 60 days**, when the Session expires (`status` shows `expires`), or sooner if Douyin revokes it.

When the variable's Session no longer works (expired, revoked, or unreadable), commands return `NOT_SIGNED_IN` with a message naming `DOUYIN_CLI_SESSION`. Then run `login --qr`, `session export`, and ask the user to replace the variable's value with the new file's contents. To stop using it, the user deletes the variable.

## Check the session

`status` reads only the names and expiry dates of the Profile's cookies, never their values, and does not contact Douyin:

```json
{"ok": true, "command": "status", "data": {"chrome": "/Applications/Google Chrome.app/...", "profile_exists": true, "signed_in": true, "expires": "2027-02-05T17:10:00+00:00", "session_source": "profile", "usage": {"loads_24h": 12, "limit": 1000, "resets_at": null}, "reads_paused_until": null}}
```

`session_source` is `"profile"` for a Session from a Login on this Profile, `"env"` for one imported from `DOUYIN_CLI_SESSION`, and `null` when signed out. An import starts Chrome briefly, still without contacting Douyin.

## Sign out

Run `close` to release an idle browser first. Delete the Profile; this also removes every other trace of the session:

```bash
rm -rf ~/.config/douyin-cli/browser-profile
```

Confirm with the user first: they will have to sign in again.
