"""The forest register: choose a yard and a period, and print it."""

from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import QComboBox, QDateEdit, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox, QVBoxLayout, QLabel

from services import timber_service as ts
from services.session import Session
from ui.forms import toast
from ui.icons import IconButton
from ui.item_scan import open_file
from ui.theme import Colors, Theme
from ui.till_screen import reason
from ui.workers import run_async


class RegisterDialog(QDialog):
    def __init__(self, parent, svc, places: list, place_id: str | None = None):
        super().__init__(parent)
        self._svc = svc
        self._open = open_file  # tests put their own here
        self.setWindowTitle("Forest register")
        self.setMinimumWidth(520)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)
        note = QLabel("What came in, what was sawn and what went out. This is our own layout: check it against your state's form.")
        note.setWordWrap(True)
        root.addWidget(note)

        form = QFormLayout()
        self.yard = QComboBox()
        for p in places:
            self.yard.addItem(p["name"], p["id"])
        self.yard.setCurrentIndex(max(0, self.yard.findData(place_id)))
        today = QDate.currentDate()
        self.start = QDateEdit(QDate(today.year(), today.month(), 1))
        self.end = QDateEdit(today)
        for d in (self.start, self.end):
            d.setCalendarPopup(True)
            d.setDisplayFormat("dd-MM-yyyy")
        self.licence = QLineEdit()
        self.licence.setMaxLength(60)
        self.licence.setPlaceholderText("Saw mill or timber depot licence number")
        self.save_btn = IconButton("Save")
        self.save_btn.setStyleSheet(Theme.btn_secondary())
        row = QHBoxLayout()
        row.addWidget(self.licence, 1)
        row.addWidget(self.save_btn)
        for w in (self.yard, self.start, self.end, self.licence):
            w.setStyleSheet(Theme.input_style())
        form.addRow("Yard", self.yard)
        form.addRow("From", self.start)
        form.addRow("To", self.end)
        form.addRow("Licence number", row)
        root.addLayout(form)

        foot = QHBoxLayout()
        foot.addStretch()
        close = IconButton("Close")
        close.setStyleSheet(Theme.btn_secondary())
        self.print_btn = IconButton("🖨  Print")
        self.print_btn.setStyleSheet(Theme.btn_primary())
        foot.addWidget(close)
        foot.addWidget(self.print_btn)
        root.addLayout(foot)

        close.clicked.connect(self.accept)
        self.save_btn.clicked.connect(self._save)
        self.print_btn.clicked.connect(self._print)
        self.yard.currentIndexChanged.connect(self._load)
        self._load()

    def _warn(self, exc):
        QMessageBox.warning(self, "Forest register", reason(exc))

    def _load(self, *_):
        yard = self.yard.currentData()
        may = bool(yard) and Session.can(ts.MASTER, yard)
        self.licence.clear()
        self.licence.setReadOnly(not may)
        self.save_btn.setVisible(may)
        self.print_btn.setEnabled(bool(yard))
        if not yard:
            return

        def show(number):
            if yard == self.yard.currentData():  # not a late answer for another yard
                self.licence.setText(number or "")

        run_async(lambda: self._svc.licence(yard), show, self._warn)

    def _save(self):
        yard, number = self.yard.currentData(), self.licence.text().strip()
        run_async(lambda: self._svc.save_licence(yard, number), lambda _r: toast(self, "Saved"), self._warn)

    def _print(self):
        yard = self.yard.currentData()
        start, end = (d.date().toString("yyyy-MM-dd") for d in (self.start, self.end))
        run_async(lambda: self._svc.save_register_pdf(yard, start, end), lambda path: self._open(str(path)), self._warn)
