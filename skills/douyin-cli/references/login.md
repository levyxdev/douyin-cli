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

On Linux with no screen (a server, or a cloud agent's container), `login` stops with `NO_DISPLAY`: use `login --qr` below.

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

The codes sign the Profile in to whichever account scans them, so send them to the user only. douyin-cli deletes them when the command ends. On a cloud container the Profile is thrown away with the container, and the next one starts signed out.

## Check the session

`status` reads only the names and expiry dates of the Profile's cookies, never their values, and does not contact Douyin:

```json
{"ok": true, "command": "status", "data": {"chrome": "/Applications/Google Chrome.app/...", "profile_exists": true, "signed_in": true, "expires": "2027-02-05T17:10:00+00:00"}}
```

## Verification pages

Douyin sometimes shows a verification page (验证码中间页) instead of a post. The command then returns `VERIFICATION_REQUIRED`. Stop retrying, run `login` so the user can complete the verification in the window then retry once. On a machine with no screen there is no window to show the page in, and `login --qr` can't pass it: tell the user and stop.

## Sign out

Delete the Profile; this also removes every other trace of the session:

```bash
rm -rf ~/.config/douyin-cli/browser-profile
```

Confirm with the user first: they will have to sign in again.
