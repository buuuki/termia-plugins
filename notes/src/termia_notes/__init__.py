# SPDX-License-Identifier: GPL-3.0-or-later
"""Factory and lifecycle for the external Notes editor."""
from .i18n import translator
from .notes_dialogs import NotesDialogs
from .notes_presenter import NotesPresenter

API_VERSION = 2


class NotesController:
    def __init__(self, notes_data, attach_window, ensure_writable, show_error, show_toast):
        self._data = notes_data
        self._attach_window = attach_window
        self._ensure_writable = ensure_writable
        self._show_error = show_error
        self._show_toast = show_toast
        self._language = None
        self._editor = None

    def show(self, language: str) -> None:
        self._show_scope(language, None)

    def show_session(self, language: str, server_id: str) -> None:
        self._show_scope(language, server_id)

    def _show_scope(self, language: str, server_id: str | None) -> None:
        language = language if language in {"en", "es", "ca"} else "en"
        if self._editor is not None and language != self._language:
            if not self.prepare_close():
                return
            self.close()
        if self._editor is None:
            data = self._data
            self._editor = NotesDialogs(
                self._attach_window, data, NotesPresenter(data.notes, data.categories, data.servers),
                translator(language), self._ensure_writable, self._show_error, self._show_toast,
            )
            self._language = language
        self._editor.show_manager(server_id)

    def prepare_close(self) -> bool:
        return self._editor is None or self._editor.prepare_close()

    def close(self) -> None:
        if self._editor is not None:
            self._editor.close()
            self._editor = None


def create(*, notes_data, attach_window, notes_ensure_writable, notes_show_error, notes_show_toast):
    return NotesController(
        notes_data, attach_window, notes_ensure_writable, notes_show_error, notes_show_toast,
    )
