# SPDX-License-Identifier: GPL-3.0-or-later
from collections import deque
from dataclasses import dataclass
from shlex import join

from gi.repository import Gio, GLib, Gtk

from .messages import MESSAGES
from .query import (
    RECORD_TYPES,
    address,
    authenticated_data,
    query_arguments,
    result_status,
    whois_arguments,
)

PROMPT = "user@hostname:~$ "
HISTORY_SEPARATOR = "\n\n" + "─" * 36 + "\n\n"


@dataclass(frozen=True)
class LookupResult:
    display_command: str
    command: str
    output: str
    elapsed: str


class DnsTool:
    def __init__(self, attach_window, apply_style):
        self.attach_window = attach_window
        self.apply_style = apply_style
        self.window = None
        self.process = None
        self.cancellable = None
        self.timer = 0
        self.command = ""
        self.executed_command = ""
        self.started_at = 0
        self.history = deque(maxlen=100)

    def show(self, language):
        if self.window is None:
            self.text = MESSAGES.get(language, MESSAGES["en"])
            self._build_window()
        self.window.present()

    def _build_window(self):
        self.window = Gtk.Window(title=self.text["title"], default_width=840, default_height=560)
        self.attach_window(self.window)
        self.window.connect("close-request", self._on_close)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for edge in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{edge}")(16)
        self.apply_style(content, "content")
        self.window.set_child(content)

        self.mode = Gtk.DropDown.new_from_strings((self.text["dns"], "WHOIS"))
        self.target = Gtk.Entry(width_chars=27, max_width_chars=32, max_length=253)
        self.reverse = False
        self.kind = Gtk.DropDown.new_from_strings(RECORD_TYPES)
        self.resolver = Gtk.Entry(
            placeholder_text=self.text["system_resolver"],
            width_chars=16, max_width_chars=20, max_length=253,
        )
        self.dnssec = Gtk.CheckButton(label="DNSSEC", active=True, valign=Gtk.Align.END)

        fields = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        main_row = Gtk.Box(spacing=12, halign=Gtk.Align.START)
        mode_field = self._labeled_field("mode", self.mode)
        main_row.append(mode_field)
        main_row.append(self._labeled_field("target", self.target))
        fields.append(main_row)

        self.dns_options = Gtk.Box(spacing=12, halign=Gtk.Align.START)
        kind_field = self._labeled_field("record_type", self.kind)
        first_column = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        first_column.add_widget(mode_field)
        first_column.add_widget(kind_field)
        self.dns_options.append(kind_field)
        self.dns_options.append(self._labeled_field("resolver", self.resolver))
        self.dns_options.append(self.dnssec)
        fields.append(self.dns_options)

        form = Gtk.Box(spacing=12, halign=Gtk.Align.START)
        form.append(fields)
        self.query = Gtk.Button(label=self.text["query"], valign=Gtk.Align.END)
        self.query.add_css_class("suggested-action")
        form.append(self.query)
        content.append(form)

        self.result = Gtk.TextView(
            editable=False, cursor_visible=False, monospace=True,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=8, right_margin=8, top_margin=8, bottom_margin=8,
        )
        self.result.update_property([Gtk.AccessibleProperty.DESCRIPTION], [self.text["result_panel"]])
        buffer = self.result.get_buffer()
        self.preview_start = buffer.create_mark(None, buffer.get_end_iter(), True)
        self.result_end = buffer.create_mark(None, buffer.get_end_iter(), False)
        result_frame = Gtk.ScrolledWindow(vexpand=True, has_frame=True)
        self.apply_style(result_frame, "text_frame")
        result_frame.set_child(self.result)
        content.append(result_frame)

        self.result_details = Gtk.Box(spacing=12, visible=False)
        self.status = Gtk.Label(xalign=0, wrap=True, selectable=True, hexpand=True)
        self.elapsed = Gtk.Label(xalign=1, selectable=True, visible=False)
        self.result_details.append(self.status)
        self.result_details.append(self.elapsed)
        content.append(self.result_details)

        actions = Gtk.Box(spacing=8)
        self.copy = Gtk.Button(label=self.text["copy"])
        self.copy.set_sensitive(False)
        self.copy.connect("clicked", self._copy)
        actions.append(self.copy)
        close = Gtk.Button(label=self.text["close"], hexpand=True, halign=Gtk.Align.END)
        close.connect("clicked", lambda _button: self.window.close())
        actions.append(close)
        content.append(actions)

        self.mode.connect("notify::selected", self._update_input)
        self.target.connect("changed", self._update_input)
        self.target.connect("activate", lambda *_: self._start())
        self.kind.connect("notify::selected-item", self._update_preview)
        self.resolver.connect("changed", self._update_preview)
        self.dnssec.connect("toggled", self._update_preview)
        self.query.connect("clicked", lambda *_: self._start())
        self._update_input()

    def _labeled_field(self, key, widget):
        field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        label = Gtk.Label(label=self.text[key], xalign=0)
        label.set_mnemonic_widget(widget)
        field.append(label)
        field.append(widget)
        return field

    def _update_input(self, *_args):
        reverse = address(self.target.get_text()) is not None
        if reverse != self.reverse:
            self.reverse = reverse
            self.kind.set_model(Gtk.StringList.new(("PTR",) if reverse else RECORD_TYPES))
            self.kind.set_selected(0)
        idle = self.process is None
        self.mode.set_sensitive(idle)
        self.target.set_sensitive(idle)
        self.dns_options.set_visible(self.mode.get_selected() == 0)
        self.dns_options.set_sensitive(idle)
        self.kind.set_sensitive(idle and not reverse)
        self.query.set_sensitive(idle and bool(self.target.get_text().strip()))
        self._update_preview()

    def _command_argv(self, is_dns, dnssec):
        target = self.target.get_text()
        if not is_dns:
            return ["whois", *whois_arguments(target)]
        record = self.kind.get_selected_item()
        if record is None:
            raise ValueError("invalid_target")
        arguments = query_arguments(target, record.get_string(), self.resolver.get_text(), dnssec=dnssec)
        return ["dig", *arguments]

    def _update_preview(self, *_args):
        if self.process is not None:
            preview = self.executed_command
        else:
            try:
                command = self._command_argv(self.mode.get_selected() == 0, self.dnssec.get_active())
            except ValueError:
                preview = ""
            else:
                preview = join(command)
                if self.history and preview == self.history[-1].display_command:
                    preview = ""

        text = f"{PROMPT}{preview}" if preview else ""
        if text and self.history:
            text = HISTORY_SEPARATOR + text
        buffer = self.result.get_buffer()
        start, end = buffer.get_iter_at_mark(self.preview_start), buffer.get_end_iter()
        if buffer.get_text(start, end, False) != text:
            buffer.delete(start, end)
            buffer.insert(buffer.get_end_iter(), text)
            self.result.scroll_mark_onscreen(self.result_end)

    def _render_history(self):
        buffer = self.result.get_buffer()
        buffer.set_text(HISTORY_SEPARATOR.join(
            f"{PROMPT}{entry.display_command}\n\n{entry.output}" for entry in self.history
        ))
        buffer.move_mark(self.preview_start, buffer.get_end_iter())
        self.result.scroll_mark_onscreen(self.result_end)

    def _copy(self, _button):
        text = "\n\n".join(
            f"{entry.command}\n\n{entry.output}\n\n{entry.elapsed}" for entry in self.history
        )
        self.result.get_clipboard().set(text)

    def _render(self, status, output="", *, finished=False, dnssec=None):
        message = self.text[status]
        if dnssec is not None:
            message += " " + self.text["ad_yes" if dnssec else "ad_unknown"]
        self.status.set_text(message)
        elapsed_text = ""
        if finished:
            elapsed = (GLib.get_monotonic_time() - self.started_at) / 1000
            elapsed_text = self.text["elapsed"].format(elapsed=elapsed)
            self.history.append(LookupResult(self.executed_command, self.command, output or message, elapsed_text))
            self._render_history()
        self.elapsed.set_text(elapsed_text)
        self.elapsed.set_visible(finished)
        self.result_details.set_visible(bool(message or elapsed_text))
        self.copy.set_sensitive(bool(self.history))
        self._update_input()

    def _start(self):
        if self.process is not None:
            return
        self.is_dns = self.mode.get_selected() == 0
        self.request_dnssec = self.is_dns and self.dnssec.get_active()
        try:
            command = self._command_argv(self.is_dns, self.request_dnssec)
        except ValueError as error:
            self._render(str(error))
            return
        executable = GLib.find_program_in_path(command[0])
        if executable is None:
            self._render("missing" if self.is_dns else "missing_whois")
            return
        flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
        executed_command = join(command)
        command[0] = executable
        self.started_at = GLib.get_monotonic_time()
        try:
            self.process = Gio.Subprocess.new(command, flags)
        except GLib.Error:
            self._render("failed")
            return

        self.executed_command = executed_command
        self.command = join(command)
        self.cancellable = Gio.Cancellable.new()
        self.timer = GLib.timeout_add_seconds(8 if self.is_dns else 20, self._timed_out)
        self.process.communicate_utf8_async(None, self.cancellable, self._completed)
        self._render("working")

    def _completed(self, process, result):
        try:
            succeeded, output, error = process.communicate_utf8_finish(result)
            succeeded = succeeded and process.get_successful()
        except GLib.Error:
            succeeded, output, error = False, "", ""
        if self.process is not process:
            return
        self.process = self.cancellable = None
        self._clear_timer()
        output, error = output or "", error or ""
        details = "\n".join(part.strip() for part in (output, error) if part.strip())
        if self.is_dns:
            status = result_status(output, error, succeeded)
        elif not succeeded:
            status = "failed"
        else:
            status = "whois_answer" if output.strip() else "whois_empty"
        dnssec = (
            authenticated_data(output)
            if self.request_dnssec and status in {"answer", "empty", "not_found"}
            else None
        )
        self._render(status, details, finished=True, dnssec=dnssec)

    def _clear_timer(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def _stop(self):
        self._clear_timer()
        if self.process is not None:
            process, cancellable = self.process, self.cancellable
            self.process = self.cancellable = None
            cancellable.cancel()
            process.force_exit()

    def _timed_out(self):
        self.timer = 0
        self._stop()
        self._render("timeout", finished=True)
        return GLib.SOURCE_REMOVE

    def _on_close(self, _window):
        self._stop()
        self.history.clear()
        self.result.get_buffer().set_text("")
        self.window = None
        return False

    def close(self):
        if self.window is not None:
            window = self.window
            self._on_close(window)
            window.destroy()
