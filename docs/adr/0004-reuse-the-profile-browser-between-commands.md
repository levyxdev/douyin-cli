# Reuse the Profile browser between commands

The Profile preserves the Session, but closing Chrome after each command loses the current page and its prefetched Native Batches. Start a local process on demand to own the browser for compatible list, read, comments and download commands. Each CLI invocation can then return independently while the agent decides what to read or download next.

## Consequences

- Only the current OS user can communicate with the process. It controls the dedicated Profile, exposes no Chrome debugging port and requires no installed service or startup entry.
- The browser and its owner normally exit after two minutes of inactivity, measured from command completion. An active download keeps them alive. The agent can release an idle Profile early with `close`, preserving the Session. A later invocation can start fresh after manual closure or a crash without replaying the interrupted command.
- A request for the next Native Batch can use data already received for the same list on the current page. Switching lists can reuse the window. Page data expires with the page and never carries over to a different Session. An explicit `--refresh` starts the list over so an agent can check for recent changes.
- A change of proxy, visibility or Session retires the idle browser before starting another one. Both forms of Login take exclusive control of the Profile. A competing command, including `close`, receives `PROFILE_BUSY` while the Profile is in use. Status remains offline. Preserve Session import and export as described in ADR 0002.
- Verification stops automation immediately. Return `VERIFICATION_REQUIRED` with any completed results. Give the user up to 15 minutes to resolve a challenge in a visible window. For headless reads, release the Profile and suggest `login` if a display is available. On a machine without a screen, stop and report the challenge. QR Login cannot resolve a read challenge. Resuming the task requires a new command.
- Reuse gives no permission to fetch a missing detail or start a download. As in ADR 0003, the agent chooses those actions explicitly.
