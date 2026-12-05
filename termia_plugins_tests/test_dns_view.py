# SPDX-License-Identifier: GPL-3.0-or-later
import sys
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import Mock, patch

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk


@unittest.skipUnless(Gtk.init_check(), "GTK display unavailable")
class DnsHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(__file__).resolve().parents[1] / "dns/src"
        with patch.object(sys, "path", [str(source), *sys.path]):
            cls.view = import_module("termia_dns.view")

    def setUp(self):
        self.tool = self.view.DnsTool(Mock(), Mock())
        self.tool.show("en")
        self.addCleanup(self.tool.close)
        launch = patch.object(self.view.Gio.Subprocess, "new", side_effect=lambda *_args: Mock())
        find = patch.object(self.view.GLib, "find_program_in_path", side_effect=lambda name: f"/usr/bin/{name}")
        for patcher in (launch, find):
            patcher.start()
            self.addCleanup(patcher.stop)

    def panel(self):
        buffer = self.tool.result.get_buffer()
        return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)

    def start_lookup(self, target):
        self.tool.target.set_text(target)
        self.tool.query.emit("clicked")
        return self.tool.process

    def finish_lookup(self, process, output):
        process.communicate_utf8_finish.return_value = (True, output, "")
        callback = process.communicate_utf8_async.call_args.args[-1]
        callback(process, None)

    def copy_history(self):
        clipboard = Mock()
        with patch.object(self.tool.result, "get_clipboard", return_value=clipboard):
            self.tool.copy.emit("clicked")
        return clipboard.set.call_args.args[0]

    def test_completed_history_stays_visible_and_copies_without_the_next_prompt(self):
        self.assertFalse(self.tool.copy.get_sensitive())
        first = self.start_lookup("first.example.invalid")
        self.finish_lookup(first, "First response")

        self.tool.mode.set_selected(1)
        self.tool.target.set_text("second.example.invalid")
        self.assertIn(f"First response{self.view.HISTORY_SEPARATOR}user@hostname:~$ whois", self.panel())

        second = self.start_lookup("second.example.invalid")
        self.assertIn("First response", self.panel())
        self.assertNotIn("second.example.invalid", self.copy_history())
        self.finish_lookup(second, "Second response")

        panel = self.panel()
        self.assertLess(panel.index("First response"), panel.index("Second response"))
        self.assertEqual(panel.count(self.view.HISTORY_SEPARATOR), 1)
        self.tool.target.set_text("preview.example.invalid")
        copied = self.copy_history()
        self.assertIn("/usr/bin/dig", copied)
        self.assertIn("/usr/bin/whois -- second.example.invalid", copied)
        self.assertLess(copied.index("First response"), copied.index("Second response"))
        self.assertEqual(copied.count("Total time:"), 2)
        self.assertNotIn("preview.example.invalid", copied)
        self.assertNotIn(self.view.HISTORY_SEPARATOR, copied)

    def test_keeps_latest_hundred_and_clears_history_on_close(self):
        self.tool.mode.set_selected(1)
        for index in range(101):
            process = self.start_lookup(f"query-{index}.example.invalid")
            self.finish_lookup(process, f"Response [{index}]")

        panel = self.panel()
        self.assertNotIn("Response [0]", panel)
        self.assertIn("Response [1]", panel)
        self.assertIn("Response [100]", panel)
        self.assertEqual(panel.count(self.view.HISTORY_SEPARATOR), 99)
        self.assertNotIn("Response [0]", self.copy_history())

        self.tool.window.close()
        self.assertFalse(self.tool.history)
        self.tool.show("en")
        self.assertEqual(self.panel(), "")
        self.assertFalse(self.tool.copy.get_sensitive())
