# Notes host contract

The `notes` manifest requests add-on API 2. Termia supplies these keyword arguments to its factory.

```python
create(
    *,
    notes_data: NotesData,
    attach_window: Callable[[Gtk.Window], None],
    notes_ensure_writable: Callable[[], bool],
    notes_show_error: Callable[[str], None],
    notes_show_toast: Callable[[str], None],
) -> NotesController
```

- `notes_data` is the existing `termia.notes_contract.NotesData` adapter for the current profile. It supplies detached note snapshots, categories, server labels, editor preferences, and editor write operations. Termia owns persistence, encryption, validation, and backups.
- `attach_window` associates the modeless editor with the host GTK application. The editor owns and destroys its window and transient dialogs.
- `notes_ensure_writable` returns the current permission to write. Termia can use its existing guard for read-only mode, locked data, and the unlock prompt.
- `notes_show_error` and `notes_show_toast` receive display-ready localized text from the add-on.

The add-on uses the existing host note model types and category rules. Termia handles note and category transfers in its configuration dialogs, including reading legacy note exports. Close the editor and save pending drafts before replacing notes.

| Controller method | Behavior |
| --- | --- |
| `show(language)` | Presents personal Notes. |
| `show_session(language, server_id)` | Presents Notes for a saved server. The host can defer this call until its menu has closed. |
| `prepare_close()` | Saves nonempty drafts and returns whether closing may proceed. On failure it leaves the editor and draft available for a retry. |
| `close()` | After a successful preflight, destroys the editor and its dialogs and cancels pending callbacks. Safe to call again. |

Invoke the controller on GTK's main thread. The supported languages are `en`, `es`, and `ca`, with English fallback. The host continues owning menu integration and profile lifecycle.
