# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional, bounded resource monitoring owned by one independent window."""
from __future__ import annotations

import logging
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from math import atan2, ceil, degrees, hypot
from threading import Event
from time import monotonic
from weakref import ref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk, Pango

from .diagnostics import LocalProcessSampler
from .dialog_actions import add_dialog_action_button, configure_dialog_content
from .dialog_window import DialogWindow
from .i18n import translator

logger = logging.getLogger(__name__)

REFRESH_INTERVALS = (1, 2, 5, 10, 30)
DEFAULT_REFRESH_INTERVAL = 5
HISTORY_LENGTH = 60
CHART_DURATION = 300
COUNTER_FIELDS = ("sessions", "terminals", "ssh_clients", "local_terminals")


def memory_text(value):
    return "—" if value is None else f"{value / 1048576:.1f} MiB"


def cpu_text(value):
    return "—" if value is None else f"{value:.1f}%"


class ResourceChart(Gtk.Widget):
    def __init__(self, metric):
        super().__init__()
        self.samples = deque(maxlen=CHART_DURATION // min(REFRESH_INTERVALS) + 1)
        self.upper = 0.1
        # Choose the shade against the actual themed foreground (including Retron).
        self.colors = ("#1559a3", "#85c1ff") if metric == "cpu" else ("#743ba3", "#d5a5ff")
        self.set_hexpand(True)
        self.set_size_request(-1, 52)

    def do_snapshot(self, snapshot):
        if not self.samples:
            return
        width, height = self.get_width() - 6, self.get_height() - 6
        if width <= 0 or height <= 0:
            return
        foreground = self.get_style_context().get_color()
        light_foreground = (0.2126 * foreground.red + 0.7152 * foreground.green
                            + 0.0722 * foreground.blue) > 0.5
        color = Gdk.RGBA()
        color.parse(self.colors[light_foreground])
        latest = self.samples[-1][0]
        previous = None
        for timestamp, value, interval in self.samples:
            age = latest - timestamp
            if value is None or age > CHART_DURATION:
                previous = None
                continue
            x = 3 + width * (1 - age / CHART_DURATION)
            y = 3 + height * (1 - value / self.upper)
            if previous is not None:
                prev_time, prev_x, prev_y, prev_interval = previous
                if timestamp - prev_time <= max(interval, prev_interval) * 1.5:
                    dx, dy = x - prev_x, y - prev_y
                    snapshot.save()
                    snapshot.translate(Graphene.Point().init(prev_x, prev_y))
                    snapshot.rotate(degrees(atan2(dy, dx)))
                    snapshot.append_color(color, Graphene.Rect().init(0, -1, hypot(dx, dy), 2))
                    snapshot.restore()
            snapshot.append_color(color, Graphene.Rect().init(x - 1, y - 1, 2, 2))
            previous = timestamp, x, y, interval


class DiagnosticsWindow(DialogWindow):
    def __init__(self, application, context, translate, apply_style, *, sampler=None):
        super().__init__(apply_style=apply_style, application=application,
                         title=translate("diagnostics"), modal=False)
        self.apply_style = apply_style
        self.t = translate
        self.context = context
        self.sampler = sampler or LocalProcessSampler()
        self.closed = False
        self.cancelled = Event()
        self.history = deque(maxlen=HISTORY_LENGTH)
        self.refresh_interval = DEFAULT_REFRESH_INTERVAL
        self._future = None
        self._timer = None
        self._poll = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="termia-diagnostics")
        self.set_default_size(760, 640)
        header = Gtk.HeaderBar(show_title_buttons=True)
        header.set_decoration_layout(":minimize,maximize,close")
        self.set_titlebar(header)
        content = configure_dialog_content(self.get_content_area(), spacing=12)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                     overlay_scrolling=True, vexpand=True)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_margin_end(18)
        scroller.set_child(body)
        content.append(scroller)
        body.append(Gtk.Label(label=self.t("diagnostics_intro"), wrap=True, xalign=0))
        controls = Gtk.Box(spacing=8)
        self.status = Gtk.Label(label=self.t("diagnostics_sampling"), wrap=True, xalign=0, hexpand=True)
        controls.append(self.status)
        refresh_label = self.t("diagnostics_refresh")
        controls.append(Gtk.Label(label=refresh_label))
        refresh = Gtk.DropDown.new_from_strings([f"{interval} s" for interval in REFRESH_INTERVALS])
        refresh.set_valign(Gtk.Align.CENTER)
        refresh.set_selected(REFRESH_INTERVALS.index(self.refresh_interval))
        refresh.update_property([Gtk.AccessibleProperty.LABEL], [refresh_label])
        refresh.connect("notify::selected", self._refresh_changed)
        controls.append(refresh)
        body.append(controls)
        body.append(self._session_counters())
        self.values = {}
        self.memory_percent = {}
        self.charts = {}
        self.chart_maximums = {}
        card_style = Gtk.CssProvider()
        card_style.load_from_data(
            b".diagnostics-resource { border: 1px solid alpha(currentColor, 0.28); "
            b"border-radius: 8px; padding: 9px 12px; }"
        )
        for group in ("main", "children"):
            title = Gtk.Label(label=self.t("diagnostics_" + group), xalign=0)
            title.add_css_class("heading")
            body.append(title)
            cards = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
            for metric in ("cpu", "memory"):
                cards.append(self._resource_card(group, metric, card_style))
            body.append(cards)
            grid = Gtk.Grid(column_spacing=12, halign=Gtk.Align.START)
            for column, metric in enumerate(("threads", "descriptors", "processes")):
                label = Gtk.Label(label=self.t("diagnostics_" + metric), xalign=0)
                value = Gtk.Label(label="—", xalign=0, selectable=True)
                attributes = Pango.AttrList()
                attributes.insert(Pango.attr_scale_new(1.35))
                attributes.insert(Pango.attr_weight_new(Pango.Weight.SEMIBOLD))
                value.set_attributes(attributes)
                grid.attach(label, column * 2, 0, 1, 1)
                grid.attach(value, column * 2 + 1, 0, 1, 1)
                self.values[group, metric] = value
            body.append(grid)
        self.orphans = Gtk.Label(wrap=True, xalign=0)
        body.append(self.orphans)
        self.process_expander, self.process_view = self._details(body, "diagnostics_process_list", expanded=True)
        self.history_expander, self.history_view = self._details(body, "diagnostics_history")
        self.history_expander.connect("notify::expanded", self._history_toggled)
        note = Gtk.Label(label=self.t("diagnostics_measurement_note"), wrap=True, xalign=0)
        note.add_css_class("dim-label")
        body.append(note)
        add_dialog_action_button(self, self.t("close"), Gtk.ResponseType.CLOSE)
        self.connect("response", lambda window, _response: window.destroy())
        self.connect("destroy", lambda window: window.stop())
        self.connect("unrealize", lambda window: window.stop())
        self._timer = GLib.timeout_add(self.refresh_interval * 1000, self._sample)
        self._sample()

    def _session_counters(self):
        row = Gtk.Box(spacing=10, homogeneous=True)
        style = Gtk.CssProvider()
        style.load_from_data(
            b".diagnostics-counter { border: 1px solid; border-radius: 8px; padding: 5px 8px; } "
            b".diagnostics-counter.sessions { border-color: #638bc5; background-color: alpha(#638bc5, 0.15); } "
            b".diagnostics-counter.terminals { border-color: #5a988d; background-color: alpha(#5a988d, 0.15); } "
            b".diagnostics-counter.ssh_clients { border-color: #9a7cb9; background-color: alpha(#9a7cb9, 0.15); } "
            b".diagnostics-counter.local_terminals { border-color: #9c8973; background-color: alpha(#9c8973, 0.15); }"
        )
        self.counters = {}
        for field in COUNTER_FIELDS:
            title = self.t("diagnostics_" + field)
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            card.add_css_class("diagnostics-counter")
            card.add_css_class(field)
            card.get_style_context().add_provider(style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            value = Gtk.Label(label="—", selectable=True)
            value.update_property([Gtk.AccessibleProperty.LABEL], [title])
            attributes = Pango.AttrList()
            attributes.insert(Pango.attr_scale_new(1.45))
            attributes.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
            value.set_attributes(attributes)
            card.append(value)
            card.append(Gtk.Label(label=title, wrap=True, justify=Gtk.Justification.CENTER))
            self.counters[field] = value
            row.append(card)
        return row

    def _refresh_changed(self, dropdown, _property):
        if self.closed or dropdown.get_selected() >= len(REFRESH_INTERVALS):
            return
        self.refresh_interval = REFRESH_INTERVALS[dropdown.get_selected()]
        if self._timer is not None:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(self.refresh_interval * 1000, self._sample)

    def _resource_card(self, group, metric, style):
        key = group, metric
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.add_css_class("diagnostics-resource")
        card.get_style_context().add_provider(style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        title = Gtk.Label(label=self.t("diagnostics_" + metric), xalign=0, wrap=True)
        title.add_css_class("heading")
        card.append(title)
        value = Gtk.Label(label="—", xalign=0, selectable=True)
        self.values[key] = value
        primary = value
        if metric == "memory":
            primary = Gtk.Label(label="—", xalign=0, selectable=True)
            basis = self.t("diagnostics_memory_basis")
            primary.set_tooltip_text(basis)
            primary.update_property([Gtk.AccessibleProperty.DESCRIPTION], [basis])
            self.memory_percent[group] = primary
        attributes = Pango.AttrList()
        attributes.insert(Pango.attr_scale_new(1.7))
        attributes.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
        primary.set_attributes(attributes)
        card.append(primary)
        if metric == "memory":
            card.append(value)
        else:
            card.append(Gtk.Label(label=self.t("diagnostics_cpu_basis"), xalign=0, wrap=True))

        plot = Gtk.Grid(column_spacing=6, row_spacing=3)
        axis = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        chart = ResourceChart(metric)
        chart.set_tooltip_text(self.t("diagnostics_history"))
        self.charts[key] = chart
        maximum = Gtk.Label(label=f"{chart.upper:g}%", xalign=1)
        self.chart_maximums[key] = maximum
        axis.append(maximum)
        axis.append(Gtk.Label(label="0%", xalign=1, valign=Gtk.Align.END, vexpand=True))
        plot.attach(axis, 0, 0, 1, 1)
        plot.attach(chart, 1, 0, 1, 1)
        times = Gtk.Box()
        times.append(Gtk.Label(label="−5 min", xalign=0, hexpand=True))
        times.append(Gtk.Label(label=self.t("diagnostics_now"), xalign=1))
        plot.attach(times, 1, 1, 1, 1)
        card.append(plot)
        return card

    def _record_charts(self, timestamp, values):
        for key, chart in self.charts.items():
            chart.samples.append((timestamp, values.get(key), self.refresh_interval))
        for metric in ("cpu", "memory"):
            keys = (("main", metric), ("children", metric))
            peak = max(
                (value for key in keys for sampled_at, value, _interval in self.charts[key].samples
                 if value is not None and timestamp - sampled_at <= CHART_DURATION),
                default=0,
            )
            step = 0.1
            if metric == "cpu":
                for boundary in (1, 10, 100):
                    if peak > boundary:
                        step = boundary
            upper = step * max(1, ceil(peak / step))
            for key in keys:
                chart = self.charts[key]
                chart.upper = upper
                self.chart_maximums[key].set_text(f"{upper:g}%")
                chart.queue_draw()

    def _details(self, parent, key, expanded=False):
        expander = Gtk.Expander(label=self.t(key), expanded=expanded)
        view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
        view.update_property([Gtk.AccessibleProperty.LABEL], [self.t(key)])
        scroller = Gtk.ScrolledWindow(min_content_height=120, max_content_height=220,
                                     propagate_natural_height=True, has_frame=True)
        scroller.set_margin_top(12)
        scroller.set_margin_bottom(6)
        self.apply_style(scroller, "text_frame")
        scroller.set_child(view)
        expander.set_child(scroller)
        parent.append(expander)
        return expander, view

    @staticmethod
    def _history_toggled(expander, _property):
        window = expander.get_root()
        if isinstance(window, DiagnosticsWindow) and not window.closed and expander.get_expanded():
            window.history.clear()
            buffer = window.history_view.get_buffer()
            buffer.set_text(window.t("diagnostics_history_columns") + "\n")
            buffer.place_cursor(buffer.get_start_iter())

    def _record_history(self):
        if self.closed or not self.history_expander.get_expanded():
            return
        buffer = self.history_view.get_buffer()
        # Edit only the new/expired rows so GTK retains the reader's position
        # and selections in the remaining text instead of rebuilding the view.
        now = monotonic()
        while self.history and (len(self.history) == self.history.maxlen
                                or now - self.history[0][0] > CHART_DURATION):
            first = buffer.get_start_iter()
            first.forward_line()  # Keep the column heading.
            end = first.copy()
            end.forward_line()
            buffer.delete(first, end)
            self.history.popleft()
        line = (f"{datetime.now():%H:%M:%S}  "
                f"{self.values['main', 'cpu'].get_text():>7}  "
                f"{self.values['main', 'memory'].get_text():>12}  "
                f"{self.values['children', 'cpu'].get_text():>7}  "
                f"{self.values['children', 'memory'].get_text():>12}")
        self.history.append((now, line))
        buffer.insert(buffer.get_end_iter(), line + "\n")

    def _sample(self):
        if self.closed:
            return GLib.SOURCE_REMOVE
        if self._future is None:
            # Only this immutable snapshot crosses from GTK to the worker.
            self._future = self._executor.submit(self.sampler.sample, self.context(), self.cancelled)
            self._poll = GLib.timeout_add(100, self._receive)
        return GLib.SOURCE_CONTINUE

    def _receive(self):
        if self.closed:
            self._poll = None
            return GLib.SOURCE_REMOVE
        if not self._future.done():
            return GLib.SOURCE_CONTINUE
        self._poll = None
        future, self._future = self._future, None
        try:
            snapshot = future.result()
        except Exception:
            logger.exception("Local diagnostics sampling failed")
            self.status.set_text(self.t("diagnostics_unavailable"))
            self._record_charts(monotonic(), {})
        else:
            self.render(snapshot)
        return GLib.SOURCE_REMOVE

    def render(self, snapshot):
        self.status.set_text(self.t("diagnostics_partial" if snapshot.incomplete else "diagnostics_live"))
        for field, counter in self.counters.items():
            counter.set_text(str(getattr(snapshot.context, field)))
        chart_values = {}
        for group, samples in (("main", (snapshot.main,) if snapshot.main else ()),
                               ("children", snapshot.children)):
            available = snapshot.main is not None or bool(samples)
            def total(field, samples=samples, available=available):
                items = [getattr(sample, field) for sample in samples]
                return sum(items) if available and all(item is not None for item in items) else None

            cpu = total("cpu")
            rss = sum(p.reading.rss for p in samples) if available else None
            memory_percent = (
                rss / snapshot.memory_total * 100 if rss is not None and snapshot.memory_total else None
            )
            self.memory_percent[group].set_text(
                "—" if memory_percent is None else f"{memory_percent:.3f}%"
            )
            chart_values[group, "cpu"] = cpu
            chart_values[group, "memory"] = memory_percent
            descriptors = total("descriptors")
            data = {
                "cpu": cpu_text(cpu),
                "memory": memory_text(rss),
                "threads": str(sum(p.reading.threads for p in samples)) if available else "—",
                "descriptors": str(descriptors) if descriptors is not None else "—",
                "processes": str(len(samples)) if available else "—",
            }
            for metric, value in data.items():
                self.values[group, metric].set_text(value)
        self._record_charts(snapshot.timestamp, chart_values)
        count = sum(sample.possible_orphan for sample in snapshot.children)
        self.orphans.set_text(self.t("diagnostics_orphans").format(count=count))
        self.orphans.set_visible(count > 0)
        lines = [self.t("diagnostics_process_columns")]
        samples = ((snapshot.main,) if snapshot.main else ()) + snapshot.children
        for sample in samples[:250]:
            record = sample.reading
            kind = "main" if sample is snapshot.main else ("orphan" if sample.possible_orphan else sample.kind)
            lines.append(f"{record.pid:>7}  {record.name:<16}  {cpu_text(sample.cpu):>7}  "
                         f"{memory_text(record.rss):>12}  {record.threads:>4}  "
                         f"{sample.descriptors if sample.descriptors is not None else '—':>5}  "
                         f"{self.t('diagnostics_kind_' + kind)}")
        if len(samples) > 250:
            lines.append(self.t("diagnostics_truncated"))
        self.process_view.get_buffer().set_text("\n".join(lines))
        self._record_history()

    def stop(self):
        if getattr(self, "closed", True):
            return
        self.closed = True
        self.cancelled.set()
        for source in (self._timer, self._poll):
            if source is not None:
                GLib.source_remove(source)
        self._timer = self._poll = None
        if self._future is not None:
            self._future.cancel()
            self._future = None
        self._executor.shutdown(wait=False, cancel_futures=True)

    def destroy(self):
        self.stop()
        super().destroy()


class DiagnosticsTool:
    def __init__(self, attach_window, context, apply_style):
        self.attach_window = attach_window
        self.apply_style = apply_style
        self.context = context
        self.window = None

    def show(self, language):
        if self.window is None or self.window.closed:
            self.window = DiagnosticsWindow(
                None, self.context, translator(language), self.apply_style
            )
            try:
                self.attach_window(self.window)
            except Exception:
                self.window.destroy()
                self.window = None
                raise
            owner = ref(self)

            def released(window):
                tool = owner()
                if tool is not None and getattr(tool, "window", None) is window:
                    tool.window = None

            self.window.connect("unrealize", released)
            self.window.connect("destroy", released)
        self.window.present()
        return self.window

    def close(self, *_args):
        if self.window is not None:
            window, self.window = self.window, None
            window.destroy()
