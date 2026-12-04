# Changelog

## Unreleased

### Added

- Add DNS Lookup and WHOIS in Termia's Tools menu. Show DNS TTL and DNSSEC information, and display the command and elapsed time after each lookup.

### Changed

- Use a compact DNS and WHOIS form with persistent field labels and grouped DNS options. Place Copy result at the bottom left and Close at the bottom right.
- Keep each DNS or WHOIS response with its executed command, separate the next preview with a horizontal line, and label the full command duration as Total time.

### Fixed

- Accept underscores in DNS query names so TXT records for DMARC and DKIM can be queried (#1).
