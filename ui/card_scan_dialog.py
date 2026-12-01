"""
ui/card_scan_dialog.py

Mark people present by scanning the QR on their ID card. Works with a USB bar-code scanner
(it types the code and presses Enter, like a keyboard): the cursor is always ready for the
next card. Pick the place this PC is at; the server records the person as present there.
A place manager sees only the places they may mark at.
"""

from datetime import datetime

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from services.api_client import APIError, ForbiddenError
from services.card_service import CardService, looks_like_card
from services.places_service import PlacesService
from services.session import Session
from ui.icons import IconButton
from ui.theme import Colors, Theme
from ui.workers import run_async

ACTION = "attendance:presence:mark"


def reason(exc: Exception) -> str:
    """Why a scan did not go through, in words for the person at the gate."""
    if isinstance(exc, ForbiddenError):
        return "Not allowed at this place."
    if isinstance(exc, APIError):
        if exc.status_code == 404:
            return "Card not recognised. It may be old, cancelled or the person is switched off."
        if exc.status_code == 409:
            return "Already marked today."
        return APIError._plain(exc.detail) or "The server refused it."
    return "No connection to the server. Try again."


class CardScanDialog(QDialog):
    def __init__(self, parent=None, svc: CardService | None = None, places: list | None = None):
        super().__init__(parent)
        self._svc = svc or CardService()
        self.setWindowTitle("Scan ID cards")
        self.setMinimumSize(520, 460)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        row = QHBoxLayout()
        row.addWidget(QLabel("This PC is at:"))
        self.place = QComboBox()
        self.place.setStyleSheet(Theme.input_style())
        row.addWidget(self.place, 1)
        root.addLayout(row)
        self.help = QLabel("Hold a card to the scanner. Each scan marks that person present today at this place.")
        self.help.setWordWrap(True)
        root.addWidget(self.help)
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("Scan a card here…")
        self.entry.setStyleSheet(Theme.input_style())
        self.entry.returnPressed.connect(self._enter)
        root.addWidget(self.entry)
        self.log = QListWidget()
        root.addWidget(self.log, 1)
        close = IconButton("Close")
        close.setStyleSheet(Theme.btn_secondary())
        close.clicked.connect(self.accept)
        root.addWidget(close)
        self._fill(places if places is not None else self._load_places())
        self.entry.setFocus()

    @staticmethod
    def _load_places() -> list:
        try:
            return PlacesService().places()
        except Exception:  # offline: the dialog explains below
            return []

    def _fill(self, places: list) -> None:
        usable = [p for p in places if p.get("is_active", True) and Session.can(ACTION, p["id"])]
        self.place.clear()
        for p in usable:
            self.place.addItem(p["name"], p)
        if not usable:
            self.help.setText("There is no place you may mark attendance at (or the place list could not be loaded).")
            self.entry.setEnabled(False)

    def _add(self, text: str, ok: bool) -> None:
        item = QListWidgetItem(f"{datetime.now():%H:%M:%S}  {text}")
        item.setForeground(Qt.GlobalColor.darkGreen if ok else Qt.GlobalColor.red)
        self.log.insertItem(0, item)

    def _enter(self) -> None:
        code = self.entry.text().strip()
        self.entry.clear()
        place = self.place.currentData()
        if not code or place is None:
            return
        if not looks_like_card(code):
            self._add("That is not a staff ID card (a product label, perhaps).", False)
            return
        name = self.place.currentText()
        run_async(lambda: self._svc.scan(code, place), lambda rec: self._done(rec, name), self._failed)

    def _done(self, rec: dict, place_name: str) -> None:
        who = (rec.get("user") or {}).get("full_name") or "Marked"
        self._add(f"{who}: present at {place_name}", True)

    def _failed(self, exc: Exception) -> None:
        self._add(reason(exc), False)
