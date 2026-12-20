"""
ui/challan_dialogs.py

Delivery challans: the paper that goes with goods when no bill does (a delivery, work sent
to a carver or polisher, stock moved, goods on approval). It moves no stock and no money.
A wrong one is cancelled with a reason, never deleted.
"""

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from services.customer_service import CustomerService
from services.session import Session
from ui.expenses_screen import date_edit, iso
from ui.supplier_pay_dialogs import _button, _fill, _table
from ui.theme import Theme
from ui.till_screen import reason

ISSUE = "sales:sale:create"
CANCEL = "sales:sale:edit"
REASONS = [
    ("Delivery to the buyer", "delivery"),
    ("Sent out for work (carving, polish)", "job_work"),
    ("Moved between our own places", "transfer"),
    ("Sent on approval", "approval"),
    ("Other", "other"),
]
COLS = ["Goods", "Quantity", "Unit", "Value ₹ (optional)"]


def _number(text: str) -> str:
    return text.replace(",", "").replace("₹", "").strip()


def still_out(challan: dict) -> str:
    """What has not come back, for work sent out or goods on approval; blank for the rest."""
    if challan.get("cancelled_at") or challan.get("reason") not in ("job_work", "approval"):
        return ""
    open_lines = [x for x in challan.get("lines", []) if float(x.get("returned") or 0) < float(x["quantity"])]
    if not open_lines:
        return "All back"
    return f"{len(open_lines)} of {len(challan['lines'])} lines"


def bill_lines(items: list[dict]) -> list[list[str]]:
    """A bill's lines as challan rows. Timber is counted in its own unit (cft, rft...)."""
    rows = []
    for x in items:
        timber = x.get("timber_qty")
        qty = f"{float(timber):g}" if timber else str(x.get("quantity") or 1)
        unit = x.get("timber_unit") if timber else "pcs"
        rows.append([x.get("item_name") or "Item", qty, unit or "pcs", str(x.get("total_price") or "")])
    return rows


class ChallanDialog(QDialog):
    """A new challan, typed or filled from a bill."""

    def __init__(self, parent, svc, bills: list[dict] | None = None):
        super().__init__(parent)
        self._svc, self._bills = svc, bills or []
        self._sale_id = None
        self.saved: dict | None = None
        self.setWindowTitle("New delivery challan")
        self.setMinimumSize(860, 560)
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        self.bill_no = QLineEdit()
        self.bill_no.setPlaceholderText("Bill number (optional): copies the buyer and goods")
        self.bill_no.setStyleSheet(Theme.input_style())
        top.addWidget(self.bill_no, 1)
        top.addWidget(_button("Fill from bill", Theme.btn_secondary(), self.fill_from_bill))
        root.addLayout(top)

        self.why = QComboBox()
        for label, value in REASONS:
            self.why.addItem(label, value)
        self.why.setStyleSheet(Theme.input_style())
        self.on = date_edit()
        self.fields: dict[str, QLineEdit] = {}
        for key in ("party_name", "party_phone", "party_address", "party_gstin", "vehicle_no", "driver_name", "notes"):
            self.fields[key] = QLineEdit()
            self.fields[key].setStyleSheet(Theme.input_style())
        f = self.fields
        halves = QHBoxLayout()  # two columns, so the goods keep room on a laptop screen
        for rows in (
            (("Reason", self.why), ("Going to", f["party_name"]), ("Phone", f["party_phone"]), ("Address", f["party_address"])),
            (("Date", self.on), ("GSTIN (if any)", f["party_gstin"]), ("Vehicle number", f["vehicle_no"]), ("Driver", f["driver_name"])),
        ):
            form = QFormLayout()
            for label, widget in rows:
                form.addRow(label, widget)
            halves.addLayout(form, 1)
        root.addLayout(halves)
        notes = QFormLayout()
        notes.addRow("Notes", f["notes"])
        root.addLayout(notes)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 320)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(220)
        Theme.style_table(self.table)
        root.addWidget(self.table, 1)
        lines = QHBoxLayout()
        lines.addWidget(_button("Add line", Theme.btn_secondary(), self.add_line))
        lines.addWidget(_button("Remove line", Theme.btn_secondary(), lambda: self.table.removeRow(self.table.currentRow())))
        lines.addStretch()
        root.addLayout(lines)
        self.add_line()

        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(_button("Cancel", Theme.btn_secondary(), self.reject))
        row.addWidget(_button("Save and print", Theme.btn_primary(), self.save))
        root.addLayout(row)

    def add_line(self, values: list[str] | None = None):
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, text in enumerate(values or ["", "1", "pcs", ""]):
            self.table.setItem(r, c, QTableWidgetItem(text))

    def lines(self) -> list[dict]:
        """The filled rows. Raises ValueError, in plain words, on a row that cannot be sent."""
        out = []
        for r in range(self.table.rowCount()):
            cells = [(self.table.item(r, c).text() if self.table.item(r, c) else "").strip() for c in range(len(COLS))]
            goods, qty, unit, value = cells
            if not goods:
                continue
            try:
                qty_ok = float(_number(qty)) > 0
                value_ok = not value or float(_number(value)) >= 0
            except ValueError:
                qty_ok = value_ok = False
            if not (qty_ok and value_ok):
                raise ValueError(f"Check the quantity and value for {goods}.")
            line = {"description": goods, "quantity": _number(qty), "unit": unit or "pcs"}
            if value:
                line["value"] = f"{float(_number(value)):.2f}"
            out.append(line)
        return out

    def fill_from_bill(self):
        wanted = self.bill_no.text().strip().lower()
        sale = next((s for s in self._bills if wanted and str(s.get("invoice_number") or "").lower().endswith(wanted)), None)
        if not sale:
            QMessageBox.information(self, "Delivery challan", "No bill with that number in Bill History.")
            return
        try:
            items = self._svc.get_sale_items(str(sale["id"]))
        except Exception as exc:
            QMessageBox.warning(self, "Delivery challan", reason(exc))
            return
        self._sale_id = str(sale["id"])
        self.bill_no.setText(str(sale.get("invoice_number") or ""))
        self.table.setRowCount(0)
        for row in bill_lines(items):
            self.add_line(row)
        buyer = self._buyer(sale.get("customer_id"))
        for key, field in (("party_name", "name"), ("party_phone", "phone"), ("party_address", "address"), ("party_gstin", "gstin")):
            self.fields[key].setText(str(buyer.get(field) or ""))

    @staticmethod
    def _buyer(customer_id) -> dict:
        if not customer_id:
            return {}
        try:
            buyers = CustomerService().get_all_or_saved()
        except Exception:  # offline or not allowed: the name is typed by hand
            return {}
        return next((c for c in buyers if str(c.get("id")) == str(customer_id)), {})

    def save(self):
        try:
            lines = self.lines()
        except ValueError as exc:
            QMessageBox.warning(self, "Delivery challan", str(exc))
            return
        data = {k: f.text().strip() or None for k, f in self.fields.items()}
        if not data["party_name"] or not lines:
            QMessageBox.warning(self, "Delivery challan", "Say who it is going to and add at least one line of goods.")
            return
        data.update(reason=self.why.currentData(), issued_on=iso(self.on), lines=lines, sale_id=self._sale_id)
        try:
            self.saved = self._svc.issue_challan(data)
        except Exception as exc:
            QMessageBox.warning(self, "Delivery challan", reason(exc))
            return
        self.accept()


