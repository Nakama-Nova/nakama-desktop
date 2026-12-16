"""
ui/loans_screen.py

Loans: money borrowed from relatives and others or against gold, what it costs in interest,
paying it back, and where the money was used. Interest paid shows up under Expenses by itself;
where it was used is only noted on the loan and adds nothing to the books.
"""

from PyQt6.QtCore import QDate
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
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import loan_service as ls
from services.i18n import tr
from services.money import inr
from services.session import Session
from ui.forms import toast
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme
from ui.till_screen import reason
from ui.workers import load_async, run_async


def _button(text: str, primary: bool = False) -> IconButton:
    b = IconButton(text)
    b.setStyleSheet(Theme.btn_primary() if primary else Theme.btn_secondary())
    return b


def _row_button(text: str, slot) -> IconButton:
    b = IconButton(text)
    b.setStyleSheet(Theme.btn_table_action())
    b.clicked.connect(lambda _=False: slot())
    return b


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(46)
    Theme.style_table(t)
    return t


def _fit_buttons(table: QTableWidget, column: int):
    """Make the column as wide as its buttons. The header does not measure them itself, and
    their words are longer in some languages."""
    widest = 0
    for r in range(table.rowCount()):
        cell = table.cellWidget(r, column)
        if cell:
            for child in (cell, *cell.findChildren(QWidget)):
                child.ensurePolished()
            widest = max(widest, cell.sizeHint().width())
    if widest:
        table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(column, widest + 32)  # the cell keeps padding around the widget


