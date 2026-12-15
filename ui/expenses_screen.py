"""
ui/expenses_screen.py

Money going out that is not timber or wages: rent, electricity, transport, tools,
repairs. Owner and manager add and fix entries; only the owner can cancel one
(it stays on record with the reason, so the books keep their history).
"""

import requests
from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.icons import IconButton
from services.money_service import BUSINESS_NAMES, BUSINESSES, PERIODS, MoneyService, period_range, rupees
from services.restoration_service import RestorationService
from services.session import Session
from ui.errors import handle_permissions
from ui.theme import Colors, Fonts, Theme
from ui.workers import load_async
from ui.forms import run_form, toast

CATEGORIES = [
    "Shop rent",
    "Electricity",
    "Transport",
    "Tools",
    "Repairs",
    "Packing",
    "Tea and food",
    "Advertising",
    "Loading and unloading",
    "Saws and blades",
    "Machine hire",
    "Other",
]
METHODS = [("Cash", "cash"), ("UPI", "upi"), ("Bank", "bank"), ("Cheque", "cheque"), ("Other", "other")]


def date_edit(iso: str | None = None) -> QDateEdit:
    d = QDateEdit(QDate.fromString(iso, Qt.DateFormat.ISODate) if iso else QDate.currentDate())
    d.setCalendarPopup(True)
    d.setDisplayFormat("dd MMM yyyy")
    d.setStyleSheet(Theme.input_style())
    return d


def iso(d: QDateEdit) -> str:
    return d.date().toString(Qt.DateFormat.ISODate)


def money_spin(maximum: float = 10_000_000) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(0, maximum)
    s.setDecimals(2)
    s.setPrefix("₹")
    s.setGroupSeparatorShown(True)
    s.setStyleSheet(Theme.input_style())
    return s


def dialog_buttons(dialog, ok_text="Save"):
    row = QHBoxLayout()
    row.addStretch()
    cancel = IconButton("Cancel")
    cancel.setStyleSheet(Theme.btn_secondary())
    cancel.clicked.connect(dialog.reject)
    ok = IconButton(ok_text)
    ok.setStyleSheet(Theme.btn_primary())
    ok.clicked.connect(dialog._check)
    row.addWidget(cancel)
    row.addWidget(ok)
    return row


class ExpenseDialog(QDialog):
    def __init__(self, parent, expense: dict | None = None, extra_categories=(), projects: list[dict] | None = None):
        super().__init__(parent)
        e = expense or {}
        self.setWindowTitle("Edit expense" if expense else "Add expense")
        self.setMinimumWidth(420)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)

        self.spent_on = date_edit(e.get("spent_on"))
        self.category = QComboBox()
        self.category.setEditable(True)  # type a new heading when none fits
        self.category.addItems(dict.fromkeys([*CATEGORIES, *extra_categories]))
        self.category.setCurrentText(e.get("category") or CATEGORIES[0])
        self.category.setStyleSheet(Theme.input_style())
        self.business = QComboBox()
        for label, value in BUSINESSES:
            self.business.addItem(label, value)
        self.business.setCurrentIndex(max(0, self.business.findData(e.get("business") or "shop")))
        self.business.setStyleSheet(Theme.input_style())
        self.amount = money_spin()
        self.amount.setValue(float(e.get("amount") or 0))
        self.payee = QLineEdit(e.get("payee") or "")
        self.payee.setPlaceholderText("who was paid (optional)")
        self.payee.setStyleSheet(Theme.input_style())
        self.method = QComboBox()
        for label, value in METHODS:
            self.method.addItem(label, value)
        self.method.setCurrentIndex(max(0, self.method.findData(e.get("method") or "cash")))
        self.method.setStyleSheet(Theme.input_style())
        self.notes = QLineEdit(e.get("notes") or "")
        self.notes.setPlaceholderText("optional")
        self.notes.setStyleSheet(Theme.input_style())
        self.project = None
        if projects is not None:  # the owner can charge an expense to a restoration or finishing project
            self.project = QComboBox()
            self.project.addItem("Not for a project", None)
            for pr in projects:
                self.project.addItem(pr["title"], pr["id"])
            self.project.setCurrentIndex(max(0, self.project.findData(e.get("restoration_id"))))
            self.project.setStyleSheet(Theme.input_style())

        for label, w in [
            ("Date", self.spent_on),
            ("Heading *", self.category),
            ("Business", self.business),
            ("Amount *", self.amount),
            ("Paid to", self.payee),
            ("How paid", self.method),
            ("Note", self.notes),
            *([("For a project", self.project)] if self.project else []),
        ]:
            form.addRow(QLabel(label, styleSheet=Theme.label()), w)
        form.addRow(dialog_buttons(self))

    def _check(self):
        if not self.category.currentText().strip():
            QMessageBox.warning(self, "Check the form", "Pick or type a heading, such as Shop rent.")
        elif self.amount.value() <= 0:
            QMessageBox.warning(self, "Check the form", "Enter the amount spent.")
        else:
            self.accept()

    def get_data(self) -> dict:
        return {
            "spent_on": iso(self.spent_on),
            "category": self.category.currentText().strip(),
            "business": self.business.currentData(),
            "amount": round(self.amount.value(), 2),
            "payee": self.payee.text().strip() or None,
            "method": self.method.currentData(),
            "notes": self.notes.text().strip() or None,
            **({"restoration_id": self.project.currentData()} if self.project else {}),
        }


