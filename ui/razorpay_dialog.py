"""
ui/razorpay_dialog.py

The Razorpay QR shown to the buyer at the counter. The buyer scans it and pays on Razorpay's
page; the window asks the server until Razorpay says the money came, then closes by itself.
Closing it early cancels the link, so it cannot be paid later by mistake.
"""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QDialog, QLabel, QMessageBox, QVBoxLayout

from services.money import inr
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme
from ui.upi_dialog import qr_image
from ui.workers import run_async

EVERY_MS = 3000


class RazorpayDialog(QDialog):
    def __init__(self, parent, payment: dict, service):
        super().__init__(parent)
        self._id, self._service = payment["id"], service
        self.paid: dict | None = None  # the confirmed payment, when there is one
        self._open, self._asking = True, False
        self.setWindowTitle("Pay by Razorpay")
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(10)
        head = QLabel(f"Scan to pay {inr(float(payment['amount']))}")
        head.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        root.addWidget(head)
        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr.setPixmap(QPixmap.fromImage(qr_image(payment["url"])))
        root.addWidget(self.qr)
        link = QLabel(payment["url"])
        link.setAlignment(Qt.AlignmentFlag.AlignCenter)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(link)
        self.status = QLabel("Waiting for the payment. The bill is made by itself once it arrives.")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(self.status)
        cancel = IconButton("Cancel")
        cancel.setStyleSheet(Theme.btn_secondary())
        cancel.clicked.connect(self.reject)
        root.addWidget(cancel)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check)
        self._timer.start(EVERY_MS)

    def check(self) -> None:
        if self._asking or not self._open:
            return
        self._asking = True
        run_async(lambda: self._service.counter_status(self._id), self.seen, self._unreachable)

    def seen(self, payment: dict | None) -> None:
        self._asking = False
        if self._open and payment and payment.get("paid"):
            self.paid = payment
            self.accept()

    def _unreachable(self, _exc) -> None:
        self._asking = False
        if self._open:
            self.status.setText("Cannot reach the server to check the payment. Still trying…")

    def done(self, code: int) -> None:
        if not self._open:
            return
        self._open = False
        self._timer.stop()
        super().done(code)

    def reject(self) -> None:
        if not self._open:
            return
        try:
            now = self._service.counter_cancel(self._id)
        except Exception:
            QMessageBox.warning(
                self, "Check Razorpay",
                "The payment link could not be cancelled. If the buyer already paid, press Razorpay again "
                "for the same amount and it will be used for the bill.",
            )
        else:
            if now and now.get("paid"):  # it arrived just as Cancel was pressed
                self.paid = now
                self.accept()
                return
        super().reject()
