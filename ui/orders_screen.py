"""
ui/orders_screen.py

Customer orders, from the shop counter and from the website: see every order and its
details, move it through its stages (New, Confirmed, In production, Ready, Delivered),
take the advance and the balance, edit the amount or delivery date, or cancel it.
Everyone who sells can look at orders, create them and take money; only the owner and
manager change stages or edit.
"""

import webbrowser

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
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
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.icons import IconButton
from ui.components.pills import ORDER_TONES, PillDelegate
from services import dues
from services.customer_service import CustomerService
from services.inventory_service import InventoryService
from services.money_service import rupees
from services.orders_service import (
    NEXT_STEP,
    BILLABLE,
    OPEN,
    SOURCE_WORDS,
    STATUS_WORDS,
    STATUSES,
    TYPE_WORDS,
    OrdersService,
    amount_of,
    days_left,
    due_soon,
    due_words,
    items_summary,
    photo_count,
    specs_words,
)
from services import pricing
from services.api_client import APIError
from services.sales_service import BillPdfError, SalesService
from services.session import Session
from ui.components.interactive import action_buttons
from ui.errors import handle_permissions
from ui.estimates_screen import CELL
from ui.expenses_screen import METHODS, date_edit, dialog_buttons, iso, money_spin
from ui.forms import run_form
from ui.letters_screen import issue_letter, show_letter
from ui.online_payments_dialog import OnlinePaymentsDialog
from ui.sms_settings_dialog import SmsSettingsDialog
from ui.components.metric_card import MetricCard
from ui.theme import Colors, Fonts, Theme
from ui.workers import load_async

STATUS_COLORS = {
    "draft": Colors.ORANGE,
    "confirmed": Colors.BLUE,
    "in_production": Colors.PURPLE,
    "ready": Colors.GREEN,
    "delivered": Colors.TEXT_MUTED,
    "cancelled": Colors.RED,
}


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


def _cell(text, right=False) -> QTableWidgetItem:
    c = QTableWidgetItem(text)
    if right:
        c.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return c


def _line(text="", placeholder="") -> QLineEdit:
    e = QLineEdit(text or "")
    e.setPlaceholderText(placeholder)
    e.setStyleSheet(Theme.input_style())
    return e


class PaymentDialog(QDialog):
    """Money received against an order. The amount starts at the balance due."""

    def __init__(self, parent, order: dict):
        super().__init__(parent)
        due = float(order.get("balance_due") or 0)
        self.setWindowTitle(f"Payment for {order['order_number']}")
        self.setMinimumWidth(400)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)
        facts = QLabel(f"Order {rupees(amount_of(order))}  ·  paid {rupees(order.get('advance_paid'))}  ·  due {rupees(due)}")
        facts.setStyleSheet(f"color: {Colors.TEXT_PRIMARY};")
        form.addRow(facts)
        self.amount = money_spin(due if due > 0 else 10_000_000)  # never more than is due
        self.amount.setValue(due)
        self.method = QComboBox()
        for label, value in METHODS:
            self.method.addItem(label, value)
        self.method.setStyleSheet(Theme.input_style())
        self.reference = _line(placeholder="UPI or cheque number (optional)")
        self.note = _line(placeholder="e.g. advance, second instalment")
        self.paid_on = date_edit()
        for label, w in [("Amount *", self.amount), ("How paid", self.method), ("Reference", self.reference), ("Note", self.note), ("Date", self.paid_on)]:
            form.addRow(QLabel(label, styleSheet=Theme.label()), w)
        form.addRow(dialog_buttons(self, "Record payment"))

    def _check(self):
        if self.amount.value() <= 0:
            QMessageBox.warning(self, "Check the form", "Enter the amount received.")
        else:
            self.accept()

    def get_data(self) -> dict:
        return {
            "amount": round(self.amount.value(), 2),
            "method": self.method.currentData(),
            "reference": self.reference.text().strip() or None,
            "note": self.note.text().strip() or None,
            "paid_on": iso(self.paid_on),
        }


class EditPaymentDialog(QDialog):
    """Correct a payment that was recorded wrongly. Only what you change is sent."""

    def __init__(self, parent, payment: dict):
        super().__init__(parent)
        self._payment = payment
        self.setWindowTitle("Correct payment")
        self.setMinimumWidth(400)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)
        self.amount = money_spin(10_000_000)
        self.amount.setValue(float(payment.get("amount") or 0))
        self.method = QComboBox()
        for label, value in METHODS:
            self.method.addItem(label, value)
        self.method.setCurrentIndex(max(0, self.method.findData(payment.get("method"))))
        self.method.setStyleSheet(Theme.input_style())
        self.reference = _line(payment.get("reference") or "", "UPI or cheque number")
        self.note = _line(payment.get("note") or "", "e.g. advance, second instalment")
        self.paid_on = date_edit(payment.get("paid_on"))
        for label, w in [("Amount *", self.amount), ("How paid", self.method), ("Reference", self.reference), ("Note", self.note), ("Date", self.paid_on)]:
            form.addRow(QLabel(label, styleSheet=Theme.label()), w)
        form.addRow(dialog_buttons(self, "Save correction"))

    def _check(self):
        if self.amount.value() <= 0:
            QMessageBox.warning(self, "Check the form", "Enter the amount received.")
        else:
            self.accept()

    def changes(self) -> dict:
        p, out = self._payment, {}
        if round(self.amount.value(), 2) != round(float(p.get("amount") or 0), 2):
            out["amount"] = round(self.amount.value(), 2)
        if self.method.currentData() != p.get("method"):
            out["method"] = self.method.currentData()
        for key, widget in (("reference", self.reference), ("note", self.note)):
            if widget.text().strip() != (p.get(key) or ""):
                out[key] = widget.text().strip()
        if iso(self.paid_on) != str(p.get("paid_on") or "")[:10]:
            out["paid_on"] = iso(self.paid_on)
        return out


