# SPDX-FileCopyrightText: 2026 Jordi Pons
# SPDX-License-Identifier: GPL-3.0-or-later
"""GTK dialog widgets and stable drop-down IDs for Notes."""
from __future__ import annotations

from typing import ClassVar

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GObject, Gtk, Pango


class DialogWindow(Gtk.Window):
    __gsignals__: ClassVar[dict] = {
        "response": (GObject.SignalFlags.RUN_LAST, None, (int,)),
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._responses: dict[int, Gtk.Button] = {}
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.add_css_class("termia-dialog-panel")
        self.set_child(outer)
        self._content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._content.add_css_class("termia-dialog-content")
        self._content.set_vexpand(True)
        outer.append(self._content)
        self._actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self._actions.set_halign(Gtk.Align.END)
        outer.append(self._actions)
        def key_pressed(controller, keyval, keycode, state):
            window = controller.get_widget()
            return (window._on_key_pressed(controller, keyval, keycode, state)
                    if isinstance(window, DialogWindow) else False)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", key_pressed)
        self.add_controller(keys)
        self.connect("close-request", lambda window: window._on_close_request(window))

    def get_content_area(self) -> Gtk.Box:
        return self._content

    def add_button(self, label: str, response: int) -> Gtk.Button:
        button = Gtk.Button(label=label)
        def clicked(source):
            window = source.get_root()
            if isinstance(window, DialogWindow):
                window.response(response)

        button.connect("clicked", clicked)
        self._responses[int(response)] = button
        self._actions.append(button)
        return button

    def get_widget_for_response(self, response: int) -> Gtk.Button | None:
        return self._responses.get(int(response))

    def set_default_response(self, response: int) -> None:
        self.set_default_widget(self.get_widget_for_response(response))

    def response(self, response: int) -> None:
        self.emit("response", int(response))

    def _on_key_pressed(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval != Gdk.KEY_Escape:
            return False
        self.response(Gtk.ResponseType.CANCEL)
        return True

    def _on_close_request(self, _window) -> bool:
        self.response(Gtk.ResponseType.DELETE_EVENT)
        return False


def text_choice() -> Gtk.DropDown:
    widget = Gtk.DropDown(model=Gtk.StringList.new([]))
    widget.add_css_class("termia-choice")
    widget._termia_choice_ids = []
    return widget


def constrain_choice(widget: Gtk.DropDown, width: int, maximum: int) -> None:
    factory = Gtk.SignalListItemFactory()

    def setup(_factory, item):
        label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        label.set_width_chars(width)
        label.set_max_width_chars(maximum)
        item.set_child(label)

    def bind(_factory, item):
        item.get_child().set_label(item.get_item().get_string())

    factory.connect("setup", setup)
    factory.connect("bind", bind)
    widget.set_factory(factory)


def append_choice(widget: Gtk.DropDown, value: str, label: str) -> None:
    widget._termia_choice_ids.append(value)
    widget.get_model().append(label)


def choice_index(widget: Gtk.DropDown) -> int:
    selected = widget.get_selected()
    return -1 if selected == Gtk.INVALID_LIST_POSITION else selected


def choice_id(widget: Gtk.DropDown) -> str | None:
    selected = choice_index(widget)
    ids = widget._termia_choice_ids
    return ids[selected] if 0 <= selected < len(ids) else None


def select_choice(widget: Gtk.DropDown, value: str) -> bool:
    ids = widget._termia_choice_ids
    if value not in ids:
        return False
    widget.set_selected(ids.index(value))
    return True


DIALOG_ACTION_SPACING = 8
DIALOG_ACTION_INSET_TOP = 16
DIALOG_ACTION_INSET_BOTTOM = 16
DIALOG_ACTION_INSET_START = 16
DIALOG_ACTION_INSET_END = 16


def configure_action_area(
    action_area: Gtk.Box, *, align: Gtk.Align | None = None,
) -> Gtk.Box:
    """Apply the shared action layout to a row built by an independent window."""
    if align is not None:
        action_area.set_halign(align)
    action_area.set_spacing(DIALOG_ACTION_SPACING)
    action_area.set_margin_top(DIALOG_ACTION_INSET_TOP)
    action_area.set_margin_bottom(DIALOG_ACTION_INSET_BOTTOM)
    action_area.set_margin_start(DIALOG_ACTION_INSET_START)
    action_area.set_margin_end(DIALOG_ACTION_INSET_END)
    return action_area


def add_dialog_action_button(
    dialog: DialogWindow,
    label: str,
    response: Gtk.ResponseType,
) -> Gtk.Button:
    """Add a dialog action and apply Termia's shared action-area layout."""
    button = dialog.add_button(label, response)
    action_area = button.get_parent()
    if isinstance(action_area, Gtk.Box):
        configure_action_area(action_area)
    return button
