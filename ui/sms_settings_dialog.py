"""
ui/sms_settings_dialog.py

The owner's SMS setup: the SMS company's key and web address, and the DLT details from
Jio, Airtel or BSNL. What is typed here goes to the server and is not kept on this
computer; the server never sends the key back, so an empty key box means "leave it".
"""

from PyQt6.QtWidgets import QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox

from ui.expenses_screen import dialog_buttons
from ui.icons import IconButton
from ui.theme import Colors, Theme

# (name sent to the server, label, example shown in the empty box)
FIELDS = [
    ("api_url", "Web address", "https://…?apikey={key}&to={phone}&text={message}"),
    ("sender_id", "Sender ID (header)", "e.g. VRKSHA"),
    ("entity_id", "DLT Entity ID", "the long number from Jio, Airtel or BSNL"),
    ("template_id", "DLT Template ID", "the approved template's number"),
    ("otp_template", "Message", "the approved text, with {code} where the number goes"),
]


class SmsSettingsDialog(QDialog):
    def __init__(self, parent, saved: dict, send_test=None):
        super().__init__(parent)
        self._send_test = send_test
        self.setWindowTitle("SMS codes")
        self.setMinimumWidth(620)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)
        form.addRow(self._note("The website texts a code to check a customer's mobile number. Enter what your SMS company and your DLT registration gave you."))

        self.api_secret = QLineEdit()
        self.api_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_secret.setPlaceholderText("Saved. Leave empty to keep it" if saved.get("has_api_key") else "Not saved yet")
        self._row(form, "API key", self.api_secret)
        self.boxes = {}
        for name, label, example in FIELDS:
            box = self.boxes[name] = QLineEdit(saved.get(name) or "")
            box.setPlaceholderText(example)
            self._row(form, label, box)
        form.addRow(self._note("Web address: copy it from your SMS company's API page and write {key}, {phone} and {message} where those values go. {sender}, {entity_id} and {template_id} work too."))

        self.enabled = QCheckBox("Send SMS codes")
        self.enabled.setChecked(bool(saved.get("enabled")))
        self.enabled.setStyleSheet(f"color: {Colors.TEXT_PRIMARY};")
        form.addRow(self.enabled)

        if send_test and saved.get("enabled"):
            self.test_phone = QLineEdit()
            self.test_phone.setPlaceholderText("your mobile number")
            self.test_phone.setStyleSheet(Theme.input_style())
            button = IconButton("Send test SMS")
            button.setStyleSheet(Theme.btn_secondary())
            button.clicked.connect(self._test)
            row = QHBoxLayout()
            row.addWidget(self.test_phone, 1)
            row.addWidget(button)
            form.addRow(QLabel("Test saved setup", styleSheet=Theme.label()), row)
        form.addRow(dialog_buttons(self, "Save"))

    def _row(self, form, label, box):
        box.setStyleSheet(Theme.input_style())
        form.addRow(QLabel(label, styleSheet=Theme.label()), box)

    def _note(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet(f"color: {Colors.TEXT_MUTED};")
        return label

    def _test(self, _checked=False):
        phone = self.test_phone.text().strip()
        if not phone:
            return
        try:
            reply = self._send_test(phone)["reply"]
        except Exception as e:  # the server's reason is the useful part
            QMessageBox.warning(self, "Test SMS", str(e))
            return
        QMessageBox.information(self, "Test SMS", f"Sent. Check the phone.\n\nThe SMS company replied: {reply}")

    def _check(self):
        self.accept()

    def get_data(self) -> dict:
        data = {name: box.text().strip() for name, box in self.boxes.items()}
        data["enabled"] = self.enabled.isChecked()
        if self.api_secret.text().strip():
            data["api_secret"] = self.api_secret.text().strip()
        return data
