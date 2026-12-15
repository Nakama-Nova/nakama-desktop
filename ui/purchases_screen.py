"""
ui/purchases_screen.py

Buying stock: record a purchase from a supplier (materials and/or finished
products), and confirm it when the goods arrive, which adds them to stock.
Owner and manager.
"""

from datetime import datetime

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
from services.money import inr
from services.inventory_service import InventoryService
from services.money_service import MoneyService
from ui.expenses_screen import CATEGORIES, METHODS
from services.places_service import NOT_PLACED, PlacesService
from services.stock_service import StockService
from ui.errors import handle_permissions
from ui.item_form import GST_CHOICES
from ui.stock_dialogs import SUPPLIER_FIELDS, ManageRowsDialog
from ui.supplier_pay_dialogs import DuesDialog, PaymentsDialog
from ui.theme import Colors, Fonts, Theme
from ui.workers import (
    load_async,
    run_async,
)
from ui.forms import run_form, toast
from ui.till_screen import reason
from services.session import Session

STATUS_WORDS = {"pending": "Waiting for goods", "confirmed": "Received", "cancelled": "Cancelled"}
TYPE_CHOICES = [("Bill from the supplier", "tax_invoice"), ("Voucher (no bill)", "purchase_voucher")]
PAY_CHOICES = [("Not paid yet", "pending"), ("Paid", "paid")]
PAY_WORDS = {"paid": "Paid", "partial": "Part paid"}


def _combo(choices) -> QComboBox:
    c = QComboBox()
    for label, value in choices:
        c.addItem(label, value)
    c.setStyleSheet(Theme.input_style())
    return c


