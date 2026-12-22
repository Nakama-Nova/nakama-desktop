"""Sales insights: the four server reports, each shown or said to be missing on its own."""

from services.report_service import ReportService
from ui.report_insights import UNAVAILABLE, InsightsPanel, change_words

COMPARE = {
    "start_date": "2026-12-01", "end_date": "2026-12-08", "previous_start": "2026-11-23", "previous_end": "2026-11-30",
    "current": {"revenue": "1500.00", "orders": 3, "average_bill": "500.00", "discount": "0"},
    "previous": {"revenue": "1000.00", "orders": 4, "average_bill": "250.00", "discount": "0"},
    "change_pct": {"revenue": "50.0", "orders": "-25.0", "average_bill": "100.0", "discount": None},
}
EARNINGS = [{"name": "Teak chair", "quantity_sold": 2, "revenue": "1000", "cost": None, "earned": None, "margin_pct": None}]
CUSTOMERS = {
    "quiet_days": 90,
    "top": [{"name": "Meena", "phone": "98", "bills": 2, "spent": "900", "last_bill_on": "2026-12-02", "days_since_last": 6}],
    "quiet": [{"name": "Ravi", "phone": None, "bills": 1, "spent": "100", "last_bill_on": "2026-06-01", "days_since_last": 190}],
    "walk_in": {"bills": 5, "spent": "750"},
}
COVER = [{"name": "Nandi", "sku": "SCU-1", "free_stock": 2, "sold_in_window": 9, "per_day": "0.1", "days_left": 20}]


def test_change_is_said_in_words():
    assert change_words("12.5") == "up 12.5%" and change_words("-3") == "down 3%"
    assert change_words("0") == "no change" and change_words(None) == "nothing before to compare"


def test_the_service_asks_each_route_and_leaves_out_only_the_one_that_fails():
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append((path, params))
            if path == "/reports/customers":
                raise RuntimeError("old server")
            return {"path": path}

    out = ReportService(Api()).get_insights("2026-12-01", "2026-12-08")
    assert [c[0] for c in calls] == ["/reports/compare", "/reports/product-earnings", "/reports/customers", "/reports/stock-cover", "/reports/ageing", "/reports/care-reminders", "/reports/partner-commissions"]
    assert calls[0][1] == {"start_date": "2026-12-01", "end_date": "2026-12-08"} and calls[3][1] is None
    assert out["customers"] is None and out["compare"] == {"path": "/reports/compare"}


def test_the_panel_shows_all_four(qapp):
    p = InsightsPanel(None)
    p.show_data({"compare": COMPARE, "earnings": EARNINGS, "customers": CUSTOMERS, "cover": COVER})
    assert p.cards["orders"].value_lbl.text() == "3" and "Revenue: up 50%" in p.compare_note.text()
    assert p.earnings.item(0, 4).text() == "—"  # no cost, so no earnings figure
    assert p.top.item(0, 0).text() == "Meena" and p.quiet.item(0, 4).text() == "190"
    assert "5 bills" in p.customers_note.text() and p.cover.item(0, 4).text() == "20"


def test_a_report_the_server_cannot_give_says_so(qapp):
    p = InsightsPanel(None)
    p.show_data({"compare": None, "earnings": None, "customers": None, "cover": COVER})
    assert p.compare_note.text() == UNAVAILABLE and p.earnings_note.text() == UNAVAILABLE
    assert p.customers_note.text() == UNAVAILABLE and p.cover.rowCount() == 1