class ChallansDialog(QDialog):
    """Every challan, newest first: make one, print it again, or cancel a wrong one."""

    def __init__(self, parent, svc, bills: list[dict] | None = None):
        super().__init__(parent)
        self._svc, self._bills = svc, bills or []
        self._rows: list[dict] = []
        self.setWindowTitle("Delivery challans")
        self.setMinimumSize(760, 460)
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name or challan number, then press Enter")
        self.search.setStyleSheet(Theme.input_style())
        self.search.returnPressed.connect(self.load)
        root.addWidget(self.search)
        self.table = _table(["Number", "Date", "Going to", "Reason", "Vehicle", "Still out", "Cancelled"])
        self.table.doubleClicked.connect(lambda _i: self.print_it())
        root.addWidget(self.table)
        row = QHBoxLayout()
        new = _button("New challan…", Theme.btn_primary(), self.new)
        cancel = _button("Cancel challan…", Theme.btn_secondary(), self.cancel)
        came_back = _button("Goods came back…", Theme.btn_secondary(), self.came_back)
        came_back.setVisible(Session.can(ISSUE))
        new.setVisible(Session.can(ISSUE))
        cancel.setVisible(Session.can(CANCEL))
        row.addWidget(new)
        row.addWidget(came_back)
        row.addWidget(_button("Print", Theme.btn_secondary(), self.print_it))
        row.addWidget(cancel)
        row.addStretch()
        row.addWidget(_button("Close", Theme.btn_secondary(), self.accept))
        root.addLayout(row)
        self.load()

    def load(self):
        try:
            self._rows = self._svc.challans(self.search.text().strip())
        except Exception as exc:
            QMessageBox.warning(self, "Delivery challans", reason(exc))
            return
        words = dict((v, k) for k, v in REASONS)
        _fill(self.table, [[c["number"], str(c["issued_on"]), c["party_name"], words.get(c["reason"], c["reason"]), c.get("vehicle_no") or "", still_out(c), c.get("cancel_reason") or ""] for c in self._rows])

    def _current(self) -> dict | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        QMessageBox.information(self, "Delivery challans", "Choose a challan in the list first.")
        return None

    def new(self):
        d = ChallanDialog(self, self._svc, self._bills)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        self.search.clear()
        self.load()
        self._open(d.saved)

    def print_it(self):
        x = self._current()
        if x:
            self._open(x)

    def _open(self, challan: dict):
        try:
            self._svc.open_pdf(self._svc.fetch_and_save_challan(challan))
        except Exception as exc:
            QMessageBox.warning(self, "Delivery challan", reason(exc))

    def came_back(self):
        x = self._current()
        if not x:
            return
        if x.get("cancelled_at"):
            QMessageBox.information(self, "Delivery challans", "This challan was cancelled.")
            return
        names = [f"{i + 1}. {ln['description']}: {ln['quantity']} {ln['unit']} out, {ln.get('returned') or 0} back" for i, ln in enumerate(x["lines"])]
        pick, ok = QInputDialog.getItem(self, "Goods came back", "Which goods?", names, 0, False)
        if not ok:
            return
        index = names.index(pick)
        qty, ok = QInputDialog.getDouble(self, "Goods came back", "How many came back?", 1, 0.001, 1000000, 3)
        if not ok:
            return
        note, ok = QInputDialog.getText(self, "Goods came back", "Note (optional, e.g. polished, two damaged)")
        if not ok:
            return
        try:
            self._svc.return_challan_goods(x["id"], index, f"{qty:.3f}", note.strip() or None)
        except Exception as exc:
            QMessageBox.warning(self, "Delivery challans", reason(exc))
            return
        self.load()

    def cancel(self):
        x = self._current()
        if not x:
            return
        why, ok = QInputDialog.getText(self, "Cancel challan", "Why is it cancelled? (kept on record)")
        if not ok or len(why.strip()) < 3:
            return
        try:
            self._svc.cancel_challan(x["id"], why.strip())
        except Exception as exc:
            QMessageBox.warning(self, "Delivery challans", reason(exc))
            return
        self.load()
