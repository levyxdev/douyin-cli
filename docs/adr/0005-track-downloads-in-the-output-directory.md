# Track completed files in each output directory

The same Post can appear in Likes and Favorites, and a gallery can have just one missing picture. Single and batch downloads share a record of completed files in each output directory so an agent can fill gaps in one collection and deliberately save another copy elsewhere. A global history would conflate separate collections, and a Post ID alone cannot establish which files arrived intact.

## Consequences

- Resolve `-o` or its default `./downloads` against the invoking command's working directory, even when the browser was started elsewhere. Keep the existing flat file names.
- Record each successfully saved file in `.douyin-downloads.json` with its Post ID, kind, original picture position when applicable, file name, byte count and checksum. Keep Session data and temporary Media URLs out of the record.
- Check only the requested files. Reuse verified files, report them separately from new files and download missing ones. Preserve modified or unrecognized files at the destination and report conflicts. Explicit `--overwrite` permits replacement only after a successful transfer.
- A Post is complete when all requested files are present and verified, even if every file was reused. This lets an agent rerun a Download Selection after an interruption and see which Posts still need attention.
- The record is shared across download paths. An explicit `download <target>` still opens the Post detail page and can fill gaps left by a list download. A batch uses only the list's Media. Both paths can try alternate Media URLs and fetch a file through the Profile's Session. Opening a detail page for a batch item requires a separate decision by the agent (ADR 0003).
- Keep the original positions of gallery and Article pictures even if one has no URL. Otherwise the next picture could be mistaken for an earlier download.