class NewPurchaseDialog(QDialog):
    def __init__(self, parent, suppliers: list, materials: list, items: list):
        super().__init__(parent)
        self.setWindowTitle("New purchase")
        self.resize(720, 560)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self._lines: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)

        form = QFormLayout()
        self.supplier = _combo([("(not chosen)", None)] + [(s["name"], s["id"]) for s in suppliers])
        self.invoice = QLineEdit()
        self.invoice.setPlaceholderText("supplier's bill number, if any")
        self.invoice.setStyleSheet(Theme.input_style())
        self.date = QDateEdit(QDate.currentDate())
        self.date.setCalendarPopup(True)
        self.date.setStyleSheet(Theme.input_style())
        self.kind = _combo(TYPE_CHOICES)
        self.paid = _combo(PAY_CHOICES)
        self.notes = QLineEdit()
        self.notes.setStyleSheet(Theme.input_style())
        self.mode = _combo([
            ("Stock: materials and products (adds to stock when received)", "stock"),
            ("General: tools, packing, repairs, anything not kept in stock", "general"),
        ])
        self.heading = QComboBox()  # general purchases are entered as an expense under this heading
        self.heading.setEditable(True)
        self.heading.addItems(CATEGORIES)
        self.heading.setStyleSheet(Theme.input_style())
        self.method = _combo(METHODS)  # how a general purchase was paid
        for label, w in [
            ("This is", self.mode),
            ("Heading", self.heading),
            ("Paid by", self.method),
            ("Supplier", self.supplier),
            ("Bill number", self.invoice),
            ("Date", self.date),
            ("Document", self.kind),
            ("Payment", self.paid),
            ("Note", self.notes),
        ]:
            form.addRow(QLabel(label, styleSheet=Theme.label()), w)
        self.form = form
        root.addLayout(form)

        # one line: what, how much, price
        add_row = QHBoxLayout()
        self.what_text = QLineEdit()  # general purchases: what was bought, in words
        self.what_text.setPlaceholderText("What you bought, for example 12 mm chisel set")
        self.what_text.setStyleSheet(Theme.input_style())
        self.what = QComboBox()
        for m in materials:
            self.what.addItem(f"Material: {m['name']} ({m.get('unit') or ''})", ("raw_material_id", m["id"]))
        for i in items:
            self.what.addItem(f"Product: {i['name']}", ("item_id", i["id"]))
        self.what.setStyleSheet(Theme.input_style())
        self.qty = QDoubleSpinBox()
        self.qty.setRange(0, 1_000_000)
        self.qty.setDecimals(2)
        self.qty.setPrefix("Qty ")
        self.price = QDoubleSpinBox()
        self.price.setRange(0, 10_000_000)
        self.price.setPrefix("₹")
        self.price.setSuffix(" each")
        self.gst = _combo([(f"GST {g}%", g) for g in GST_CHOICES])
        add = IconButton("➕ Add line")
        add.setStyleSheet(Theme.btn_secondary())
        add.clicked.connect(self._add_line)
        for w in (self.what, self.what_text, self.qty, self.price, self.gst, add):
            if isinstance(w, QDoubleSpinBox):
                w.setStyleSheet(Theme.input_style())
            add_row.addWidget(w)
        add_row.setStretch(0, 3)
        add_row.setStretch(1, 3)
        root.addLayout(add_row)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self._mode_changed()

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["What", "Qty", "Price", "GST", ""])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        Theme.style_table(self.table)
        root.addWidget(self.table)

        bottom = QHBoxLayout()
        self.total = QLabel("Total ₹0.00")
        self.total.setStyleSheet(Theme.subheading())
        bottom.addWidget(self.total)
        bottom.addStretch()
        cancel = IconButton("Cancel")
        cancel.setStyleSheet(Theme.btn_secondary())
        cancel.clicked.connect(self.reject)
        save = IconButton("💾 Save purchase")
        save.setStyleSheet(Theme.btn_primary())
        save.clicked.connect(self._check)
        bottom.addWidget(cancel)
        bottom.addWidget(save)
        root.addLayout(bottom)

    def _general(self) -> bool:
        return self.mode.currentData() == "general"

    def _mode_changed(self, _i=0):
        """A stock purchase picks materials and products; a general one is typed in words and is
        recorded as an expense (the server's purchase lines must name a material or a product)."""
        general = self._general()
        self.what.setVisible(not general)
        self.what_text.setVisible(general)
        for w in (self.heading, self.method):
            self.form.setRowVisible(w, general)
        for w in (self.kind, self.paid):
            self.form.setRowVisible(w, not general)
        if self._lines:  # lines of the other kind do not carry over
            self._lines.clear()
            self._redraw()

    def _add_line(self):
        if self._general():
            label = self.what_text.text().strip()
            if not label or self.qty.value() <= 0:
                QMessageBox.warning(self, "Line", "Say what you bought and a quantity above zero.")
                return
            self._lines.append(
                {"label": label, "quantity": self.qty.value(), "unit_price": self.price.value(), "gst_percent": self.gst.currentData()}
            )
            self.what_text.clear()
            self.qty.setValue(0)
            self._redraw()
            return
        if self.what.count() == 0 or self.qty.value() <= 0:
            QMessageBox.warning(self, "Line", "Choose what you bought and a quantity above zero.")
            return
        key, ident = self.what.currentData()
        self._lines.append(
            {
                "label": self.what.currentText(),
                key: ident,
                "quantity": self.qty.value(),
                "unit_price": self.price.value(),
                "gst_percent": self.gst.currentData(),
            }
        )
        self.qty.setValue(0)
        self._redraw()

    def _redraw(self):
        self.table.setRowCount(len(self._lines))
        total = 0.0
        for r, line in enumerate(self._lines):
            base = line["quantity"] * line["unit_price"]
            total += base * (1 + line["gst_percent"] / 100)
            for c, text in enumerate(
                [line["label"], f"{line['quantity']:g}", f"{inr(line['unit_price'])}", f"{line['gst_percent']}%"]
            ):
                self.table.setItem(r, c, QTableWidgetItem(text))
            rm = IconButton("✖")
            rm.setStyleSheet(Theme.btn_table_action())
            rm.clicked.connect(lambda _=False, i=r: self._remove(i))
            self.table.setCellWidget(r, 4, rm)
        self.total.setText(f"Total {inr(total)}")

    def _remove(self, index: int):
        if 0 <= index < len(self._lines):
            del self._lines[index]
            self._redraw()

    def _check(self):
        if not self._lines:
            QMessageBox.warning(self, "Purchase", "Add at least one line.")
            return
        self.accept()

    def get_data(self) -> dict:
        d = self.date.date()
        when = datetime(d.year(), d.month(), d.day(), 12, 0)
        if self._general():
            total = sum(l["quantity"] * l["unit_price"] * (1 + l["gst_percent"] / 100) for l in self._lines)
            what = "; ".join(f"{l['quantity']:g} x {l['label']} at {inr(l['unit_price'])}" + (f" +{l['gst_percent']}% GST" if l["gst_percent"] else "") for l in self._lines)
            bill = self.invoice.text().strip()
            note = " | ".join(x for x in (what, f"Bill {bill}" if bill else "", self.notes.text().strip()) if x)
            supplier = self.supplier.currentText() if self.supplier.currentData() else ""
            return {
                "general": True,
                "expense": {
                    "spent_on": when.date().isoformat(),
                    "category": self.heading.currentText().strip() or CATEGORIES[0],
                    "amount": round(total, 2),
                    "payee": supplier or None,
                    "method": self.method.currentData(),
                    "notes": note[:500] or None,
                },
            }
        return {
            "supplier_id": self.supplier.currentData(),
            "invoice_number": self.invoice.text().strip() or None,
            "purchase_date": when.isoformat(),
            "purchase_type": self.kind.currentData(),
            "payment_status": self.paid.currentData(),
            "notes": self.notes.text().strip() or None,
            "items": [
                {k: v for k, v in line.items() if k != "label"} for line in self._lines
            ],
        }


