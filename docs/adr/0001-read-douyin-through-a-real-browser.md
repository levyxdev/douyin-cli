# Read Douyin through a real browser, not a request-signing library

douyin-cli opens Douyin's own pages in the user's installed Chrome (driven by Playwright, with a dedicated **Profile**) and keeps the JSON those pages fetch, instead of calling Douyin's web API directly. Douyin's own scripts sign every request, so its anti-bot changes don't break the reads, at the cost of a heavier dependency and slower reads.

## Considered Options

- **Signing requests ourselves.** Douyin keeps changing how it signs and checks requests, so any signing code is one change behind and rejected until it catches up.
- **Importing cookies from the user's everyday browser.** Blocked by agent sandboxes and the OS Keychain, impossible for Chrome/Edge on Windows (app-bound encryption), and a fresh browser carrying those cookies still lands on Verification. (Cookies a douyin-cli Profile got from its own Login do carry over to a fresh Profile: see ADR 0002.)
- **Reading the rendered page (DOM).** Fewer fields than the JSON and breaks on every redesign.

## Consequences

- When Douyin shows Verification, the user completes it in the Profile's window; douyin-cli never tries to get past it on its own.
