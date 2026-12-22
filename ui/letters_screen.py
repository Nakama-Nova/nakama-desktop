"""
ui/letters_screen.py

Official letters on the shop letterhead: quotation, order confirmation with advance
receipt, purchase receipt for a piece bought from another artisan, and the completion
certificate of a temple restoration. Each gets its number once (QTN-2026-27-0001) and
opens as a PDF; a wrong one is voided, never deleted. The owner edits the letterhead.
"""

import shutil
from pathlib import Path

from PyQt6.QtCore import QDate, Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.icons import IconButton
from services import app_settings
from services.customer_service import CustomerService
from services.inventory_service import InventoryService
from services.letters_service import (
    KIND_SHORT,
    KIND_WORDS,
    KINDS,
    LETTERHEAD_FIELDS,
    LettersService,
    may_issue,
)
from services.money_service import MoneyService, rupees
from services.staff_service import StaffService
from services.orders_service import OrdersService, amount_of
from services.restoration_service import RestorationService
from services.session import Session
from services.stock_service import StockService
from ui.errors import handle_permissions
from ui.forms import run_form, toast
from services import gst
from ui.expenses_screen import METHODS, date_edit, dialog_buttons, iso, money_spin
from ui.item_scan import open_file
from ui.theme import Colors, Fonts, Theme
from ui.workers import load_async


def _table(headers, stretch=None) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    h = t.horizontalHeader()
    h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    if stretch is not None:
        h.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    Theme.style_table(t)
    return t


def _line(text="", placeholder="") -> QLineEdit:
    e = QLineEdit(text or "")
    e.setPlaceholderText(placeholder)
    e.setStyleSheet(Theme.input_style())
    return e


def _text(placeholder="", height=70) -> QPlainTextEdit:
    e = QPlainTextEdit()
    e.setPlaceholderText(placeholder)
    e.setFixedHeight(height)
    e.setStyleSheet(Theme.input_style())
    return e


def _combo() -> QComboBox:
    c = QComboBox()
    c.setStyleSheet(Theme.input_style())
    return c


def _form_dialog(dialog: QDialog, title: str, width: int = 520) -> QFormLayout:
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(width)
    dialog.setStyleSheet(f"background-color: {Colors.BG};")
    form = QFormLayout(dialog)
    form.setContentsMargins(24, 20, 24, 20)
    form.setSpacing(10)
    return form


def _rows(form: QFormLayout, rows) -> None:
    for label, widget in rows:
        form.addRow(QLabel(label, styleSheet=Theme.label()), widget)


def _none(value: str) -> str | None:
    return value.strip() or None


