"""
ui/profit_screen.py

What the business really earned: sales billed and demolition money, minus timber bought,
wages paid and expenses; side by side for the shop, the timber depot and demolition, and
month by month. Owner and manager only.
"""

import requests
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.icons import IconButton
from services.api_client import APIError
from services.money_service import PERIODS, MoneyService, period_range, rupees
from ui.components.charts import DonutChart, GroupedBarChart, TrendChart
from ui.components.metric_card import MetricCard
from ui.errors import handle_permissions
from ui.theme import Colors, Fonts, Theme
from ui.workers import load_async


def _partners_words(rep: dict) -> str:
    """The profit above counts demolition work in full; say how much of it is not ours."""
    share = float(rep.get("partners_share") or 0)
    if not share:
        return ""
    what = "profit" if share > 0 else "loss"
    return f"\nOf the demolition {what} so far, your partners' part is {rupees(abs(share))}."


class ProfitScreen(QWidget):
    def __init__(self):
        super().__init__()
        self._svc = MoneyService()
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)
        head = QHBoxLayout()
        title = QLabel("Profit")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        self.period = QComboBox()
        for label, key in PERIODS:
            self.period.addItem(label, key)
        self.period.setStyleSheet(Theme.input_style())
        self.period.currentIndexChanged.connect(lambda _i: self.refresh_data())
        head.addWidget(self.period)
        refresh = IconButton("🔄  Refresh")
        refresh.setStyleSheet(Theme.btn_secondary())
        refresh.clicked.connect(self.refresh_data)
        head.addWidget(refresh)
        layout.addLayout(head)

        grid = QGridLayout()
        grid.setSpacing(14)
        self.cards = {
            "sales": MetricCard("Sales billed (before GST)", "₹0.00", Colors.GREEN, icon="🧾"),
            "purchases": MetricCard("Timber & materials bought", "₹0.00", Colors.BLUE, icon="🌳"),
            "wages": MetricCard("Wages paid", "₹0.00", Colors.PURPLE, icon="👷"),
            "expenses": MetricCard("Other expenses", "₹0.00", Colors.ORANGE, icon="💸"),
            "profit": MetricCard("Profit", "₹0.00", Colors.GREEN, icon="💹"),
            "margin": MetricCard("Margin", "0%", Colors.GREEN, icon="📈"),
        }
        for i, key in enumerate(self.cards):
            grid.addWidget(self.cards[key], i // 3, i % 3)
        layout.addLayout(grid)

        self.owed = QLabel("")
        self.owed.setWordWrap(True)
        self.owed.setStyleSheet(f"color: {Colors.TEXT_PRIMARY}; font-weight: 600;")
        layout.addWidget(self.owed)
        self.where = QLabel("")
        self.where.setWordWrap(True)
        self.where.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        layout.addWidget(self.where)

        charts_row = QHBoxLayout()
        charts_row.setSpacing(12)
        self.trend_chart = TrendChart("Monthly trend", "Sales, total costs, and net profit")
        self.expense_donut = DonutChart("Expense breakdown", "Other expenses by category")
        self.business_chart = GroupedBarChart("Business lines", "Money in vs money out")
        charts_row.addWidget(self.trend_chart, 2)
        charts_row.addWidget(self.expense_donut, 1)
        charts_row.addWidget(self.business_chart, 1)
        layout.addLayout(charts_row)

        self.forecast_note = QLabel("")
        self.forecast_note.setWordWrap(True)
        self.forecast_note.setStyleSheet(f"color: {Colors.TEXT_PRIMARY}; font-weight: 600;")
        layout.addWidget(self.forecast_note)

        self.business_title = QLabel("By business (double-click a line for what makes it up)")
        self.business_title.setStyleSheet(Theme.subheading())
        layout.addWidget(self.business_title)
        self.business = QTableWidget(0, 6)
        self.business.setHorizontalHeaderLabels(
            ["Business", "Money in", "Money out", "Result", "Money came from", "Money went on"]
        )
        h = self.business.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for column in (4, 5):
            h.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.business.verticalHeader().setVisible(False)
        self.business.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.business.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.business.setMinimumHeight(190)
        Theme.style_table(self.business)
        layout.addWidget(self.business)

        months_title = QLabel("Month by month")
        months_title.setStyleSheet(Theme.subheading())
        layout.addWidget(months_title)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Month", "Sales", "Demolition, no bill", "Timber & materials", "Wages", "Expenses", "Profit"]
        )
        self.table.setMinimumHeight(220)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        Theme.style_table(self.table)
        layout.addWidget(self.table)

        note = QLabel(
            "The cards and months show what came in minus what went out in the same dates: timber counts "
            "when you buy it, so a big purchase lowers that month; stock still on hand is not lost. "
            "By business counts timber when it is sold and coolies on the day worked, so its results need "
            "not add up to the profit above. Enter a load of timber once: as a Timber lot, or as a Purchase."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {Colors.TEXT_MUTED};")
        layout.addWidget(note)

    @staticmethod
    def _tint(card: MetricCard, color: str):
        card.value_lbl.setStyleSheet(
            f"font-size: 28px; font-weight: bold; color: {color}; margin-top: 4px;"
        )

    def _fetch(self, start, end):
        report = self._svc.profit(start, end)
        try:
            lines = self._svc.business_lines(start, end)["lines"]
        except (requests.RequestException, APIError):  # the profit still shows without the split
            lines = None
        return report, lines

    @handle_permissions
    def refresh_data(self, _checked=False):
        self._show(self._fetch(*period_range(self.period.currentData())))

    def refresh_async(self, _checked=False):
        start, end = period_range(self.period.currentData())
        load_async(self, lambda: self._fetch(start, end), self._show)

    def _show_business(self, lines):
        self.business_title.setVisible(lines is not None)
        self.business.setVisible(lines is not None)
        self.business.setRowCount(len(lines or []))
        for r, line in enumerate(lines or []):
            made, spent = (
                "  ·  ".join(f"{label} {rupees(v)}" for label, v in line[side].items()) or "—"
                for side in ("income", "costs")
            )
            values = [line["name"], *(rupees(line[k]) for k in ("income_total", "cost_total", "result")), made, spent]
            for c, text in enumerate(values):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text.replace("  ·  ", "\n"))
                if 1 <= c <= 3:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 3 and float(line["result"]) < 0:
                    cell.setForeground(Qt.GlobalColor.red)
                self.business.setItem(r, c, cell)

    def _show(self, data):
        rep, lines = data
        self._show_business(lines)
        for key in ("sales", "purchases", "wages", "expenses", "profit"):
            self.cards[key].set_value(rupees(rep[key]))
        self.cards["margin"].set_value(f"{float(rep['margin_pct']):.1f}%")
        loss = float(rep["profit"]) < 0
        for key in ("profit", "margin"):
            self._tint(self.cards[key], Colors.RED if loss else Colors.GREEN)

        self.owed.setText(
            f"Owed to staff now {rupees(rep['unpaid_wages'])}   ·   "
            f"Advances staff owe you {rupees(rep['advances_outstanding'])}   ·   "
            f"Materials in stock {rupees(rep['raw_material_stock_value'])}   ·   "
            f"Timber in the depot {rupees(rep.get('timber_stock_value', 0))}"
            + _partners_words(rep)
        )
        cats = [f"{c['category']} {rupees(c['total'])}" for c in rep["expenses_by_category"]]
        self.where.setText("Expenses: " + "   ·   ".join(cats) if cats else "")

        palette = [Colors.BRAND_GOLD, Colors.ORANGE, Colors.PURPLE, Colors.TEAL, Colors.BLUE, Colors.RED]
        self.expense_donut.set_data([
            (c["category"], float(c["total"] or 0), rupees(c["total"]), palette[i % len(palette)])
            for i, c in enumerate(rep["expenses_by_category"])
        ])
        self.business_chart.set_data(
            [
                (
                    line["name"],
                    float(line.get("income_total") or 0),
                    float(line.get("cost_total") or 0),
                    rupees(line.get("income_total") or 0),
                    rupees(line.get("cost_total") or 0),
                )
                for line in (lines or [])
            ],
            legend=("Money in", "Money out"),
        )

        months = rep["months"]
        recent = months[-6:] if len(months) > 6 else months
        hist_sales = [float(m.get("sales") or 0) + float(m.get("other_income") or 0) for m in months]
        hist_costs = [float(m.get("purchases") or 0) + float(m.get("wages") or 0) + float(m.get("expenses") or 0) for m in months]
        hist_profit = [float(m.get("profit") or 0) for m in months]

        def _proj(vals: list[float], step: int) -> float:
            if not vals:
                return 0.0
            avg = sum(vals) / len(vals)
            slope = (vals[-1] - vals[0]) / (len(vals) - 1) if len(vals) >= 2 else 0.0
            slope = max(-avg * 0.25, min(avg * 0.25, slope))
            return max(0.0, avg + slope * step)

        r_sales = [float(m.get("sales") or 0) + float(m.get("other_income") or 0) for m in recent]
        r_costs = [float(m.get("purchases") or 0) + float(m.get("wages") or 0) + float(m.get("expenses") or 0) for m in recent]
        p_sales = [_proj(r_sales, i) for i in (1, 2, 3)]
        p_costs = [_proj(r_costs, i) for i in (1, 2, 3)]
        p_profit = [s - c for s, c in zip(p_sales, p_costs)]

        if months:
            self.forecast_note.setText(
                f"30/60/90-day cashflow forecast: "
                f"Next 30d {rupees(p_profit[0])}   ·   "
                f"60d {rupees(p_profit[1])}   ·   "
                f"90d {rupees(p_profit[2])}   "
                f"(Projected 90-day total: {rupees(sum(p_profit))})"
            )
        else:
            self.forecast_note.setText("")

        self.trend_chart.set_data(
            [m["month"] for m in months] + (["+30d", "+60d", "+90d"] if months else []),
            [
                ("Sales", hist_sales + (p_sales if months else []), Colors.BRAND_GOLD),
                ("Costs", hist_costs + (p_costs if months else []), Colors.ORANGE),
                ("Profit", hist_profit + (p_profit if months else []), Colors.GREEN),
            ],
        )
        self.table.setRowCount(len(months))
        for r, m in enumerate(months):
            columns = ("sales", "other_income", "purchases", "wages", "expenses", "profit")
            values = [m["month"], *(rupees(m.get(k, 0)) for k in columns)]
            for c, text in enumerate(values):
                cell = QTableWidgetItem(text)
                if c:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 6 and float(m["profit"]) < 0:
                    cell.setForeground(Qt.GlobalColor.red)
                self.table.setItem(r, c, cell)
