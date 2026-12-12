"""
ui/journal_dialog.py

An entry the owner types into the books: an opening balance, money the owner puts in or takes
out, a correction. Every line is an account with a debit or a credit; the two sides must be
equal before it can be saved. Editing one passes the entry and asks why: the server reverses
the old entry and posts the new one, so the history stays.
"""

from decimal import Decimal

from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from services.money import inr
from ui.icons import IconButton
from ui.theme import Colors, Theme

TITLE = "Journal entry"


def _spin() -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(0, 999_999_999)
    s.setDecimals(2)
    s.setPrefix("₹ ")
    s.setGroupSeparatorShown(True)
    s.setStyleSheet(Theme.input_style())
    return s


def _button(text: str, primary: bool = False) -> IconButton:
    b = IconButton(text)
    b.setStyleSheet(Theme.btn_primary() if primary else Theme.btn_secondary())
    return b


def _dec(box: QDoubleSpinBox) -> Decimal:
    return Decimal(f"{box.value():.2f}")


class _Line(QWidget):
    def __init__(self, accounts: list, on_change, on_remove):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.account = QComboBox()
        self.account.addItem("Choose an account", "")
        for a in accounts:
            self.account.addItem(f"{a['code']}  {a['name']}", a["code"])
        self.account.setStyleSheet(Theme.input_style())
        self.account.setMinimumWidth(240)
        self.debit, self.credit = _spin(), _spin()
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note (optional)")
        self.note.setStyleSheet(Theme.input_style())
        remove = _button("✕")
        remove.clicked.connect(lambda _=False: on_remove(self))
        row.addWidget(self.account, 3)
        for w in (self.debit, self.credit):
            row.addWidget(w, 2)
        row.addWidget(self.note, 2)
        row.addWidget(remove)
        self.debit.valueChanged.connect(lambda _v: on_change())
        self.credit.valueChanged.connect(lambda _v: on_change())

    def used(self) -> bool:
        return bool(self.account.currentData()) or self.debit.value() > 0 or self.credit.value() > 0

    def set_from(self, line: dict) -> None:
        self.account.setCurrentIndex(max(0, self.account.findData(line.get("account"))))
        self.debit.setValue(float(line.get("debit") or 0))
        self.credit.setValue(float(line.get("credit") or 0))
        self.note.setText(line.get("note") or "")


class JournalDialog(QDialog):
    def __init__(self, parent, accounts: list, entry: dict | None = None):
        super().__init__(parent)
        self._editing = entry is not None
        self.setWindowTitle("Correct the entry" if self._editing else "New journal entry")
        self.setMinimumWidth(900)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self._accounts = sorted((a for a in accounts if a.get("is_active", True)), key=lambda a: a["code"])
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(10)

        top = QHBoxLayout()
        self.day = QDateEdit(QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("dd MMM yyyy")
        self.day.setStyleSheet(Theme.input_style())
        self.day.setMaximumDate(QDate.currentDate())
        self.memo = QLineEdit()
        self.memo.setPlaceholderText("What this is, e.g. Opening balances on 1 April")
        self.memo.setStyleSheet(Theme.input_style())
        top.addWidget(QLabel("Date", styleSheet=Theme.label()))
        top.addWidget(self.day)
        top.addWidget(QLabel("What happened", styleSheet=Theme.label()))
        top.addWidget(self.memo, 1)
        v.addLayout(top)

        heads = QHBoxLayout()
        for text, stretch in (("Account", 3), ("Debit (money in)", 2), ("Credit (money out)", 2), ("Note", 2)):
            heads.addWidget(QLabel(text, styleSheet=f"color: {Colors.TEXT_SECONDARY}; font-weight: 600;"), stretch)
        heads.addSpacing(40)
        v.addLayout(heads)
        self.lines_box = QVBoxLayout()
        self.lines_box.setSpacing(6)
        v.addLayout(self.lines_box)
        self._rows: list[_Line] = []
        add = _button("➕  Add a line")
        add.clicked.connect(lambda _=False: self._add_line())
        v.addWidget(add, 0)

        self.sums = QLabel()
        self.sums.setStyleSheet("font-weight: 700;")
        v.addWidget(self.sums)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("Why is it being corrected? (kept on record)")
        self.reason.setStyleSheet(Theme.input_style())
        self.reason.setVisible(self._editing)
        v.addWidget(self.reason)

        row = QHBoxLayout()
        row.addStretch()
        cancel, ok = _button("Cancel"), _button("Save", primary=True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        v.addLayout(row)

        if entry:
            self.memo.setText(entry.get("memo") or "")
            when = QDate.fromString(str(entry.get("entry_date"))[:10], "yyyy-MM-dd")
            if when.isValid():
                self.day.setDate(when)
            for line in entry.get("lines") or []:
                self._add_line().set_from(line)
        else:
            self._add_line()
            self._add_line()
        self._count()

    def _add_line(self) -> _Line:
        line = _Line(self._accounts, self._count, self._remove_line)
        self._rows.append(line)
        self.lines_box.addWidget(line)
        self._count()
        return line

    def _remove_line(self, line: _Line) -> None:
        if len(self._rows) > 2:
            self._rows.remove(line)
            line.setParent(None)
            line.deleteLater()
            self._count()

    def _totals(self) -> tuple[Decimal, Decimal]:
        used = [r for r in self._rows if r.used()]
        return sum((_dec(r.debit) for r in used), Decimal(0)), sum((_dec(r.credit) for r in used), Decimal(0))

    def _count(self) -> None:
        debit, credit = self._totals()
        diff = debit - credit
        if diff == 0 and debit > 0:
            self.sums.setText(f"Debits {inr(debit)}  ·  Credits {inr(credit)}  ·  Balanced")
            self.sums.setStyleSheet(f"font-weight: 700; color: {Colors.GREEN};")
        else:
            side = "more debit" if diff > 0 else "more credit"
            self.sums.setText(f"Debits {inr(debit)}  ·  Credits {inr(credit)}  ·  {inr(abs(diff))} {side} than the other side" if diff else "Enter the amounts.")
            self.sums.setStyleSheet(f"font-weight: 700; color: {Colors.ORANGE};")

    def problem(self) -> str:
        if len(self.memo.text().strip()) < 3:
            return "Say what this entry is, in a few words."
        used = [r for r in self._rows if r.used()]
        if len(used) < 2:
            return "An entry needs at least two lines."
        for r in used:
            if not r.account.currentData():
                return "Choose an account on every line."
            if (r.debit.value() > 0) == (r.credit.value() > 0):
                return "Each line is either a debit or a credit: fill in one of them."
        debit, credit = self._totals()
        if debit != credit:
            return "Debits and credits must be equal."
        if self._editing and len(self.reason.text().strip()) < 3:
            return "Say why it is being corrected."
        return ""

    def data(self) -> dict:
        lines = []
        for r in (r for r in self._rows if r.used()):
            lines.append({
                "account": r.account.currentData(),
                "debit": f"{r.debit.value():.2f}" if r.debit.value() > 0 else None,
                "credit": f"{r.credit.value():.2f}" if r.credit.value() > 0 else None,
                "note": r.note.text().strip() or None,
            })
        body = {"entry_date": self.day.date().toString("yyyy-MM-dd"), "memo": self.memo.text().strip(), "lines": lines}
        if self._editing:
            body["reason"] = self.reason.text().strip()
        return body

    def _accept(self) -> None:
        if self.problem():
            QMessageBox.warning(self, TITLE, self.problem())
            return
        self.accept()
