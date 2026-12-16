# Log in on cloud machines by relaying QR codes, and carry the Session in an environment variable

A cloud agent's container has no screen and is thrown away between sessions, so the windowed **Login** can't run there and the **Profile** doesn't survive. On those machines douyin-cli runs headed Chrome under Xvfb, has the agent relay Douyin's QR codes to the user's phone, and keeps the **Session** across containers as the Profile's Douyin cookies (about 6 KB, gzip + base64) in the `DOUYIN_CLI_SESSION` environment variable, imported into a fresh Profile on first use. Tested in Claude Code cloud environments in December 2026: a Session made this way, imported on another container, read Posts with no **Verification**.

## Considered Options

- **Headless Chrome for the Login.** douyin.com goes straight to Verification (the slider 验证码中间页) in headless Chrome on a cloud IP; under Xvfb the same page shows its QR sign-in dialog. Once signed in, headless reads work, so only the Login needs Xvfb.
- **SMS code or password for the 身份验证 Douyin asks for after the scan.** Both would pass a secret through the agent's chat. Face verification is a second QR code scanned in the Douyin app, so it is the one douyin-cli picks; without it, the Login stops with `VERIFICATION_REQUIRED`.
- **A remote-debugging port or noVNC so the user works the page from their own computer.** Not needed once both steps are QR codes, and either one would open the signed-in browser to the network.
- **Copying the whole Profile between containers.** About 109 MB, mostly cache; the cookies alone carry the Session.
- **A mounted volume, or a Session file committed to git.** Cloud environments have no persistent disk; a Session in git is a live credential in history.

## Consequences

- A QR code is valid for 60 seconds, so `login --qr` keeps a current one on disk and the agent sends it only when the user is ready to scan.
- The environment variable is plain text that every session and command in that environment can read: keep it in a personal environment used only for douyin-cli. douyin-cli never prints the exported Session and never writes the variable; the user pastes it in.
- When the Session expires (about 60 days) or Douyin revokes it, the user logs in again and replaces the variable.
- Containers run as root, and Chrome won't start sandboxed as root, so douyin-cli turns Chrome's sandbox off when it runs as root on Linux. Running it as a regular user keeps the sandbox.
- ADR 0001's finding that imported cookies land on Verification holds for cookies from the user's everyday browser, not for cookies a douyin-cli Profile got from its own Login.
