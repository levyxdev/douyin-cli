# Read Douyin through a real browser, not a request-signing library

douyin-cli opens Douyin's own pages in the user's installed Chrome (driven by Playwright, with a dedicated **Profile**) and keeps the JSON those pages fetch, instead of calling Douyin's web API directly. Signing requests ourselves means chasing Douyin's anti-bot changes: f2 0.0.1.7 now gets HTTP 403 on every Post even with a valid Session, and its fix sits unreleased on a dev branch. A real browser lets Douyin's own scripts sign every request, at the cost of a heavier dependency and slower reads.

## Considered Options

- **f2 (dropped).** Worked until Douyin's Argus check began rejecting its requests; confirmed 403 with a correctly formatted cookie on 2026-12-07.
- **Another signing library.** Same arms race, one release behind Douyin.
- **Importing cookies from the user's everyday browser (dropped).** Blocked by agent sandboxes and the OS Keychain, impossible for Chrome/Edge on Windows (app-bound encryption), and a fresh browser carrying those cookies still lands on Verification.
- **Reading the rendered page (DOM).** Fewer fields than the JSON and breaks on every redesign.

## Consequences

- When Douyin shows Verification, the user completes it in the Profile's window; douyin-cli never tries to get past it on its own.
