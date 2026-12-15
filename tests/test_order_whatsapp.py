"""An estimate or an order can be sent to the customer on WhatsApp."""

from urllib.parse import unquote

from PyQt6.QtWidgets import QPushButton

from services import dues
from ui import estimates_screen, orders_screen

ORDER = {
    "id": "o1", "order_number": "ORD-7", "status": "ready", "customer_name": "Ramesh", "customer_phone": "9876543210",
    "final_amount": "9000", "advance_paid": "5000", "balance_due": "4000", "expected_delivery": "2026-12-20", "items": [],
    "order_type": "custom", "order_date": "2026-12-01",
}
ESTIMATE = {
    "id": "e1", "number": "EST-3", "status": "open", "title": "Teak table", "party_name": "Sita", "party_phone": "9123456780",
    "total": "23600", "gst_amount": "3600", "cost": "15000", "expected_profit": "5000", "valid_days": 15, "kind": "furniture",
}


def test_a_ready_order_says_so_with_what_is_left_to_pay():
    text = dues.order_message(ORDER)
    assert "your order ORD-7 is ready" in text and "Still to pay" in text
    assert "Expected by" not in text  # it is already here
    assert "Expected by: 2026-12-20" in dues.order_message({**ORDER, "status": "confirmed"})


def test_an_estimate_gives_the_price_and_never_our_cost_or_profit():
    text = dues.estimate_message(ESTIMATE)
    assert "Teak table (EST-3)" in text and "23,600" in text and "including GST" in text
    assert "15,000" not in text and "5,000" not in text
    assert "We can pay you" in dues.estimate_message({**ESTIMATE, "direction": "we_pay"})


def test_the_order_button_opens_the_customers_chat(qapp, monkeypatch):
    opened = []
    monkeypatch.setattr(orders_screen.webbrowser, "open", opened.append)
    screen = orders_screen.OrdersScreen()
    screen._current = ORDER
    screen.whatsapp_btn.click()
    assert opened[0].startswith("https://wa.me/919876543210?text=") and "ready" in unquote(opened[0])


def test_an_open_estimate_has_the_button(qapp, monkeypatch):
    opened = []
    monkeypatch.setattr(estimates_screen.webbrowser, "open", opened.append)
    screen = estimates_screen.EstimatesScreen()
    screen._show([ESTIMATE])
    next(b for b in screen.table.cellWidget(0, 6).findChildren(QPushButton) if b.text() == "WhatsApp").click()
    assert opened[0].startswith("https://wa.me/919123456780?text=")
