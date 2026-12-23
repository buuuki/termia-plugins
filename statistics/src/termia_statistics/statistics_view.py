# SPDX-FileCopyrightText: 2026 Jordi Pons
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Pango

from .dialog_actions import add_dialog_action_button, configure_dialog_content
from .dialog_window import DialogWindow
from .statistics_presenter import (
    StatisticCard,
    StatisticsDashboard,
    StatisticsPresenter,
)


class StatisticsDialog:
    """Builds the statistics dialog from explicit GTK and presentation dependencies."""

    def __init__(
        self,
        make_window: Callable[..., DialogWindow],
        presenter: StatisticsPresenter,
        translate: Callable[[str], str],
    ) -> None:
        self.make_window = make_window
        self.presenter = presenter
        self.translate = translate

    def show(self) -> None:
        dialog = self.make_window(title=self.translate("statistics_title"), modal=True)
        dialog.set_resizable(True)
        dialog.set_default_size(620, 620)
        add_dialog_action_button(
            dialog, self.translate("close"), Gtk.ResponseType.CLOSE,
        )

        dashboard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_end=16)
        self.add_scrollable_content(dialog, dashboard)
        presentation = self.presenter.dashboard()
        cards = Gtk.Grid(column_homogeneous=True, column_spacing=10, row_spacing=10)
        for index, card in enumerate(presentation.cards):
            cards.attach(self.build_stat_card(card), index % 2, index // 2, 1, 1)
        dashboard.append(cards)
        dashboard.append(self.build_top_servers(presentation))

        dialog.connect("response", lambda current, _response: current.destroy())
        dialog.present()

    def show_session(self, server_connections: int) -> None:
        dialog = self.make_window(
            title=self.translate("session_statistics"),
            modal=True,
        )
        dialog.set_resizable(False)
        dialog.set_default_size(360, 168)
        close_button = add_dialog_action_button(
            dialog, self.translate("close"), Gtk.ResponseType.CLOSE,
        )
        card = self.build_stat_card(
            StatisticCard(self.translate("server_connections"), str(server_connections)),
            selectable=True,
        )
        self.add_scrollable_content(dialog, card)
        dialog.set_focus(close_button)
        dialog.connect("response", lambda current, _response: current.destroy())
        dialog.present()

    def add_scrollable_content(self, dialog: DialogWindow, widget: Gtk.Widget) -> None:
        scroller = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            overlay_scrolling=True,
            vexpand=True,
        )
        scroller.set_child(widget)
        configure_dialog_content(dialog.get_content_area()).append(scroller)

    def build_stat_card(
        self, presentation: StatisticCard, *, selectable: bool = False,
    ) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        card.add_css_class("stat-card")
        title_label = Gtk.Label(label=presentation.title, xalign=0, wrap=True)
        title_label.add_css_class("stat-card-title")
        value_label = Gtk.Label(label=presentation.value, xalign=0, selectable=selectable)
        value_label.add_css_class("stat-card-value")
        card.append(title_label)
        card.append(value_label)
        if presentation.subtitle:
            subtitle_label = Gtk.Label(label=presentation.subtitle, xalign=0, wrap=True)
            subtitle_label.add_css_class("stat-card-subtitle")
            subtitle_label.add_css_class("dim-label")
            card.append(subtitle_label)
        return card

    def build_top_servers(self, presentation: StatisticsDashboard) -> Gtk.Widget:
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        section.add_css_class("stat-card")
        heading = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        title = Gtk.Label(label=self.translate("top_servers"), xalign=0, hexpand=True, wrap=True)
        title.add_css_class("heading")
        heading.append(title)
        section.append(heading)
        if not presentation.top_servers:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            message = Gtk.Label(label=self.translate("no_server_connections"), wrap=True)
            message.add_css_class("dim-label")
            empty.append(message)
            section.append(empty)
            return section

        units = Gtk.Label(label=self.translate("connections"), xalign=1, margin_end=8)
        units.add_css_class("dim-label")
        heading.append(units)
        section.append(self.build_top_servers_list(presentation))
        return section

    def build_top_servers_list(self, presentation: StatisticsDashboard) -> Gtk.ListBox:
        list_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        transparent = Gtk.CssProvider()
        transparent.load_from_data(b"list { background: transparent; border-radius: 10px; } row { background: transparent; } .stat-row { border-bottom: none; }")
        list_box.set_overflow(Gtk.Overflow.HIDDEN)
        list_box.get_style_context().add_provider(transparent, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        for item in presentation.top_servers:
            row = Gtk.ListBoxRow(activatable=False, selectable=False, focusable=False)
            row.get_style_context().add_provider(transparent, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
            row_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            row_box.add_css_class("stat-row")
            row_box.get_style_context().add_provider(transparent, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
            header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            name_label = self.build_server_label(f"{item.index}. {item.name}")
            name_label.set_hexpand(True)
            name_label.add_css_class("heading")
            count_label = Gtk.Label(label=str(item.count), xalign=1)
            count_label.add_css_class("heading")
            header.append(name_label)
            header.append(count_label)
            row_box.append(header)
            if item.subtitle:
                subtitle_label = self.build_server_label(item.subtitle)
                subtitle_label.add_css_class("dim-label")
                row_box.append(subtitle_label)
            progress = Gtk.LevelBar.new_for_interval(0, max(1, presentation.max_server_count))
            progress.set_value(item.count)
            progress.set_hexpand(True)
            row_box.append(progress)
            row.set_child(row_box)
            list_box.append(row)
        return list_box

    def build_server_label(self, text: str) -> Gtk.Label:
        return Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END, tooltip_text=text)