class VoidPaymentDialog(QDialog):
    """Take a wrong payment off the order. It stays on record, with the reason."""

    def __init__(self, parent, payment: dict, order_number: str):
        super().__init__(parent)
        self.setWindowTitle("Take payment off")
        self.setMinimumWidth(460)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(12)
        v.addWidget(QLabel(f"Take {rupees(payment.get('amount'))} off {order_number}?", styleSheet=Theme.subheading()))
        note = QLabel(
            "The payment stays on record, marked Void, with your reason. The order's paid total, "
            "its bill and the books follow. To change its amount instead, use Correct."
        )
        note.setWordWrap(True)
        note.setStyleSheet(Theme.alert("warning"))
        v.addWidget(note)
        self.reason = _line(placeholder="Why? e.g. entered twice, wrong order")
        form = QFormLayout()
        form.addRow(QLabel("Reason *", styleSheet=Theme.label()), self.reason)
        v.addLayout(form)
        v.addLayout(dialog_buttons(self, "Take it off"))

    def _check(self):
        if len(self.reason.text().strip()) < 3:
            QMessageBox.warning(self, "Reason", "Please say why, in a few words.")
        else:
            self.accept()

    def reason_text(self) -> str:
        return self.reason.text().strip()


class EditOrderDialog(QDialog):
    """Amounts, delivery date and notes of an open order. Only what changed is sent."""

    def __init__(self, parent, order: dict):
        super().__init__(parent)
        self._o = order
        self.setWindowTitle(f"Edit {order['order_number']}")
        self.setMinimumWidth(440)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)
        self.estimate = money_spin()
        self.estimate.setValue(float(order.get("estimated_amount") or 0))
        self.final = money_spin()
        self.final.setValue(float(order.get("final_amount") or 0))
        self.final.setSpecialValueText("not set")
        self.final.setToolTip("The agreed price once the work is finished. Leave on 'not set' to use the estimate.")
        self.has_date = QCheckBox("Promised delivery date")
        self.has_date.setChecked(bool(order.get("expected_delivery")))
        self.date = date_edit(order.get("expected_delivery"))
        self.date.setEnabled(self.has_date.isChecked())
        self.has_date.toggled.connect(self.date.setEnabled)
        self.notes = QPlainTextEdit(order.get("notes") or "")
        self.notes.setFixedHeight(90)
        self.notes.setStyleSheet(Theme.input_style())
        form.addRow(QLabel("Estimate", styleSheet=Theme.label()), self.estimate)
        form.addRow(QLabel("Final amount", styleSheet=Theme.label()), self.final)
        form.addRow(self.has_date, self.date)
        form.addRow(QLabel("Notes", styleSheet=Theme.label()), self.notes)
        form.addRow(dialog_buttons(self))

    def _check(self):
        paid = float(self._o.get("advance_paid") or 0)
        if 0 < self.final.value() < paid:
            QMessageBox.warning(self, "Check the form", f"The final amount is less than the {rupees(paid)} already paid.")
        else:
            self.accept()

    def get_data(self) -> dict:
        o, out = self._o, {}
        if round(self.estimate.value(), 2) != round(float(o.get("estimated_amount") or 0), 2):
            out["estimated_amount"] = round(self.estimate.value(), 2)
        if round(self.final.value(), 2) != round(float(o.get("final_amount") or 0), 2):
            out["final_amount"] = round(self.final.value(), 2)
        date = iso(self.date) if self.has_date.isChecked() else None
        if date != o.get("expected_delivery"):
            out["expected_delivery"] = date
        notes = self.notes.toPlainText().strip()
        if notes != (o.get("notes") or ""):
            out["notes"] = notes
        return out