class PurchasesScreen(QWidget):
    def __init__(self):
        super().__init__()
        self._svc = StockService()
        self._inventory = InventoryService()
        self._rows: list[dict] = []
        self._suppliers: dict[str, str] = {}
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)
        head = QHBoxLayout()
        title = QLabel("Purchases")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        for text, style, slot in [
            ("🏭  Suppliers", Theme.btn_secondary(), self._suppliers_dialog),
            ("Money we owe", Theme.btn_secondary(), self._dues),
            ("🔄  Refresh", Theme.btn_secondary(), self.refresh_data),
            ("➕  New purchase", Theme.btn_primary(), self._new),
        ]:
            b = IconButton(text)
            b.setStyleSheet(style)
            b.clicked.connect(slot)
            head.addWidget(b)
            if slot == self._new:
                b.setVisible(Session.can("purchases:purchase:create"))
        layout.addLayout(head)

        hint = QLabel(
            "Save a purchase when you order or get the bill. Press Confirm when the goods"
            " arrive: that adds them to stock."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        layout.addWidget(hint)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Date", "Bill no.", "Supplier", "Total (₹)", "Status", "Payment", ""]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(6, 250)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        Theme.style_table(self.table)
        layout.addWidget(self.table)

    def _fetch(self):
        return {s["id"]: s["name"] for s in self._svc.rows("suppliers")}, self._svc.purchases()

    @handle_permissions
    def refresh_data(self, _checked=False):
        self._show(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)

    def _show(self, data):
        self._suppliers, self._rows = data
        self.table.setRowCount(len(self._rows))
        for r, p in enumerate(self._rows):
            status = STATUS_WORDS.get(p.get("status"), p.get("status") or "")
            values = [
                str(p.get("purchase_date") or "")[:10],
                p.get("invoice_number") or "",
                self._suppliers.get(p.get("supplier_id"), ""),
                f"{float(p.get('total_amount') or 0):,.2f}",
                status,
                PAY_WORDS.get(p.get("payment_status"), "Not paid yet"),
            ]
            for c, text in enumerate(values):
                cell = QTableWidgetItem(text)
                if c == 3:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, cell)
            self.table.setCellWidget(r, 6, self._actions(p))
            self.table.setRowHeight(r, 52)

    def _actions(self, p: dict) -> QWidget:
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(4, 4, 4, 4)
        h.setSpacing(6)
        view = IconButton("👁 View")
        view.setStyleSheet(Theme.btn_table_action())
        view.setFixedHeight(30)
        view.clicked.connect(lambda _=False, pp=p: self._view(pp))
        h.addWidget(view)
        pending = p.get("status") == "pending"
        if p.get("status") == "confirmed":
            pay = IconButton("Payments")
            pay.setStyleSheet(Theme.btn_table_action())
            pay.setFixedHeight(30)
            pay.clicked.connect(lambda _=False, pp=p: self._payments(pp))
            h.addWidget(pay)
        for text, action, slot in (("✅ Confirm", "purchases:purchase:confirm", self._confirm),
                                   ("✖ Cancel", "purchases:purchase:cancel", self._cancel)):
            if pending and Session.can(action):
                b = IconButton(text)
                b.setStyleSheet(Theme.btn_table_action())
                b.setFixedHeight(30)
                b.clicked.connect(lambda _=False, pp=p, s=slot: s(pp))
                h.addWidget(b)
        return box

    @handle_permissions
    def _payments(self, p: dict):
        PaymentsDialog(self, self._svc, p, self._suppliers.get(p.get("supplier_id"), "")).exec()
        self.refresh_data()

    @handle_permissions
    def _dues(self, _checked=False):
        DuesDialog(self, self._svc).exec()
        self.refresh_data()

    @handle_permissions
    def _cancel(self, p: dict):
        why, ok = QInputDialog.getText(self, "Cancel purchase", "Why is it cancelled? (kept on record)")
        if not ok:
            return
        if len(why.strip()) < 3:
            QMessageBox.warning(self, "Cancel purchase", "Say why, in a few words.")
            return
        run_async(
            lambda: self._svc.cancel_purchase(p["id"], why.strip()),
            lambda _r: (toast(self, "Purchase cancelled"), self.refresh_data()),
            lambda exc: QMessageBox.warning(self, "Cancel purchase", reason(exc)),
        )

    @handle_permissions
    def _new(self, _checked=False):
        dialog = NewPurchaseDialog(
            self,
            self._svc.rows("suppliers"),
            self._svc.materials(),
            self._inventory.get_items() or [],
        )
        made = run_form(dialog, self._save_purchase, failed="Could not save the purchase")
        if made:
            toast(self, "General purchase saved as an expense" if made == "general" else "Purchase saved")
            self.refresh_data()

    def _save_purchase(self, data: dict):
        """A stock purchase goes to the server's purchases; a general one has no material or product
        for a line to name, so it is entered as an expense."""
        if data.get("general"):
            return "general" if MoneyService().add_expense(data["expense"]) is not None else None
        return "stock" if self._svc.create_purchase(data) is not None else None

    @handle_permissions
    def _view(self, p: dict):
        full = self._svc.purchase(p["id"])
        lines = "\n".join(
            f"• {float(i['quantity']):g} × {inr(float(i['unit_price']))}"
            f"  (GST {float(i.get('gst_percent') or 0):g}%)  = {inr(float(i['line_total']))}"
            for i in full.get("items", [])
        )
        QMessageBox.information(
            self,
            f"Purchase {full.get('invoice_number') or ''}".strip(),
            f"{lines}\n\nTotal {inr(float(full.get('total_amount') or 0))}"
            f"\nTax {inr(float(full.get('tax_total') or 0))}",
        )

    @handle_permissions
    def _confirm(self, p: dict):
        ask = QMessageBox.question(
            self,
            "Goods received?",
            "Confirming adds these goods to stock. This cannot be undone. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ask != QMessageBox.StandardButton.Yes:
            return
        places = [pl for pl in PlacesService().places() if pl.get("is_active", True)]
        location_id = None
        if places:  # say where the goods went, so the stock counts at that place
            names = [NOT_PLACED] + [pl["name"] for pl in places]
            choice, ok = QInputDialog.getItem(self, "Where did they arrive?", "Received at:", names, 0, False)
            if not ok:
                return
            if choice != NOT_PLACED:
                location_id = str(places[names.index(choice) - 1]["id"])
        self._svc.confirm_purchase(p["id"], location_id)
        self.refresh_data()

    @handle_permissions
    def _suppliers_dialog(self, _checked=False):
        ManageRowsDialog(self, self._svc, "suppliers", "Suppliers", SUPPLIER_FIELDS).exec()
        self.refresh_data()
