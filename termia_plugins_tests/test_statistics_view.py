import unittest
from typing import get_type_hints

from .statistics_plugin_support import plugin_module

StatisticsPresenter = plugin_module("statistics_presenter").StatisticsPresenter
StatisticsDialog = plugin_module("statistics_view").StatisticsDialog
StatisticsDashboard = plugin_module("statistics_presenter").StatisticsDashboard
StatisticCard = plugin_module("statistics_presenter").StatisticCard
TopServerStat = plugin_module("statistics_utils").TopServerStat
view = plugin_module("statistics_view")
Gtk = view.Gtk
DialogWindow = view.DialogWindow
i18n = plugin_module("i18n")


class StatisticsDialogTests(unittest.TestCase):
    def test_presenter_annotation_supports_runtime_introspection(self):
        self.assertIs(get_type_hints(StatisticsDialog.__init__)["presenter"], StatisticsPresenter)

    def test_accepts_only_explicit_view_dependencies(self) -> None:
        make_window = object()
        presenter = object()
        def translate(key):
            return key

        dialog = StatisticsDialog(make_window, presenter, translate)

        self.assertIs(dialog.make_window, make_window)
        self.assertIs(dialog.presenter, presenter)
        self.assertIs(dialog.translate, translate)

    def make_view(self, dashboard=None, language="en"):
        windows = []

        def make_window(**kwargs):
            window = DialogWindow(apply_style=lambda *_args: None, **kwargs)
            self.addCleanup(window.destroy)
            windows.append(window)
            return window

        class Presenter:
            def dashboard(self):
                return dashboard

        return StatisticsDialog(make_window, Presenter(), i18n.translator(language)), windows

    def test_dashboard_groups_cards_in_two_equal_columns(self):
        labels = ("Connections", "Completed", "Average", "Longest")
        stat_view, windows = self.make_view(StatisticsDashboard(
            tuple(StatisticCard(label, "0") for label in labels), (), 1,
        ))
        stat_view.show()

        scroller = windows[0].get_content_area().get_first_child()
        grid = scroller.get_child().get_child().get_first_child()
        self.assertTrue(grid.get_column_homogeneous())
        self.assertEqual(
            [grid.get_child_at(column, row).get_first_child().get_label()
             for row in range(2) for column in range(2)],
            list(labels),
        )
        self.assertIsNone(grid.get_child_at(2, 0))

    def test_server_rows_keep_counts_and_share_the_same_scale(self):
        name = "Synthetic server with a long descriptive name"
        endpoint = "operator@example.invalid:2222"
        dashboard = StatisticsDashboard((), (
            TopServerStat(1, name, endpoint, 20),
            TopServerStat(2, "Backup", "", 5),
        ), 20)
        stat_view, _windows = self.make_view(dashboard)

        server_list = stat_view.build_top_servers_list(dashboard)
        for index, count in enumerate((20, 5)):
            row = server_list.get_row_at_index(index)
            content = row.get_child()
            header = content.get_first_child()
            bar = content.get_last_child()
            self.assertFalse(row.get_activatable())
            self.assertEqual(header.get_last_child().get_label(), str(count))
            self.assertEqual(bar.get_max_value(), 20)
            self.assertEqual(bar.get_value(), count)
        content = server_list.get_row_at_index(0).get_child()
        header = content.get_first_child()
        self.assertEqual(header.get_first_child().get_tooltip_text(), f"1. {name}")
        self.assertEqual(header.get_next_sibling().get_tooltip_text(), endpoint)

    def test_server_empty_state_is_localized(self):
        dashboard = StatisticsDashboard((), (), 1)
        messages = {
            "en": "No server connections recorded yet",
            "es": "Aún no se han registrado conexiones a servidores",
            "ca": "Encara no s'han registrat connexions a servidors",
        }
        for language, expected in messages.items():
            with self.subTest(language=language):
                stat_view, _windows = self.make_view(dashboard, language)
                section = stat_view.build_top_servers(dashboard)
                self.assertEqual(section.get_last_child().get_first_child().get_label(), expected)

    def test_session_shows_a_selectable_zero_in_a_separate_metric(self):
        stat_view, windows = self.make_view(language="es")
        stat_view.show_session(0)

        window = windows[0]
        scroller = window.get_content_area().get_first_child()
        card = scroller.get_child().get_child()
        self.assertEqual(card.get_first_child().get_label(), "Conexiones totales a este servidor")
        self.assertEqual(card.get_last_child().get_label(), "0")
        self.assertTrue(card.get_last_child().get_selectable())
        self.assertEqual(window.get_widget_for_response(Gtk.ResponseType.CLOSE).get_label(), "Cerrar")
