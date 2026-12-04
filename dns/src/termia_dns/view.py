# SPDX-License-Identifier: GPL-3.0-or-later
from shlex import join

from gi.repository import Gio, GLib, Gtk, Pango

from .messages import MESSAGES
from .query import (
    RECORD_TYPES,
    address,
    authenticated_data,
    query_arguments,
    result_status,
    whois_arguments,
)


class DnsTool:
    def __init__(self, attach_window, apply_style):
        self.attach_window = attach_window
        self.apply_style = apply_style
        self.window = None
        self.process = None
        self.cancellable = None
        self.timer = 0
        self.command = ""
        self.started_at = 0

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

        row = Gtk.Box(spacing=8)
        self.mode = Gtk.DropDown.new_from_strings((self.text["dns"], "WHOIS"))
        self.mode.connect("notify::selected", self._update_input)
        self.target = Gtk.Entry(placeholder_text=self.text["target"], hexpand=True, max_length=253)
        self.reverse = False
        self.kind = Gtk.DropDown.new_from_strings(RECORD_TYPES)
        self.query = Gtk.Button(label=self.text["query"])
        self.query.add_css_class("suggested-action")
        self.query.set_sensitive(False)
        self.target.connect("changed", self._update_input)
        self.target.connect("activate", lambda *_: self._start())
        self.query.connect("clicked", lambda *_: self._start())
        for widget in (self.mode, self.target, self.query):
            row.append(widget)
        content.append(row)

        self.dns_options = Gtk.Box(spacing=8)
        self.resolver = Gtk.Entry(
            placeholder_text=self.text["resolver"], hexpand=True, max_length=253,
        )
        self.dnssec = Gtk.CheckButton(label="DNSSEC", active=True)
        for widget in (self.kind, self.resolver, self.dnssec):
            self.dns_options.append(widget)
        content.append(self.dns_options)

        self.copy = Gtk.Button(label=self.text["copy"], halign=Gtk.Align.END)
        self.copy.set_sensitive(False)
        self.copy.connect("clicked", self._copy)
        content.append(self.copy)

        self.status = Gtk.Label(xalign=0, wrap=True, selectable=True)
        content.append(self.status)
        self.result = Gtk.TextView(
            editable=False, cursor_visible=False, monospace=True,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=8, right_margin=8, top_margin=8, bottom_margin=8,
        )
        scroller = Gtk.ScrolledWindow(vexpand=True, has_frame=True)
        self.apply_style(scroller, "text_frame")
        scroller.set_child(self.result)
        content.append(scroller)

        self.footer = Gtk.Label(
            xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
            selectable=True, margin_top=8, margin_bottom=8, margin_start=10, margin_end=10,
        )
        self.footer_frame = Gtk.Frame(child=self.footer, visible=False)
        self.apply_style(self.footer_frame, "text_frame")
        content.append(self.footer_frame)

        actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        close = Gtk.Button(label=self.text["close"])
        close.connect("clicked", lambda _button: self.window.close())
        actions.append(close)
        content.append(actions)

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

    def _copy(self, _button):
        buffer = self.result.get_buffer()
        text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        footer = self.footer.get_text()
        self.result.get_clipboard().set("\n\n".join(part for part in (text, footer) if part))

    def _render(self, status, output="", *, finished=False, dnssec=None):
        message = self.text[status]
        if dnssec is not None:
            message += " " + self.text["ad_yes" if dnssec else "ad_unknown"]
        self.status.set_text(message)
        self.result.get_buffer().set_text(output)
        footer = ""
        if finished:
            elapsed = (GLib.get_monotonic_time() - self.started_at) / 1000
            footer = self.text["execution"].format(command=self.command, elapsed=elapsed)
        self.footer.set_text(footer)
        self.footer_frame.set_visible(bool(footer))
        self.copy.set_sensitive(bool(output or footer))
        self._update_input()

    def _start(self):
        if self.process is not None:
            return
        self.is_dns = self.mode.get_selected() == 0
        self.request_dnssec = self.is_dns and self.dnssec.get_active()
        target = self.target.get_text()
        try:
            if self.is_dns:
                record_type = self.kind.get_selected_item().get_string()
                arguments = query_arguments(target, record_type, self.resolver.get_text(),
                                            dnssec=self.request_dnssec)
            else:
                arguments = whois_arguments(target)
        except ValueError as error:
            self._render(str(error))
            return
        program = "dig" if self.is_dns else "whois"
        executable = GLib.find_program_in_path(program)
        if executable is None:
            self._render("missing" if self.is_dns else "missing_whois")
            return
        flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
        command = [executable, *arguments]
        self.started_at = GLib.get_monotonic_time()
        try:
            self.process = Gio.Subprocess.new(command, flags)
        except GLib.Error:
            self._render("failed")
            return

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
        self.window = None
        return False

    def close(self):
        self._stop()
        if self.window is not None:
            window, self.window = self.window, None
            window.destroy()
