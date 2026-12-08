"""
ui/reports_screen.py

Reports screen — hides UUID item IDs, user-friendly column names.
"""

from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QPushButton,
    QGridLayout,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor

from ui.icons import IconButton
from ui.theme import Theme, Colors, Fonts
from ui.components.metric_card import MetricCard
from ui.gst_summary import GstSummaryPanel
from ui.report_insights import InsightsPanel
from services.money import inr
from services.report_service import ReportService
from ui.workers import load_async


class ReportsScreen(QWidget):

    def __init__(self):
        super().__init__()
        self._report_service = ReportService()
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(20)

        # Header
        header_row = QHBoxLayout()
        header = QLabel("Reports")
        header.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        header_row.addWidget(header)
        header_row.addStretch()

        refresh_btn = IconButton("🔄  Refresh")
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.setStyleSheet(Theme.btn_secondary())
        refresh_btn.clicked.connect(self.refresh_data)
        header_row.addWidget(refresh_btn)
        layout.addLayout(header_row)

        # Metric cards
        cards_grid = QGridLayout()
        cards_grid.setSpacing(14)

        self.card_today_orders = MetricCard(
            "Today's Bills", "0", Colors.GREEN, icon="🧾"
        )
        self.card_today_revenue = MetricCard(
            "Today's Revenue", "₹0.00", Colors.BLUE, icon="💰"
        )
        self.card_all_orders = MetricCard("Total Bills", "0", Colors.TEAL, icon="📜")
        self.card_total_revenue = MetricCard(
            "Total Revenue", "₹0.00", Colors.ORANGE, icon="📈"
        )
        self.card_total_tax = MetricCard("Total Tax", "₹0.00", Colors.PURPLE, icon="🏛️")
        self.card_low_stock = MetricCard("Low Stock Items", "0", Colors.RED, icon="⚠️")

        cards_grid.addWidget(self.card_today_orders, 0, 0)
        cards_grid.addWidget(self.card_today_revenue, 0, 1)
        cards_grid.addWidget(self.card_all_orders, 0, 2)
        cards_grid.addWidget(self.card_total_revenue, 1, 0)
        cards_grid.addWidget(self.card_total_tax, 1, 1)
        cards_grid.addWidget(self.card_low_stock, 1, 2)

        layout.addLayout(cards_grid)

        self.gst_panel = GstSummaryPanel(self._report_service)
        layout.addWidget(self.gst_panel)

        self.insights = InsightsPanel(self._report_service)
        layout.addWidget(self.insights)

        # Low stock alerts
        alert_header = QLabel("Low Stock Alerts")
        alert_header.setStyleSheet(Theme.subheading())
        layout.addWidget(alert_header)

        # Table — NO UUID Item ID, friendly column names
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(
            ["Item Name", "Code", "In Stock", "Reorder At"]
        )
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        Theme.style_table(self.table)

        layout.addWidget(self.table)

        # ── RBAC Overlay ──────────────────────────────
        self._enforce_rbac()

    def _enforce_rbac(self):
        from services.session import Session

        if not Session.can("reports:report:read"):
            # Hide the main content and show a permission denied message
            for i in range(self.layout().count()):
                widget = self.layout().itemAt(i).widget()
                if widget:
                    widget.hide()

            # Show lock icon and message
            lock_label = QLabel("Permission Denied")
            lock_label.setStyleSheet(Theme.heading(Fonts.HEADING_XL))
            lock_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

            sub_label = QLabel(
                "Only Owners and Managers can view business reports and analytics."
            )
            sub_label.setStyleSheet(
                f"color: {Colors.TEXT_SECONDARY}; font-size: {Fonts.BODY}px;"
            )
            sub_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

            self.layout().addStretch()
            self.layout().addWidget(lock_label)
            self.layout().addWidget(sub_label)
            self.layout().addStretch()

    def _fetch(self):
        svc = self._report_service
        return svc.get_dashboard_summary(), svc.get_sales_report(), svc.get_low_stock_items()

    def refresh_data(self):
        self._show(self._fetch())
        self._refresh_gst()

    def _refresh_gst(self):
        if self.gst_panel.isVisible():
            self.gst_panel.refresh()
        if self.insights.isVisible():
            self.insights.refresh()

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)
        self._refresh_gst()

    def _show(self, data):
        dash, sales, low_stock = data
        # Dashboard summary (today's data)
        if dash:
            self.card_today_orders.set_value(dash.get("today_sales_count", 0))
            self.card_today_revenue.set_value(
                f"{inr(float(dash.get('today_revenue', 0)))}"
            )
            self.card_low_stock.set_value(dash.get("low_stock_count", 0))

        # Sales report (all-time)
        if sales:
            self.card_all_orders.set_value(sales.get("total_orders", 0))
            self.card_total_revenue.set_value(
                f"{inr(float(sales.get('total_revenue', 0)))}"
            )
            self.card_total_tax.set_value(f"{inr(float(sales.get('total_tax', 0)))}")

        # Low stock items
        self.table.setRowCount(0)
        for row, item in enumerate(low_stock):
            self.table.insertRow(row)

            bg = QColor(Colors.LOW_STOCK_BG)

            name_item = QTableWidgetItem(item["name"])
            code_item = QTableWidgetItem(item.get("sku", ""))
            stock_item = QTableWidgetItem(str(item["current_stock"]))
            reorder_item = QTableWidgetItem(str(item["min_stock"]))

            stock_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            reorder_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            for cell in (name_item, code_item, stock_item, reorder_item):
                cell.setBackground(bg)

            self.table.setRowHeight(row, 42)
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, code_item)
            self.table.setItem(row, 2, stock_item)
            self.table.setItem(row, 3, reorder_item)
