"""
ui/upi_dialog.py

The UPI QR shown to the buyer at the counter: scan it with any UPI app, the amount is filled in.
The program cannot see the payment, so the cashier presses Close once the success screen shows,
then creates the bill paid by UPI.
"""

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QDialog, QLabel, QVBoxLayout

from services.money import inr
from services.upi import upi_link
from ui import label_render
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme

SIZE = 360


def qr_image(link: str, size: int = SIZE) -> QImage:
    """The link as a QR picture (no logo: it must scan from any phone, at any distance)."""
    img = QImage(size, size, QImage.Format.Format_RGB32)
    img.fill(label_render.WHITE)
    p = QPainter(img)
    label_render.paint_qr(p, "", QRectF(0, 0, size, size), None, payload=link)
    p.end()
    return img


class UpiDialog(QDialog):
    def __init__(self, parent, vpa: str, shop_name: str, amount, note: str = ""):
        super().__init__(parent)
        self.link = upi_link(vpa, shop_name, amount, note)  # raises ValueError for a bad id or no amount
        self.setWindowTitle("Pay by UPI")
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(10)
        head = QLabel(f"Scan to pay {inr(amount)}")
        head.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        root.addWidget(head)
        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr.setPixmap(QPixmap.fromImage(qr_image(self.link)))
        root.addWidget(self.qr)
        who = QLabel(f"{shop_name or 'Shop'}  ·  {vpa}")
        who.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(who)
        hint = QLabel("When the buyer's phone shows the payment went through, close this and create the bill paid by UPI.")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(hint)
        close = IconButton("Done")
        close.setStyleSheet(Theme.btn_primary())
        close.clicked.connect(self.accept)
        root.addWidget(close)
