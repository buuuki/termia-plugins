# Termia plugins

Termia add-ons for diagnostics, connection statistics, file transfers, and DNS and WHOIS lookups.
Each add-on is available as a separate download for Termia's experimental add-on API 2.

To create your own add-on, follow the developer guide in [English](docs/DEVELOPING_ADDONS.md),
[Español](docs/DEVELOPING_ADDONS.es.md), or [Català](docs/DEVELOPING_ADDONS.ca.md).

## Available add-ons

| Add-on | Package ID | What it does | Where to open it |
| --- | --- | --- | --- |
| Diagnostics | `diagnostics` | Shows local Termia resources, sessions, terminals, and SSH clients. | **Tools → Diagnostics** |
| Statistics | `statistics` | Shows connection counts and session durations. | **Tools → Statistics** |
| SCP | `scp` | Uploads local files to an SSH server. | **Send files to server** in a server or SSH terminal menu |
| SFTP | `sftp` | Browses remote files and folders, uploads and downloads files, and manages remote entries. | **Browse files (SFTP)** in a server or SSH terminal menu |
| DNS Lookup | `dns` | Looks up DNS records, reverse IP addresses, and WHOIS registration data. | **Tools → DNS Lookup** |

## Install from Termia

1. Open **Add-ons** from Termia's main menu.
2. Select **Download and install** for the add-on you want. Termia verifies the package checksum.
3. Enable the add-on, click **Save**, and open it from the menu listed above. If you reinstall an existing add-on, restart Termia to load the replacement.

The packages shown in **Add-ons** depend on your Termia version. To install a preview that is unavailable there, use the manual steps below.

## Download and install manually

