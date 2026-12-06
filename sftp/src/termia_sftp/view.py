# SPDX-FileCopyrightText: 2026 Jordi Pons
# SPDX-License-Identifier: GPL-3.0-or-later
"""SFTP window: GTK presentation, with a host-provided connection."""
from __future__ import annotations

import posixpath
import stat
from datetime import datetime
from functools import partial
from pathlib import Path
from time import monotonic

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gtk, Pango
from termia.debug import log_event
from termia.dialog_actions import (
    add_dialog_action_button,
    configure_action_area,
    configure_dialog_content,
)
from termia.dialog_window import DialogWindow
from termia.sftp_service import (
    AuthenticationRequired,
    Cancelled,
    HostKeyChanged,
    UnknownHost,
    child_path,
)
from termia.ui_state import SignalConnections

FILE_COLUMN_KEYS = ("sftp_column_name", "sftp_column_size", "sftp_column_modified", "sftp_column_permissions")
MIN_COLUMN_WIDTH = 48


def format_file_size(size: int) -> str:
    amount = float(size)
    for unit in ("B", "kB", "MB", "GB"):
        if amount < 1000 or unit == "GB":
            return f"{size} B" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1000


def format_modification_time(timestamp):
    try:
        return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError, OSError):
        return "—"


class SFTPWindow(Gtk.Window):
    def __init__(self, parent, connection, title, translate, on_closed,
                 owner_session_id=None):
        super().__init__(title=f"SFTP — {title}", application=parent.get_application())
        self.set_modal(False)
        # A modal SFTP prompt must not grab unrelated Termia windows.
        self.window_group = Gtk.WindowGroup()
        self.window_group.add_window(self)
        self.t = translate
        self.connection = connection
        self.on_closed = on_closed
        self.owner_session_id = owner_session_id
        self.service = None
        self.disposed = False
        self.ui_released = False
        self.ui_signals = SignalConnections()
        self.dialogs = set()
        self.dialog_signals = {}
        self.file_menu = None
        self.file_menu_row = None
        self.transfer_active = False
        self.connection_ready = False
        self.listing_ready = False
        self.stop_source = 0
        self.reconnect_pending = False
        self.path = "."
        self.set_default_size(820, 560)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(12)
        self.set_child(box)
        self.toolbar = Gtk.Box(spacing=6)
        box.append(self.toolbar)
        self.button("sftp_up", lambda: self.navigate(posixpath.dirname(self.path) or "/"))
        self.location = Gtk.Entry(text=self.path, hexpand=True)
        self.ui_signals.connect(self.location, "activate", lambda *_: self.navigate(self.location.get_text()))
        self.toolbar.append(self.location)
        self.button("sftp_refresh", lambda: self.navigate(self.path))
        self.actions = Gtk.Box(spacing=6)
        box.append(self.actions)
        self.button("sftp_upload", lambda: self.choose_upload(False), self.actions)
        self.button("sftp_upload_folder", lambda: self.choose_upload(True), self.actions)
        self.button("sftp_download", self.choose_download, self.actions)
        self.button(
            "sftp_mkdir",
            lambda: self.prompt("sftp_mkdir", self.make_directory, focus_entry=True, content_spacing=8),
            self.actions,
        )
        self.button("sftp_rename", self.rename_selected, self.actions)
        self.button("sftp_delete", self.delete_selected, self.actions)
        self.rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, vexpand=True)
        self.rows.set_activate_on_single_click(False)
        self.ui_signals.connect(self.rows, "row-activated", self.activate_row)
        click = Gtk.GestureClick(button=3)
        self.ui_signals.connect(click, "pressed", self.open_file_menu)
        self.rows.add_controller(click)
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        # Header and data use the same list-row padding and scroll viewport.
        headings = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, focusable=False)
        heading_row = Gtk.ListBoxRow(activatable=False, selectable=False, focusable=False)
        self.column_sizes = tuple(Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL) for _ in FILE_COLUMN_KEYS)
        self.heading_cells = []
        self.column_dividers = []
        self.columns_manually_sized = False
        self.column_drag = None
        self.column_headings = self.file_line((self.t(key) for key in FILE_COLUMN_KEYS), heading=True)
        drag = Gtk.GestureDrag(button=1)
        self.ui_signals.connect(drag, "drag-begin", self.begin_column_resize)
        self.ui_signals.connect(drag, "drag-update", self.resize_column)
        self.column_headings.add_controller(drag)
        heading_row.set_child(self.column_headings)
        headings.append(heading_row)
        listing.append(headings)
        listing.append(Gtk.Separator())
        listing.append(self.rows)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.add_css_class("termia-content-frame")
        scroll.set_child(listing)
        box.append(scroll)
        self.progress = Gtk.ProgressBar(show_text=True)
        self.progress.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        box.append(self.progress)
        self.status = Gtk.Label(xalign=0, wrap=True)
        box.append(self.status)
        controls = Gtk.Box()
        configure_action_area(controls)
        controls.set_halign(Gtk.Align.END)
        box.append(controls)
        self.cancel_button = self.button("cancel", self.cancel, controls)
        self.reconnect_button = self.button("sftp_reconnect", self.connect_backend, controls)
        self.disconnect_button = self.button("disconnect", self.disconnect, controls)
        self.ui_signals.connect(self, "close-request", self.close_requested)
        self.connect_backend()

    def button(self, key, callback, box=None):
        button = Gtk.Button(label=self.t(key))
        self.ui_signals.connect(button, "clicked", lambda *_: callback())
        (box if box is not None else self.toolbar).append(button)
        return button

    def set_busy(self, busy):
        stopping = bool(self.service and self.service.is_cancelled and not self.service.stopped)
        busy = busy or stopping
        can_navigate = not busy and self.connection_ready
        can_use_listing = can_navigate and self.listing_ready
        self.toolbar.set_sensitive(can_navigate)
        self.actions.set_sensitive(can_use_listing)
        self.rows.set_sensitive(can_use_listing)
        if not can_use_listing:
            self.dismiss_file_menu()
        self.cancel_button.set_sensitive(busy and not stopping)
        self.reconnect_button.set_sensitive(not busy)

    def connect_backend(self):
        if self.disposed or self.reconnect_pending:
            return
        if self.service and self.service.busy and not self.service.is_cancelled:
            return
        self.connection_ready = False
        self.listing_ready = False
        self.clear_rows()
        if self.service:
            self.service.close()
            if not self.service.stopped or self.stop_source:
                self.reconnect_pending = True
                self.status.set_text(self.t("sftp_stopping"))
                self.monitor_stop()
                return
        self.service = self.connection.create_service(GLib.idle_add)
        def connected(path):
            self.connection_ready = True
            self.navigate(path)
        self.run(self.service.connect, connected)

    def run(self, operation, done=None, *, transfer=False):
        if self.disposed or self.service.busy:
            return
        if self.service.is_cancelled:
            self.status.set_text(self.t("sftp_reconnect_required"))
            return
        self.set_busy(True)
        self.transfer_active = transfer
        self.status.set_text(self.t("sftp_working"))
        if transfer:
            self.progress.set_fraction(0)
            self.progress.set_text("")
            self.progress.set_tooltip_text(None)

        def completed(value):
            self.transfer_active = False
            self.set_busy(False)
            if transfer:
                self.progress.set_fraction(1)
            self.status.set_text(self.t("sftp_done"))
            if done:
                done(value)

        operation(completed, self.failed, self.show_progress)

    def show_progress(self, value):
        mb = 1000 * 1000
        if value.total is None:
            self.progress.pulse()
            size = f"{value.current / mb:.1f} MB"
        else:
            self.progress.set_fraction(min(value.current / value.total, 1) if value.total else 1)
            size = f"{value.current / mb:.1f} / {value.total / mb:.1f} MB"
        text = self.t("sftp_progress").format(
            name=value.name, size=size, files=value.files_completed,
            speed=f"{value.bytes_per_second / mb:.2f}")
        self.progress.set_text(text)
        self.progress.set_tooltip_text(text + "\n" + self.t("sftp_progress_total").format(
            transferred=f"{value.bytes_transferred / mb:.1f}"))

    def failed(self, error):
        transfer = self.transfer_active
        self.transfer_active = False
        self.set_busy(False)
        if self.service.cleanup_failed:
            self.status.set_text(self.t("sftp_cleanup_failed"))
            return
        if isinstance(error, UnknownHost):
            self.status.set_text(self.t("sftp_reconnect_required"))
            self.confirm(
                f"{self.connection.address}\n{error.key_type}\n{error.fingerprint}\n" + self.t("sftp_trust"),
                lambda: self.accept_host(error),
            )
        elif isinstance(error, AuthenticationRequired):
            self.status.set_text(self.t("sftp_reconnect_required"))
            self.prompt("sftp_credential", self.use_password, secret=True)
        elif isinstance(error, HostKeyChanged):
            self.status.set_text(self.t("sftp_key_changed"))
        elif isinstance(error, Cancelled):
            self.status.set_text(self.t("sftp_cancelled"))
        else:
            key, reconnect = self.connection.failure_details(error)
            message = self.t(key)
            if reconnect:
                self.connection_ready = False
                self.service.cancel()
                self.monitor_stop()
                message += " " + self.t("sftp_reconnect_required")
            if transfer:
                message += " " + self.t("sftp_partial")
            self.status.set_text(message)

    def accept_host(self, error):
        if self.connection.accept_host(error):
            self.connect_backend()
        else:
            self.status.set_text(self.t("sftp_failed"))

    def use_password(self, password):
        self.connection.use_password(password)
        self.connect_backend()

    def clear_rows(self):
        self.dismiss_file_menu()
        while (row := self.rows.get_first_child()) is not None:
            self.rows.remove(row)

    def file_line(self, values, *, heading=False, icon=None):
        line = Gtk.Box()
        for index, (column, value) in enumerate(zip(self.column_sizes, values, strict=True)):
            cell = Gtk.Box(spacing=8, margin_start=6, margin_end=6,
                           hexpand=index == 0 and not self.columns_manually_sized)
            if index == 0 and icon is not None:
                cell.append(Gtk.Image.new_from_icon_name(icon))
            max_chars = 0 if self.columns_manually_sized else (50 if index == 0 else -1)
            label = Gtk.Label(label=value, xalign=0, hexpand=True,
                              ellipsize=Pango.EllipsizeMode.END, max_width_chars=max_chars)
            label.set_tooltip_text(value)
            cell.append(label)
            column.add_widget(cell)
            line.append(cell)

            divider = Gtk.Box(width_request=9)
            divider.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                                         halign=Gtk.Align.CENTER, can_target=False))
            if heading:
                label.add_css_class("heading")
                divider.set_cursor_from_name("col-resize")
                self.heading_cells.append(cell)
                self.column_dividers.append(divider)
            line.append(divider)
        return line

    def begin_column_resize(self, gesture, x, y):
        target = self.column_headings.pick(x, y, Gtk.PickFlags.DEFAULT)
        self.column_drag = None
        if target not in self.column_dividers:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return

        index = self.column_dividers.index(target)
        self.column_drag = (index, self.heading_cells[index].get_width())
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        if not self.columns_manually_sized:
            # Freeze the displayed widths so expanding one column moves its border.
            self.columns_manually_sized = True
            for heading, group in zip(self.heading_cells, self.column_sizes, strict=True):
                heading.set_size_request(heading.get_width(), -1)
                for cell in group.get_widgets():
                    cell.set_hexpand(False)
                    cell.get_last_child().set_max_width_chars(0)

    def resize_column(self, _gesture, offset_x, _offset_y):
        if self.column_drag is not None:
            index, start_width = self.column_drag
            width = max(MIN_COLUMN_WIDTH, start_width + round(offset_x))
            self.heading_cells[index].set_size_request(width, -1)

    def navigate(self, path):
        if not path or any(ord(c) < 32 for c in path):
            return
        if not self.listing_ready:
            # With no usable listing, keep this path available for Refresh and Up.
            self.path = path
            self.location.set_text(path)
        def display(entries):
            self.path = path
            self.location.set_text(path)
            self.clear_rows()
            for entry in entries:
                row = Gtk.ListBoxRow()
                row.entry = entry
                icon = "folder-symbolic" if stat.S_ISDIR(entry.mode) else "text-x-generic-symbolic"
                date = format_modification_time(entry.modified)
                line = self.file_line((entry.name, format_file_size(entry.size), date, stat.filemode(entry.mode)),
                                      icon=icon)
                row.set_child(line)
                self.rows.append(row)
            self.listing_ready = True
            self.set_busy(False)
        self.run(partial(self.service.list_directory, path), display)

    def activate_row(self, _rows, row):
        if stat.S_ISDIR(row.entry.mode):
            self.navigate(child_path(self.path, row.entry.name))

    def selected(self):
        row = self.rows.get_selected_row()
        return child_path(self.path, row.entry.name) if row else None

    def open_file_menu(self, gesture, _presses, x, y):
        self.dismiss_file_menu()
        if self.disposed or not self.rows.is_sensitive():
            return
        row = self.rows.get_row_at_y(int(y))
        if row is None:
            return
        parent = self.get_child()
        valid, point = self.rows.compute_point(parent, Graphene.Point().init(x, y))
        if not valid:
            return

        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.rows.select_row(row)
        if self.file_menu is None:
            self.file_menu = self.build_file_menu(parent)
        self.file_menu_row = row
        rect = Gdk.Rectangle()
        rect.x, rect.y = int(point.x), int(point.y)
        rect.width = rect.height = 1
        self.file_menu.set_pointing_to(rect)
        self.file_menu.popup()

    def build_file_menu(self, parent):
        model = Gio.Menu()
        actions = Gio.SimpleActionGroup()
        for name, label, callback in (
            ("download", "sftp_download", self.choose_download),
            ("rename", "sftp_rename", self.rename_selected),
            ("delete", "sftp_delete", self.delete_selected),
            ("properties", "sftp_properties", self.show_file_properties),
        ):
            action = Gio.SimpleAction.new(name, None)
            self.ui_signals.connect(action, "activate", self.activate_file_menu_action, callback)
            actions.add_action(action)
            model.append(self.t(label), f"sftp-file.{name}")
        menu = Gtk.PopoverMenu.new_from_model(model)
        menu.add_css_class("termia-menu-popover")
        menu.set_has_arrow(False)
        menu.insert_action_group("sftp-file", actions)
        menu.set_parent(parent)
        return menu

    def dismiss_file_menu(self):
        self.file_menu_row = None
        if self.file_menu is not None:
            self.file_menu.popdown()

    def activate_file_menu_action(self, _action, _parameter, callback):
        row = self.file_menu_row
        self.dismiss_file_menu()
        if self.disposed or not self.rows.is_sensitive() or row is None or row.get_parent() is not self.rows:
            return
        self.rows.select_row(row)
        callback()

    def show_file_properties(self):
        row = self.rows.get_selected_row()
        if row is None:
            return
        entry = row.entry
        fields = (
            ("sftp_column_name", entry.name),
            ("sftp_path", child_path(self.path, entry.name)),
            ("sftp_column_size", format_file_size(entry.size)),
            ("sftp_column_modified", format_modification_time(entry.modified)),
            ("sftp_column_permissions", stat.filemode(entry.mode)),
        )
        dialog = DialogWindow(transient_for=self, modal=True, title=self.t("sftp_properties"))
        dialog.set_default_size(380, 225)
        # Measure wrapped values at the displayed width when sizing the dialog.
        dialog.set_size_request(380, -1)
        dialog.set_resizable(False)
        add_dialog_action_button(dialog, self.t("close"), Gtk.ResponseType.CLOSE)
        dialog.set_default_response(Gtk.ResponseType.CLOSE)
        grid = Gtk.Grid(column_spacing=16, row_spacing=8)
        for index, (key, value) in enumerate(fields):
            grid.attach(Gtk.Label(label=self.t(key), xalign=0, valign=Gtk.Align.START), 0, index, 1, 1)
            label = Gtk.Label(label=value, selectable=True, xalign=0, wrap=True, hexpand=True,
                              wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=48)
            grid.attach(label, 1, index, 1, 1)
        configure_dialog_content(dialog.get_content_area()).append(grid)
        self.present_dialog(dialog, lambda current, _response: self.release_dialog(current))

    def refresh_after(self, _result):
        self.navigate(self.path)

    def make_directory(self, name):
        try:
            path = child_path(self.path, name)
        except ValueError:
            self.status.set_text(self.t("sftp_invalid_name"))
            return
        self.run(partial(self.service.mkdir, path), self.refresh_after)

    def rename_selected(self):
        source = self.selected()
        if source:
            def rename(name):
                try:
                    target = child_path(self.path, name)
                except ValueError:
                    self.status.set_text(self.t("sftp_invalid_name"))
                    return
                if target != source:
                    self.run(partial(self.service.rename, source, target), self.refresh_after)
            self.prompt(
                "sftp_rename", rename, focus_entry=True, content_spacing=8,
                initial_name=posixpath.basename(source),
            )

    def delete_selected(self):
        source = self.selected()
        if source:
            self.confirm(self.t("sftp_delete_confirm") + "\n" + source,
                         lambda: self.run(partial(self.service.delete, source), self.refresh_after))

    def choose_upload(self, directory):
        self.choose_local(directory, lambda paths: self.upload_paths(paths))

    def upload_paths(self, paths):
        self.run(partial(self.service.upload, tuple(paths), self.path), self.refresh_after, transfer=True)

    def choose_download(self):
        source = self.selected()
        if source:
            self.choose_local(True, lambda paths: self.run(
                partial(self.service.download, source, paths[0] / posixpath.basename(source)),
                transfer=True))

    def choose_local(self, directory, callback):
        action = Gtk.FileChooserAction.SELECT_FOLDER if directory else Gtk.FileChooserAction.OPEN
        dialog = Gtk.FileChooserDialog(title=self.t("sftp_select"), transient_for=self, modal=True, action=action)
        add_dialog_action_button(dialog, self.t("cancel"), Gtk.ResponseType.CANCEL)
        add_dialog_action_button(
            dialog, self.t("sftp_select"), Gtk.ResponseType.OK,
        )
        dialog.set_select_multiple(not directory)
        def response(current, result):
            paths = []
            if result == Gtk.ResponseType.OK:
                files = current.get_files()
                paths = [Path(files.get_item(i).get_path()) for i in range(files.get_n_items())
                         if files.get_item(i).get_path()]
            self.release_dialog(current)
            if paths and not self.disposed:
                callback(paths)
        self.present_dialog(dialog, response)

    def prompt(self, key, callback, secret=False, *, focus_entry=False, content_spacing=None, initial_name=None):
        entry = Gtk.Entry(visibility=not secret, activates_default=True)
        if initial_name is not None:
            entry.set_text(initial_name)
        dialog = self.dialog(self.t(key), callback, entry, focus_entry=focus_entry, content_spacing=content_spacing)
        if initial_name is not None:
            dialog.set_default_response(Gtk.ResponseType.OK)
            entry.select_region(0, -1)

    def confirm(self, message, callback):
        self.dialog(message, lambda _value: callback())

    def dialog(self, message, callback, entry=None, *, focus_entry=False, content_spacing=None):
        previous_status = self.status.get_text()
        dialog = DialogWindow(transient_for=self, modal=True, title="SFTP")
        add_dialog_action_button(dialog, self.t("cancel"), Gtk.ResponseType.CANCEL)
        add_dialog_action_button(
            dialog, self.t("sftp_continue"), Gtk.ResponseType.OK,
        )
        content = dialog.get_content_area()
        if content_spacing is not None:
            configure_dialog_content(content, spacing=content_spacing)
        content.append(Gtk.Label(label=message, wrap=True, selectable=True))
        if entry is not None:
            content.append(entry)
            if focus_entry:
                dialog.set_focus(entry)
        def response(current, result):
            value = entry.get_text() if entry is not None else ""
            if entry is not None:
                entry.set_text("")
            self.release_dialog(current)
            if result == Gtk.ResponseType.OK and not self.disposed:
                callback(value)
            elif not self.disposed:
                self.status.set_text(previous_status)
        self.present_dialog(dialog, response)
        return dialog

    def present_dialog(self, dialog, response):
        self.dialogs.add(dialog)
        signals = self.dialog_signals[dialog] = SignalConnections()
        signals.connect(dialog, "response", response)
        dialog.present()

    def release_dialog(self, dialog):
        self.dialogs.discard(dialog)
        signals = self.dialog_signals.pop(dialog, None)
        if signals is not None:
            signals.disconnect()
        dialog.destroy()

    def release_closed_ui(self):
        """Retire UI handlers only after the service has verifiably stopped."""
        if self.ui_released:
            return
        if not self.disposed or not self.service.stopped:
            return
        self.ui_released = True
        self.ui_signals.disconnect()
        if self.file_menu is not None:
            self.file_menu.unparent()
            self.file_menu = None
        for dialog in tuple(self.dialogs):
            self.release_dialog(dialog)
        self.window_group.remove_window(self)
        on_closed, self.on_closed = self.on_closed, None
        try:
            if on_closed is not None:
                on_closed(self)
        finally:
            self.destroy()

    def cancel(self):
        self.reconnect_pending = False
        self.connection_ready = False
        self.service.cancel()
        self.status.set_text(self.t("sftp_cancelled"))
        self.monitor_stop()

    def monitor_stop(self):
        """Observe actual worker/closer exit without blocking the GTK thread."""
        if self.stop_source:
            return
        started = monotonic()
        service = self.service

        def check():
            if service.stopped:
                self.stop_source = 0
                if self.disposed:
                    self.release_closed_ui()
                elif self.reconnect_pending:
                    self.reconnect_pending = False
                    self.connect_backend()
                else:
                    self.set_busy(False)
                return GLib.SOURCE_REMOVE
            if service.cleanup_failed:
                self.stop_source = 0
                self.reconnect_pending = False
                self.status.set_text(self.t("sftp_cleanup_failed"))
                log_event("sftp.cleanup_failed", window_disposed=self.disposed)
                # Keep ownership in the host registry for shutdown observation,
                # but do not poll a terminal failure forever or replace it.
                return GLib.SOURCE_REMOVE
            if monotonic() - started >= 30:
                # Keep observing; a deadline is not proof that cleanup succeeded.
                self.status.set_text(self.t("sftp_stopping"))
            return GLib.SOURCE_CONTINUE

        self.set_busy(True)
        self.cancel_button.set_sensitive(False)
        self.stop_source = GLib.timeout_add(50, check)

    def disconnect(self):
        self.close_requested()

    def cancel_active_transfer(self, *, close_dialog=False):
        if close_dialog:
            self.close_requested()
        else:
            self.cancel()

    def shutdown_cleanup_state(self):
        return self.service.shutdown_cleanup_state()

    def close_requested(self, *_args):
        if not self.disposed:
            self.disposed = True
            self.reconnect_pending = False
            self.dismiss_file_menu()
            self.service.close()
            for dialog in tuple(self.dialogs):
                self.release_dialog(dialog)
            self.connection.clear_password()
            self.set_visible(False)
            self.monitor_stop()
        return True
