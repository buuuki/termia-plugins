# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the external Notes controller with synthetic host data."""
import importlib.util
import sys
import unittest
from copy import copy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk
from termia.models import Note

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "notes/src/termia_notes"


class SyntheticNotesData:
    def __init__(self):
        self.read_only = False
        self.encryption_locked = False
        self.fail_writes = False
        self.editor_preferences = {}
        self.write_count = 0
        self.records = [Note("personal", "Personal fixture", "A personal note"),
                        Note("server", "Server fixture", "A server note", server_id="server-a")]

    def notes(self):
        return [copy(note) for note in self.records]

    def find_note(self, note_id):
        return next((note for note in self.notes() if note.id == note_id), None)

    def servers(self):
        return [SimpleNamespace(id="server-a", name="Synthetic server")]

    def categories(self):
        return []

    def editor_settings(self):
        return self.editor_preferences.copy()

    def update_editor_settings(self, values):
        self.editor_preferences.update(values)
        return self.editor_settings()

    def sidebar_width(self):
        return 280

    def save_sidebar_width(self, _width):
        pass

    def add_note(self, title, content, category, server_id):
        self.check_write()
        note = Note(f"fixture-{self.write_count}", title, content, category, server_id)
        self.records.append(note)
        return copy(note)

    def update_note(self, note_id, title, content, category, server_id):
        self.check_write()
        index = next(i for i, note in enumerate(self.records) if note.id == note_id)
        self.records[index] = Note(note_id, title, content, category, server_id)

    def check_write(self):
        if self.fail_writes or self.read_only:
            raise OSError("Synthetic write failure")
        self.write_count += 1


class NotesPluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            raise unittest.SkipTest("Notes GTK tests require a display")
        spec = importlib.util.spec_from_file_location(
            "_termia_notes_tests", PACKAGE / "__init__.py",
            submodule_search_locations=[str(PACKAGE)],
        )
        cls.plugin = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.plugin
        spec.loader.exec_module(cls.plugin)

    def setUp(self):
        self.data = SyntheticNotesData()
        self.windows = []
        self.show_error = Mock()
        self.show_toast = Mock()
        self.tool = self.plugin.create(
            notes_data=self.data,
            attach_window=self.windows.append,
            notes_ensure_writable=lambda: not self.data.read_only and not self.data.encryption_locked,
            notes_show_error=self.show_error,
            notes_show_toast=self.show_toast,
        )
        self.addCleanup(self.tool.close)

    def editor(self):
        return self.tool._editor

    def test_personal_and_server_entry_points_and_save(self):
        self.tool.show("en")
        editor = self.editor()
        self.assertEqual(self.windows, [editor.window])
        self.assertEqual(editor.scope_mode, "personal")
        editor.text_view.get_buffer().set_text("New personal notes")
        self.assertTrue(editor.save_editor())
        self.tool.show_session("en", "server-a")
        self.assertIs(self.editor(), editor)
        self.assertEqual(editor.server_filter_id, "server-a")
        self.assertFalse(editor.import_export_menu_button.get_visible())
        editor.create_note()
        editor.text_view.get_buffer().set_text("New server notes")
        self.assertTrue(editor.save_editor())
        self.assertEqual([(note.server_id, note.content) for note in self.data.records[-2:]], [
            (None, "New personal notes"), ("server-a", "New server notes"),
        ])

    def test_read_only_editor_shows_notes_and_disables_writes(self):
        self.data.read_only = True
        self.tool.show("es")
        editor = self.editor()
        self.assertEqual(editor.window.get_title(), editor.translate("notes_title"))
        self.assertFalse(editor.add_button.get_sensitive())
        self.assertFalse(editor.import_action.get_enabled())
        self.assertTrue(editor.export_action.get_enabled())
        editor.load_editor(self.data.find_note("personal"))
        self.assertEqual(editor.editor_content(), "A personal note")
        self.assertFalse(editor.text_view.get_editable())
        self.assertTrue(self.tool.prepare_close())
        self.assertEqual(self.data.write_count, 0)

    def test_failed_close_retains_active_draft_and_retry_saves(self):
        self.tool.show("ca")
        editor = self.editor()
        window = editor.window
        self.assertEqual(window.get_title(), editor.translate("notes_title"))
        editor.text_view.get_buffer().set_text("Draft preserved on failure")
        self.data.fail_writes = True
        self.assertFalse(self.tool.prepare_close())
        self.assertIs(editor.window, window)
        self.assertTrue(window.get_visible())
        self.assertTrue(editor.editor_dirty)
        self.assertEqual(editor.editor_content(), "Draft preserved on failure")
        self.show_error.assert_called_once()
        self.assertEqual(self.data.write_count, 0)
        self.data.fail_writes = False
        self.assertTrue(self.tool.prepare_close())
        self.assertEqual(self.data.records[-1].content, "Draft preserved on failure")
        editor._defer(lambda: self.fail("closed editor ran a queued callback"))
        source_ids = tuple(editor._deferred_sources)
        self.assertTrue(source_ids)
        self.tool.close()
        self.tool.close()
        self.assertIsNone(self.editor())
        self.assertIsNone(editor.window)
        self.assertIsNone(editor.autosave_id)
        self.assertTrue(editor._cancellable.is_cancelled())
        self.assertTrue(all(GLib.MainContext.default().find_source_by_id(source) is None
                            for source in source_ids))

    def test_failed_close_retains_background_draft_and_retry_keeps_tab(self):
        self.tool.show("en")
        editor = self.editor()
        draft = editor.editor_tabs[editor.active_editor_tab_key]
        editor.create_note()
        self.assertNotEqual(editor.active_editor_tab_key, draft.key)
        draft.dirty = True
        draft.content = "Background fixture"
        self.data.fail_writes = True
        self.assertFalse(self.tool.prepare_close())
        self.assertTrue(draft.dirty)
        self.assertEqual(draft.content, "Background fixture")
        self.data.fail_writes = False
        self.assertTrue(self.tool.prepare_close())
        self.assertIn(draft.key, editor.editor_tabs)
        self.assertFalse(draft.dirty)
        self.assertEqual(self.data.find_note(draft.note_id).content, "Background fixture")

    def test_import_and_export_file_operations_use_notes_data(self):
        self.tool.show("en")
        editor = self.editor()
        fixture = Note("imported", "Imported", "Local synthetic fixture")
        self.data.read_import = Mock(return_value=([fixture], []))
        self.data.replace_notes = Mock()
        self.data.export_notes = Mock()
        self.data.records.clear()
        import_path = Path("/synthetic/notes-import.json")
        export_path = Path("/synthetic/notes-export.json")
        editor.import_path = import_path
        editor.read_import("fixture-password")
        self.data.read_import.assert_called_once_with(import_path, "fixture-password")
        self.data.replace_notes.assert_called_once_with([fixture], [])
        file_dialog = Mock()
        file_dialog.save_finish.return_value.get_path.return_value = str(export_path)
        editor.on_export_file_selected(file_dialog, Mock(), "fixture-password")
        self.data.export_notes.assert_called_once_with(export_path, "fixture-password")

    def test_own_locales_and_fallback(self):
        i18n = sys.modules[self.plugin.__name__ + ".i18n"]
        english = i18n.catalog("en")
        for language in ("es", "ca"):
            with self.subTest(language=language):
                catalog = i18n.catalog(language)
                self.assertEqual(catalog.keys(), english.keys())
                self.assertNotEqual(catalog["notes_empty_personal"], english["notes_empty_personal"])
        self.assertEqual(i18n.translator("unsupported")("notes_title"), english["notes_title"])