class NewOrderDialog(QDialog):
    """A new order: who it is for, what they want (catalogue pieces or a custom piece), the price and the advance."""

    CUSTOM = "__custom__"

    def __init__(self, parent, items: list[dict]):
        super().__init__(parent)
        self._items = {i["id"]: i for i in items}
        self._estimate_by_hand = False
        self.setWindowTitle("New order")
        self.setMinimumWidth(720)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(10)

        who = QFormLayout()
        self.name = _line(placeholder="customer name")
        self.phone = _line(placeholder="phone (finds them if they have ordered before)")
        self.kind = QComboBox()
        self.kind.addItem("Custom piece (made to order)", "custom")
        self.kind.addItem("Standard catalogue pieces", "standard")
        self.kind.setStyleSheet(Theme.input_style())
        who.addRow(QLabel("Customer", styleSheet=Theme.label()), self.name)
        who.addRow(QLabel("Phone", styleSheet=Theme.label()), self.phone)
        who.addRow(QLabel("Order type", styleSheet=Theme.label()), self.kind)
        root.addLayout(who)

        root.addWidget(QLabel("What they want", styleSheet=Theme.subheading()))
        self.lines = _table(["Piece", "Description (for a custom piece)", "Qty", "Price each (with GST)"], 1)
        self.lines.setMinimumHeight(120)  # the header and a whole line
        self.lines.setMaximumHeight(190)
        root.addWidget(self.lines)
        row = QHBoxLayout()
        add = IconButton("➕  Add a piece")
        add.setStyleSheet(Theme.btn_secondary())
        add.clicked.connect(lambda _c=False: self._add_line())
        drop = IconButton("Remove last")
        drop.setStyleSheet(Theme.btn_secondary())
        drop.clicked.connect(self._remove_last)
        row.addWidget(add)
        row.addWidget(drop)
        row.addStretch()
        root.addLayout(row)

        money = QFormLayout()
        self.estimate = money_spin()
        self.estimate.valueChanged.connect(self._estimate_edited)
        self.advance = money_spin()
        self.method = QComboBox()
        for label, value in METHODS:
            self.method.addItem(label, value)
        self.method.setStyleSheet(Theme.input_style())
        self.has_date = QCheckBox("Promised delivery date")
        self.date = date_edit()
        self.date.setEnabled(False)
        self.has_date.toggled.connect(self.date.setEnabled)
        self.notes = _line(placeholder="wood, size, motif, anything the carver should know")
        money.addRow(QLabel("Estimate", styleSheet=Theme.label()), self.estimate)
        money.addRow(QLabel("Advance received", styleSheet=Theme.label()), self.advance)
        money.addRow(QLabel("Advance paid by", styleSheet=Theme.label()), self.method)
        money.addRow(self.has_date, self.date)
        money.addRow(QLabel("Notes", styleSheet=Theme.label()), self.notes)
        root.addLayout(money)
        root.addLayout(dialog_buttons(self, "Create order"))
        self._add_line()

    # -- the piece lines -----------------------------------------------
    def _add_line(self):
        r = self.lines.rowCount()
        self.lines.insertRow(r)
        pick = QComboBox()
        pick.addItem("Custom piece…", self.CUSTOM)
        for i in self._items.values():
            pick.addItem(f"{i['name']}  ({i.get('sku', '')})", i["id"])
        pick.setStyleSheet(Theme.input_style())
        text = _line(placeholder="e.g. Door with Ganesha, 6 ft")
        qty = QSpinBox()
        qty.setRange(1, 999)
        qty.setStyleSheet(Theme.input_style())
        price = money_spin(10_000_000)
        for widget, col in ((pick, 0), (text, 1), (qty, 2), (price, 3)):
            widget.setStyleSheet(widget.styleSheet() + CELL)
            self.lines.setCellWidget(r, col, widget)
        self.lines.setRowHeight(r, 44)
        pick.currentIndexChanged.connect(lambda _i, p=pick, t=text, pr=price: self._picked(p, t, pr))
        qty.valueChanged.connect(lambda _v: self._recount())
        price.valueChanged.connect(lambda _v: self._recount())
        self._recount()

    def _remove_last(self):
        if self.lines.rowCount() > 1:
            self.lines.removeRow(self.lines.rowCount() - 1)
            self._recount()

    def _picked(self, pick, text, price):
        item = self._items.get(pick.currentData())
        text.setEnabled(item is None)
        if item:
            text.setText("")
            price.setValue(pricing.price_with_gst(item))  # the customer price: GST included
        self._recount()

    def _recount(self):
        if self._estimate_by_hand:
            return
        total = sum(self.lines.cellWidget(r, 2).value() * self.lines.cellWidget(r, 3).value() for r in range(self.lines.rowCount()))
        self.estimate.blockSignals(True)
        self.estimate.setValue(total)
        self.estimate.blockSignals(False)

    def _estimate_edited(self, _v):
        self._estimate_by_hand = True  # the owner typed a price: stop overwriting it

    # -- result -----------------------------------------------------------
    def _lines(self) -> list[dict]:
        out = []
        for r in range(self.lines.rowCount()):
            pick, text = self.lines.cellWidget(r, 0), self.lines.cellWidget(r, 1)
            line = {"quantity": self.lines.cellWidget(r, 2).value(), "unit_price": round(self.lines.cellWidget(r, 3).value(), 2)}
            if pick.currentData() == self.CUSTOM:
                line["item_name"] = text.text().strip()
            else:
                line["item_id"] = pick.currentData()
            out.append(line)
        return out

    def _check(self):
        lines = self._lines()
        if any("item_id" not in ln and not ln["item_name"] for ln in lines):
            QMessageBox.warning(self, "Check the form", "Describe each custom piece, or pick one from the catalogue.")
        elif self.advance.value() > 0 and self.estimate.value() > 0 and self.advance.value() > self.estimate.value():
            QMessageBox.warning(self, "Check the form", "The advance is more than the estimate.")
        elif self.phone.text().strip() and not self.name.text().strip():
            QMessageBox.warning(self, "Check the form", "Enter the customer's name too.")
        else:
            self.accept()

    def get_data(self) -> dict:
        order = {
            "order_type": self.kind.currentData(),
            "items": self._lines(),
            "estimated_amount": round(self.estimate.value(), 2),
            "advance_paid": 0,  # the advance is recorded as a payment, so it has a date and a method
            "notes": self.notes.text().strip() or None,
        }
        if self.has_date.isChecked():
            order["expected_delivery"] = iso(self.date)
        return {
            "name": self.name.text().strip(),
            "phone": self.phone.text().strip(),
            "order": order,
            "advance": round(self.advance.value(), 2),
            "method": self.method.currentData(),
        }


