# Pace reads and pause after Verification

douyin-cli reads through the user's own account, and an agent can loop over far more Posts than the user realizes. Douyin's community rules prohibit automated access well above a normal user's rate. Space out Loads, stop a runaway loop at a generous daily limit, and stay away from Douyin after a challenge. The aim is to read less, not to be harder to detect: there is no fingerprint spoofing, imitation of human behaviour or way past Verification (ADR 0001).

## Consequences

- Leave at least 2 seconds between page opens and 1 second between scrolls for another Native Batch. A command may load at most 50 new batches, and the Profile at most 1,000 Loads in any 24 hours. Douyin publishes no thresholds, so these are guesses, not known safe values.
- My Posts are the user's own work. They are paced like everything else but never count towards the daily limit or stop at it.
- Keep the record in `usage.json` beside the Profile, so commands and agent sessions share it. The command lock already keeps two commands from writing it at once. Batches already received and files verified on disk cost nothing.
- Check the daily limit before a command's first Load only. A command that has started can finish slightly over the limit, which avoids returning half a selection.
- After `VERIFICATION_REQUIRED`, refuse reads without opening Douyin until the user finishes in the open window or completes `login`, or until 30 minutes have passed. The timeout is the only way out on a machine without a screen, because QR Login cannot resolve a read challenge.
- There is no flag to raise the limit. An agent runs with the user's permissions, so a setting could not stop it from raising the limit on its own.
- The record covers this Profile only. It cannot see the user's everyday browser or phone, and it starts again in each new cloud container.
