"""The SMS setup window: the key is typed, sent and never shown back."""

from PyQt6.QtWidgets import QApplication, QLineEdit, QMessageBox

from ui.sms_settings_dialog import SmsSettingsDialog

app = QApplication.instance() or QApplication([])

SAVED = {
    "enabled": True,
    "has_api_key": True,
    "api_url": "https://sms.example.test/send?k={key}&to={phone}&m={message}",
    "sender_id": "VRKSHA",
    "entity_id": "1101",
    "template_id": "1107",
    "otp_template": "{code} is your code",
}


def test_the_saved_key_is_kept_when_the_box_is_left_empty():
    d = SmsSettingsDialog(None, SAVED)
    assert d.api_secret.text() == ""
    sent = d.get_data()
    assert "api_secret" not in sent and sent["sender_id"] == "VRKSHA" and sent["enabled"]


def test_a_typed_key_is_hidden_on_screen_and_sent():
    d = SmsSettingsDialog(None, {})
    assert d.api_secret.echoMode() == QLineEdit.EchoMode.Password
    d.api_secret.setText(" a-test-value ")
    assert d.get_data()["api_secret"] == "a-test-value"


def test_the_test_button_sends_to_the_typed_number(monkeypatch):
    asked, shown = [], []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))
    d = SmsSettingsDialog(None, SAVED, send_test=lambda p: asked.append(p) or {"reply": "OK"})
    d.test_phone.setText("9876543210")
    d._test()
    assert asked == ["9876543210"] and "OK" in shown[0]
