"""
ui/supplier_pay_dialogs.py

What the shop owes its suppliers: the unpaid bills, and the payments made on one bill.
A payment typed wrong is cancelled with a reason, never deleted.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from services.money import inr
from services.session import Session
from ui.expenses_screen import date_edit, iso, money_spin
from ui.icons import IconButton
from ui.theme import Colors, Theme
from ui.till_screen import reason

PAY = "purchases:purchase:confirm"
VOID = "purchases:purchase:cancel"
METHODS = [("Cash", "cash"), ("UPI", "upi"), ("Bank transfer", "bank"), ("Cheque", "cheque"), ("Card", "card")]


def _table(headers) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    t.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    Theme.style_table(t)
    return t


def _fill(table: QTableWidget, rows: list[list[str]]) -> None:
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            table.setItem(r, c, QTableWidgetItem(text))


def _button(text: str, style: str, slot) -> IconButton:
    b = IconButton(text)
    b.setStyleSheet(style)
    b.clicked.connect(lambda _c=False: slot())
    return b


class PaymentsDialog(QDialog):
    """One bill: what is still owed, what was paid, and a new payment."""

    def __init__(self, parent, svc, purchase: dict, title: str = ""):
        super().__init__(parent)
        self._svc, self._purchase = svc, purchase
        self._payments: list[dict] = []
        self.setWindowTitle(f"Payments {title}".strip())
        self.setMinimumWidth(620)
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        self.left = QLabel("")
        root.addWidget(self.left)
        self.table = _table(["Date", "Amount", "How", "Note", "Cancelled"])
        root.addWidget(self.table)
        form = QFormLayout()
        self.amount = money_spin()
        self.method = QComboBox()
        for label, value in METHODS:
            self.method.addItem(label, value)
        self.method.setStyleSheet(Theme.input_style())
        self.paid_on = date_edit()
        self.note = QLineEdit()
        self.note.setPlaceholderText("optional, e.g. cheque number")
        self.note.setStyleSheet(Theme.input_style())
        for label, widget in (("Amount", self.amount), ("Paid by", self.method), ("On", self.paid_on), ("Note", self.note)):
            form.addRow(label, widget)
        root.addLayout(form)
        row = QHBoxLayout()
        self.pay_btn = _button("Record payment", Theme.btn_primary(), self.pay)
        self.void_btn = _button("Cancel a payment…", Theme.btn_secondary(), self.void)
        self.pay_btn.setVisible(Session.can(PAY))
        self.void_btn.setVisible(Session.can(VOID))
        row.addWidget(self.pay_btn)
        row.addWidget(self.void_btn)
        row.addStretch()
        row.addWidget(_button("Close", Theme.btn_secondary(), self.accept))
        root.addLayout(row)
        self.load()

    def owed(self) -> float:
        total = float(self._purchase.get("total_amount") or 0)
        paid = sum(float(p["amount"]) for p in self._payments if not p.get("voided_at"))
        # marked paid when the bill was saved, with nothing entered: settled
        if not self._payments and self._purchase.get("payment_status") == "paid":
            return 0.0
        return max(round(total - paid, 2), 0.0)

    def load(self):
        try:
            self._payments = self._svc.supplier_payments(self._purchase["id"])
        except Exception as exc:
            QMessageBox.warning(self, "Payments", reason(exc))
            return
        words = dict((v, k) for k, v in METHODS)
        _fill(self.table, [[str(p["paid_on"]), inr(p["amount"]), words.get(p["method"], p["method"]), p.get("note") or "", p.get("void_reason") or ""] for p in self._payments])
        left = self.owed()
        self.left.setText(f"Bill total {inr(self._purchase.get('total_amount'))}   ·   Still to pay {inr(left)}")
        self.amount.setValue(left)
        self.pay_btn.setEnabled(left > 0)

    def pay(self):
        amount = self.amount.value()
        if amount <= 0 or amount > self.owed():
            QMessageBox.warning(self, "Payments", f"Enter an amount up to {inr(self.owed())}.")
            return
        data = {"amount": f"{amount:.2f}", "method": self.method.currentData(), "paid_on": iso(self.paid_on), "note": self.note.text().strip() or None}
        try:
            self._svc.pay_supplier(self._purchase["id"], data)
        except Exception as exc:
            QMessageBox.warning(self, "Payments", reason(exc))
            return
        self.note.clear()
        self.load()

    def void(self):
        row = self.table.currentRow()
        if not (0 <= row < len(self._payments)) or self._payments[row].get("voided_at"):
            QMessageBox.information(self, "Payments", "Choose a payment in the list first.")
            return
        why, ok = QInputDialog.getText(self, "Cancel payment", "Why is it cancelled? (kept on record)")
        if not ok or len(why.strip()) < 3:
            return
        try:
            self._svc.void_supplier_payment(self._payments[row]["id"], why.strip())
        except Exception as exc:
            QMessageBox.warning(self, "Payments", reason(exc))
            return
        self.load()


class DuesDialog(QDialog):
    """Every unpaid bill, the supplier owed the most first."""

    def __init__(self, parent, svc):
        super().__init__(parent)
        self._svc = svc
        self._bills: list[dict] = []
        self.setWindowTitle("Money we owe")
        self.setMinimumSize(760, 440)
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        self.total = QLabel("")
        self.total.setStyleSheet(Theme.heading(18))
        root.addWidget(self.total)
        self.table = _table(["Supplier", "Phone", "Bill no.", "Bill date", "Bill", "Paid", "Still to pay"])
        self.table.doubleClicked.connect(lambda _i: self.open_bill())
        root.addWidget(self.table)
        note = QLabel("A star means the bill was marked part paid but the amount was never entered. Enter it here.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(note)
        row = QHBoxLayout()
        row.addWidget(_button("Payments for this bill…", Theme.btn_primary(), self.open_bill))
        row.addStretch()
        row.addWidget(_button("Close", Theme.btn_secondary(), self.accept))
        root.addLayout(row)
        self.load()

    def load(self):
        try:
            dues = self._svc.supplier_dues()
        except Exception as exc:
            self.total.setText(reason(exc))
            return
        self._bills = [{**b, "supplier": d["supplier_name"], "phone": d.get("phone") or ""} for d in dues for b in d["bills"]]
        total = sum(float(d["owed"]) for d in dues)
        self.total.setText(f"We owe {inr(total)} to {len(dues)} supplier(s)" if dues else "Nothing is owed to any supplier.")
        _fill(self.table, [[b["supplier"] + (" *" if b.get("part_paid_unrecorded") else ""), b["phone"], b.get("invoice_number") or "", str(b.get("purchase_date") or ""), inr(b["total"]), inr(b["paid"]), inr(b["balance"])] for b in self._bills])
        for r in range(self.table.rowCount()):
            self.table.item(r, 6).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def open_bill(self):
        row = self.table.currentRow()
        if not 0 <= row < len(self._bills):
            QMessageBox.information(self, "Money we owe", "Choose a bill first.")
            return
        b = self._bills[row]
        purchase = {"id": b["purchase_id"], "total_amount": b["total"], "payment_status": "partial" if float(b["paid"]) else "pending"}
        PaymentsDialog(self, self._svc, purchase, f"to {b['supplier']}").exec()
        self.load()
