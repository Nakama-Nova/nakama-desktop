"""Orders that are late or promised this week, soonest first."""

from datetime import date, timedelta

from services.orders_service import days_left, due_soon, due_words
from ui.orders_screen import OrdersScreen

TODAY = date.today()


def order(number, days, status="confirmed"):
    return {
        "id": number, "order_number": number, "status": status, "order_type": "standard", "order_date": "2026-10-01",
        "final_amount": "100", "advance_paid": "0", "balance_due": "100", "items": [],
        "expected_delivery": None if days is None else str(TODAY + timedelta(days=days)),
    }


def test_late_and_this_week_only_soonest_first_and_never_delivered():
    rows = [order("A", 3), order("B", -2), order("C", 30), order("D", None), order("E", -5, "delivered"), order("F", 7, "ready")]
    assert [o["id"] for o in due_soon(rows)] == ["B", "A", "F"]
    assert days_left(order("B", -2)) == -2
    assert [due_words(n) for n in (-2, -1, 0, 1, 3)] == ["2 days late", "1 day late", "today", "tomorrow", "in 3 days"]


def test_the_orders_screen_says_how_late(qapp):
    s = OrdersScreen()
    s.status.blockSignals(True)
    s.status.setCurrentIndex(s.status.findData("due"))
    s._show_orders(due_soon([order("A", 3), order("B", -2)]))
    assert s.table.item(0, 8).text().endswith("2 days late")
    assert s.count.text().startswith("1 late, 1 due")