# ------------------------------------------------------------------ dialogs
class QuotationDialog(QDialog):
    """Who the quotation is for, the lines with their prices, and how long it holds."""

    def __init__(self, parent, customers: list[dict]):
        super().__init__(parent)
        self._customers = {c["id"]: c for c in customers}
        form = _form_dialog(self, "New quotation", 640)
        self.customer = _combo()
        self.customer.addItem("Someone not in the customer list", None)
        for c in customers:
            self.customer.addItem(f"{c['name']}  {c.get('phone') or ''}".strip(), c["id"])
        self.customer.currentIndexChanged.connect(self._picked)
        self.name = _line(placeholder="name on the quotation")
        self.phone = _line()
        self.address = _line()
        self.subject = _line(placeholder="optional, e.g. Quotation for temple door")
        self.lines = _table(["What", "Qty", "Price each (with GST)"], 0)
        self.lines.setMaximumHeight(170)
        add = IconButton("➕  Add a line")
        add.setStyleSheet(Theme.btn_secondary())
        add.clicked.connect(lambda _c=False: self._add_line())
        drop = IconButton("Remove last")
        drop.setStyleSheet(Theme.btn_secondary())
        drop.clicked.connect(self._remove_last)
        buttons = QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(drop)
        buttons.addStretch()
        self.days = QSpinBox()
        self.days.setRange(1, 365)
        self.days.setValue(app_settings.get("quotation_valid_days"))
        self.days.setSuffix(" days")
        self.days.setStyleSheet(Theme.input_style())
        self.notes = _text("wood, finish, delivery, anything the customer should know")
        _rows(form, [("Customer", self.customer), ("Name *", self.name), ("Phone", self.phone), ("Address", self.address), ("Subject", self.subject)])
        form.addRow(QLabel("Lines", styleSheet=Theme.subheading()))
        form.addRow(self.lines)
        form.addRow(buttons)
        _rows(form, [("Valid for", self.days), ("Notes", self.notes)])
        form.addRow(dialog_buttons(self, "Issue quotation"))
        self._add_line()

    def _picked(self, _i=0):
        c = self._customers.get(self.customer.currentData())
        if c:
            self.name.setText(c["name"])
            self.phone.setText(c.get("phone") or "")
            self.address.setText(c.get("address") or "")

    def _add_line(self):
        r = self.lines.rowCount()
        self.lines.insertRow(r)
        qty = QSpinBox()
        qty.setRange(1, 10000)
        qty.setStyleSheet(Theme.input_style())
        for col, widget in enumerate((_line(placeholder="e.g. Teak door with Ganesha, 7 ft"), qty, money_spin())):
            self.lines.setCellWidget(r, col, widget)
        self.lines.setRowHeight(r, 44)

    def _remove_last(self):
        if self.lines.rowCount() > 1:
            self.lines.removeRow(self.lines.rowCount() - 1)

    def _lines(self) -> list[dict]:
        out = []
        for r in range(self.lines.rowCount()):
            text = self.lines.cellWidget(r, 0).text().strip()
            if text:
                out.append({"description": text, "quantity": self.lines.cellWidget(r, 1).value(), "unit_price": round(self.lines.cellWidget(r, 2).value(), 2)})
        return out

    def _check(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Check the form", "Say who the quotation is for.")
        elif not self._lines():
            QMessageBox.warning(self, "Check the form", "Add at least one line with a description.")
        else:
            self.accept()

    def get_data(self) -> dict:
        return {
            "customer_id": self.customer.currentData(),
            "party_name": self.name.text().strip(),
            "party_phone": _none(self.phone.text()),
            "party_address": _none(self.address.text()),
            "subject": _none(self.subject.text()),
            "lines": self._lines(),
            "valid_days": self.days.value(),
            "notes": _none(self.notes.toPlainText()),
        }


class OrderConfirmationDialog(QDialog):
    """Pick the order; the letter carries its pieces, the advance received and the balance."""

    def __init__(self, parent, orders: list[dict]):
        super().__init__(parent)
        form = _form_dialog(self, "Order confirmation and advance receipt", 560)
        self.order = _combo()
        for o in orders:
            who = o.get("customer_name") or "no customer"
            self.order.addItem(f"{o['order_number']}  ·  {who}  ·  {rupees(amount_of(o))}, advance {rupees(o.get('advance_paid'))}", o["id"])
        self._orders = {o["id"]: o for o in orders}
        self.notes = _text("optional, printed on the letter")
        note = QLabel("The letter shows the order's pieces, every payment received so far, and the balance due. It cannot change after it is issued; issue a new one after the next payment.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        form.addRow(note)
        _rows(form, [("Order *", self.order), ("Notes", self.notes)])
        form.addRow(dialog_buttons(self, "Issue letter"))

    def _check(self):
        o = self._orders.get(self.order.currentData())
        if not o:
            QMessageBox.warning(self, "Check the form", "There is no order to write about.")
        elif not o.get("customer_name"):
            QMessageBox.warning(self, "Check the form", "This order has no customer. Add the customer to the order first.")
        else:
            self.accept()

    def get_data(self) -> dict:
        return {"order_id": self.order.currentData(), "notes": _none(self.notes.toPlainText())}


class PurchaseReceiptDialog(QDialog):
    """A piece bought from another artisan: who sold it, what it is, what was paid."""

    def __init__(self, parent, suppliers: list[dict], items: list[dict]):
        super().__init__(parent)
        self._suppliers = {s["id"]: s for s in suppliers}
        form = _form_dialog(self, "Purchase receipt", 560)
        self.supplier = _combo()
        self.supplier.addItem("Someone not in the supplier list", None)
        for s in suppliers:
            self.supplier.addItem(f"{s['name']}  {s.get('phone') or ''}".strip(), s["id"])
        self.supplier.currentIndexChanged.connect(self._picked)
        self.name = _line(placeholder="name of the artisan who sold it")
        self.phone = _line()
        self.address = _line()
        self.item = _combo()
        self.item.addItem("Not linked to a product in Stock", None)
        for i in sorted(items, key=lambda i: (i.get("item_type") != "sculpture", i.get("sku") or "")):
            self.item.addItem(f"{i.get('sku', '')}  {i['name']}", i["id"])
        self.description = _line(placeholder="e.g. Carved Ganesha, 2 ft, unfinished")
        self.qty = QSpinBox()
        self.qty.setRange(1, 10000)
        self.qty.setStyleSheet(Theme.input_style())
        self.amount = money_spin()
        self.paid_on = date_edit()
        self.method = _combo()
        for label, value in METHODS:
            self.method.addItem(label, value)
        self.reference = _line(placeholder="UPI id, cheque number (optional)")
        self.notes = _text("optional, printed on the receipt", 54)
        _rows(
            form,
            [
                ("Bought from", self.supplier), ("Name *", self.name), ("Phone", self.phone), ("Address", self.address),
                ("Piece in Stock", self.item), ("What *", self.description), ("Quantity", self.qty), ("Amount paid *", self.amount),
                ("Paid on", self.paid_on), ("Paid by", self.method), ("Reference", self.reference), ("Notes", self.notes),
            ],
        )  # fmt: skip
        form.addRow(dialog_buttons(self, "Issue receipt"))

    def _picked(self, _i=0):
        s = self._suppliers.get(self.supplier.currentData())
        if s:
            self.name.setText(s["name"])
            self.phone.setText(s.get("phone") or "")
            self.address.setText(s.get("address") or "")

    def _check(self):
        if not self.name.text().strip() or not self.description.text().strip():
            QMessageBox.warning(self, "Check the form", "Fill in who sold it and what it is.")
        elif self.amount.value() <= 0:
            QMessageBox.warning(self, "Check the form", "Enter the amount paid.")
        else:
            self.accept()

    def get_data(self) -> dict:
        return {
            "supplier_id": self.supplier.currentData(),
            "seller_name": self.name.text().strip(),
            "seller_phone": _none(self.phone.text()),
            "seller_address": _none(self.address.text()),
            "item_id": self.item.currentData(),
            "description": self.description.text().strip(),
            "quantity": self.qty.value(),
            "amount": round(self.amount.value(), 2),
            "paid_on": iso(self.paid_on),
            "method": self.method.currentData(),
            "reference": _none(self.reference.text()),
            "notes": _none(self.notes.toPlainText()),
        }


class PurchaseOrderDialog(QDialog):
    """An order to a supplier: who, what goods in what quantity and unit at what rate, and when."""

    def __init__(self, parent, suppliers: list[dict]):
        super().__init__(parent)
        self._suppliers = {s["id"]: s for s in suppliers}
        form = _form_dialog(self, "New purchase order", 680)
        self.supplier = _combo()
        self.supplier.addItem("A supplier not in the list", None)
        for s in suppliers:
            self.supplier.addItem(f"{s['name']}  {s.get('phone') or ''}".strip(), s["id"])
        self.supplier.currentIndexChanged.connect(self._picked)
        self.name = _line(placeholder="name of the supplier")
        self.phone = _line()
        self.address = _line()
        self.gstin = _line(placeholder="optional")
        self.lines = _table(["Goods", "Qty", "Unit", "Rate"], 0)
        self.lines.setMaximumHeight(190)
        add = IconButton("➕  Add a line")
        add.setStyleSheet(Theme.btn_secondary())
        add.clicked.connect(lambda _c=False: self._add_line())
        drop = IconButton("Remove last")
        drop.setStyleSheet(Theme.btn_secondary())
        drop.clicked.connect(self._remove_last)
        buttons = QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(drop)
        buttons.addStretch()
        self.deliver_by = date_edit()
        self.deliver_by.setDate(QDate.currentDate().addDays(7))
        self.deliver_to = _line(placeholder="optional, e.g. our Puttur godown")
        self.terms = _line(placeholder="optional, e.g. 50% advance, balance on delivery")
        self.notes = _text("grade, size, anything the supplier should know", 54)
        _rows(form, [("Supplier", self.supplier), ("Name *", self.name), ("Phone", self.phone), ("Address", self.address), ("GSTIN", self.gstin)])
        form.addRow(QLabel("Goods", styleSheet=Theme.subheading()))
        form.addRow(self.lines)
        form.addRow(buttons)
        _rows(form, [("Deliver by", self.deliver_by), ("Deliver to", self.deliver_to), ("Payment", self.terms), ("Notes", self.notes)])
        form.addRow(dialog_buttons(self, "Issue order"))
        self._add_line()

    def _picked(self, _i=0):
        s = self._suppliers.get(self.supplier.currentData())
        if s:
            self.name.setText(s["name"])
            self.phone.setText(s.get("phone") or "")
            self.address.setText(s.get("address") or "")
            self.gstin.setText(s.get("gstin") or "")

    def _add_line(self):
        r = self.lines.rowCount()
        self.lines.insertRow(r)
        qty = QDoubleSpinBox()
        qty.setRange(0, 1000000)
        qty.setDecimals(3)
        qty.setStyleSheet(Theme.input_style())
        unit = _line("nos")
        for col, widget in enumerate((_line(placeholder="e.g. Teak plank 2 in"), qty, unit, money_spin())):
            self.lines.setCellWidget(r, col, widget)
        self.lines.setRowHeight(r, 44)

    def _remove_last(self):
        if self.lines.rowCount() > 1:
            self.lines.removeRow(self.lines.rowCount() - 1)

    def _lines(self) -> list[dict]:
        out = []
        for r in range(self.lines.rowCount()):
            text = self.lines.cellWidget(r, 0).text().strip()
            qty = self.lines.cellWidget(r, 1).value()
            if text and qty > 0:
                out.append({"description": text, "quantity": f"{qty:.3f}", "unit": self.lines.cellWidget(r, 2).text().strip() or "nos", "rate": round(self.lines.cellWidget(r, 3).value(), 2)})
        return out

    def _check(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Check the form", "Say which supplier the order is for.")
        elif not self._lines():
            QMessageBox.warning(self, "Check the form", "Add at least one line with goods and a quantity.")
        else:
            self.accept()

    def get_data(self) -> dict:
        return {
            "supplier_id": self.supplier.currentData(),
            "party_name": self.name.text().strip(),
            "party_phone": _none(self.phone.text()),
            "party_address": _none(self.address.text()),
            "party_gstin": _none(self.gstin.text()),
            "lines": self._lines(),
            "deliver_by": iso(self.deliver_by),
            "deliver_to": _none(self.deliver_to.text()),
            "payment_terms": _none(self.terms.text()),
            "notes": _none(self.notes.toPlainText()),
        }


class CertificateDialog(QDialog):
    """The certificate of a temple restoration that is marked Restored."""

    def __init__(self, parent, projects: list[dict]):
        super().__init__(parent)
        form = _form_dialog(self, "Certificate of completion", 560)
        self.project = _combo()
        for p in projects:
            self.project.addItem(f"{p['title']}  ·  {p.get('temple_name') or ''}", p["id"])
        self.work = _text("what was done: repairs, recarving, cleaning, finish", 100)
        self.done_on = date_edit()
        self.notes = _text("optional", 54)
        if not projects:
            note = QLabel("No temple restoration is marked Restored yet. Set its status to Restored in the Restoration screen first.")
            note.setWordWrap(True)
            note.setStyleSheet(f"color: {Colors.RED};")
            form.addRow(note)
        _rows(form, [("Restoration *", self.project), ("Work done *", self.work), ("Completed on", self.done_on), ("Notes", self.notes)])
        form.addRow(dialog_buttons(self, "Issue certificate"))

    def _check(self):
        if not self.project.currentData():
            QMessageBox.warning(self, "Check the form", "Choose a restoration that is marked Restored.")
        elif not self.work.toPlainText().strip():
            QMessageBox.warning(self, "Check the form", "Say what work was done.")
        else:
            self.accept()

    def get_data(self) -> dict:
        return {
            "restoration_id": self.project.currentData(),
            "work_done": self.work.toPlainText().strip(),
            "completed_on": iso(self.done_on),
            "notes": _none(self.notes.toPlainText()),
        }


class _Box(QPlainTextEdit):
    """A few lines of text that reads and writes like a one-line field (so the form treats both alike)."""

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, value: str) -> None:
        self.setPlainText(value)


# what each letterhead field is for, in plain words, and whether it takes more than one line
LETTERHEAD_HELP = {
    "name": "Printed large at the top of every letter. Required.",
    "tagline": "A short line under the name, for example what the shop makes.",
    "address": "The full address; press Enter for a new line.",
    "phone": "The number customers call. Printed under the address.",
    "email": "Printed next to the phone number.",
    "gstin": "Leave empty until the shop is registered; it is printed only when given.",
    "signatory_name": "Whose name goes under the signature line.",
    "signatory_title": "Their position, for example Proprietor.",
    "footer_note": "A line at the bottom of every letter, for example thanks or bank details.",
}
LETTERHEAD_MULTILINE = {"address": 3, "footer_note": 2}


class LetterheadDialog(QDialog):
    """The name, address and signatory printed at the top of every letter (owner only), with a
    preview that shows what will be printed as it is typed."""

    def __init__(self, parent, profile: dict):
        super().__init__(parent)
        form = _form_dialog(self, "Letterhead", 640)
        self.fields = {}
        for key, _label in LETTERHEAD_FIELDS:
            if key in LETTERHEAD_MULTILINE:
                box = _Box(profile.get(key) or "")
                box.setFixedHeight(22 * LETTERHEAD_MULTILINE[key] + 24)
                self.fields[key] = box
            else:
                self.fields[key] = _line(profile.get(key) or "")
        for key, label in LETTERHEAD_FIELDS:
            widget = self.fields[key]
            widget.setToolTip(LETTERHEAD_HELP[key])
            hint = QLabel(LETTERHEAD_HELP[key])
            hint.setWordWrap(True)
            hint.setStyleSheet(f"color: {Colors.TEXT_MUTED}; font-size: {Fonts.BODY_SM}px;")
            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            column.addWidget(widget)
            column.addWidget(hint)
            form.addRow(QLabel(label + (" *" if key == "name" else ""), styleSheet=Theme.label()), holder)
            widget.textChanged.connect(self._preview)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setTextFormat(Qt.TextFormat.RichText)
        self.preview.setStyleSheet(f"background: {Colors.CARD_BG}; border: 1px solid {Colors.CARD_BORDER}; border-radius: 10px; padding: 14px;")
        form.addRow(QLabel("How it prints", styleSheet=Theme.label()), self.preview)
        note = QLabel("Letters already issued keep the letterhead they were issued with.")
        note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        form.addRow(note)
        form.addRow(dialog_buttons(self))
        self._preview()

    def _preview(self, *_):
        from html import escape

        v = {k: escape(w.text().strip()) for k, w in self.fields.items()}
        lines = [f"<div style='font-size:18px; font-weight:700;'>{v['name'] or '(name)'}</div>"]
        if v["tagline"]:
            lines.append(f"<div style='font-style:italic;'>{v['tagline']}</div>")
        if v["address"]:
            lines.append(v["address"].replace("\n", "<br>"))
        contact = " · ".join(x for x in (v["phone"], v["email"]) if x)
        if contact:
            lines.append(contact)
        if v["gstin"]:
            lines.append(f"GSTIN: {v['gstin'].upper()}")
        if v["footer_note"]:
            lines.append(f"<div style='color:gray; font-size:11px;'>{v['footer_note'].replace(chr(10), '<br>')}</div>")
        if v["signatory_name"]:
            who = v["signatory_name"] + (f", {v['signatory_title']}" if v["signatory_title"] else "")
            lines.append(f"<div style='margin-top:6px;'>Signed by {who}</div>")
        self.preview.setText("<br>".join(lines))

    def _check(self):
        self.accept()  # the form that shows this dialog checks the fields (run_form calls problems())

    def problems(self):
        found = []
        if not self.fields["name"].text().strip():
            found.append((self.fields["name"], "The letterhead needs a name"))
        email = self.fields["email"].text().strip()
        if email and ("@" not in email or "." not in email.split("@")[-1]):
            found.append((self.fields["email"], "That email address does not look right"))
        problem = gst.gstin_problem(self.fields["gstin"].text())
        if problem:
            found.append((self.fields["gstin"], problem))
        return found

    def get_data(self) -> dict:
        data = {key: e.text().strip() for key, e in self.fields.items()}
        data["gstin"] = gst.clean(data["gstin"]) if data["gstin"] else ""
        return data


class _StaffLetterDialog(QDialog):
    """Shared start of the three staff letters: pick the person."""

    def __init__(self, parent, title: str, staff: list[dict]):
        super().__init__(parent)
        self.form = _form_dialog(self, title, 520)
        self.person = _combo()
        for u in staff:
            code = f"  ·  {u['staff_code']}" if u.get("staff_code") else ""
            self.person.addItem(f"{u.get('full_name') or u['username']}{code}", u["id"])
        self.designation = _line(placeholder="optional; the server uses their role if empty")


class OfferLetterDialog(_StaffLetterDialog):
    """Also the appointment letter: the same terms, worded for someone who has joined."""

    def __init__(self, parent, staff: list[dict], title: str = "Offer letter"):
        super().__init__(parent, title, staff)
        self.probation = QSpinBox()
        self.probation.setRange(0, 24)
        self.probation.setValue(app_settings.get("probation_months"))
        self.probation.setSuffix(" months")
        self.notice = QSpinBox()
        self.notice.setRange(0, 180)
        self.notice.setValue(30)
        self.notice.setSuffix(" days")
        self.notes = _text("optional, printed on the letter")
        self.terms = _text("optional extra terms")
        _rows(self.form, [("Person *", self.person), ("Designation", self.designation), ("Probation", self.probation), ("Notice", self.notice), ("Notes", self.notes), ("Terms", self.terms)])
        self.form.addRow(dialog_buttons(self, "Issue letter"))

    def _check(self):
        self.accept() if self.person.currentData() else QMessageBox.warning(self, "Check the form", "There is no one to write to.")

    def get_data(self) -> dict:
        return {
            "user_id": self.person.currentData(),
            "designation": _none(self.designation.text()),
            "probation_months": self.probation.value(),
            "notice_days": self.notice.value(),
            "notes": _none(self.notes.toPlainText()),
            "terms": _none(self.terms.toPlainText()),
        }


class ExperienceLetterDialog(_StaffLetterDialog):
    def __init__(self, parent, staff: list[dict]):
        super().__init__(parent, "Experience and relieving letter", staff)
        self.remarks = _text("optional, printed on the letter")
        note = QLabel("The person must be marked as having left (Staff, Offboard) and have a joining date.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        self.form.addRow(note)
        _rows(self.form, [("Person *", self.person), ("Designation", self.designation), ("Remarks", self.remarks)])
        self.form.addRow(dialog_buttons(self, "Issue letter"))

    def _check(self):
        self.accept() if self.person.currentData() else QMessageBox.warning(self, "Check the form", "There is no one to write to.")

    def get_data(self) -> dict:
        return {"user_id": self.person.currentData(), "designation": _none(self.designation.text()), "remarks": _none(self.remarks.toPlainText())}


class _StaffPaperDialog(_StaffLetterDialog):
    """A staff letter: the person, its own fields, and an optional note."""

    title = ""
    hint = ""

    def __init__(self, parent, staff: list[dict]):
        super().__init__(parent, self.title, staff)
        self.notes = _text("optional, printed on the letter")
        if self.hint:
            note = QLabel(self.hint)
            note.setWordWrap(True)
            note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
            self.form.addRow(note)
        _rows(self.form, [("Person *", self.person), ("Designation", self.designation), *self.fields(), ("Notes", self.notes)])
        self.form.addRow(dialog_buttons(self, "Issue letter"))

    def fields(self) -> list:
        return []

    def extra(self) -> dict:
        return {}

    def problem(self) -> str | None:
        return None

    def _check(self):
        problem = "There is no one to write to." if not self.person.currentData() else self.problem()
        self.accept() if not problem else QMessageBox.warning(self, "Check the form", problem)

    def get_data(self) -> dict:
        return {"user_id": self.person.currentData(), "designation": _none(self.designation.text()), "notes": _none(self.notes.toPlainText()), **self.extra()}


class SalaryCertificateDialog(_StaffPaperDialog):
    title = "Salary certificate"
    hint = "Shows their pay from Statutory pay, or from the staff form if there is no structure there."

    def fields(self) -> list:
        self.purpose = _line(placeholder="optional, e.g. a bank loan")
        return [("Needed for", self.purpose)]

    def extra(self) -> dict:
        return {"purpose": _none(self.purpose.text())}


class SalaryRevisionDialog(_StaffPaperDialog):
    title = "Salary revision letter"
    hint = "This only writes the letter. Change the pay itself in Staff or Statutory pay."

    def fields(self) -> list:
        self.amount = money_spin()
        self.unit = _combo()
        for label, value in (("per month", "monthly"), ("per week", "weekly"), ("per day", "daily"), ("per hour", "hourly")):
            self.unit.addItem(label, value)
        self.from_date = date_edit()
        return [("New pay *", self.amount), ("Paid", self.unit), ("From *", self.from_date)]

    def problem(self) -> str | None:
        return None if self.amount.value() > 0 else "Enter the new pay."

    def extra(self) -> dict:
        return {"new_amount": f"{self.amount.value():.2f}", "pay_type": self.unit.currentData(), "effective_from": iso(self.from_date)}


class WarningLetterDialog(_StaffPaperDialog):
    title = "Warning letter"

    def fields(self) -> list:
        self.incident_date = date_edit()
        self.incident = _text("what happened, in plain words", 110)
        self.expected = _text("optional, what should change")
        return [("When", self.incident_date), ("What happened *", self.incident), ("Expected", self.expected)]

    def problem(self) -> str | None:
        return None if len(self.incident.toPlainText().strip()) >= 5 else "Say what happened."

    def extra(self) -> dict:
        return {"incident": self.incident.toPlainText().strip(), "incident_date": iso(self.incident_date), "expected": _none(self.expected.toPlainText())}


class RegistrationDetailsDialog(_StaffPaperDialog):
    title = "ESI and PF joining details"
    hint = "One sheet of what the ESI and PF websites ask for. Fill it first under Statutory pay, Joining details."


class ResignationAcceptanceDialog(_StaffPaperDialog):
    title = "Resignation acceptance letter"
    hint = "This only writes the letter. Record the last working day with Offboard on the Staff screen."

    def __init__(self, parent, staff: list[dict]):
        super().__init__(parent, staff)
        self._last_days = {u["id"]: u.get("last_working_date") for u in staff}
        self.person.currentIndexChanged.connect(self._fill_last_day)
        self._fill_last_day()

    def fields(self) -> list:
        self.resigned_on = date_edit()
        self.last_day = date_edit()
        return [("Resigned on *", self.resigned_on), ("Last working day *", self.last_day)]

    def _fill_last_day(self):
        """The day on their staff record, else 30 days (the usual notice) from today."""
        known = self._last_days.get(self.person.currentData())
        self.last_day.setDate(QDate.fromString(known, Qt.DateFormat.ISODate) if known else QDate.currentDate().addDays(30))

    def problem(self) -> str | None:
        return "The last working day is before the resignation." if self.last_day.date() < self.resigned_on.date() else None

    def extra(self) -> dict:
        return {"resigned_on": iso(self.resigned_on), "last_working_date": iso(self.last_day)}


class ExitChecklistDialog(_StaffPaperDialog):
    title = "Exit checklist"
    hint = "Print it, tick each line as it is done, and both sign."

    def fields(self) -> list:
        self.items = _text("one per line; leave empty for the usual list", 110)
        return [("To be done", self.items)]

    def _lines(self) -> list:
        return [x.strip() for x in self.items.toPlainText().splitlines() if x.strip()]

    def problem(self) -> str | None:
        lines = self._lines()
        return "Use at most 20 lines of 200 letters each." if len(lines) > 20 or any(len(x) > 200 for x in lines) else None

    def extra(self) -> dict:
        return {"items": self._lines() or None}


class FinalSettlementDialog(_StaffPaperDialog):
    title = "Full and final settlement"
    hint = "Offboard the person first. The statement shows what is still owed and what was paid; it does not pay anyone."


STAFF_PAPERS = {
    "resignation_acceptance": ResignationAcceptanceDialog,
    "exit_checklist": ExitChecklistDialog,
    "final_settlement": FinalSettlementDialog,
    "salary_certificate": SalaryCertificateDialog,
    "salary_revision": SalaryRevisionDialog,
    "warning_letter": WarningLetterDialog,
    "registration_details": RegistrationDetailsDialog,
}


class PayslipDialog(QDialog):
    """Pick a salary payment; asking again for the same payment returns the same slip."""

    def __init__(self, parent, payments: list[dict], names: dict):
        super().__init__(parent)
        form = _form_dialog(self, "Payslip", 520)
        self.payment = _combo()
        for p in payments:
            self.payment.addItem(f"{p['paid_on']}  ·  {names.get(p['user_id'], 'former staff')}  ·  {rupees(p['net_paid'])}", p["id"])
        _rows(form, [("Payment *", self.payment)])
        form.addRow(dialog_buttons(self, "Issue payslip"))

    def _check(self):
        self.accept() if self.payment.currentData() else QMessageBox.warning(self, "Check the form", "There is no salary payment yet.")

    def get_data(self) -> dict:
        return {"payment_id": self.payment.currentData()}


# ------------------------------------------------------------------- screen
def issue_letter(parent, kind: str, order: dict | None = None, restoration: dict | None = None, svc: LettersService | None = None):
    """Ask for the details and issue the letter; None if cancelled. `order` / `restoration` fix
    the dialog to that one order or project (the buttons on those screens)."""
    svc = svc or LettersService()
    if kind == "quotation":
        dialog = QuotationDialog(parent, CustomerService().get_all())
    elif kind == "order_confirmation":
        orders = [order] if order else [o for o in OrdersService().orders(limit=100) if o["status"] != "cancelled"]
        dialog = OrderConfirmationDialog(parent, orders)
    elif kind == "purchase_receipt":
        dialog = PurchaseReceiptDialog(parent, StockService().rows("suppliers"), InventoryService().get_items(allow_cached=True) or [])
    elif kind == "purchase_order":
        dialog = PurchaseOrderDialog(parent, StockService().rows("suppliers"))
    elif kind in ("offer_letter", "appointment_letter", "experience_letter") or kind in STAFF_PAPERS:
        users = StaffService().users()
        # someone who has left still needs a salary certificate or an experience letter
        keep_left = kind in ("salary_certificate", "experience_letter", "resignation_acceptance", "exit_checklist", "final_settlement")
        staff = [u for u in users if keep_left or u.get("is_active", True)]
        if kind == "experience_letter":
            dialog = ExperienceLetterDialog(parent, staff)
        elif kind in STAFF_PAPERS:
            dialog = STAFF_PAPERS[kind](parent, staff)
        else:
            dialog = OfferLetterDialog(parent, staff, "Appointment letter" if kind == "appointment_letter" else "Offer letter")
    elif kind == "payslip":
        names = {u["id"]: u.get("full_name") or u["username"] for u in StaffService().users()}
        dialog = PayslipDialog(parent, MoneyService().payments()[:60], names)
    else:
        projects = [restoration] if restoration else [p for p in RestorationService().projects("restored") if p.get("kind", "temple") == "temple"]
        dialog = CertificateDialog(parent, projects)
    return run_form(dialog, lambda data: svc.issue(kind, data), failed="Could not issue the letter")


def show_letter(letter: dict, svc: LettersService | None = None, opener=None) -> None:
    """Fetch a letter's PDF and open it in the PC's PDF viewer."""
    (opener or open_file)(str((svc or LettersService()).save_pdf(letter)))


class LettersScreen(QWidget):
    COL_NUMBER, COL_TYPE, COL_DATE, COL_TO, COL_AMOUNT, COL_STATUS = range(6)

    def __init__(self, scope: str = "all"):
        super().__init__()
        self._svc = LettersService()
        self._scope = scope
        from services.letters_service import CUSTOMER_KINDS, CUSTOMER_KIND_SET, STAFF_KINDS, STAFF_KIND_SET

        if scope == "customer":
            self._kinds = CUSTOMER_KINDS
            self._kind_set = CUSTOMER_KIND_SET
        elif scope == "staff":
            self._kinds = STAFF_KINDS
            self._kind_set = STAFF_KIND_SET
        else:
            self._kinds = KINDS
            self._kind_set = None
        self._rows: list[dict] = []
        self.opener = open_file
        self.setStyleSheet(Theme.content_bg())
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(400)
        self._search_timer.timeout.connect(self.refresh_data)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(14)
        head = QHBoxLayout()
        title_text = "Customer letters" if self._scope == "customer" else ("Staff letters" if self._scope == "staff" else "Letters")
        title = QLabel(title_text)
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        self.search = _line(placeholder="Search number, name or subject")
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        head.addWidget(self.search)
        self.kind_filter = _combo()
        self.kind_filter.addItem("All kinds", None)
        for label, value in self._kinds:
            if may_issue(value):
                self.kind_filter.addItem(KIND_SHORT[value], value)
        self.kind_filter.currentIndexChanged.connect(lambda _i: self.refresh_data())
        head.addWidget(self.kind_filter)
        self.status_filter = _combo()
        for label, value in (("Issued", "issued"), ("Voided", "void"), ("All", None)):
            self.status_filter.addItem(label, value)
        self.status_filter.currentIndexChanged.connect(lambda _i: self.refresh_data())
        head.addWidget(self.status_filter)
        refresh = IconButton("🔄  Refresh")
        refresh.setStyleSheet(Theme.btn_secondary())
        refresh.clicked.connect(self.refresh_data)
        head.addWidget(refresh)
        self.head_btn = IconButton("🏷️  Letterhead")
        self.head_btn.setStyleSheet(Theme.btn_secondary())
        self.head_btn.setVisible(Session.can("letters:profile:write"))
        self.head_btn.clicked.connect(lambda _c=False: self._letterhead())
        head.addWidget(self.head_btn)
        self.new_btn = IconButton("➕  New letter")
        self.new_btn.setStyleSheet(Theme.btn_primary())
        self.new_menu = QMenu(self)
        self.new_actions = {}
        for label, value in self._kinds:
            if may_issue(value):
                action = self.new_menu.addAction(label)
                action.triggered.connect(lambda _c=False, k=value: self._new(k))
                self.new_actions[value] = action
        self.new_btn.setMenu(self.new_menu)
        head.addWidget(self.new_btn)
        root.addLayout(head)

        if self._scope == "staff":
            hint_text = "HR and staff letters on the shop letterhead: offer, appointment, payslip, salary revision, warning, experience and settlement letters."
        elif self._scope == "customer":
            hint_text = "Customer and supplier letters on the shop letterhead: quotations, order confirmations, purchase receipts, purchase orders and completion certificates."
        else:
            hint_text = "Every letter gets its own number, once, and opens as a PDF on the shop letterhead. A letter cannot be changed after it is issued; if one is wrong, void it and issue a new one."
        hint = QLabel(hint_text)
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(hint)

        self.table = _table(["Number", "Letter", "Date", "To", "Amount", "Status"], self.COL_TO)
        self.table.itemSelectionChanged.connect(self._selected)
        self.table.doubleClicked.connect(lambda _i: self._open())
        root.addWidget(self.table)

        actions = QHBoxLayout()
        self.open_btn = IconButton("📄  Open PDF")
        self.save_btn = IconButton("💾  Save PDF…")
        self.void_btn = IconButton("🚫  Void…")
        self.void_btn.setVisible(Session.can("letters:letter:void"))
        self.delete_btn = IconButton("🗑️  Delete")
        self.delete_btn.setToolTip("Remove a void letter for good (void it first, with a reason)")
        self.delete_btn.setVisible(Session.can("letters:letter:delete"))
        for b, slot in ((self.open_btn, self._open), (self.save_btn, self._save), (self.void_btn, self._void), (self.delete_btn, self._delete)):
            b.setStyleSheet(Theme.btn_secondary())
            b.setEnabled(False)
            b.clicked.connect(lambda _c=False, s=slot: s())
            actions.addWidget(b)
        actions.addStretch()
        root.addLayout(actions)
        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(self.detail)

    # ------------------------------------------------------------- data
    @handle_permissions
    def refresh_data(self, _checked=False):
        self._show(self._svc.letters(self.kind_filter.currentData(), self.status_filter.currentData(), self.search.text().strip()))

    def refresh_async(self, _checked=False):
        kind, status, search = self.kind_filter.currentData(), self.status_filter.currentData(), self.search.text().strip()
        load_async(self, lambda: self._svc.letters(kind, status, search), self._show)

    def _show(self, rows):
        keep = self._current()["id"] if self._current() else None
        if self._kind_set is not None:
            rows = [r for r in rows if r.get("kind") in self._kind_set]
        self._rows = rows
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._rows))
        for r, x in enumerate(self._rows):
            values = [
                x["number"], KIND_SHORT.get(x["kind"], x["kind"]), x["issued_on"], x["party_name"],
                rupees(x["amount"]) if x.get("amount") is not None else "",
                "Void" if x["status"] == "void" else "Issued",
            ]  # fmt: skip
            for c, text in enumerate(values):
                self.table.setItem(r, c, QTableWidgetItem(text))
            self.table.setRowHeight(r, 40)
            if x["id"] == keep:
                self.table.selectRow(r)
        self.table.blockSignals(False)
        self._selected()

    def _current(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self._rows[rows[0].row()] if rows and rows[0].row() < len(self._rows) else None

    def _selected(self):
        x = self._current()
        for b in (self.open_btn, self.save_btn):
            b.setEnabled(bool(x))
        self.void_btn.setEnabled(bool(x) and x["status"] != "void")
        self.delete_btn.setEnabled(bool(x) and x["status"] == "void")  # only a void letter can be deleted
        if not x:
            self.detail.setText("")
        elif x["status"] == "void":
            self.detail.setText(f"{x['number']} was voided: {x.get('void_reason') or 'no reason given'}")
        else:
            self.detail.setText(f"{x['number']}  ·  {x['subject']}")

    # ---------------------------------------------------------- actions
    def open_pdf(self, letter: dict) -> None:
        show_letter(letter, self._svc, self.opener)

    @handle_permissions
    def _new(self, kind: str):
        letter = issue_letter(self, kind, svc=self._svc)
        if letter:
            self.status_filter.blockSignals(True)
            self.status_filter.setCurrentIndex(self.status_filter.findData(None))
            self.status_filter.blockSignals(False)
            self.refresh_data()
            self.open_pdf(letter)

    @handle_permissions
    def _open(self):
        x = self._current()
        if x:
            self.open_pdf(x)

    @handle_permissions
    def _save(self):
        x = self._current()
        if not x:
            return
        dest, _ = QFileDialog.getSaveFileName(self, "Save the letter", f"{x['number']}.pdf", "PDF (*.pdf)")
        if dest:
            shutil.copyfile(self._svc.save_pdf(x), Path(dest))
            QMessageBox.information(self, "Saved", f"Saved to {dest}")

    @handle_permissions
    def _void(self):
        x = self._current()
        if not x or x["status"] == "void":
            return
        reason, ok = QInputDialog.getText(self, "Void letter", f"Why is {x['number']} void? It stays on record with this reason, and its number is not used again.")
        if not ok:
            return
        if len(reason.strip()) < 3:
            QMessageBox.warning(self, "Void letter", "Please give a short reason.")
            return
        self._svc.void(x["id"], reason.strip())
        self.refresh_data()

    @handle_permissions
    def _delete(self):
        x = self._current()
        if not x or x["status"] != "void":
            return
        ask = QMessageBox.question(
            self,
            "Delete letter",
            f"Delete the void letter {x['number']} for good?\n\nWhat it said is kept in the audit log; the number is not used again.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ask == QMessageBox.StandardButton.Yes and self._svc.delete(x["id"]):
            self.refresh_data()

    @handle_permissions
    def _letterhead(self):
        d = LetterheadDialog(self, self._svc.profile())
        if run_form(d, lambda data: self._svc.save_profile(data) or True, [(d.fields["name"], "Name")], "Could not save the letterhead"):
            toast(self, "Letterhead saved: new letters will use it")