1. Open the [release page for `v0.1.0.dev1`](https://github.com/buuuki/termia-plugins/releases/tag/v0.1.0.dev1). Under **Assets**, download the `termia-plugin-<id>-0.1.0.dev1.tar.gz` archive for your add-on and its matching `.tar.gz.sha256` file. Keep both files in the same directory.
2. Close Termia. If you are updating an add-on manually, move its existing folder to a backup location outside the plugins directory first.
3. Open a terminal in the download directory and run the commands below. This example installs DNS Lookup. Change `plugin=dns` to the package ID of the add-on you downloaded.

   ```bash
   plugin=dns
   version=0.1.0.dev1
   archive="termia-plugin-$plugin-$version.tar.gz"
   plugins_dir="${TERMIA_PLUGINS_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/termia/plugins}"

   sha256sum --check -- "$archive.sha256" &&
     mkdir -p -- "$plugins_dir" &&
     tar -xzf "$archive" -C "$plugins_dir"
   ```

   The default plugins directory is `~/.local/share/termia/plugins`. The archive contains its own add-on folder with a `plugin.json` file. For DNS Lookup, the default result is `~/.local/share/termia/plugins/dns/plugin.json`.

4. Start Termia, open **Add-ons**, enable the add-on, and click **Save**. Use the menu listed above to open it. If it does not appear in **Add-ons**, check that its `plugin.json` is directly inside its add-on folder and that your Termia build supports add-on API 2.

Add-ons run with Termia's permissions. Install them from sources you trust.

## Layout

- `diagnostics/`: manifest, implementation and EN/ES/CA translations.
- `statistics/`: connection counts, session durations, dashboards and EN/ES/CA translations.
- `scp/`: contextual file selection, destination and progress UI for SCP uploads.
- `sftp/`: contextual GTK explorer backed by Termia’s SFTP operations.
- `dns/`: DNS record lookup and reverse IP queries.
- `notes/`: Notes editor and presenter in development. Use a matching Termia build with Notes in configuration import and export before updating this add-on. See the [host contract](notes/HOST_CONTRACT.md).
- `package_plugin.py`: reproducible per-plugin packaging from Git tar snapshots.
- `termia_plugins_tests/`: plugin unit, packaging and host integration tests.
- `LICENSE`: GPL-3.0-or-later; copied into each archive.

## DNS Lookup

Open **Tools → DNS Lookup** and choose DNS lookup or WHOIS.
DNS mode uses the locally installed `dig` and the system resolver by default.
Enter a DNS server name or IP to override it for this window. Responses include
record TTLs. With DNSSEC enabled, Termia requests DNSSEC records and reports
whether the responding resolver set the authenticated-data (AD) flag.

WHOIS uses the locally installed `whois` and sends the requested name or IP
to the relevant registration service.

The command preview updates as you fill in the form. Select **Look up** to add
the command and its response to the panel. The window keeps the latest 100
completed lookups until you close it and separates each lookup with a line.
**Total time** measures the full command run, while `dig`'s query time measures
the DNS exchange. **Copy history** copies the completed commands, responses,
and total times. Use text selection to copy part of the panel.

## Continuous integration

The [CI workflow](.github/workflows/ci.yml) reports Ruff and plugin unit and
integration checks on pull requests and runs them again on pushes to `main`.
It uses Ubuntu 24.04 and a pinned Termia revision with the Notes transfer
contract. Update the pin when a plugin needs a newer host API, and run the
plugin suite against that revision before publishing the change.

To reproduce the CI checks locally with the workflow's system dependencies,
check out the pinned Termia revision and run from this repository's root:

```bash
pipx run --spec ruff==0.17.2 ruff check --isolated --target-version py310 --ignore-noqa --no-cache .
/usr/bin/python3 ../termia/scripts/run_sandbox_tests.py discover \
  -s "$PWD/termia_plugins_tests" -t "$PWD"
```

The runner creates a private GTK display, D-Bus session and temporary Termia
profile. The checks use synthetic data and require no private credentials.

## Local validation

Keep this directory beside the compatible Termia checkout as `termia-plugins`.
From the Termia checkout, use its existing GTK test runner and dependencies:

```bash
python3 scripts/run_sandbox_tests.py
python3 scripts/run_sandbox_tests.py discover -s ../termia-plugins/termia_plugins_tests -t ../termia-plugins
python3 tools/addon-lab/run.py
```

The first command tests the host independently; the second tests the external
plugin and its integration. A missing external checkout is an error, not a skip.
The laboratory uses an isolated profile and honors `TERMIA_PLUGINS_DIR`; its
`--without-addon` mode runs without loading external plugins.

For a fresh combined line/branch measurement, run from the Termia checkout with
its existing Coverage installation and access to system GTK:

```bash
export TERMIA_SOURCE_DIR="$PWD"
export TERMIA_PLUGINS_SOURCE="$(realpath ../termia-plugins)"
export COVERAGE_RCFILE="$TERMIA_PLUGINS_SOURCE/.coveragerc"
test -f "$TERMIA_PLUGINS_SOURCE/diagnostics/plugin.json" &&
test -f "$TERMIA_PLUGINS_SOURCE/statistics/plugin.json" &&
test -f "$TERMIA_PLUGINS_SOURCE/scp/plugin.json" &&
test -f "$TERMIA_PLUGINS_SOURCE/sftp/plugin.json" &&
coverage erase &&
coverage run scripts/run_sandbox_tests.py &&
coverage run scripts/run_sandbox_tests.py discover -s "$TERMIA_PLUGINS_SOURCE/termia_plugins_tests" -t "$TERMIA_PLUGINS_SOURCE" &&
coverage combine &&
coverage report &&
coverage html &&
coverage json -o htmlcov/coverage.json
unset COVERAGE_RCFILE TERMIA_SOURCE_DIR TERMIA_PLUGINS_SOURCE
```

Both runs produce subprocess data; combine only after both succeed. Verify every
application and plugin production module is present. Report separate Termia, Diagnostics, Statistics, SCP and SFTP
line and branch totals as well as the combined result. No coverage exclusions or
minimum percentages apply. Reports remain ignored in Termia's `htmlcov/`.
Coverage maps the installed Statistics package exercised by the restart test back
to its source directory. Verify that Statistics has executed lines.
Coverage does not measure native GTK/VTE code or guarantee child data after an
abrupt process termination. Termia's combined CI configuration pins a compatible
plugin commit and requires both suites and complete production-module coverage
inventory. That repository and commit must be published before remote CI can run.
Local standalone Termia commands measure only the host.

## Packaging

The packager accepts a tar snapshot rooted at this directory, containing the
plugin and `LICENSE`. From this checkout, package the approved committed source:

```bash
mkdir -p dist
git archive --format=tar --output=dist/source.tar HEAD
python3 package_plugin.py diagnostics --snapshot dist/source.tar --output dist
python3 package_plugin.py sftp --snapshot dist/source.tar --output dist
python3 package_plugin.py scp --snapshot dist/source.tar --output dist
python3 package_plugin.py statistics --snapshot dist/source.tar --output dist
python3 package_plugin.py dns --snapshot dist/source.tar --output dist
```

These commands produce one `termia-plugin-<id>-<version>.tar.gz` archive and one `.sha256` file per plugin.
Use a fresh output directory for each build. Compare the archives byte for byte and verify their checksums before distributing them.
