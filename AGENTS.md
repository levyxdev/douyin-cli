## Git

Every commit is pushed straight away: `git push` right after `git commit`, on the same branch.

## Live Douyin tests

Before opening Douyin, inspecting responses or diagnosing Verification, follow the [headless live test and sign-in steps](skills/douyin-cli/references/login.md#live-tests).

## Agent skills

### Issue tracker

Issues live in GitHub Issues for levyxdev/douyin-cli, managed with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Uses the five default triage labels: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` plus `docs/adr/` at the repo root (created lazily when needed). See `docs/agents/domain.md`.
