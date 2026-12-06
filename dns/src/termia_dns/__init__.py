# SPDX-License-Identifier: GPL-3.0-or-later
API_VERSION = 2


def create(*, attach_window, apply_style):
    from .view import DnsTool

    return DnsTool(attach_window, apply_style)
