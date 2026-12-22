"""
ui/report_insights.py

Sales insights on the Reports screen, in four tabs:

  Compare          this period against the same number of days before it
  Product earnings what each product brought in, cost and earned
  Customers        who spends the most, who has gone quiet, and the walk-in total
  Stock cover      how many days each selling product's free stock will last

The server does the sums. A report it cannot give (an older server, or no connection) says so
in its own tab and the others still show.
"""

import webbrowser

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget

from services.dues import chat_link
from services.money import inr
from services.money_service import PERIODS, period_range
from ui.components.charts import GroupedBarChart, HorizontalBarChart
from ui.components.metric_card import MetricCard
from ui.icons import IconButton
from ui.theme import Colors, Theme
from ui.workers import load_async

UNAVAILABLE = "This report could not be loaded. Check the connection; an older server does not have it yet."


def change_words(percent) -> str:
    """'up 12.5%' / 'down 3%' / 'no change'; empty figures (nothing before to compare with) say so."""
    if percent is None:
        return "nothing before to compare"
    value = float(percent)
    if not value:
        return "no change"
    return f"{'up' if value > 0 else 'down'} {abs(value):g}%"


def _money(value) -> str:
    return "—" if value is None else inr(float(value))


def _table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.setMinimumHeight(240)
    Theme.style_table(table)
    return table


def _fill(table: QTableWidget, rows: list[list[str]]) -> None:
    table.setRowCount(len(rows))
    for r, cells in enumerate(rows):
        for c, text in enumerate(cells):
            item = QTableWidgetItem(text)
            if c:  # the first column is the name; the rest are figures
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            table.setItem(r, c, item)


def _note() -> QLabel:
    label = QLabel("")
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
    return label