def _number(decimals: int, maximum: float, prefix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(0, maximum)
    s.setDecimals(decimals)
    s.setPrefix(prefix)
    s.setStyleSheet(Theme.input_style())
    return s


def _money() -> QDoubleSpinBox:
    s = _number(2, 999_999_999, "₹ ")
    s.setGroupSeparatorShown(True)
    return s


def _choice(options: list, chosen=None) -> QComboBox:
    box = QComboBox()
    for label, value in options:
        box.addItem(label, value)
    box.setCurrentIndex(max(0, box.findData(chosen)))
    box.setStyleSheet(Theme.input_style())
    return box


def _date(day: QDate) -> QDateEdit:
    box = QDateEdit(day)
    box.setCalendarPopup(True)
    box.setDisplayFormat("dd MMM yyyy")
    box.setStyleSheet(Theme.input_style())
    return box


def _line(placeholder: str = "") -> QLineEdit:
    box = QLineEdit()
    box.setPlaceholderText(placeholder)
    box.setStyleSheet(Theme.input_style())
    return box


def _iso(box: QDateEdit) -> str:
    return box.date().toString("yyyy-MM-dd")


def day_text(iso: str | None) -> str:
    return QDate.fromString(iso, "yyyy-MM-dd").toString("dd MMM yyyy") if iso else ""


def interest_text(value) -> str:
    amount = ls.d(value)
    return tr("{0} paid ahead").format(inr(-amount)) if amount < 0 else inr(amount)


def _method_words(value: str) -> str:
    return tr(next((label for label, v in ls.METHODS if v == value), value))


def used_text(loans: list, unused) -> str:
    """Where the money of these loans went, one figure per area."""
    parts = [f"{tr(label)} {inr(amount)}" for label, amount in ls.by_area(loans)]
    return "  ·  ".join([*parts, tr("not yet marked {0}").format(inr(unused))])


def ask_why(parent, title: str, question: str) -> str:
    """Why an entry is undone; empty when the person changes their mind."""
    why, ok = QInputDialog.getText(parent, title, f"{question} {tr('(kept on record)')}")
    if not ok:
        return ""
    if len(why.strip()) < 3:
        QMessageBox.warning(parent, title, "Say why, in a few words.")
        return ""
    return why.strip()


class _Form(QDialog):
    """A titled form with Cancel and Save; Save waits until `problem()` is empty."""

    TITLE = ""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(self.TITLE)
        self.setMinimumWidth(460)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self.form = QFormLayout(self)
        self.form.setContentsMargins(24, 20, 24, 20)
        self.form.setSpacing(10)

    def _buttons(self):
        row = QHBoxLayout()
        row.addStretch()
        cancel, ok = _button("Cancel"), _button("Save", primary=True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        self.form.addRow(row)

    def problem(self) -> str:
        return ""

    def _accept(self):
        if self.problem():
            QMessageBox.warning(self, self.TITLE, self.problem())
            return
        self.accept()


class LoanDialog(_Form):
    TITLE = "Money borrowed"

    def __init__(self, parent, svc, loan: dict | None = None):
        super().__init__(parent)
        if loan:
            self.setWindowTitle("Correct the loan")
        self._svc = svc
        self.lender = _line("Who the money is from")
        self.source = _choice(ls.SOURCES)
        self.day = _date(QDate.currentDate())
        self.day.setMaximumDate(QDate.currentDate())
        self.amount = _money()
        self.method = _choice(ls.METHODS)
        self.interest = _choice(ls.INTEREST)
        self.rate = _number(3, 1200)
        self.basis = _choice(ls.BASIS)
        self.compound = _choice(ls.COMPOUND, 12)
        self.months = QSpinBox()
        self.months.setRange(0, 600)
        self.months.setSpecialValueText(tr("Not decided"))
        self.months.setSuffix(" " + tr("months"))
        self.months.setStyleSheet(Theme.input_style())
        self.gold_grams = _number(3, 100_000)
        self.gold_grams.setSuffix(" g")
        self.reference = _line("Pledge receipt or loan number")
        self.note = _line("What the money is for")
        self.cost = QLabel()
        self.cost.setWordWrap(True)
        self.cost.setStyleSheet("font-weight: 600;")
        self.cost.setMinimumHeight(3 * self.cost.fontMetrics().lineSpacing() + 6)  # a form clips a wrapped label
        for label, widget in (
            ("From *", self.lender), ("Kind", self.source), ("Taken on", self.day), ("Amount *", self.amount),
            ("Received by", self.method), ("Interest", self.interest), ("Rate *", self.rate), ("Rate is", self.basis),
            ("Added to the loan", self.compound), ("Held for", self.months), ("Gold pledged", self.gold_grams),
            ("Receipt number", self.reference), ("Note", self.note), ("", self.cost),
        ):
            self.form.addRow(label, widget)
        self._buttons()
        for box in (self.source, self.interest):
            box.currentIndexChanged.connect(lambda _i: self._show_rows())
        for box in (self.interest, self.basis, self.compound):
            box.currentIndexChanged.connect(lambda _i: self._count())
        for box in (self.amount, self.rate, self.months):
            box.valueChanged.connect(lambda _v: self._count())
        self.day.dateChanged.connect(lambda _d: self._count())
        if loan:
            self._fill(loan)
        self._show_rows()

    def _fill(self, loan: dict):
        for box, key in (
            (self.source, "source"), (self.method, "method"), (self.interest, "interest_type"),
            (self.basis, "rate_basis"), (self.compound, "compound_every"),
        ):
            box.setCurrentIndex(max(0, box.findData(loan.get(key))))
        for box, key in ((self.lender, "lender_name"), (self.reference, "reference"), (self.note, "note")):
            box.setText(loan.get(key) or "")
        self.day.setDate(QDate.fromString(loan["taken_on"], "yyyy-MM-dd"))
        for box, key in ((self.amount, "amount"), (self.rate, "rate"), (self.gold_grams, "gold_grams")):
            box.setValue(float(loan.get(key) or 0))
        self.months.setValue(loan.get("months") or 0)

    def _show_rows(self):
        kind = self.interest.currentData()
        for widget in (self.rate, self.basis):
            self.form.setRowVisible(widget, kind != "none")
        self.form.setRowVisible(self.compound, kind == "compound")
        self.form.setRowVisible(self.gold_grams, self.source.currentData() == "gold")

    def _terms(self) -> dict:
        kind = self.interest.currentData()
        return {
            "amount": f"{self.amount.value():.2f}",
            "interest_type": kind,
            "rate": "0" if kind == "none" else f"{self.rate.value():.3f}",
            "rate_basis": self.basis.currentData(),
            "compound_every": self.compound.currentData(),
            "months": self.months.value() or None,
        }

    def _money_problem(self) -> str:
        if self.amount.value() <= 0:
            return "Enter the amount."
        if self.interest.currentData() == "none":
            return ""
        if self.rate.value() <= 0:
            return "Enter the rate."
        if self.basis.currentData() == "per_100_month" and self.rate.value() > 100:
            return "Rupees per 100 a month cannot be above 100."
        return ""

    def problem(self) -> str:
        return "Enter who the money is from." if len(self.lender.text().strip()) < 2 else self._money_problem()

    def _count(self):
        """Ask the server what these terms cost, so it is seen before saving."""
        self.cost.setText("")
        if self._money_problem() or not self.months.value():
            return
        body = {**self._terms(), "taken_on": _iso(self.day)}

        def done(q):
            if q and body == {**self._terms(), "taken_on": _iso(self.day)}:
                self.cost.setText(
                    tr("By {0}: interest {1}, {2} to pay back ({3} in the first month).").format(
                        day_text(q["due_on"]), inr(q["interest"]), inr(q["total"]), inr(q["interest_a_month"])
                    )
                )

        run_async(lambda: self._svc.quote(body), done, lambda e: self.cost.setText(reason(e)))

    def data(self) -> dict:
        gold = self.source.currentData() == "gold" and self.gold_grams.value() > 0
        return {
            **self._terms(),
            "lender_name": self.lender.text().strip(),
            "source": self.source.currentData(),
            "taken_on": _iso(self.day),
            "method": self.method.currentData(),
            "gold_grams": f"{self.gold_grams.value():.3f}" if gold else None,
            "reference": self.reference.text().strip() or None,
            "note": self.note.text().strip() or None,
        }


class RepayDialog(_Form):
    TITLE = "Pay back"

    def __init__(self, parent, svc, loan: dict):
        super().__init__(parent)
        self._svc, self._loan = svc, loan
        about = QLabel(tr("{0}: {1} of the principal still owed. {2}.").format(loan["lender_name"], inr(loan["owed"]), ls.rate_words(loan)))
        about.setWordWrap(True)
        self.day = _date(QDate.currentDate())
        self.day.setDateRange(QDate.fromString(loan["taken_on"], "yyyy-MM-dd"), QDate.currentDate())
        self.due = QLabel()
        self.principal, self.interest = _money(), _money()
        self.method = _choice(ls.METHODS)
        self.note = _line()
        self._suggested = 0.0
        self.form.addRow(about)
        for label, widget in (
            ("Paid on", self.day), ("Interest due", self.due), ("Principal paid", self.principal),
            ("Interest paid", self.interest), ("Paid by", self.method), ("Note", self.note),
        ):
            self.form.addRow(label, widget)
        self._buttons()
        self._show_due(loan["interest_due"])
        self.day.dateChanged.connect(lambda _d: self._ask_due())

    def _show_due(self, value):
        self.due.setText(interest_text(value))
        if self.interest.value() == self._suggested:  # not typed over: keep it in step
            self._suggested = max(0.0, float(ls.d(value)))
            self.interest.setValue(self._suggested)

    def _ask_due(self):
        day = _iso(self.day)
        self.due.setText("Counting…")

        def done(rows):
            row = next((x for x in rows if x["id"] == self._loan["id"]), None)
            if row and day == _iso(self.day):
                self._show_due(row["interest_due"])

        run_async(lambda: self._svc.loans(as_of=day), done, lambda e: self.due.setText(reason(e)))

    def problem(self) -> str:
        if self.principal.value() <= 0 and self.interest.value() <= 0:
            return "Enter what was paid back."
        if round(self.principal.value(), 2) > float(ls.d(self._loan["owed"])):
            return tr("Only {0} of the principal is still owed.").format(inr(self._loan["owed"]))
        return ""

    def data(self) -> dict:
        return {
            "paid_on": _iso(self.day),
            "principal": f"{self.principal.value():.2f}",
            "interest": f"{self.interest.value():.2f}",
            "method": self.method.currentData(),
            "note": self.note.text().strip() or None,
        }


class UseDialog(_Form):
    TITLE = "Where the money was used"

    def __init__(self, parent, loan: dict):
        super().__init__(parent)
        self._unused = ls.d(loan.get("unused"))
        about = QLabel(tr("{0}: {1} of {2} is not yet marked.").format(loan["lender_name"], inr(self._unused), inr(loan["amount"])))
        about.setWordWrap(True)
        self.area = _choice(ls.AREAS)
        self.amount = _money()
        self.day = _date(QDate.currentDate())
        self.day.setDateRange(QDate.fromString(loan["taken_on"], "yyyy-MM-dd"), QDate.currentDate())
        self.note = _line("What was bought or done")
        self.form.addRow(about)
        for label, widget in (("Used for", self.area), ("Amount *", self.amount), ("Used on", self.day), ("Note", self.note)):
            self.form.addRow(label, widget)
        self._buttons()

    def problem(self) -> str:
        if self.amount.value() <= 0:
            return "Enter the amount."
        if round(self.amount.value(), 2) > float(self._unused):
            return tr("Only {0} of this loan is not yet marked.").format(inr(self._unused))
        return ""

    def data(self) -> dict:
        return {
            "area": self.area.currentData(),
            "amount": f"{self.amount.value():.2f}",
            "used_on": _iso(self.day),
            "note": self.note.text().strip() or None,
        }


class LoanDetailDialog(QDialog):
    """One loan's terms, where its money was used and what has been paid on it; wrong
    entries are undone here."""

    def __init__(self, parent, svc, loan: dict, changed):
        super().__init__(parent)
        self._svc, self._loan, self._changed = svc, loan, changed
        self.setWindowTitle(tr("Loan from {0}").format(loan["lender_name"]))
        self.setMinimumSize(640, 560)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        parts = [
            tr("{0} taken on {1}, {2}.").format(inr(loan["amount"]), day_text(loan["taken_on"]), ls.rate_words(loan)),
            tr("Owed today: {0} principal, interest {1}.").format(inr(loan["owed"]), interest_text(loan["interest_due"])),
        ]
        if loan.get("due_on"):
            parts.append(
                tr("Due {0}; held to then without paying: interest {1}.").format(day_text(loan["due_on"]), inr(loan["interest_for_term"]))
            )
        if loan.get("gold_grams"):
            parts.append(tr("Gold pledged: {0} g.").format(f"{ls.d(loan['gold_grams']).normalize():f}"))
        if loan.get("reference"):
            parts.append(tr("Receipt {0}.").format(loan["reference"]))
        if loan.get("note"):
            parts.append(loan["note"])
        self.about = QLabel("\n".join(parts))
        self.about.setWordWrap(True)
        root.addWidget(self.about)
        head = QHBoxLayout()
        self.used = QLabel()
        self.used.setWordWrap(True)
        self.used.setStyleSheet("font-weight: 600;")
        head.addWidget(self.used, 1)
        self.use_btn = _button("➕  Add use", primary=True)
        self.use_btn.clicked.connect(lambda _=False: self._add_use())
        head.addWidget(self.use_btn)
        root.addLayout(head)
        self.uses = _table(["Used on", "Used for", "Amount", "Note", ""])
        self.uses.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.uses, 1)
        self._show_uses(loan)
        root.addWidget(QLabel("Paid back"))
        self.table = _table(["Paid on", "Principal", "Interest", "How", "Note", ""])
        paid = loan.get("repayments") or []
        self.table.setRowCount(len(paid))
        for r, p in enumerate(paid):
            values = [day_text(p["paid_on"]), inr(p["principal"]), inr(p["interest"]), _method_words(p["method"]), p.get("note") or ""]
            for c, text in enumerate(values):
                self.table.setItem(r, c, QTableWidgetItem(text))
            if Session.can(ls.WRITE):
                self.table.setCellWidget(r, 5, _row_button("Undo", lambda row=p: self._undo_repayment(row)))
        _fit_buttons(self.table, 5)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)
        bar = QHBoxLayout()
        self.edit_btn = _button("Edit this loan")
        self.edit_btn.setVisible(Session.can(ls.WRITE))
        self.edit_btn.clicked.connect(lambda _=False: self._edit_loan())
        bar.addWidget(self.edit_btn)
        self.undo_loan_btn = _button("Delete this loan")
        self.undo_loan_btn.setVisible(Session.can(ls.WRITE))
        self.undo_loan_btn.setEnabled(not paid)
        self.undo_loan_btn.setToolTip("Undo its payments first" if paid else "For a loan entered by mistake")
        self.undo_loan_btn.clicked.connect(lambda _=False: self._undo_loan())
        close = _button("Close", primary=True)
        close.clicked.connect(self.reject)
        bar.addWidget(self.undo_loan_btn)
        bar.addStretch()
        bar.addWidget(close)
        root.addLayout(bar)

    def _show_uses(self, loan: dict):
        self._loan = loan
        self.used.setText(tr("Where it was used: {0}").format(used_text([loan], loan.get("unused"))))
        self.use_btn.setVisible(Session.can(ls.WRITE) and ls.d(loan.get("unused")) > 0)
        areas = {value: label for label, value in ls.AREAS}
        rows = loan.get("uses") or []
        self.uses.setRowCount(0)
        self.uses.setRowCount(len(rows))
        for r, u in enumerate(rows):
            values = [day_text(u["used_on"]), tr(areas.get(u["area"], u["area"])), inr(u["amount"]), u.get("note") or ""]
            for c, text in enumerate(values):
                self.uses.setItem(r, c, QTableWidgetItem(text))
            if Session.can(ls.WRITE):
                self.uses.setCellWidget(r, 4, _row_button("Undo", lambda row=u: self._undo_use(row)))
        _fit_buttons(self.uses, 4)

    def _use_change(self, work):
        """Add or undo a use and stay open, as one loan is often split several ways."""

        def done(loan):
            self._show_uses(loan)
            self._changed()

        run_async(work, done, lambda e: QMessageBox.warning(self, "Loans", reason(e)))

    def _add_use(self):
        dialog = UseDialog(self, self._loan)
        if dialog.exec():
            body = dialog.data()
            self._use_change(lambda: self._svc.add_use(self._loan["id"], body))

    def _undo_use(self, row: dict):
        question = tr("Why undo {0} used on {1}?").format(inr(row["amount"]), day_text(row["used_on"]))
        why = ask_why(self, "Undo use", question)
        if why:
            self._use_change(lambda: self._svc.undo_use(row["id"], why))

    def _run(self, work):
        def done(_r):
            self._changed()
            self.accept()

        run_async(work, done, lambda e: QMessageBox.warning(self, "Loans", reason(e)))

    def _undo_repayment(self, row: dict):
        why = ask_why(self, "Undo payment", tr("Why undo the payment of {0}?").format(day_text(row["paid_on"])))
        if why:
            self._run(lambda: self._svc.undo_repayment(row["id"], why))

    def _edit_loan(self):
        dialog = LoanDialog(self, self._svc, self._loan)
        if dialog.exec():
            body = dialog.data()
            self._run(lambda: self._svc.update(self._loan["id"], body))

    def _undo_loan(self):
        why = ask_why(self, "Delete loan", tr("Why delete the loan from {0}?").format(self._loan["lender_name"]))
        if why:
            self._run(lambda: self._svc.undo_loan(self._loan["id"], why))