class PhotosDialog(QDialog):
    """The pictures the customer sent with a website request, one under the other."""

    def __init__(self, order_number: str, pictures: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Customer's photos · {order_number}")
        self.resize(720, 640)
        inside = QWidget()
        column = QVBoxLayout(inside)
        for data in pictures:
            label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            image = QPixmap()
            if image.loadFromData(data):
                if image.width() > 660:
                    image = image.scaledToWidth(660, Qt.TransformationMode.SmoothTransformation)
                label.setPixmap(image)
            else:
                label.setText("This picture could not be opened.")
            column.addWidget(label)
        column.addStretch()
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(inside)
        QVBoxLayout(self).addWidget(scroll)


PROGRESS_STAGES = [
    ("timber_selected", "Timber selected"),
    ("rough_carving", "Rough carving"),
    ("hand_finishing", "Hand finishing"),
    ("polishing", "Polishing"),
    ("ready", "Ready"),
]


class ProgressPhotosDialog(QDialog):
    """View, upload, and remove workshop progress photos shown on /track."""

    def __init__(self, svc: OrdersService, order: dict, can_manage: bool, parent=None):
        super().__init__(parent)
        self._svc = svc
        self._order = order
        self._can_manage = can_manage
        self.setWindowTitle(f"Workshop progress · {order['order_number']}")
        self.resize(740, 680)
        root = QVBoxLayout(self)
        if can_manage:
            bar = QHBoxLayout()
            self._stage = QComboBox()
            for code, label in PROGRESS_STAGES:
                self._stage.addItem(label, code)
            self._stage.setCurrentIndex(1)
            self._note = QLineEdit()
            self._note.setPlaceholderText("Note for customer (optional)")
            add_btn = QPushButton("Add photo…")
            add_btn.setStyleSheet(Theme.btn_primary())
            add_btn.clicked.connect(lambda _c=False: self._upload())
            bar.addWidget(self._stage)
            bar.addWidget(self._note, 1)
            bar.addWidget(add_btn)
            root.addLayout(bar)
        self._inside = QWidget()
        self._col = QVBoxLayout(self._inside)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(self._inside)
        root.addWidget(scroll, 1)
        self._reload()

    def _clear(self):
        while self._col.count():
            item = self._col.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _reload(self):
        self._clear()
        try:
            rows = self._svc.progress_photos(self._order["id"])
        except APIError as exc:
            self._col.addWidget(QLabel(APIError._plain(exc.detail)))
            return
        if not rows:
            self._col.addWidget(QLabel("No workshop progress photos yet."))
            self._col.addStretch()
            return
        labels = dict(PROGRESS_STAGES)
        for p in rows:
            hdr = QHBoxLayout()
            stage_text = labels.get(p.get("stage", ""), p.get("stage", ""))
            date_text = str(p.get("created_at") or "").split("T")[0]
            hdr.addWidget(QLabel(f"<b>{stage_text}</b> · {date_text}"))
            hdr.addStretch()
            if self._can_manage:
                rm = QPushButton("Remove")
                rm.setStyleSheet(Theme.btn_secondary())
                pid = p["id"]
                rm.clicked.connect(lambda _c=False, photo_id=pid: self._remove(photo_id))
                hdr.addWidget(rm)
            self._col.addLayout(hdr)
            if p.get("note"):
                self._col.addWidget(QLabel(p["note"]))
            img_label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            try:
                data = self._svc.progress_photo_image(self._order["id"], p["id"])
                pix = QPixmap()
                if pix.loadFromData(data):
                    if pix.width() > 660:
                        pix = pix.scaledToWidth(660, Qt.TransformationMode.SmoothTransformation)
                    img_label.setPixmap(pix)
                else:
                    img_label.setText("This picture could not be opened.")
            except APIError:
                img_label.setText("This picture could not be loaded.")
            self._col.addWidget(img_label)
        self._col.addStretch()

    def _upload(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose progress photo",
            "",
            "Images (*.jpg *.jpeg *.png *.webp)",
        )
        if not path:
            return
        try:
            self._svc.add_progress_photo(
                self._order["id"],
                path,
                self._stage.currentData(),
                self._note.text(),
            )
            self._note.clear()
            self._reload()
        except APIError as exc:
            QMessageBox.warning(self, "Workshop progress", APIError._plain(exc.detail))

    def _remove(self, photo_id: str):
        try:
            self._svc.delete_progress_photo(self._order["id"], photo_id)
            self._reload()
        except APIError as exc:
            QMessageBox.warning(self, "Workshop progress", APIError._plain(exc.detail))


class OrdersScreen(QWidget):
    COL_NO, COL_DATE, COL_CUSTOMER, COL_ITEMS, COL_AMOUNT, COL_PAID, COL_DUE, COL_STATUS, COL_DELIVERY = range(9)

    def __init__(self):
        super().__init__()
        self._svc = OrdersService()
        self._rows: list[dict] = []
        self._current: dict | None = None
        self.can_manage = Session.can("sales:order:update")
        self._is_owner = Session.can("sales:order:payment_edit")  # corrects or voids payments
        self._can_delete = Session.can("sales:order:delete")  # one that never went anywhere
        self.setStyleSheet(Theme.content_bg())
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(400)
        self._search_timer.timeout.connect(self.refresh_async)
        self._build_ui()

    # ------------------------------------------------------------ layout
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(14)
        head = QHBoxLayout()
        title = QLabel("Orders")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search order, name or phone")
        self.search.setStyleSheet(Theme.input_style())
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        head.addWidget(self.search)
        self.status = QComboBox()
        self.status.addItem("Open orders", "open")
        self.status.addItem("Late and due this week", "due")
        self.status.addItem("All orders", "all")
        for label, value in STATUSES:
            self.status.addItem(label, value)
        self.status.setStyleSheet(Theme.input_style())
        self.status.currentIndexChanged.connect(lambda _i: self.refresh_async())
        head.addWidget(self.status)
        self.source = QComboBox()
        self.source.addItem("Shop and website", None)
        self.source.addItem("Shop only", "pos")
        self.source.addItem("Website only", "web")
        self.source.setStyleSheet(Theme.input_style())
        self.source.currentIndexChanged.connect(lambda _i: self.refresh_async())
        head.addWidget(self.source)
        refresh = IconButton("🔄  Refresh")
        refresh.setStyleSheet(Theme.btn_secondary())
        refresh.clicked.connect(self.refresh_async)
        head.addWidget(refresh)
        online = IconButton("💳  Online payments")
        online.setStyleSheet(Theme.btn_secondary())
        online.clicked.connect(self._online_payments)
        online.setVisible(Session.can("sales:online_payments:manage"))
        head.addWidget(online)
        sms = IconButton("✉️  SMS codes")
        sms.setStyleSheet(Theme.btn_secondary())
        sms.clicked.connect(self._sms_settings)
        sms.setVisible(Session.can("system:sms:manage"))
        head.addWidget(sms)
        self.new_btn = IconButton("➕  New order")
        self.new_btn.setStyleSheet(Theme.btn_primary())
        self.new_btn.clicked.connect(self._new)
        self.new_btn.setVisible(Session.can("sales:order:create"))
        head.addWidget(self.new_btn)
        root.addLayout(head)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.stat_shown = MetricCard("Orders shown", "0", Colors.BRAND_BROWN, icon="📦")
        self.stat_advance = MetricCard("Advance held", "₹0", Colors.GREEN, icon="💰")
        self.stat_due = MetricCard("Balance to collect", "₹0", Colors.ORANGE, icon="⏳")
        for card in (self.stat_shown, self.stat_advance, self.stat_due):
            stats.addWidget(card)
        root.addLayout(stats)

        self.table = _table(["Order", "Date", "Customer", "Items", "Amount", "Paid", "Due", "Status", "Delivery"], self.COL_ITEMS)
        self.table.setItemDelegateForColumn(self.COL_STATUS, PillDelegate(ORDER_TONES, self.table))
        self.table.setMaximumHeight(250)
        self.table.itemSelectionChanged.connect(self._selected)
        root.addWidget(self.table)
        self.count = QLabel("")
        self.count.setStyleSheet(f"color: {Colors.TEXT_MUTED};")
        root.addWidget(self.count)

        self.detail = QWidget()
        d = QVBoxLayout(self.detail)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(8)
        self.heading = QLabel("")
        self.heading.setStyleSheet(Theme.subheading())
        self.who = QLabel("")
        self.who.setWordWrap(True)
        self.who.setStyleSheet(f"color: {Colors.TEXT_PRIMARY};")
        self.extra = QLabel("")
        self.extra.setWordWrap(True)
        self.extra.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        for w in (self.heading, self.who, self.extra):
            d.addWidget(w)
        actions = QHBoxLayout()
        self.next_btn = IconButton("")
        self.next_btn.setStyleSheet(Theme.btn_primary())
        self.next_btn.clicked.connect(lambda _c=False: self._advance())
        self.pay_btn = IconButton("💵  Record payment")
        self.edit_btn = IconButton("✏️  Edit")
        self.cancel_btn = IconButton("Cancel order")
        self.delete_btn = IconButton("🗑️  Delete order")
        self.delete_btn.setToolTip("Only for an order with no payments, bill, jobs or letters")
        self.letter_btn = IconButton("✉️  Confirmation letter")
        self.bill_btn = IconButton("🧾  Create bill")
        self.whatsapp_btn = IconButton("💬  WhatsApp")
        self.whatsapp_btn.setToolTip("Opens WhatsApp with where the order stands typed in; you press send")
        self.photos_btn = IconButton("🖼  Customer's photos")
        self.photos_btn.setStyleSheet(Theme.btn_secondary())
        self.photos_btn.clicked.connect(lambda _c=False: self._photos())
        self.photos_btn.setVisible(False)
        self.progress_btn = IconButton("📷  Progress photos")
        self.progress_btn.setStyleSheet(Theme.btn_secondary())
        self.progress_btn.clicked.connect(lambda _c=False: self._progress_photos())
        self.progress_btn.setVisible(False)
        self.cert_btn = IconButton("📜  Care certificate")
        self.cert_btn.setStyleSheet(Theme.btn_secondary())
        self.cert_btn.clicked.connect(lambda _c=False: self._care_certificate())
        self.cert_btn.setVisible(False)
        for b, slot in ((self.pay_btn, self._pay), (self.bill_btn, self._bill), (self.letter_btn, self._letter), (self.whatsapp_btn, self._whatsapp), (self.edit_btn, self._edit), (self.cancel_btn, self._cancel), (self.delete_btn, self._delete_order)):
            b.setStyleSheet(Theme.btn_secondary())
            b.clicked.connect(lambda _c=False, s=slot: s())
        for b in (self.next_btn, self.pay_btn, self.bill_btn, self.letter_btn, self.whatsapp_btn, self.edit_btn, self.cancel_btn, self.delete_btn):
            actions.addWidget(b)
        self.delete_btn.setVisible(False)
        actions.addWidget(self.photos_btn)
        actions.addWidget(self.progress_btn)
        actions.addWidget(self.cert_btn)
        actions.addStretch()
        d.addLayout(actions)
        both = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        left.addWidget(QLabel("Pieces ordered", styleSheet=Theme.subheading()))
        self.lines = _table(["Piece", "Qty", "Price (with GST)", "Note"], 0)
        left.addWidget(self.lines)
        right.addWidget(QLabel("Payments", styleSheet=Theme.subheading()))
        self.payments = _table(["Date", "Amount", "How", "Reference", ""], 3)
        right.addWidget(self.payments)
        both.addLayout(left, 3)
        both.addLayout(right, 2)
        d.addLayout(both)
        self.detail.setVisible(False)
        root.addWidget(self.detail)

    # ------------------------------------------------------------- data
    @handle_permissions
    def refresh_data(self, _checked=False):
        self._show_orders(self._load_orders(self._order_query()))

    def refresh_async(self, _checked=False):
        """Same as refresh_data, but the orders are fetched in the background."""
        query = self._order_query()
        load_async(self, lambda: self._load_orders(query), self._show_orders)

    def _order_query(self):
        return self.status.currentData(), self.source.currentData(), self.search.text().strip()

    def _load_orders(self, query):
        """The server call (no widgets), so it can run on a background thread."""
        status, source, search = query
        asked = None if status in ("open", "due", "all") else status
        rows = self._svc.orders(asked, source, search)
        if status == "open":
            rows = [o for o in rows if o["status"] in OPEN]
        elif status == "due":
            rows = due_soon(rows)
        return rows

    def _show_orders(self, rows):
        due_view = self.status.currentData() == "due"
        keep = self._current["id"] if self._current else None
        self._rows = rows
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for r, o in enumerate(rows):
            customer = o.get("customer_name") or "Walk-in"
            if o.get("customer_phone"):
                customer += f"  ·  {o['customer_phone']}"
            values = [
                o["order_number"] + ("  (website)" if o.get("source") == "web" else ""),
                str(o["order_date"])[:10],
                customer,
                items_summary(o),
                rupees(amount_of(o)),
                rupees(o["advance_paid"]),
                rupees(o["balance_due"]),
                STATUS_WORDS.get(o["status"], o["status"]),
                (o.get("expected_delivery") or "") + (f"  ·  {due_words(days_left(o))}" if due_view else ""),
            ]
            for c, text in enumerate(values):
                cell = _cell(text, right=c in (self.COL_AMOUNT, self.COL_PAID, self.COL_DUE))
                self.table.setItem(r, c, cell)  # the status is drawn as a pill (see PillDelegate)
            self.table.setRowHeight(r, 42)
            if o["id"] == keep:
                self.table.selectRow(r)
        self.table.blockSignals(False)
        self.stat_shown.set_value(len(rows))
        self.stat_advance.set_value(rupees(sum(float(o.get("advance_paid") or 0) for o in rows)))
        self.stat_due.set_value(rupees(sum(float(o.get("balance_due") or 0) for o in rows)))
        self.count.setText(f"{len(rows)} order{'s' if len(rows) != 1 else ''}" + ("  (the newest 100)" if len(rows) >= 100 else ""))
        if due_view:
            late = sum(days_left(o) < 0 for o in rows)
            self.count.setText(f"{late} late, {len(rows) - late} due in the next 7 days, soonest first" if rows else "Nothing is late or due this week.")
        match = next((o for o in rows if o["id"] == keep), None)
        if match:
            self._show(match)
        else:
            self._current = None
            self.detail.setVisible(False)

    def _selected(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self._show(self._rows[rows[0].row()])

    def _show(self, o: dict):
        self._current = o
        self.detail.setVisible(True)
        kind = f"{SOURCE_WORDS.get(o.get('source'), 'Shop')} {TYPE_WORDS.get(o['order_type'], o['order_type']).lower()} order"
        billed = o.get("invoice_number")
        self.heading.setText(f"{o['order_number']}  ·  {STATUS_WORDS.get(o['status'], o['status'])}  ·  {kind}" + (f"  ·  Bill {billed}" if billed else ""))
        who = o.get("customer_name") or "Walk-in customer"
        if o.get("customer_phone"):
            who += f"  ·  {o['customer_phone']}"
        address = o.get("delivery_address") or {}
        if address:
            who += "\nDeliver to: " + ", ".join(str(v) for v in address.values() if v)
        self.who.setText(who)
        bits = [f"Amount {rupees(amount_of(o))}", f"Paid {rupees(o['advance_paid'])}", f"Due {rupees(o['balance_due'])}"]
        if o.get("expected_delivery"):
            bits.append(f"Promised {o['expected_delivery']}")
        extra = ["   ·   ".join(bits)]
        if specs_words(o):
            extra.append("Specs: " + specs_words(o))
        if o.get("notes"):
            extra.append("Notes: " + o["notes"])
        self.extra.setText("\n".join(extra))
        self.photos_btn.setVisible(photo_count(o) > 0)
        self.photos_btn.setText(f"🖼  Customer's photos ({photo_count(o)})")
        self.progress_btn.setVisible(o.get("status") != "cancelled")
        self.cert_btn.setVisible(o.get("status") != "cancelled")

        step = NEXT_STEP.get(o["status"])
        self.next_btn.setVisible(bool(step) and self.can_manage)
        self.next_btn.setText(step[1] if step else "")
        self.edit_btn.setVisible(o["status"] in OPEN and self.can_manage and not billed)  # a billed order's amount is fixed
        self.cancel_btn.setVisible(o["status"] in OPEN and self.can_manage and not billed)
        self.bill_btn.setVisible(bool(billed) or o["status"] in BILLABLE)
        self.bill_btn.setText("🧾  Open bill" if billed else "🧾  Create bill")
        self.pay_btn.setVisible(o["status"] != "cancelled")
        self.letter_btn.setVisible(o["status"] != "cancelled")
        self.whatsapp_btn.setVisible(o["status"] != "cancelled")
        self.pay_btn.setEnabled(not (float(o["balance_due"]) <= 0 < amount_of(o)))  # nothing left to collect

        self.lines.setRowCount(len(o.get("items") or []))
        for r, ln in enumerate(o.get("items") or []):
            for c, text in enumerate([ln.get("item_name") or "Catalogue piece", str(ln["quantity"]), rupees(ln["unit_price"]), ln.get("notes") or ""]):
                self.lines.setItem(r, c, _cell(text, right=c in (1, 2)))
        pays = o.get("payments") or []
        self.payments.setRowCount(len(pays))
        for r, p in enumerate(pays):
            how = "UPI" if p["method"] == "upi" else p["method"].title()
            voided = bool(p.get("voided_at"))
            detail = " · ".join(x for x in (p.get("reference"), p.get("note")) if x)
            if voided:
                detail = f"VOID: {p.get('void_reason') or ''}"
            for c, text in enumerate([p["paid_on"], rupees(p["amount"]), how, detail]):
                cell = _cell(text, right=c == 1)
                if voided:
                    cell.setForeground(QColor(Colors.TEXT_MUTED))
                    f = cell.font()
                    f.setStrikeOut(c != 3)
                    cell.setFont(f)
                self.payments.setItem(r, c, cell)
            if self._is_owner and not voided and o.get("status") != "cancelled":
                self.payments.setCellWidget(
                    r, 4,
                    action_buttons([("✏️", lambda pp=p: self._correct_payment(pp), "Correct this payment"), ("🚫", lambda pp=p: self._void_payment(pp), "Take this payment off the order")]),
                )
            self.payments.setRowHeight(r, 40)
        # a voided payment is still on record, so the server refuses to delete an order that has one
        self.delete_btn.setVisible(self._can_delete and not pays and o.get("status") in ("draft", "confirmed", "cancelled"))

    # ---------------------------------------------------------- actions
    @handle_permissions
    def _photos(self):
        o = self._current
        if not o:
            return
        try:
            pictures = [self._svc.photo(o["id"], n) for n in range(1, photo_count(o) + 1)]
        except APIError as exc:
            QMessageBox.warning(self, "Customer's photos", APIError._plain(exc.detail))
            return
        PhotosDialog(o["order_number"], pictures, self).exec()

    @handle_permissions
    def _progress_photos(self):
        o = self._current
        if o:
            ProgressPhotosDialog(self._svc, o, self.can_manage, self).exec()

    @handle_permissions
    def _whatsapp(self):
        o = self._current
        if o:
            webbrowser.open(dues.chat_link(o.get("customer_phone"), dues.order_message(o)))

    def _advance(self):
        o = self._current
        step = NEXT_STEP.get(o["status"]) if o else None
        if not step:
            return
        if step[0] == "delivered" and float(o["balance_due"]) > 0:
            ask = QMessageBox.question(
                self,
                "Balance still due",
                f"{rupees(o['balance_due'])} is still due on {o['order_number']}. Mark it delivered anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ask != QMessageBox.StandardButton.Yes:
                return
        self._svc.set_status(o["id"], step[0])
        self.refresh_data()

    @handle_permissions
    def _cancel(self):
        o = self._current
        if not o:
            return
        reason, ok = QInputDialog.getText(self, "Cancel order", f"Why is {o['order_number']} cancelled?")
        if not ok:
            return
        if len(reason.strip()) < 3:
            QMessageBox.warning(self, "Cancel order", "Please give a short reason.")
            return
        notes = ((o.get("notes") or "") + f"\nCancelled: {reason.strip()}").strip()
        self._svc.set_status(o["id"], "cancelled", notes)
        self.refresh_data()

    @handle_permissions
    def _correct_payment(self, payment: dict):
        o = self._current
        d = EditPaymentDialog(self, payment)
        if o and d.exec() == QDialog.DialogCode.Accepted and d.changes():
            self._svc.update_payment(o["id"], payment["id"], d.changes())
            self.refresh_data()

    @handle_permissions
    def _void_payment(self, payment: dict):
        o = self._current
        d = VoidPaymentDialog(self, payment, o["order_number"] if o else "")
        if o and d.exec() == QDialog.DialogCode.Accepted:
            self._svc.void_payment(o["id"], payment["id"], d.reason_text())
            self.refresh_data()

    @handle_permissions
    def _delete_order(self):
        o = self._current
        if not o:
            return
        ask = QMessageBox.question(
            self,
            "Delete order",
            f"Delete {o['order_number']} for good? Any stock held for it is released.\n\n"
            "Only an order with no payments, bill, jobs or letters can be deleted; otherwise cancel it.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ask == QMessageBox.StandardButton.Yes and self._svc.delete_order(o["id"]):
            self._current = None
            self.refresh_data()

    @handle_permissions
    def _pay(self):
        o = self._current
        if not o:
            return
        d = PaymentDialog(self, o)
        if d.exec() == QDialog.DialogCode.Accepted:
            self._svc.add_payment(o["id"], d.get_data())
            self.refresh_data()

    @handle_permissions
    def _bill(self):
        """Make the order's bill (once) and open its PDF; opening it again is the same button."""
        o = self._current
        if not o:
            return
        invoice = o.get("invoice_number")
        if not invoice:
            ask = QMessageBox.question(
                self,
                "Create the bill",
                f"Make the bill for {o['order_number']}: {rupees(amount_of(o))}?\n\n"
                "Stock is taken off for catalogue pieces, and what the customer has already paid "
                f"({rupees(o['advance_paid'])}) is carried onto the bill. The amount can no longer be "
                "changed afterwards.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ask != QMessageBox.StandardButton.Yes:
                return
            sale = self._make_bill(o)
            if sale is None:
                return
            invoice = sale["invoice_number"]
            self.refresh_data()
        self._show_bill(invoice)

    def _make_bill(self, o: dict) -> dict | None:
        """The bill, or None with the reason shown. Offers to go ahead when stock is short."""
        try:
            return self._svc.invoice(o["id"])
        except APIError as exc:
            if exc.status_code == 400 and "stock" in str(exc).lower():
                again = QMessageBox.question(
                    self,
                    "Not enough in stock",
                    f"{exc}\n\nBill it anyway? Use this when the pieces have already left the workshop; "
                    "the stock count will go below zero until it is corrected.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if again == QMessageBox.StandardButton.Yes:
                    return self._svc.invoice(o["id"], allow_negative_stock=True)
                return None
            QMessageBox.warning(self, "The bill was not made", str(exc))
            return None

    def _show_bill(self, invoice_number: str):
        try:
            SalesService.open_pdf(SalesService().fetch_and_save_pdf(invoice_number))
        except BillPdfError as exc:
            QMessageBox.warning(self, "Bill made, PDF not shown", f"The bill {invoice_number} was made, but its PDF could not be opened.\n\n{exc}")

    @handle_permissions
    def _letter(self):
        o = self._current
        letter = issue_letter(self, "order_confirmation", order=o) if o else None
        if letter:
            show_letter(letter)

    @handle_permissions
    def _care_certificate(self):
        o = self._current
        if not o:
            return
        SalesService.open_pdf(self._svc.save_care_certificate_pdf(o))

    @handle_permissions
    def _edit(self):
        o = self._current
        if not o:
            return
        d = EditOrderDialog(self, o)
        if d.exec() == QDialog.DialogCode.Accepted:
            changes = d.get_data()
            if changes:
                self._svc.update(o["id"], changes)
                self.refresh_data()

    @handle_permissions
    def _online_payments(self, _checked=False):
        d = OnlinePaymentsDialog(self, self._svc.online_payments())
        run_form(d, self._svc.save_online_payments, failed="Could not save the Razorpay setup")

    @handle_permissions
    def _sms_settings(self, _checked=False):
        d = SmsSettingsDialog(self, self._svc.sms_settings(), self._svc.send_test_sms)
        run_form(d, self._svc.save_sms_settings, failed="Could not save the SMS setup")

    @handle_permissions
    def _new(self, _checked=False):
        items = InventoryService().get_items(allow_cached=True) or []
        d = NewOrderDialog(self, items)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        data = d.get_data()
        order = data["order"]
        if data["phone"]:
            order["customer_id"] = CustomerService().ensure_customer(data["name"], data["phone"])
        created = self._svc.create(order)
        if data["advance"] > 0:
            created = self._svc.add_payment(created["id"], {"amount": data["advance"], "method": data["method"], "note": "Advance"})
        self._current = created
        self.status.blockSignals(True)
        self.status.setCurrentIndex(self.status.findData("all"))  # show every order so the new one is certainly listed
        self.status.blockSignals(False)
        self.refresh_data()