class InsightsPanel(QWidget):
    def __init__(self, service, parent: QWidget | None = None):
        super().__init__(parent)
        self._service = service
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.addWidget(QLabel("Sales insights", styleSheet=Theme.subheading()))
        head.addStretch()
        self.period = QComboBox()
        for label, key in PERIODS:
            if key != "all":  # a comparison needs a period with a "before"
                self.period.addItem(label, key)
        self.period.setStyleSheet(Theme.input_style())
        self.period.currentIndexChanged.connect(lambda _i: self.refresh())
        head.addWidget(self.period)
        root.addLayout(head)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs)

        page = QWidget()
        v = QVBoxLayout(page)
        cards = QHBoxLayout()
        self.cards = {
            "revenue": MetricCard("Revenue", "—", Colors.GREEN, icon="💰"),
            "orders": MetricCard("Bills", "—", Colors.BLUE, icon="🧾"),
            "average_bill": MetricCard("Average bill", "—", Colors.TEAL, icon="📈"),
            "discount": MetricCard("Discount given", "—", Colors.ORANGE, icon="🏷️"),
        }
        for card in self.cards.values():
            cards.addWidget(card)
        v.addLayout(cards)
        self.compare_chart = GroupedBarChart("Period comparison", "This period vs previous period")
        v.addWidget(self.compare_chart)
        self.compare_note = _note()
        v.addWidget(self.compare_note)
        v.addStretch()
        self.tabs.addTab(page, "Compare")

        page = QWidget()
        v = QVBoxLayout(page)
        self.earnings_note = _note()
        self.earnings_chart = HorizontalBarChart("Top earners", "Net earnings before tax (top 8 products)")
        self.earnings = _table(["Product", "Sold", "Revenue", "Cost", "Earned", "Margin"])
        v.addWidget(self.earnings_note)
        v.addWidget(self.earnings_chart)
        v.addWidget(self.earnings)
        self.tabs.addTab(page, "Product earnings")

        page = QWidget()
        v = QVBoxLayout(page)
        self.customers_note = _note()
        v.addWidget(self.customers_note)
        self.customers_chart = HorizontalBarChart("Top spenders", "Highest spending customers in period")
        v.addWidget(self.customers_chart)
        v.addWidget(QLabel("Spend the most"))
        self.top = _table(["Buyer", "Phone", "Bills", "Spent", "Last bill"])
        v.addWidget(self.top)
        self.quiet_title = QLabel("Gone quiet")
        v.addWidget(self.quiet_title)
        self.quiet = _table(["Buyer", "Phone", "Bills", "Spent", "Days away"])
        v.addWidget(self.quiet)
        self.tabs.addTab(page, "Customers")

        page = QWidget()
        v = QVBoxLayout(page)
        self.cover_note = _note()
        self.cover_chart = HorizontalBarChart("Stock cover urgency", "Days of free stock remaining (soonest to run out)")
        self.cover = _table(["Product", "Code", "Free stock", "Sold (90 days)", "Days left"])
        v.addWidget(self.cover_note)
        v.addWidget(self.cover_chart)
        v.addWidget(self.cover)
        self.tabs.addTab(page, "Stock cover")

        page = QWidget()
        v = QVBoxLayout(page)
        self.ageing_note = _note()
        v.addWidget(self.ageing_note)
        v.addWidget(QLabel("Customers owing us"))
        self.cust_ageing = _table(["Order", "Customer", "Phone", "Days", "Due"])
        v.addWidget(self.cust_ageing)
        v.addWidget(QLabel("Suppliers we owe"))
        self.sup_ageing = _table(["Bill / Ref", "Supplier", "Phone", "Days", "Due"])
        v.addWidget(self.sup_ageing)
        self.tabs.addTab(page, "Ageing")

        page = QWidget()
        v = QVBoxLayout(page)
        self.care_note = _note()
        v.addWidget(self.care_note)
        self.care_table = _table(["Order", "Customer", "Phone", "Milestone", "Delivered on", "Message", ""])
        self.care_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.care_table.setColumnWidth(6, 130)
        v.addWidget(self.care_table)
        self.tabs.addTab(page, "Care reminders")

        page = QWidget()
        v = QVBoxLayout(page)
        self.partner_note = _note()
        v.addWidget(self.partner_note)
        self.partner_table = _table(["Partner / Architect", "Orders", "Order total", "Avg %", "Commission"])
        v.addWidget(self.partner_table)
        self.tabs.addTab(page, "Partner commissions")

    def refresh(self) -> None:
        start, end = period_range(self.period.currentData())
        load_async(self, lambda: self._service.get_insights(start, end), self.show_data)

    def show_data(self, data: dict) -> None:
        self._show_compare(data.get("compare"))
        self._show_earnings(data.get("earnings"))
        self._show_customers(data.get("customers"))
        self._show_cover(data.get("cover"))
        self._show_ageing(data.get("ageing"))
        self._show_care(data.get("care_reminders"))
        self._show_partners(data.get("partners"))

    def _show_compare(self, compare) -> None:
        if compare is None:
            for card in self.cards.values():
                card.set_value("—")
            self.compare_chart.set_data([])
            self.compare_note.setText(UNAVAILABLE)
            return
        current, previous, change = compare["current"], compare["previous"], compare["change_pct"]
        for key, card in self.cards.items():
            card.set_value(str(current[key]) if key == "orders" else _money(current[key]))
        self.compare_chart.set_data(
            [
                ("Revenue", float(current["revenue"] or 0), float(previous["revenue"] or 0), _money(current["revenue"]), _money(previous["revenue"])),
                ("Avg bill", float(current["average_bill"] or 0), float(previous["average_bill"] or 0), _money(current["average_bill"]), _money(previous["average_bill"])),
                ("Discount", float(current["discount"] or 0), float(previous["discount"] or 0), _money(current["discount"]), _money(previous["discount"])),
            ],
            legend=("This period", "Before"),
        )
        names = {"revenue": "Revenue", "orders": "Bills", "average_bill": "Average bill", "discount": "Discount"}
        lines = [
            f"{names[key]}: {change_words(change.get(key))} (before: {previous[key] if key == 'orders' else _money(previous[key])})"
            for key in names
        ]
        self.compare_note.setText(
            f"{compare['start_date']} to {compare['end_date']} against {compare['previous_start']} to {compare['previous_end']}.\n"
            + "\n".join(lines)
        )

    def _show_earnings(self, rows) -> None:
        self.earnings_note.setText(
            UNAVAILABLE if rows is None else "Before tax, biggest earner first. Cost is today's cost; a product without one shows no earnings."
        )
        top_rows = [r for r in (rows or []) if r.get("earned") is not None][:8]
        self.earnings_chart.set_data([
            (
                r["name"],
                max(0.0, float(r["earned"] or 0)),
                f"{_money(r['earned'])} ({float(r['margin_pct']):g}%)" if r.get("margin_pct") is not None else _money(r["earned"]),
                Colors.GREEN if float(r["earned"] or 0) >= 0 else Colors.RED,
            )
            for r in top_rows
        ])
        _fill(self.earnings, [
            [r["name"], str(r["quantity_sold"]), _money(r["revenue"]), _money(r.get("cost")), _money(r.get("earned")),
             "—" if r.get("margin_pct") is None else f"{float(r['margin_pct']):g}%"]
            for r in rows or []
        ])

    def _show_customers(self, data) -> None:
        if data is None:
            self.customers_note.setText(UNAVAILABLE)
            self.customers_chart.set_data([])
            _fill(self.top, [])
            _fill(self.quiet, [])
            return
        walk = data["walk_in"]
        self.customers_note.setText(f"Walk-in buyers: {walk['bills']} bills, {_money(walk['spent'])}.")
        self.quiet_title.setText(f"Gone quiet (no bill for {data['quiet_days']} days)")
        self.customers_chart.set_data([
            (c["name"], float(c["spent"] or 0), f"{_money(c['spent'])} ({c['bills']} bills)", Colors.BRAND_GOLD)
            for c in (data.get("top") or [])[:8]
        ])
        _fill(self.top, [[c["name"], c.get("phone") or "", str(c["bills"]), _money(c["spent"]), c.get("last_bill_on") or ""] for c in data["top"]])
        _fill(self.quiet, [[c["name"], c.get("phone") or "", str(c["bills"]), _money(c["spent"]), str(c.get("days_since_last") or "")] for c in data["quiet"]])

    def _show_cover(self, rows) -> None:
        self.cover_note.setText(
            UNAVAILABLE if rows is None else "Soonest to run out first, from the average of the last 90 days. It does not allow for season."
        )
        self.cover_chart.set_data([
            (
                r["name"],
                float(r["days_left"] or 0),
                f"{r['days_left']}d ({r['free_stock']} left)",
                Colors.RED if float(r["days_left"] or 0) <= 7 else (Colors.ORANGE if float(r["days_left"] or 0) <= 21 else Colors.GREEN),
            )
            for r in (rows or [])[:8]
        ])
        _fill(self.cover, [[r["name"], r.get("sku") or "", str(r["free_stock"]), str(r["sold_in_window"]), str(r["days_left"])] for r in rows or []])

    def _show_ageing(self, data) -> None:
        if data is None:
            self.ageing_note.setText(UNAVAILABLE)
            _fill(self.cust_ageing, [])
            _fill(self.sup_ageing, [])
            return
        c, s = data["customers"], data["suppliers"]
        cb, sb = c["buckets"], s["buckets"]
        self.ageing_note.setText(
            f"Owed to us: {_money(c['total'])} (0-30d: {_money(cb['0_30'])}, 31-60d: {_money(cb['31_60'])}, 61-90d: {_money(cb['61_90'])}, 90+d: {_money(cb['90_plus'])})\n"
            f"We owe suppliers: {_money(s['total'])} (0-30d: {_money(sb['0_30'])}, 31-60d: {_money(sb['31_60'])}, 61-90d: {_money(sb['61_90'])}, 90+d: {_money(sb['90_plus'])})"
        )
        _fill(self.cust_ageing, [[r["reference"], r["name"], r.get("phone") or "", str(r["days"]), _money(r["due"])] for r in c["rows"]])
        _fill(self.sup_ageing, [[r["reference"], r["name"], r.get("phone") or "", str(r["days"]), _money(r["due"])] for r in s["rows"]])

    def _show_care(self, rows) -> None:
        self.care_note.setText(
            UNAVAILABLE if rows is None else "Past buyers at 6 months or 1 year since delivery—ideal for wood-care & re-polish follow-ups."
        )
        data = rows or []
        _fill(self.care_table, [
            [r["order_number"], r["customer_name"], r["phone"], "6 months" if r["milestone"] == "6_months" else "1 year", r["delivered_on"], r["message"], ""]
            for r in data
        ])
        for i, r in enumerate(data):
            phone = (r.get("phone") or "").strip()
            if phone:
                btn = IconButton("💬 WhatsApp")
                btn.setStyleSheet(Theme.btn_table_action())
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                url = chat_link(phone, r.get("message") or "")
                btn.clicked.connect(lambda _c=False, u=url: webbrowser.open(u))
                self.care_table.setCellWidget(i, 6, btn)

    def _show_partners(self, rows) -> None:
        self.partner_note.setText(
            UNAVAILABLE if rows is None else "Architect, interior designer, and temple-trust partner orders and commissions."
        )
        _fill(self.partner_table, [
            [
                r.get("partner_name") or "",
                str(r.get("order_count") or 0),
                _money(r.get("total_amount")),
                f"{float(r.get('avg_commission_pct') or 0):g}%",
                _money(r.get("commission_amount")),
            ]
            for r in rows or []
        ])