class LoansScreen(QWidget):
    HEADERS = ["From", "Kind", "Taken on", "Rate", "Principal owed", "Interest due", "Total due", "Pay by", ""]

    def __init__(self, svc=None):
        super().__init__()
        self._svc = svc or ls.LoanService()
        self._loans: list[dict] = []
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Loans")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        refresh = _button("🔄  Refresh")
        refresh.clicked.connect(self.refresh_async)
        head.addWidget(refresh)
        self.add_btn = _button("➕  Add loan", primary=True)
        self.add_btn.clicked.connect(lambda _=False: self._add())
        self.add_btn.setVisible(Session.can(ls.WRITE))
        head.addWidget(self.add_btn)
        root.addLayout(head)
        hint = QLabel("Money borrowed and what it costs, as of today. Press Where used on a loan to note where its money went.")
        hint.setWordWrap(True)
        root.addWidget(hint)
        self.totals = QLabel()
        self.totals.setStyleSheet("font-weight: 600;")
        root.addWidget(self.totals)
        self.used_totals = QLabel()
        self.used_totals.setWordWrap(True)
        root.addWidget(self.used_totals)
        self.table = _table(self.HEADERS)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._details(self._loans[r]))
        root.addWidget(self.table, 1)

    def refresh_data(self):
        self._show(self._svc.loans())

    def refresh_async(self, _checked=False):
        load_async(self, self._svc.loans, self._show)

    def _show(self, loans: list):
        self._loans = loans
        self.add_btn.setVisible(Session.can(ls.WRITE))
        self.table.setRowCount(0)
        self.table.setRowCount(len(loans))
        kinds = {value: label for label, value in ls.SOURCES}
        for r, x in enumerate(loans):
            values = [
                x["lender_name"], tr(kinds.get(x["source"], x["source"])), day_text(x["taken_on"]),
                ls.rate_words(x), inr(x["owed"]), interest_text(x["interest_due"]), inr(x["total_due"]), day_text(x.get("due_on")),
            ]
            for c, text in enumerate(values):
                self.table.setItem(r, c, QTableWidgetItem(text))
            self.table.setCellWidget(r, 8, self._actions(x))
        _fit_buttons(self.table, 8)
        unused = sum((ls.d(x.get("unused")) for x in loans), ls.d(0))
        self.used_totals.setText(tr("Money used for: {0}").format(used_text(loans, unused)) if loans else "")
        if not loans:
            self.totals.setText("No loans recorded.")
            return
        owed = sum((ls.d(x["owed"]) for x in loans), ls.d(0))
        total = sum((ls.d(x["total_due"]) for x in loans), ls.d(0))
        month = sum((ls.d(x.get("interest_a_month")) for x in loans), ls.d(0))
        self.totals.setText(tr("Principal owed {0}  ·  with interest {1}  ·  interest a month now {2}").format(inr(owed), inr(total), inr(month)))

    def _actions(self, loan: dict) -> QWidget:
        cell = QWidget()
        row = QHBoxLayout(cell)
        row.setContentsMargins(4, 2, 4, 2)
        row.addWidget(_row_button("Where used", lambda: self._details(loan)))
        if not Session.can(ls.WRITE):
            row.addStretch()
            return cell
        row.addWidget(_row_button("Edit", lambda: self._edit(loan)))
        if ls.d(loan["total_due"]) > 0:
            row.addWidget(_row_button("Pay back", lambda: self._pay(loan)))
        row.addWidget(_row_button("Delete", lambda: self._delete(loan)))
        row.addStretch()
        return cell

    def _edit(self, loan: dict):
        dialog = LoanDialog(self, self._svc, loan)
        if dialog.exec():
            body = dialog.data()
            self._save(lambda: self._svc.update(loan["id"], body))

    def _delete(self, loan: dict):
        """Takes a loan entered by mistake out of the list and the books (kept on record)."""
        if loan.get("repayments"):
            QMessageBox.information(self, "Delete loan", "This loan has payments. Double-click it and undo them first.")
            return
        why = ask_why(self, "Delete loan", tr("Why delete the loan of {0} from {1}?").format(inr(loan["amount"]), loan["lender_name"]))
        if why:
            self._save(lambda: self._svc.undo_loan(loan["id"], why))

    def _save(self, work):
        def done(_r):
            toast(self, "Saved")
            self.refresh_async()

        run_async(work, done, lambda e: (QMessageBox.warning(self, "Loans", reason(e)), self.refresh_async()))

    def _add(self):
        dialog = LoanDialog(self, self._svc)
        if dialog.exec():
            body = dialog.data()
            self._save(lambda: self._svc.borrow(body))

    def _pay(self, loan: dict):
        dialog = RepayDialog(self, self._svc, loan)
        if dialog.exec():
            body = dialog.data()
            self._save(lambda: self._svc.repay(loan["id"], body))

    def _details(self, loan: dict):
        LoanDetailDialog(self, self._svc, loan, self.refresh_async).exec()
