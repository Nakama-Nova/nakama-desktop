"""The Razorpay setup window: secrets are typed, sent and never shown back."""

import time

from PyQt6.QtWidgets import QApplication, QLineEdit, QMessageBox

from ui.online_payments_dialog import OnlinePaymentsDialog
from ui.razorpay_dialog import RazorpayDialog
from services.sales_service import SalesService
from ui.sales_screen import CartItem, SalesScreen

app = QApplication.instance() or QApplication([])

SAVED = {
    "enabled": False,
    "key_id": "rzp_test_abc",
    "has_key_secret": True,
    "has_webhook_secret": True,
    "test_mode": True,
    "webhook_url": "https://api.example.test/public/razorpay/webhook",
}


def test_saved_secrets_are_kept_when_the_boxes_are_left_empty():
    d = OnlinePaymentsDialog(None, SAVED)
    assert d.key_secret.text() == "" and d.webhook_secret.text() == ""
    d.enabled.setChecked(True)
    assert d.get_data() == {"enabled": True, "key_id": "rzp_test_abc"}


def test_typed_secrets_are_hidden_on_screen_and_sent():
    d = OnlinePaymentsDialog(None, {**SAVED, "key_id": None})
    assert d.key_secret.echoMode() == QLineEdit.EchoMode.Password
    d.key_id.setText(" rzp_test_new ")
    d.key_secret.setText("a-test-value")
    assert d.get_data() == {"enabled": False, "key_id": "rzp_test_new", "key_secret": "a-test-value"}


class Till:
    """Stands in for the sales service while the QR window is open."""

    def __init__(self, paid_on_cancel=False):
        self.paid_on_cancel, self.cancelled = paid_on_cancel, 0

    def counter_cancel(self, _id):
        self.cancelled += 1
        return {"id": "a1", "paid": self.paid_on_cancel}


ASKED = {"id": "a1", "amount": "1180.00", "url": "https://rzp.io/i/test", "paid": False}


def test_the_qr_window_closes_by_itself_once_razorpay_says_paid():
    d = RazorpayDialog(None, ASKED, Till())
    d.seen({"id": "a1", "paid": False})
    assert d.paid is None
    d.seen({"id": "a1", "paid": True})
    assert d.paid["id"] == "a1" and d.result() == d.DialogCode.Accepted


def test_cancel_kills_the_link_unless_the_money_already_came():
    till = Till()
    d = RazorpayDialog(None, ASKED, till)
    d.reject()
    assert till.cancelled == 1 and d.paid is None
    late = RazorpayDialog(None, ASKED, Till(paid_on_cancel=True))
    late.reject()
    assert late.paid and late.result() == late.DialogCode.Accepted


def test_the_razorpay_button_makes_the_bill_with_the_confirmed_payment(qapp, monkeypatch):
    s = SalesScreen()
    s._cart = [CartItem("i1", "Chair", 1000.0, 0.0, 1)]
    s._update_totals()
    s.phone_input.setText("9876543210")
    s.customer_input.setText("Meena")
    sent, shown = {}, []

    def paid(window):  # the buyer scans and pays while the window is up
        window.seen({"id": "a1", "paid": True})

    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    monkeypatch.setattr(RazorpayDialog, "exec", paid)
    monkeypatch.setattr(SalesService, "is_online", lambda self: True)
    monkeypatch.setattr(SalesService, "counter_start", lambda self, amount: {**ASKED, "amount": amount})
    monkeypatch.setattr(s._customer_service, "ensure_customer", lambda n, p: "c1")
    monkeypatch.setattr(SalesService, "create_sale", lambda self, **kw: sent.update(kw) or {"invoice_number": "INV-9", "payment_status": "paid"})
    monkeypatch.setattr(SalesService, "fetch_and_save_pdf", lambda self, n: "b.pdf")
    monkeypatch.setattr(SalesService, "open_pdf", staticmethod(lambda p: None))
    s.received_in.setValue(0)  # whatever the Received box says, Razorpay takes the whole bill
    s._take_razorpay()
    deadline = time.monotonic() + 10
    while s._bill_in_flight and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    assert sent["counter_payment_id"] == "a1" and sent["payment_method"] == "razorpay"
    assert s._counter_paid is None and not s._cart
    assert not any("Balance" in text for text in shown)
