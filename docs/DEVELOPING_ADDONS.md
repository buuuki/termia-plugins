# Develop a Termia add-on

[Español](DEVELOPING_ADDONS.es.md) · [Català](DEVELOPING_ADDONS.ca.md)

This guide builds a small GTK 4 add-on that adds **Hello Tool** to Termia's
**Tools** menu. Start with a working Termia installation that supports
experimental add-on API 2. Add-ons run in Termia's process with the same
permissions as the application. Review third-party code before running it.

## Create the add-on

Run the following commands from the root of your `termia-plugins` checkout.
The example uses a temporary directory for the add-on and its test profile.
Keep the same shell open for the rest of the guide.

```bash
plugin_repo="$PWD"
demo=$(mktemp -d)
plugin_dir="$demo/plugins/hello-tool"
mkdir -p "$plugin_dir/src/hello_tool" "$demo/config" "$demo/state" "$demo/data" "$demo/cache"
cp "$plugin_repo/LICENSE" "$plugin_dir/LICENSE"
```

Save the following manifest as `$plugin_dir/plugin.json`.

```json
{
  "id": "hello-tool",
  "name": {"en": "Hello Tool", "es": "Herramienta de saludo", "ca": "Eina de salutació"},
  "version": "0.1.0",
  "api_version": 2,
  "module": "hello_tool",
  "icon": "dialog-information-symbolic",
  "capabilities": ["attach_window"],
  "default_enabled": false
}
```

| Field | What Termia expects |
| --- | --- |
| `id` | The add-on directory name. Start with a lowercase ASCII letter and use lowercase letters, digits, hyphens, or underscores. |
| `name` | Display names by language, with a nonempty `en` entry. |
| `version` | A package version string. Start with an ASCII letter or digit and use letters, digits, dots, plus signs, or hyphens for the rest. |
| `api_version` | The integer `2` for this example. The manifest, Python module, and host must agree. |
| `module` | A Python identifier that names the package under `src/`. Termia loads `src/<module>/__init__.py`. |
| `icon` | A nonempty GTK icon name. |
| `capabilities` | A list of names provided by the host. Use an empty list when the add-on needs none. |
| `default_enabled` | Optional boolean. Defaults to `false`. A saved activation choice takes precedence. |

Save the following entry point as `$plugin_dir/src/hello_tool/__init__.py`.

```python
# SPDX-License-Identifier: GPL-3.0-or-later
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

API_VERSION = 2

LABELS = {
    "en": "Hello from a Termia add-on!",
    "es": "¡Hola desde un complemento de Termia!",
    "ca": "Hola des d'un complement de Termia!",
}


class HelloTool:
    def __init__(self, attach_window):
        self.attach_window = attach_window
        self.window = None

    def show(self, language):
        message = LABELS.get(language, LABELS["en"])
        if self.window is None:
            self.window = Gtk.Window(title="Hello Tool", default_width=360, default_height=120)
            self.window.set_child(Gtk.Label())
            self.window.connect("close-request", self.on_close_request)
            self.attach_window(self.window)
        self.window.get_child().set_label(message)
        self.window.present()

    def on_close_request(self, _window):
        self.close()
        return True

    def close(self):
        if self.window is not None:
            window = self.window
            self.window = None
            window.destroy()


def create(*, attach_window):
    return HelloTool(attach_window)
```

## Load and test it

Start Termia with the temporary profile. Use the first `host` line for the
installed launcher. Use the commented line instead if you are testing from a
sibling `termia` checkout with its runtime dependencies already available.

```bash
host=(termia)
# host=(python3 -B "$plugin_repo/../termia/run_termia.py")
PYTHONDONTWRITEBYTECODE=1 \
XDG_CONFIG_HOME="$demo/config" \
XDG_DATA_HOME="$demo/data" \
XDG_STATE_HOME="$demo/state" \
XDG_CACHE_HOME="$demo/cache" \
TERMIA_CONFIG_DIR="$demo/config/termia" \
TERMIA_STATE_DIR="$demo/state" \
TERMIA_PLUGINS_DIR="$demo/plugins" \
TERMIA_DISABLE_PLUGINS=0 \
"${host[@]}"
```

1. Open **Add-ons** from the main menu, enable **Hello Tool**, and click **Save**.
2. Open **Tools → Hello Tool**. Check that the greeting appears. Close the window and open it again.
3. With the greeting window open, disable **Hello Tool** in **Add-ons** and click **Save**. The window closes and the tool disappears from **Tools**.
4. Restart Termia after changing the manifest or Python files so it loads the new code.

If the add-on is missing, check `TERMIA_PLUGINS_DIR` and the manifest path.
For an incompatible add-on, check the API versions and requested capabilities.
For a load failure, check the terminal output for import errors and verify that
the module exposes a callable `create()` and returns a controller with the
required methods.

## Factory, lifecycle, and host capabilities

Termia calls `create(**capabilities)` with the exact keyword names requested in
the manifest. A controller provides `show(language)` and `close()`. Keep GTK
work on the main thread. In `close()`, destroy windows and release workers,
timers, and other resources owned by the add-on.

An add-on with pending writes can provide `prepare_close() -> bool`. Return
`True` to allow disabling or application shutdown. Return `False` after
reporting a save failure to keep the add-on active and allow a retry.

Capabilities depend on the host build. These examples show how each
capability is used.

| Host capability | Purpose and example |
| --- | --- |
| `attach_window`, `apply_style` | Attach a GTK window to Termia and apply host style roles. See [DNS Lookup](../dns/src/termia_dns/). |
| `diagnostics_context` | Read a diagnostics snapshot. See [Diagnostics](../diagnostics/src/termia_diagnostics/). |
| `statistics_data`, `session_events` | Access Statistics data and receive session events through `on_session_event(event, value)`. See [Statistics](../statistics/src/termia_statistics/). |
| `scp_upload_ui`, `sftp_explorer` | Implement host-specific file actions. See [SCP](../scp/src/termia_scp/) and [SFTP](../sftp/src/termia_sftp/). |
| `notes_data`, `notes_ensure_writable`, `notes_show_error`, `notes_show_toast` | Access the host Notes adapter and its callbacks. The Notes controller also provides `show_session(language, server_id)` and `prepare_close()`. See the [Notes host contract](../notes/HOST_CONTRACT.md). |

Keep translations with your add-on and provide an English fallback. The API
is experimental. Test each Termia build you intend to support.

## Build and verify a package

Run this in the same shell after closing the test instance. The example uses
the repository's GPL-3.0-or-later license. Include the license that applies to
your add-on when you package your own code.

```bash
tar -C "$demo/plugins" -cf "$demo/source.tar" hello-tool
python3 -B "$plugin_repo/package_plugin.py" hello-tool \
  --snapshot "$demo/source.tar" --output "$demo/dist"
(
  cd "$demo/dist" &&
    sha256sum --check termia-plugin-hello-tool-0.1.0.tar.gz.sha256 &&
    tar -tzf termia-plugin-hello-tool-0.1.0.tar.gz
)
```

Expect a successful checksum and an archive containing `hello-tool/LICENSE`,
`hello-tool/plugin.json`, and `hello-tool/src/hello_tool/__init__.py`.
Keep your test profile and generated bytecode out of the archive.

Share the archive and checksum together. Users can follow the
[manual installation guide](../README.md#download-and-install-manually), using
your archive name. Termia's built-in download list is supplied by its official
signed catalog.
