"""The Razorpay setup window: secrets are typed, sent and never shown back."""

from PyQt6.QtWidgets import QApplication, QLineEdit

from ui.online_payments_dialog import OnlinePaymentsDialog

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
