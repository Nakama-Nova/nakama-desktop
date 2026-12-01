"""
ui/readers_dialog.py

Card readers: add one at a place, switch a lost one off, and see what was scanned lately.
The reader's token is shown once, when it is made: copy it into the reader's setup then.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from services.places_service import PlacesService
from services.readers_service import ReadersService
from ui.components.glass import AsyncWorker
from ui.errors import handle_permissions
from ui.forms import run_form, toast
from ui.icons import IconButton
from ui.theme import Colors, Theme

RESULT_WORDS = {
    "marked": "Marked present",
    "already_marked": "Already marked",
    "unknown": "Not recognised",
    "revoked": "Cancelled card",
    "inactive": "Person switched off",
}


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    Theme.style_table(t)
    return t


class ReaderDialog(QDialog):
    """Name a reader and pick the place it stands at."""

    def __init__(self, parent, places: list):
        super().__init__(parent)
        self.setWindowTitle("Add a reader")
        self.setMinimumWidth(380)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        self.name = QLineEdit()
        self.name.setPlaceholderText("for example Main gate")
        self.name.setStyleSheet(Theme.input_style())
        self.place = QComboBox()
        self.place.setStyleSheet(Theme.input_style())
        for p in places:
            if p.get("is_active", True):
                self.place.addItem(p["name"], p["id"])
        form.addRow(QLabel("Name *", styleSheet=Theme.label()), self.name)
        form.addRow(QLabel("Place *", styleSheet=Theme.label()), self.place)
        row = QHBoxLayout()
        row.addStretch()
        cancel = IconButton("Cancel")
        cancel.setStyleSheet(Theme.btn_secondary())
        cancel.clicked.connect(self.reject)
        save = IconButton("Add reader")
        save.setStyleSheet(Theme.btn_primary())
        save.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(save)
        form.addRow(row)

    def get_data(self) -> dict:
        return {"name": self.name.text().strip(), "plant_unit_id": self.place.currentData()}


class ReadersDialog(QDialog):
    def __init__(self, parent=None, svc: ReadersService | None = None, places: list | None = None):
        super().__init__(parent)
        self._svc = svc or ReadersService()
        self._places = places
        self._readers: list[dict] = []
        self.setWindowTitle("Card readers")
        self.setMinimumSize(720, 520)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        self.note = QLabel("Loading…")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.table = _table(["Reader", "Place", "Status", "Last scan"])
        box.addWidget(self.table, 2)
        row = QHBoxLayout()
        self.add_btn = IconButton("➕ Add reader")
        self.add_btn.setStyleSheet(Theme.btn_primary())
        self.add_btn.clicked.connect(self._add)
        self.switch_btn = IconButton("Switch off / on")
        self.switch_btn.setStyleSheet(Theme.btn_secondary())
        self.switch_btn.clicked.connect(self._switch)
        done = IconButton("Done")
        done.setStyleSheet(Theme.btn_primary())
        done.clicked.connect(self.accept)
        row.addWidget(self.add_btn)
        row.addWidget(self.switch_btn)
        row.addStretch()
        row.addWidget(done)
        box.addLayout(row)
        box.addWidget(QLabel("Recent scans"))
        self.log = _table(["When", "Reader", "Card", "What happened"])
        box.addWidget(self.log, 2)
        self.reload()

    def _place_name(self, place_id) -> str:
        return next((p["name"] for p in self._places or [] if p["id"] == place_id), "")

    def reload(self):
        def load():
            if self._places is None:
                self._places = PlacesService().places()
            return self._svc.readers(), self._svc.events()

        worker = AsyncWorker(load, self)
        worker.success.connect(lambda data: self._show(*data))
        worker.error.connect(lambda _e: self.note.setText("Could not load the readers. Only the owner can see them."))
        self._worker = worker
        worker.start()

    def _show(self, readers: list, events: list):
        self._readers = readers
        live = sum(1 for r in readers if r.get("is_active"))
        self.note.setText(
            f"{live} reader{'s' if live != 1 else ''} working. A reader posts the QR or chip it reads with its own "
            "token, and the person is marked present at the reader's place."
        )
        self.table.setRowCount(len(readers))
        for i, r in enumerate(readers):
            cells = [
                r["name"],
                self._place_name(r["plant_unit_id"]),
                "Working" if r.get("is_active") else "Switched off",
                str(r.get("last_seen_at") or "never")[:16].replace("T", " "),
            ]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if not r.get("is_active"):
                    item.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(i, c, item)
        names = {r["id"]: r["name"] for r in readers}
        self.log.setRowCount(len(events))
        for i, e in enumerate(events):
            cells = [
                str(e.get("at") or "")[:16].replace("T", " "),
                names.get(e["reader_id"], ""),
                "QR code" if e.get("kind") == "qr" else "RFID chip",
                RESULT_WORDS.get(e.get("result"), e.get("result") or ""),
            ]
            for c, text in enumerate(cells):
                self.log.setItem(i, c, QTableWidgetItem(text))

    @handle_permissions
    def _add(self, _checked=False):
        d = ReaderDialog(self, self._places or [])
        made = run_form(d, lambda data: self._svc.add(data["name"], data["plant_unit_id"]), [(d.name, "A name")], "Could not add the reader")
        if not made:
            return
        QApplication.clipboard().setText(made["token"])
        QMessageBox.information(
            self,
            "Reader token",
            f"{made['name']} is ready.\n\nIts token (copied to your clipboard) is shown only now:\n\n{made['token']}\n\n"
            "Put it in the reader's setup. If it is lost, add the reader again and switch this one off.",
        )
        self.reload()

    @handle_permissions
    def _switch(self, _checked=False):
        row = self.table.currentRow()
        if row < 0 or row >= len(self._readers):
            QMessageBox.information(self, "Card readers", "Click a reader first.")
            return
        r = self._readers[row]
        on = not r.get("is_active")
        if not on and QMessageBox.question(
            self, "Switch off", f"Switch off {r['name']}? Its token stops working at once.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self._svc.switch(r["id"], on)
        toast(self, "Reader switched on" if on else "Reader switched off")
        self.reload()
