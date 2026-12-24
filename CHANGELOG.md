# Changelog

## Unreleased

### Added

- Extract the Notes editor and presenter as an experimental API 2 add-on with its own translations and draft-aware shutdown (#21).
- Run Ruff and plugin unit and integration tests in GitHub Actions for pull requests and pushes to `main` (#29).

### Changed

- Show live CPU and resident memory charts for Termia and its child processes, with per-core CPU percentages and the share of system RAM. Add a refresh interval selector and separate counters for sessions, VTE terminals, active SSH clients, and local terminals (#30).
- Group Statistics metrics in a two-column dashboard, compare server connection counts on a common scale, and clarify session totals and empty states.

### Removed

- Remove standalone Notes import and export actions. Use Termia’s configuration transfer dialogs instead.

## 0.1.0.dev1

### Added

- Add DNS Lookup and WHOIS in Termia's Tools menu. Show DNS TTL and DNSSEC information, and display the command and elapsed time after each lookup.
- Add localized headings and draggable column separators to the SFTP file list (#5).
- Add a file and directory context menu with download, rename, delete, and read-only properties in SFTP (#7).

### Changed

- Package Diagnostics, Statistics, SCP, SFTP, and DNS Lookup for the 0.1.0.dev1 preview.
- Use a compact DNS and WHOIS form with persistent field labels and grouped DNS options. Place Copy history at the bottom left and Close at the bottom right.
- Keep and copy the latest 100 completed DNS and WHOIS lookups per window. Show commands with their responses, separate lookups with a horizontal line, and label the full command duration as Total time.

### Fixed

- Accept underscores in DNS query names so TXT records for DMARC and DKIM can be queried (#1).
- Clear stale SFTP directory entries on reconnect and enable file actions only after a successful listing (#3).
- Focus the name field when opening the SFTP Create Folder dialog (#9).
- Align the SFTP Create Folder form with the dialog buttons and separate the label from the name field (#12).
- Match the Create Folder spacing in the SFTP Rename dialog, select the current name, and confirm with Enter (#14).
