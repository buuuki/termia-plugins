import errno
import os
import time
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from termia.i18n import translate_key
from termia.sftp_connection import SFTPConnection
from termia.sftp_service import Cancelled, Endpoint, RemoteEntry, TransferProgress

from .sftp_plugin_support import plugin_module

SFTPWindow = plugin_module("view").SFTPWindow
translator = plugin_module("i18n").translator


@unittest.skipUnless(
    os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"),
    "GTK display unavailable",
)
class SFTPViewTests(unittest.TestCase):
    def make_window(self, backend, translate=lambda key: translate_key(key, "en")):
        try:
            parent = Gtk.Window()
        except RuntimeError as error:
            self.skipTest(str(error))
        closed = Mock()
        window = SFTPWindow(parent, SFTPConnection(Endpoint("example.test", 22, "test"), lambda _: backend), "Synthetic",
                            translate, closed,
                            owner_session_id="session-1")
        self.addCleanup(parent.destroy)
        self.addCleanup(window.destroy)
        return parent, window, closed

    def drain_window(self, window):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            while GLib.MainContext.default().pending():
                GLib.MainContext.default().iteration(False)
            if window.rows.get_first_child() is not None:
                break
            time.sleep(0.005)

    def wait_for(self, predicate):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            while GLib.MainContext.default().pending():
                GLib.MainContext.default().iteration(False)
            if predicate():
                return
            time.sleep(0.005)
        self.fail("Timed out waiting for isolated SFTP operation")

    def test_shutdown_cleanup_state_distinguishes_pending_stopped_and_failed(self):
        from termia.sftp_service import SFTPService

        service = SFTPService(Mock(), Mock())
        host = SimpleNamespace(service=service)
        self.assertEqual(SFTPWindow.shutdown_cleanup_state(host), "pending")
        service.cleanup_failed = True
        service.worker = Mock()
        service.worker.is_alive.return_value = True
        self.assertEqual(SFTPWindow.shutdown_cleanup_state(host), "pending")
        service.worker.is_alive.return_value = False
        self.assertEqual(SFTPWindow.shutdown_cleanup_state(host), "failed")
        service.cleanup_failed = False
        service.cancelled.set()
        self.assertEqual(SFTPWindow.shutdown_cleanup_state(host), "stopped")

    def test_idle_reconnect_waits_for_old_closer_and_ignores_repeat_requests(self):
        old_backend, new_backend = Mock(), Mock()
        for backend in (old_backend, new_backend):
            backend.connect.return_value = "/synthetic"
            backend.list_directory.return_value = []
        _parent, window, closed = self.make_window(old_backend)
        self.wait_for(lambda: not window.service.busy)
        old = window.service
        closing, release = Event(), Event()
        def close():
            closing.set()
            release.wait(2)
        old_backend.close.side_effect = close
        window.connection.backend_factory = Mock(return_value=new_backend)
        try:
            window.connect_backend()
            self.assertTrue(closing.wait(1))
            window.connect_backend()
            self.assertIs(window.service, old)
            self.assertTrue(window.reconnect_pending)
            window.connection.backend_factory.assert_not_called()
            self.assertFalse(window.reconnect_button.get_sensitive())
            heartbeat = Mock(return_value=GLib.SOURCE_REMOVE)
            GLib.idle_add(heartbeat)
            self.wait_for(lambda: heartbeat.called)
        finally:
            release.set()
        self.wait_for(lambda: window.service is not old and not window.service.busy)
        window.connection.backend_factory.assert_called_once()
        new_backend.connect.assert_called_once()
        self.assertTrue(old.stopped)
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_close_during_pending_reconnect_never_opens_replacement(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = []
        _parent, window, closed = self.make_window(backend)
        self.wait_for(lambda: not window.service.busy)
        closing, release = Event(), Event()
        def close():
            closing.set()
            release.wait(2)
        backend.close.side_effect = close
        window.connection.backend_factory = Mock()
        try:
            window.connect_backend()
            self.assertTrue(closing.wait(1))
            window.disconnect()
            window.connect_backend()
            self.assertFalse(window.reconnect_pending)
        finally:
            release.set()
        self.wait_for(lambda: closed.called)
        window.connection.backend_factory.assert_not_called()
        closed.assert_called_once_with(window)

    def test_failed_listing_on_reconnect_clears_stale_rows_and_allows_recovery(self):
        backend, replacement = Mock(), Mock()
        backend.connect.return_value = "/previous"
        backend.list_directory.return_value = [RemoteEntry("stale.txt", 4, 0, 0o100600)]
        replacement.connect.return_value = "/restricted"
        fresh = RemoteEntry("fresh.txt", 4, 0, 0o100600)
        replacement.list_directory.side_effect = [PermissionError(errno.EACCES, "synthetic failure"), [fresh]]

        _parent, window, closed = self.make_window(backend)
        self.wait_for(lambda: window.rows.get_first_child() is not None)
        window.rows.select_row(window.rows.get_first_child())
        self.assertEqual(window.selected(), "/previous/stale.txt")
        self.assertTrue(window.actions.get_sensitive())

        window.connection.backend_factory = Mock(return_value=replacement)
        window.connect_backend()
        self.assertIsNone(window.rows.get_first_child())
        self.assertFalse(window.actions.get_sensitive())
        self.wait_for(lambda: window.status.get_text() == translate_key("sftp_permission", "en"))
        self.assertIsNone(window.selected())
        self.assertEqual(window.path, "/restricted")
        self.assertTrue(window.toolbar.get_sensitive())
        self.assertFalse(window.actions.get_sensitive())
        self.assertFalse(window.rows.get_sensitive())

        window.location.set_text("/allowed")
        window.location.emit("activate")
        self.wait_for(lambda: window.rows.get_first_child() is not None)
        window.rows.select_row(window.rows.get_first_child())
        self.assertEqual(window.selected(), "/allowed/fresh.txt")
        self.assertTrue(window.actions.get_sensitive())
        self.assertTrue(window.rows.get_sensitive())
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_old_queued_completion_cannot_update_reconnected_window(self):
        backend, replacement = Mock(), Mock()
        for current in (backend, replacement):
            current.connect.return_value = "/synthetic"
            current.list_directory.return_value = []
        _parent, window, closed = self.make_window(backend)
        self.wait_for(lambda: not window.service.busy)
        old = window.service
        queued = []
        old.dispatch = lambda callback, *args: queued.append((callback, args))
        completed = Mock()
        backend.list_directory.return_value = "stale result"
        window.run(lambda *callbacks: old.list_directory("/synthetic", *callbacks), completed)
        old.worker.join(2)
        window.cancel()
        old.close_worker.join(2)
        window.connection.backend_factory = Mock(return_value=replacement)
        window.connect_backend()
        self.wait_for(lambda: window.service is not old and not window.service.busy)
        before = window.status.get_text()
        for callback, args in queued:
            callback(*args)
        completed.assert_not_called()
        self.assertEqual(window.status.get_text(), before)
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_cancel_while_waiting_clears_only_the_queued_reconnect(self):
        backend, replacement = Mock(), Mock()
        for current in (backend, replacement):
            current.connect.return_value = "/synthetic"
            current.list_directory.return_value = []
        _parent, window, closed = self.make_window(backend)
        self.wait_for(lambda: not window.service.busy)
        old = window.service
        closing, release = Event(), Event()
        def close():
            closing.set()
            release.wait(2)
        backend.close.side_effect = close
        window.connection.backend_factory = Mock(return_value=replacement)
        try:
            window.connect_backend()
            self.assertTrue(closing.wait(1))
            window.cancel()
        finally:
            release.set()
        self.wait_for(lambda: not window.stop_source)
        self.assertIs(window.service, old)
        window.connection.backend_factory.assert_not_called()
        self.assertTrue(window.reconnect_button.get_sensitive())
        window.connect_backend()
        self.wait_for(lambda: window.service is not old and not window.service.busy)
        replacement.connect.assert_called_once()
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_failed_cleanup_stops_monitor_without_dropping_resource_owner(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = []
        _parent, window, closed = self.make_window(backend)
        self.wait_for(lambda: not window.service.busy)
        backend.close.side_effect = OSError("sensitive synthetic error")
        factory = Mock()
        window.connection.backend_factory = factory
        window.connect_backend()
        self.wait_for(lambda: window.service.cleanup_failed and not window.stop_source)
        self.assertEqual(window.shutdown_cleanup_state(), "failed")
        self.assertFalse(window.reconnect_pending)
        self.assertFalse(window.reconnect_button.get_sensitive())
        self.assertFalse(window.cancel_button.get_sensitive())
        self.assertEqual(backend.close.call_count, 2)
        self.assertIn("failed after retrying", window.status.get_text())
        self.assertNotIn("sensitive", window.status.get_text())
        window.failed(Cancelled())
        self.assertIn("failed after retrying", window.status.get_text())
        window.disconnect()
        self.wait_for(lambda: not window.stop_source)
        self.assertTrue(window.disposed)
        self.assertFalse(window.get_visible())
        closed.assert_not_called()
        factory.assert_not_called()
        self.assertEqual(window.shutdown_cleanup_state(), "failed")

    def test_reconnect_can_recover_after_one_transient_cleanup_failure(self):
        backend, replacement = Mock(), Mock()
        for current in (backend, replacement):
            current.connect.return_value = "/synthetic"
            current.list_directory.return_value = []
        _parent, window, closed = self.make_window(backend)
        self.wait_for(lambda: not window.service.busy)
        old = window.service
        backend.close.side_effect = [OSError("synthetic transient failure"), None]
        window.connection.backend_factory = Mock(return_value=replacement)
        window.connect_backend()
        self.wait_for(lambda: window.service is not old and not window.service.busy)
        self.assertEqual(backend.close.call_count, 2)
        self.assertTrue(old.stopped)
        replacement.connect.assert_called_once()
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_window_lists_files_without_changing_parent_and_closes_backend(self):
        backend = Mock()
        backend.connect.return_value = "/home/synthetic"
        backend.list_directory.return_value = [RemoteEntry("test.txt", 4, 0, 0o100600)]
        parent, window, closed = self.make_window(backend)
        self.drain_window(window)
        self.assertEqual(window.path, "/home/synthetic")
        self.assertEqual(window.rows.get_first_child().entry.name, "test.txt")
        self.assertIsNone(parent.get_child())
        window.cancel_active_transfer(close_dialog=True)
        self.wait_for(lambda: closed.called)
        self.assertTrue(window.disposed)
        backend.close.assert_called()
        closed.assert_called_once_with(window)

    def test_actions_are_right_aligned_and_disconnect_closes_idle_window(self):
        backend = Mock()
        backend.connect.return_value = "/home/synthetic"
        backend.list_directory.return_value = []
        _parent, window, closed = self.make_window(backend)
        window.service.worker.join(2)
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)

        controls = window.cancel_button.get_parent()
        self.assertEqual(controls.get_halign(), Gtk.Align.END)
        self.assertIs(controls.get_first_child(), window.cancel_button)
        self.assertIs(window.cancel_button.get_next_sibling(), window.reconnect_button)
        self.assertIs(window.reconnect_button.get_next_sibling(), window.disconnect_button)
        self.assertFalse(window.cancel_button.get_sensitive())
        self.assertTrue(window.reconnect_button.get_sensitive())
        self.assertTrue(window.disconnect_button.get_sensitive())

        window.disconnect_button.emit("clicked")
        self.wait_for(lambda: closed.called)
        self.assertTrue(window.disposed)
        backend.close.assert_called()
        closed.assert_called_once_with(window)

    def test_file_list_uses_readable_decimal_sizes_and_preserves_byte_counts(self):
        cases = ((0, "0 B"), (999, "999 B"), (1000, "1.0 kB"),
                 (1500, "1.5 kB"), (1000 ** 2, "1.0 MB"),
                 (128 * 1000 ** 2, "128.0 MB"), (1000 ** 3, "1.0 GB"),
                 (5 * 1000 ** 3 // 2, "2.5 GB"))
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = [
            RemoteEntry(f"file-{index}", size, 0, 0o100600)
            for index, (size, _label) in enumerate(cases)
        ]
        _parent, window, closed = self.make_window(backend)
        self.drain_window(window)
        row = window.rows.get_first_child()
        for size, label in cases:
            with self.subTest(size=size):
                name_cell = row.get_child().get_first_child()
                size_cell = name_cell.get_next_sibling().get_next_sibling()
                self.assertEqual(size_cell.get_first_child().get_text(), label)
                self.assertEqual(row.entry.size, size)
                row = row.get_next_sibling()
        self.assertIsNone(row)
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_column_headings_match_rows_and_remain_visible_in_empty_directories(self):
        translations = {
            "en": ("Name", "Size", "Last modified", "Permissions"),
            "es": ("Fichero", "Tamaño", "Última modificación", "Permisos"),
            "ca": ("Fitxer", "Mida", "Darrera modificació", "Permisos"),
        }
        for language, expected in translations.items():
            with self.subTest(language=language):
                backend = Mock()
                backend.connect.return_value = "/synthetic"
                entry = RemoteEntry("long-filename-" * 10 + ".txt", 1000, 0, 0o100600)
                backend.list_directory.side_effect = [[entry], []]
                _parent, window, closed = self.make_window(backend, translator(language))
                window.present()
                self.wait_for(lambda window=window: window.rows.get_first_child() is not None)

                labels = [cell.get_last_child() for cell in window.heading_cells]
                self.assertEqual(tuple(label.get_text() for label in labels), expected)

                cell = window.rows.get_first_child().get_child().get_first_child()
                for group, heading in zip(window.column_sizes, window.heading_cells, strict=True):
                    self.assertIn(heading, group.get_widgets())
                    self.assertIn(cell, group.get_widgets())
                    divider = cell.get_next_sibling()
                    self.assertIsInstance(divider.get_first_child(), Gtk.Separator)
                    cell = divider.get_next_sibling()
                self.assertIsNone(cell)

                window.navigate("/empty")
                self.wait_for(lambda window=window: window.path == "/empty" and not window.service.busy)
                self.assertIsNone(window.rows.get_first_child())
                self.assertTrue(all(label.is_visible() for label in labels))
                window.disconnect()
                self.wait_for(lambda closed=closed: closed.called)

    def test_dragging_column_divider_resizes_current_and_new_rows(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.side_effect = [
            [RemoteEntry("before.txt", 123, 0, 0o100600)],
            [RemoteEntry("long-replacement-name-" * 8 + ".txt", 456, 0, 0o100600)],
        ]
        _parent, window, closed = self.make_window(backend, translator("en"))
        window.present()
        heading = window.heading_cells[0]
        divider = window.column_dividers[0]
        self.wait_for(lambda: divider.get_width() > 0 and window.rows.get_first_child() is not None)
        initial = heading.get_width()
        ok, bounds = divider.compute_bounds(window.column_headings)
        self.assertTrue(ok)
        gesture = Mock()
        window.begin_column_resize(gesture, bounds.get_x() + bounds.get_width() / 2,
                                   bounds.get_y() + bounds.get_height() / 2)
        gesture.set_state.assert_called_once_with(Gtk.EventSequenceState.CLAIMED)

        first_cell = window.rows.get_first_child().get_child().get_first_child()
        for offset in (40, -40):
            window.resize_column(gesture, offset, 0)
            width = initial + offset
            self.wait_for(lambda width=width: heading.get_width() == first_cell.get_width() == width)

        window.navigate("/next")
        self.wait_for(lambda: window.path == "/next" and not window.service.busy)
        replacement_cell = window.rows.get_first_child().get_child().get_first_child()
        self.wait_for(lambda: replacement_cell.get_width() == heading.get_width() == initial - 40)
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_selected_directory_can_be_downloaded_without_navigating(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = [RemoteEntry("folder", 0, 0, 0o040700)]
        _parent, window, closed = self.make_window(backend)
        self.drain_window(window)
        self.assertFalse(window.rows.get_activate_on_single_click())
        row = window.rows.get_first_child()
        window.rows.select_row(row)
        self.assertEqual(window.path, "/synthetic")
        self.assertEqual(window.selected(), "/synthetic/folder")
        backend.list_directory.assert_called_once_with("/synthetic")
        destination = Path("/synthetic-downloads")
        with patch.object(window, "choose_local", side_effect=lambda directory, callback: callback([destination])) as chooser:
            window.choose_download()
            self.wait_for(lambda: not window.service.busy)
        chooser.assert_called_once()
        self.assertTrue(chooser.call_args.args[0])
        self.assertEqual(backend.download.call_args.args[:2],
                         ("/synthetic/folder", destination / "folder"))
        self.assertEqual(window.path, "/synthetic")
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_file_context_menu_targets_the_clicked_row(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = [RemoteEntry("other.txt", 1, 0, 0o100600),
                                               RemoteEntry("folder", 0, 0, 0o040700)]
        _parent, window, closed = self.make_window(backend, translator("en"))
        window.present()
        self.wait_for(lambda: window.rows.get_first_child() is not None and window.rows.get_height() > 0)
        other = window.rows.get_first_child()

        def open_folder_menu():
            file_row = window.rows.get_first_child()
            folder = file_row.get_next_sibling()
            self.wait_for(lambda: folder.get_height() > 0)
            window.rows.select_row(file_row)
            ok, bounds = folder.compute_bounds(window.rows)
            self.assertTrue(ok)
            window.open_file_menu(Mock(), 1, 8, bounds.get_y() + bounds.get_height() / 2)
            self.assertIs(window.rows.get_selected_row(), folder)
            return bounds

        open_folder_menu()
        window.rows.select_row(other)
        destination = Path("/synthetic-downloads")
        with patch.object(window, "choose_local", side_effect=lambda _directory, callback: callback([destination])):
            self.assertTrue(window.file_menu.activate_action("sftp-file.download", None))
            self.wait_for(lambda: not window.service.busy)
        self.assertEqual(backend.download.call_args.args[:2], ("/synthetic/folder", destination / "folder"))

        open_folder_menu()
        self.assertTrue(window.file_menu.activate_action("sftp-file.rename", None))
        rename = next(iter(window.dialogs))
        rename.get_content_area().get_last_child().set_text("renamed")
        rename.response(Gtk.ResponseType.OK)
        self.wait_for(lambda: not window.service.busy)
        backend.rename.assert_called_once_with("/synthetic/folder", "/synthetic/renamed")

        open_folder_menu()
        self.assertTrue(window.file_menu.activate_action("sftp-file.delete", None))
        confirmation = next(iter(window.dialogs))
        self.assertIn("/synthetic/folder", confirmation.get_content_area().get_first_child().get_text())
        confirmation.response(Gtk.ResponseType.CANCEL)
        backend.delete.assert_not_called()

        bounds = open_folder_menu()
        self.assertTrue(window.file_menu.activate_action("sftp-file.properties", None))
        properties = next(iter(window.dialogs))
        self.assertEqual(properties.get_title(), "Properties")
        grid = properties.get_content_area().get_first_child()
        values = [grid.get_child_at(1, index).get_text() for index in range(5)]
        self.assertEqual(values[:3], ["folder", "/synthetic/folder", "0 B"])
        self.assertNotEqual(values[3], "—")
        self.assertEqual(values[4], "drwx------")
        properties.response(Gtk.ResponseType.CLOSE)
        self.assertFalse(window.dialogs)

        empty_y = bounds.get_y() + bounds.get_height() + 8
        self.assertLess(empty_y, window.rows.get_height())
        window.open_file_menu(Mock(), 1, 8, empty_y)
        self.assertIsNone(window.file_menu_row)
        self.assertTrue(window.file_menu.activate_action("sftp-file.delete", None))
        self.assertFalse(window.dialogs)
        backend.delete.assert_not_called()
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_file_properties_height_is_measured_at_its_displayed_width(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = [
            RemoteEntry("short.txt", 1, 0, 0o100600),
            RemoteEntry("a-long-filename-" * 10 + ".txt", 1, 0, 0o100600),
        ]
        _parent, window, closed = self.make_window(backend, translator("en"))
        window.present()
        self.wait_for(lambda: window.rows.get_first_child() is not None)
        first = window.rows.get_first_child()
        for row in (first, first.get_next_sibling()):
            window.rows.select_row(row)
            window.show_file_properties()
            dialog = next(iter(window.dialogs))
            self.assertFalse(dialog.get_resizable())
            self.wait_for(lambda dialog=dialog: dialog.get_width() > 0 and dialog.get_height() > 0)
            self.assertEqual(dialog.get_width(), 380)
            minimum_height = dialog.get_child().measure(Gtk.Orientation.VERTICAL, 380)[0]
            self.assertEqual(dialog.get_height(), max(225, minimum_height))
            dialog.response(Gtk.ResponseType.CLOSE)
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_row_activation_opens_directory_and_keeps_file_navigation_unchanged(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = [RemoteEntry("folder", 0, 0, 0o040700),
                                               RemoteEntry("file.txt", 1, 0, 0o100600)]
        _parent, window, closed = self.make_window(backend)
        self.drain_window(window)
        folder = window.rows.get_first_child()
        file_row = folder.get_next_sibling()
        window.rows.select_row(file_row)
        file_row.emit("activate")
        self.assertEqual(window.path, "/synthetic")
        backend.list_directory.assert_called_once_with("/synthetic")
        folder.emit("activate")
        self.wait_for(lambda: window.path == "/synthetic/folder")
        backend.list_directory.assert_called_with("/synthetic/folder")
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_keyboard_activation_still_opens_focused_directory(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = [RemoteEntry("folder", 0, 0, 0o040700)]
        _parent, window, closed = self.make_window(backend)
        self.drain_window(window)
        window.present()
        self.wait_for(window.get_mapped)
        row = window.rows.get_first_child()
        self.assertTrue(row.grab_focus())
        window.rows.emit("activate-cursor-row")
        self.wait_for(lambda: window.path == "/synthetic/folder")
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_disconnect_during_connection_closes_backend_and_suppresses_completion(self):
        started, released = Event(), Event()
        backend = Mock()

        def connect():
            started.set()
            released.wait(2)
            return "/home/synthetic"

        backend.connect.side_effect = connect
        backend.close.side_effect = released.set
        _parent, window, closed = self.make_window(backend)
        self.assertTrue(started.wait(2))
        self.assertTrue(window.cancel_button.get_sensitive())
        self.assertFalse(window.reconnect_button.get_sensitive())
        self.assertTrue(window.disconnect_button.get_sensitive())

        window.disconnect_button.emit("clicked")
        self.wait_for(lambda: closed.called)
        window.service.worker.join(2)
        self.assertFalse(window.service.worker.is_alive())
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        self.assertTrue(window.disposed)
        backend.close.assert_called()
        backend.list_directory.assert_not_called()
        closed.assert_called_once_with(window)

    def test_independent_window_and_modal_prompts_leave_parent_in_separate_group(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = []
        parent, window, closed = self.make_window(backend)
        self.wait_for(lambda: not window.service.busy)
        self.assertIsNone(window.get_transient_for())
        self.assertFalse(window.get_modal())
        self.assertIsNot(window.get_group(), parent.get_group())
        previous = window.status.get_text()
        action = Mock()
        window.confirm("Synthetic confirmation", action)
        dialog = next(iter(window.dialogs))
        self.assertIs(dialog.get_group(), window.get_group())
        dialog.response(Gtk.ResponseType.CANCEL)
        action.assert_not_called()
        self.assertEqual(window.status.get_text(), previous)
        self.assertFalse(window.service.cancelled.is_set())
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_transfer_and_slow_cancel_leave_main_loop_responsive(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = []
        _parent, window, closed = self.make_window(backend)
        self.wait_for(lambda: not window.service.busy)
        started, release, closing = Event(), Event(), Event()
        def transfer(*_):
            started.set()
            release.wait(2)
        def close():
            closing.set()
            release.wait(2)
        backend.close.side_effect = close
        try:
            backend.upload.side_effect = transfer
            window.upload_paths([Path("synthetic.txt")])
            self.assertTrue(started.wait(1))
            heartbeat = Mock(return_value=GLib.SOURCE_REMOVE)
            GLib.idle_add(heartbeat)
            self.wait_for(lambda: heartbeat.called)
            window.cancel()
            self.assertTrue(closing.wait(1))
            GLib.idle_add(heartbeat)
            self.wait_for(lambda: heartbeat.call_count == 2)
            self.assertFalse(window.reconnect_button.get_sensitive())
        finally:
            release.set()
        self.wait_for(lambda: window.service.stopped)
        window.disconnect()
        self.wait_for(lambda: closed.called)

    def test_transfer_progress_final_empty_directory_and_safe_error(self):
        backend = Mock()
        backend.connect.return_value = "/synthetic"
        backend.list_directory.return_value = []
        _parent, window, closed = self.make_window(backend)
        self.wait_for(lambda: not window.service.busy)
        mb = 1000 * 1000
        value = TransferProgress("synthetic.txt", 64 * mb, 128 * mb, 2, 192 * mb, 12.5 * mb)
        window.show_progress(value)
        self.assertEqual(window.progress.get_fraction(), 0.5)
        self.assertIn("synthetic.txt", window.progress.get_text())
        self.assertIn("2 files completed", window.progress.get_text())
        self.assertIn("64.0 / 128.0 MB", window.progress.get_text())
        self.assertIn("12.50 MB/s", window.progress.get_text())
        self.assertNotIn("192.0", window.progress.get_text())
        self.assertIn("192.0 MB transferred", window.progress.get_tooltip_text())
        backend.upload.side_effect = lambda _local, _remote, report: report(0, None, name="empty-directory")
        window.upload_paths([Path("empty-directory")])
        self.wait_for(lambda: not window.service.busy)
        self.assertEqual(window.progress.get_fraction(), 1)
        self.assertIn("empty-directory", window.progress.get_text())
        window.failed(PermissionError(13, "sensitive backend path"))
        self.assertNotIn("sensitive", window.status.get_text())
        self.assertIn("Permission denied", window.status.get_text())
        window.disconnect()
        self.wait_for(lambda: closed.called)
