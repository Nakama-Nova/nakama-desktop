"""A state's professional tax table: pick or type the state and how often it is taken, then type
the slabs. Saving replaces the table from the 1st of the chosen month; earlier months keep theirs."""

from decimal import Decimal, InvalidOperation

from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import statutory_service as ss
from ui.forms import toast
from ui.icons import IconButton
from ui.theme import Colors, Theme
from ui.till_screen import reason
from ui.workers import run_async

HEADERS = ["Pay from", "Pay up to (empty: no limit)", "Tax", "Tax in February (optional)"]
# (label, months the tax covers, months it is taken in; None: choose them)
SCHEDULES = [
    ("Every month", 1, []),
    ("Half-yearly, taken in August and January", 6, [8, 1]),
    ("Half-yearly, taken in September and March", 6, [9, 3]),
    ("Half-yearly, other months", 6, None),
]


def parse_slabs(cells: list[list[str]]) -> tuple[list[dict], str]:
    """Rows of typed text -> (slabs for the server, "") or ([], what is wrong). Empty rows are skipped."""
    out = []
    for n, row in enumerate(cells, 1):
        values = [c.replace(",", "").replace("₹", "").strip() for c in row]
        if not any(values):
            continue
        try:
            low, high, tax, feb = (Decimal(v) if v else None for v in values)
        except InvalidOperation:
            return [], f"Row {n}: use numbers only."
        if low is None or tax is None:
            return [], f"Row {n}: “Pay from” and “Tax” are needed."
        if any(v is not None and (not v.is_finite() or v < 0) for v in (low, high, tax, feb)):
            return [], f"Row {n}: amounts cannot be negative."
        text = lambda v: None if v is None else str(v)  # noqa: E731
        out.append({"min_amount": text(low), "max_amount": text(high), "amount": text(tax), "feb_amount": text(feb)})
    return (out, "") if out else ([], "Add at least one slab.")


def _amount(v) -> str:
    return "" if v is None else f"{Decimal(str(v)).normalize():f}"


class PtSlabsDialog(QDialog):
    def __init__(self, parent, svc, states: list[str] | None = None):
        super().__init__(parent)
        self._svc = svc
        self.setWindowTitle("Professional tax tables")
        self.setMinimumSize(720, 520)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        form = QFormLayout()
        self.state = QComboBox()
        self.state.setEditable(True)
        self.state.addItems(list(states or ss.STATES))
        self.state.setStyleSheet(Theme.input_style())
        self.schedule = QComboBox()
        for label, _p, _m in SCHEDULES:
            self.schedule.addItem(label)
        self.schedule.setStyleSheet(Theme.input_style())
        self.first, self.second = QSpinBox(), QSpinBox()
        for box, value in ((self.first, 8), (self.second, 1)):
            box.setRange(1, 12)
            box.setValue(value)
            box.setPrefix("month ")
        self.months = QWidget()
        h = QHBoxLayout(self.months)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.first)
        h.addWidget(self.second)
        h.addStretch()
        today = QDate.currentDate()
        self.from_month = QDateEdit(QDate(today.year(), today.month(), 1))
        self.from_month.setDisplayFormat("MMMM yyyy")
        self.from_month.setCalendarPopup(True)
        form.addRow("State", self.state)
        form.addRow("Taken", self.schedule)
        form.addRow("In", self.months)
        form.addRow("New table applies from", self.from_month)
        root.addLayout(form)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(self.note)
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        Theme.style_table(self.table)
        root.addWidget(self.table, 1)
        row = QHBoxLayout()
        add, remove = IconButton("Add slab"), IconButton("Remove slab")
        close, self.save_btn = IconButton("Close"), IconButton("Save table")
        for b in (add, remove, close):
            b.setStyleSheet(Theme.btn_secondary())
        self.save_btn.setStyleSheet(Theme.btn_primary())
        add.clicked.connect(lambda _=False: self._add_row())
        remove.clicked.connect(self._remove_row)
        close.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self._save)
        for w in (add, remove):
            row.addWidget(w)
        row.addStretch()
        row.addWidget(close)
        row.addWidget(self.save_btn)
        root.addLayout(row)
        self.schedule.currentIndexChanged.connect(self._schedule_changed)
        self.state.activated.connect(lambda _i: self.load())
        self.state.lineEdit().editingFinished.connect(self.load)
        self._loaded = None
        self._schedule_changed()
        self.load()

    def _schedule_changed(self, _i=0):
        self.months.setEnabled(SCHEDULES[self.schedule.currentIndex()][2] is None)

    def _add_row(self, values=("", "", "", "")):
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, v in enumerate(values):
            self.table.setItem(r, c, QTableWidgetItem(v))

    def _remove_row(self, _checked=False):
        r = self.table.currentRow()
        self.table.removeRow(r if r >= 0 else self.table.rowCount() - 1)

    def load(self):
        """Fill in the table the server holds for the state shown (once per state)."""
        state = self.state.currentText().strip()
        if not state or state == self._loaded:
            return
        self._loaded = state
        run_async(lambda: self._svc.pt_slabs(state), lambda data: self.show_table(state, data), self._failed)

    def show_table(self, state: str, data: dict):
        if state != self.state.currentText().strip():
            return  # another state was picked meanwhile
        self.table.setRowCount(0)
        slabs = data.get("slabs") or []
        for s in slabs:
            self._add_row([_amount(s.get(k)) for k in ("min_amount", "max_amount", "amount", "feb_amount")])
        if not slabs:
            self._add_row(("0", "", "", ""))
            self.note.setText(f"No table saved for {state} yet.")
            return
        months = list(data.get("collect_months") or [])
        period = data.get("period_months") or 1
        index = next(
            (i for i, (_l, p, m) in enumerate(SCHEDULES) if p == period and m is not None and sorted(m) == sorted(months)),
            len(SCHEDULES) - 1,
        )
        self.schedule.setCurrentIndex(index)
        if len(months) == 2:
            self.first.setValue(months[0])
            self.second.setValue(months[1])
        basis = "half a year's pay" if period > 1 else "a month's pay"
        self.note.setText(f"The saved table applies from {data.get('from_date')} and is on {basis}.")

    def cells(self) -> list[list[str]]:
        return [
            [self.table.item(r, c).text() if self.table.item(r, c) else "" for c in range(len(HEADERS))]
            for r in range(self.table.rowCount())
        ]

    def body(self) -> tuple[dict | None, str]:
        state = self.state.currentText().strip()
        if len(state) < 2:
            return None, "Pick or type the state."
        slabs, problem = parse_slabs(self.cells())
        if problem:
            return None, problem
        _label, period, months = SCHEDULES[self.schedule.currentIndex()]
        if months is None:
            months = [self.first.value(), self.second.value()]
        return {
            "state": state,
            "from_date": self.from_month.date().toString("yyyy-MM-01"),
            "period_months": period,
            "collect_months": months,
            "slabs": slabs,
        }, ""

    def _failed(self, exc):
        self._loaded = None
        QMessageBox.warning(self, "Professional tax", reason(exc))

    def _save(self, _checked=False):
        self.table.setCurrentItem(None)  # commit a cell still being typed
        body, problem = self.body()
        if problem:
            QMessageBox.warning(self, "Professional tax", problem)
            return
        run_async(lambda: self._svc.save_pt_slabs(body), lambda _r: (toast(self, "Saved"), self.accept()), self._failed)
