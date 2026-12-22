"""
ui/whatsapp_bot_dialog.py

The owner's Meta WhatsApp Cloud API setup. Tokens typed here are sent to the
server and stored encrypted; the server never sends a secret back, so an empty
secret box means "leave it".
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
)

from ui.expenses_screen import dialog_buttons
from ui.icons import IconButton
from ui.theme import Colors, Theme


class WhatsAppBotDialog(QDialog):
    def __init__(self, parent, saved: dict):
        super().__init__(parent)
        self.setWindowTitle("WhatsApp bot (Meta Cloud API)")
        self.setMinimumWidth(560)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)

        extra = (
            " Currently using server environment tokens."
            if saved.get("using_env_fallback")
            else ""
        )
        form.addRow(
            self._note(
                "Enable 2-way WhatsApp ordering, tracking, and alerts. "
                "Enter your Meta Cloud API credentials whenever you are ready." + extra
            )
        )

        self.phone_number_id = QLineEdit(saved.get("phone_number_id") or "")
        self.phone_number_id.setPlaceholderText("e.g. 123456789012345")
        self.access_token = self._secret(saved.get("has_access_token"))
        self.app_secret = self._secret(saved.get("has_app_secret"))
        self.verify_token = QLineEdit(saved.get("verify_token") or "")
        self.verify_token.setPlaceholderText("Any secret phrase for Meta webhook check")
        for label, widget in [
            ("Phone Number ID", self.phone_number_id),
            ("Access Token", self.access_token),
            ("App Secret", self.app_secret),
            ("Verify Token", self.verify_token),
        ]:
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
        form.addRow(
            self._note(
                "In Meta App Dashboard -> WhatsApp -> Configuration, paste this Callback URL, "
                "your Verify Token, and subscribe to the 'messages' field."
            )
        )

        self.enabled = QCheckBox("Enable WhatsApp bot & order notifications")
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
        box.setPlaceholderText(
            "Saved. Leave empty to keep it" if saved else "Not saved yet"
        )
        return box

    def _check(self):
        self.accept()

    def get_data(self) -> dict:
        data = {
            "enabled": self.enabled.isChecked(),
            "phone_number_id": self.phone_number_id.text().strip(),
            "verify_token": self.verify_token.text().strip(),
        }
        for name in ("access_token", "app_secret"):
            text = getattr(self, name).text().strip()
            if text:
                data[name] = text
        return data