class ExpensesScreen(QWidget):
    COL_DATE, COL_CAT, COL_BUSINESS, COL_PAYEE, COL_METHOD, COL_AMOUNT, COL_NOTES, COL_ACTIONS = range(8)

    def __init__(self):
        super().__init__()
        self._svc = MoneyService()
        self._rows: list[dict] = []
        self._all: list[dict] = []
        self._summary: dict = {"total": 0, "by_category": []}
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)
        head = QHBoxLayout()
        title = QLabel("Expenses")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        self.period = QComboBox()
        for label, key in PERIODS:
            self.period.addItem(label, key)
        self.period.setStyleSheet(Theme.input_style())
        self.period.currentIndexChanged.connect(lambda _i: self.refresh_data())
        self.business = QComboBox()
        self.business.addItem("All businesses", None)
        for label, value in BUSINESSES:
            self.business.addItem(label, value)
        self.business.setStyleSheet(Theme.input_style())
        self.business.currentIndexChanged.connect(lambda _i: self._fill())
        head.addWidget(self.business)
        head.addWidget(self.period)
        self.add_btn = IconButton("➕  Add expense")
        self.add_btn.setStyleSheet(Theme.btn_primary())
        self.add_btn.clicked.connect(self._add)
        self.add_btn.setVisible(Session.can("expenses:expense:write"))
        head.addWidget(self.add_btn)
        layout.addLayout(head)

        hint = QLabel(
            "Rent, electricity, transport, tools, repairs: for the shop, the timber depot or demolition. "
            "Leave out timber lots (Timber), materials (Purchases), staff pay (Wages) and a building's "
            "payments, loads and coolies (Demolition): those are counted from their own screens."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        layout.addWidget(hint)

        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(f"color: {Colors.TEXT_PRIMARY}; font-weight: 600;")
        layout.addWidget(self.summary)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["Date", "Heading", "Business", "Paid to", "How", "Amount", "Note", ""])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(self.COL_NOTES, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(self.COL_ACTIONS, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(self.COL_ACTIONS, 200)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        Theme.style_table(self.table)
        layout.addWidget(self.table)

    def _fetch(self, start, end):
        return self._svc.expenses(start, end), self._svc.expense_summary(start, end)

    @handle_permissions
    def refresh_data(self, _checked=False):
        self._show(self._fetch(*period_range(self.period.currentData())))

    def refresh_async(self, _checked=False):
        start, end = period_range(self.period.currentData())
        load_async(self, lambda: self._fetch(start, end), self._show)

    def _show(self, data):
        self._all, self._summary = data
        self._fill()

    def _headline(self, wanted: str | None) -> str:
        if wanted:
            total = sum(float(e["amount"]) for e in self._rows)
            return f"{BUSINESS_NAMES[wanted]}: spent {rupees(total)}"
        parts = [f"{c['category']} {rupees(c['total'])}" for c in self._summary["by_category"]]
        spent: dict[str, float] = {}
        for e in self._rows:
            key = e.get("business") or "shop"
            spent[key] = spent.get(key, 0) + float(e["amount"])
        if set(spent) - {"shop"}:  # worth splitting once the depot or demolition has spent something
            parts = [f"{label} {rupees(spent[key])}" for label, key in BUSINESSES if key in spent] + parts
        return f"Total spent {rupees(self._summary['total'])}" + ("   ·   " + "   ·   ".join(parts) if parts else "")

    def _fill(self):
        wanted = self.business.currentData()
        self._rows = [e for e in self._all if not wanted or (e.get("business") or "shop") == wanted]
        self.summary.setText(self._headline(wanted))
        can_void = Session.can("expenses:expense:void")
        self.table.setRowCount(len(self._rows))
        for r, e in enumerate(self._rows):
            values = [
                e["spent_on"],
                e["category"],
                BUSINESS_NAMES.get(e.get("business") or "shop", ""),
                e.get("payee") or "",
                e["method"].upper() if e["method"] == "upi" else e["method"].title(),
                rupees(e["amount"]),
                e.get("notes") or "",
            ]
            for c, text in enumerate(values):
                cell = QTableWidgetItem(text)
                if c == self.COL_AMOUNT:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, cell)
            self.table.setCellWidget(r, self.COL_ACTIONS, self._actions(e, can_void))
            self.table.setRowHeight(r, 48)

    def _actions(self, e: dict, can_void: bool) -> QWidget:
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(4, 4, 4, 4)
        h.setSpacing(6)
        buttons = [("✏️ Edit", self._edit)] if Session.can("expenses:expense:write") else []
        if can_void:
            buttons.append(("Cancel entry", self._void))
        for text, slot in buttons:
            b = IconButton(text)
            b.setFixedHeight(30)
            b.setStyleSheet(Theme.btn_table_action())
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, ee=e, s=slot: s(ee))
            h.addWidget(b)
        return box

    def _projects(self):
        """Restoration and finishing projects to charge an expense to: the owner only (None hides it)."""
        if not Session.can("restoration:cost:read"):
            return None
        try:
            return RestorationService().projects()
        except requests.RequestException:
            return []

    def _headings(self):
        return [e["category"] for e in self._all]

    @handle_permissions
    def _add(self, _checked=False):
        d = ExpenseDialog(self, extra_categories=self._headings(), projects=self._projects())
        if run_form(d, lambda data: self._svc.add_expense(data) or True, failed="Could not add the entry"):
            toast(self, "Entry added")
            self.refresh_data()

    @handle_permissions
    def _edit(self, e: dict):
        d = ExpenseDialog(self, e, self._headings(), projects=self._projects())
        if run_form(d, lambda data: self._svc.edit_expense(e["id"], data) or True, failed="Could not save the entry"):
            toast(self, "Entry saved")
            self.refresh_data()

    @handle_permissions
    def _void(self, e: dict):
        reason, ok = QInputDialog.getText(
            self,
            "Cancel this entry",
            f"{e['category']} {rupees(e['amount'])} on {e['spent_on']}.\n"
            "It stays on record, marked cancelled. Why is it wrong?",
        )
        if not ok:
            return
        if len(reason.strip()) < 3:
            QMessageBox.warning(self, "Cancel entry", "Please give a short reason.")
            return
        self._svc.void_expense(e["id"], reason.strip())
        self.refresh_data()
