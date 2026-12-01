"""
ui/card_print_dialog.py

Print a staff ID card: preview it, then save a PDF or send it to a printer. The card's code
is shown by the server only once, so this opens right after the code is made.
"""

from datetime import datetime

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

from services.sales_service import BillPdfError, SalesService
from ui import card_render
from ui.icons import IconButton
from ui.theme import Colors, Theme

CARD_DIR = SalesService.INVOICE_DIR.parent / "cards"


class CardPrintDialog(QDialog):
    def __init__(self, parent, person: dict):
        """person: name, role, code (what the QR carries)."""
        super().__init__(parent)
        self._person = person
        self.setWindowTitle(f"ID card: {person['name']}")
        self.setMinimumWidth(520)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        info = QLabel(
            "Print this now: the code is not shown again. Any older card of this person has stopped working. "
            "A manager scans the QR on the Attendance screen to mark them present."
        )
        info.setWordWrap(True)
        root.addWidget(info)
        form = QFormLayout()
        self.format = QComboBox()
        for f in card_render.CARD_FORMATS:
            self.format.addItem(f.title, f.key)
        self.format.setStyleSheet(Theme.input_style())
        form.addRow("Print on", self.format)
        root.addLayout(form)
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        img = card_render.card_image(person, dpi=200)
        self.preview.setPixmap(QPixmap.fromImage(img).scaledToWidth(420, Qt.TransformationMode.SmoothTransformation))
        root.addWidget(self.preview)
        row = QHBoxLayout()
        row.addStretch()
        close = IconButton("Close")
        close.setStyleSheet(Theme.btn_secondary())
        close.clicked.connect(self.accept)
        self.print_btn = QPushButton("🖨  Print…")
        self.print_btn.setStyleSheet(Theme.btn_secondary())
        self.print_btn.clicked.connect(self._print)
        self.pdf_btn = QPushButton("📄  Save PDF and open")
        self.pdf_btn.setStyleSheet(Theme.btn_primary())
        self.pdf_btn.clicked.connect(self._pdf)
        for b in (close, self.print_btn, self.pdf_btn):
            row.addWidget(b)
        root.addLayout(row)

    def fmt(self):
        return next(f for f in card_render.CARD_FORMATS if f.key == self.format.currentData())

    def _pdf(self, _checked=False):
        try:
            CARD_DIR.mkdir(parents=True, exist_ok=True)
            path = CARD_DIR / f"card-{datetime.now():%Y%m%d-%H%M%S}.pdf"
            card_render.save_pdf(str(path), self.fmt(), [self._person])
            SalesService.open_pdf(path)
        except (OSError, BillPdfError) as exc:
            QMessageBox.warning(self, "Could not make the PDF", str(exc))

    def _print(self, _checked=False):
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        if QPrintDialog(printer, self).exec() == QDialog.DialogCode.Accepted:
            card_render.render(printer, self.fmt(), [self._person])
