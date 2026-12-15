"""The timber price list: what we ask for each wood, before GST. The counter fills these in."""

from PyQt6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QComboBox,
)

from services import timber_service as ts
from services.money import inr
from services.session import Session
from services.timber_bill import UNITS
from ui.forms import toast
from ui.icons import IconButton
from ui.item_scan import open_file
from ui.theme import Colors, Theme
from ui.till_screen import reason
from ui.workers import run_async

KINDS = [("Sawn", "sawn"), ("Logs", "log")]


def _combo(items) -> QComboBox:
    box = QComboBox()
    for label, value in items:
        box.addItem(label, value)
    box.setStyleSheet(Theme.input_style())
    return box


class PriceListDialog(QDialog):
    def __init__(self, parent, svc, species: list, grades: list):
        super().__init__(parent)
        self._svc = svc
        self._rows: list[dict] = []
        self._open = open_file  # tests put their own here
        self.setWindowTitle("Timber price list")
        self.setMinimumSize(820, 460)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.addWidget(QLabel("Rates before GST. “Any grade” covers every grade without its own rate."))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Species", "Grade", "Kind", "Sold by", "Rate"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        Theme.style_table(self.table)
        self.table.cellClicked.connect(self._pick)
        root.addWidget(self.table, 1)

        entry = QHBoxLayout()
        self.species = _combo((s["name"], s["id"]) for s in species if s.get("is_active", True))
        self.grade = _combo([("Any grade", None)] + [(g["name"], g["id"]) for g in grades if g.get("is_active", True)])
        self.kind = _combo(KINDS)
        self.unit = _combo(UNITS)
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0, 10_000_000)
        self.rate.setPrefix("₹ ")
        self.rate.setStyleSheet(Theme.input_style())
        self.add_btn = IconButton("Save rate")
        self.add_btn.setStyleSheet(Theme.btn_primary())
        self.add_btn.clicked.connect(self._save)
        for w in (self.species, self.grade, self.kind, self.unit, self.rate, self.add_btn):
            entry.addWidget(w)
        root.addLayout(entry)

        foot = QHBoxLayout()
        self.remove_btn = IconButton("Remove the selected rate")
        self.print_btn = IconButton("🖨  Print")
        close = IconButton("Close")
        for b in (self.remove_btn, self.print_btn, close):
            b.setStyleSheet(Theme.btn_secondary())
        self.remove_btn.clicked.connect(self._remove)
        self.print_btn.clicked.connect(self._print)
        close.clicked.connect(self.accept)
        foot.addWidget(self.remove_btn)
        foot.addStretch()
        foot.addWidget(self.print_btn)
        foot.addWidget(close)
        root.addLayout(foot)

        may = Session.can(ts.MASTER)
        for w in (self.species, self.grade, self.kind, self.unit, self.rate, self.add_btn, self.remove_btn):
            w.setVisible(may)
        self._load()

    def _failed(self, exc):
        QMessageBox.warning(self, "Price list", reason(exc))

    def _load(self, *_):
        run_async(self._svc.prices, self._show, self._failed)

    def _show(self, rows: list):
        self._rows = rows
        units = {v: k for k, v in UNITS}
        kinds = {v: k for k, v in KINDS}
        self.table.setRowCount(len(rows))
        for r, p in enumerate(rows):
            cells = (p["species"], p.get("grade") or "Any grade", kinds[p["form"]], units[p["unit"]], inr(p["rate"]))
            for c, text in enumerate(cells):
                self.table.setItem(r, c, QTableWidgetItem(text))

    def _pick(self, row: int, _column: int):
        """Clicking a rate puts it in the boxes below, ready to change."""
        p = self._rows[row]
        for box, value in ((self.species, p["species_id"]), (self.grade, p.get("grade_id")),
                           (self.kind, p["form"]), (self.unit, p["unit"])):
            box.setCurrentIndex(max(0, box.findData(value)))
        self.rate.setValue(float(p["rate"]))

    def _save(self, _checked=False):
        if self.species.currentData() is None:
            QMessageBox.warning(self, "Price list", "Add a species first, under “Species and grades”.")
            return
        if self.rate.value() <= 0:
            QMessageBox.warning(self, "Price list", "Enter the rate.")
            return
        data = {
            "species_id": self.species.currentData(), "grade_id": self.grade.currentData(),
            "form": self.kind.currentData(), "unit": self.unit.currentData(), "rate": f"{self.rate.value():.2f}",
        }
        run_async(lambda: self._svc.save_price(data), lambda _p: (toast(self, "Rate saved"), self._load()), self._failed)

    def _remove(self, _checked=False):
        row = self.table.currentRow()
        if not 0 <= row < len(self._rows):
            return
        price_id = self._rows[row]["id"]
        run_async(lambda: self._svc.delete_price(price_id), self._load, self._failed)

    def _print(self, _checked=False):
        run_async(self._svc.save_price_pdf, lambda path: self._open(str(path)), self._failed)
