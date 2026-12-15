"""A bill can be sent to the buyer on WhatsApp."""

from urllib.parse import unquote

from services import dues
from ui import receipt_dialog
from ui.receipt_render import receipt_from_sale
from ui.sales_screen import SalesScreen

SALE = {"invoice_number": "INV-0007", "invoice_date": "2026-12-11", "customer_name": "Ramesh", "customer_phone": "9876543210", "total_amount": 9000, "amount_paid": 5000}
ITEMS = [{"item_name": "Teak Chair", "quantity": 2, "price_at_sale": 4500, "total_price": 9000}]


def test_the_link_opens_the_buyers_chat_with_the_bill_typed_in():
    link = dues.bill_link(receipt_from_sale(SALE, ITEMS))
    assert link.startswith("https://wa.me/919876543210?text=")
    text = unquote(link)
    for part in ("Namaste Ramesh", "Bill INV-0007", "Teak Chair x 2", "Total", "Still to pay"):
        assert part in text


def test_with_no_number_whatsapp_asks_whom_to_send_it_to():
    link = dues.bill_link(receipt_from_sale({**SALE, "customer_phone": "", "amount_paid": 9000}, ITEMS))
    assert link.startswith("https://wa.me/?text=")
    assert "Still to pay" not in unquote(link)


def test_new_bill_sends_the_bill_just_made(qapp, monkeypatch):
    opened = []
    monkeypatch.setattr(receipt_dialog.webbrowser, "open", opened.append)
    screen = SalesScreen()
    assert not screen.whatsapp_btn.isEnabled()
    screen.customer_input.setText("Ramesh")
    screen.phone_input.setText("9876543210")
    screen._remember_bill({**SALE, "items": ITEMS}, False)
    screen.whatsapp_btn.click()
    assert opened and "919876543210" in opened[0]
