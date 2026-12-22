"""Headless tests for QPainter chart widgets in ui/components/charts.py."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QApplication

from ui.components.charts import (
    DonutChart,
    GroupedBarChart,
    HorizontalBarChart,
    TrendChart,
)
from ui.theme import Colors


def _app():
    return QApplication.instance() or QApplication([])


def _render(widget):
    widget.resize(480, 240)
    image = QImage(480, 240, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    widget.render(painter)
    painter.end()
    return image


def test_charts_render_with_data_and_empty_state():
    _app()

    hbar = HorizontalBarChart("Top earners", "Net earnings")
    hbar.set_data([])
    _render(hbar)
    hbar.set_data([("Teak Door", 12000.0, "₹12,000", Colors.GREEN), ("Sal Frame", 4500.0, "₹4,500", None)])
    _render(hbar)

    gbar = GroupedBarChart("Period comparison")
    gbar.set_data([("Revenue", 50000.0, 42000.0, "₹50,000", "₹42,000")])
    _render(gbar)

    donut = DonutChart("GST split")
    donut.set_data([("CGST", 900.0, "₹900", Colors.GREEN), ("SGST", 900.0, "₹900", Colors.TEAL)])
    _render(donut)

    trend = TrendChart("Monthly trend")
    trend.set_data(
        ["2026-01", "2026-02", "2026-03"],
        [
            ("Sales", [10000.0, 14000.0, 12000.0], Colors.BRAND_GOLD),
            ("Profit", [2000.0, 4000.0, -500.0], Colors.GREEN),
        ],
    )
    _render(trend)
