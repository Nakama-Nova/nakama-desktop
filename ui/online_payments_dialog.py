"""
ui/online_payments_dialog.py

The owner's Razorpay setup. What is typed here goes to the server and is not kept on this
computer; the server never sends a secret back, so an empty secret box means "leave it".
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit

from ui.expenses_screen import dialog_buttons
from ui.icons import IconButton
from ui.theme import Colors, Theme


class OnlinePaymentsDialog(QDialog):
    def __init__(self, parent, saved: dict):
        super().__init__(parent)
        self.setWindowTitle("Online payments (Razorpay)")
        self.setMinimumWidth(560)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)

        mode = "" if not saved.get("key_id") else " Saved keys are TEST keys: no real money moves." if saved.get("test_mode") else " Saved keys are LIVE keys: real money."
        form.addRow(self._note("Customers can pay a confirmed order on the website. Get the keys from your Razorpay dashboard." + mode))

        self.key_id = QLineEdit(saved.get("key_id") or "")
        self.key_id.setPlaceholderText("rzp_test_… or rzp_live_…")
        self.key_secret = self._secret(saved.get("has_key_secret"))
        self.webhook_secret = self._secret(saved.get("has_webhook_secret"))
        for label, widget in [("Key Id", self.key_id), ("Key Secret", self.key_secret), ("Webhook Secret", self.webhook_secret)]:
            widget.setStyleSheet(Theme.input_style())
            form.addRow(QLabel(label, styleSheet=Theme.label()), widget)

        address = QLabel(saved.get("webhook_url") or "")
        address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        address.setStyleSheet(f"color: {Colors.TEXT_PRIMARY};")
        copy = IconButton("Copy")
        copy.setStyleSheet(Theme.btn_secondary())
        copy.clicked.connect(lambda: QApplication.clipboard().setText(address.text()))
        row = QHBoxLayout()
        row.addWidget(address, 1)
        row.addWidget(copy)
        form.addRow(QLabel("Webhook URL", styleSheet=Theme.label()), row)
        form.addRow(self._note("In Razorpay add a webhook with this URL, your Webhook Secret, and the events payment.authorized and payment.captured."))

        self.enabled = QCheckBox("Accept online payments")
        self.enabled.setChecked(bool(saved.get("enabled")))
        self.enabled.setStyleSheet(f"color: {Colors.TEXT_PRIMARY};")
        form.addRow(self.enabled)
        form.addRow(dialog_buttons(self, "Save"))

    def _note(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet(f"color: {Colors.TEXT_MUTED};")
        return label

    def _secret(self, saved) -> QLineEdit:
        box = QLineEdit()
        box.setEchoMode(QLineEdit.EchoMode.Password)
        box.setPlaceholderText("Saved. Leave empty to keep it" if saved else "Not saved yet")
        return box

    def _check(self):
        self.accept()

    def get_data(self) -> dict:
        data = {"enabled": self.enabled.isChecked()}
        for name in ("key_id", "key_secret", "webhook_secret"):
            text = getattr(self, name).text().strip()
            if text:
                data[name] = text
        return data
