"""
ui/customers_screen.py

Buyers screen — hides UUIDs, user-friendly labels, styled buttons.
"""

import webbrowser

from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QMessageBox,
    QCheckBox,
    QDialog,
    QFormLayout,
    QLineEdit,
    QLabel,
)
from PyQt6.QtCore import Qt

from ui.icons import IconButton
from ui.theme import Theme, Colors, Fonts
from ui.errors import handle_permissions
from services.customer_service import CustomerService
from services.session import Session
from ui.workers import load_async
from ui.forms import run_form, toast
from services import dues, saved_lists
from services.money import inr
from services.sales_service import SalesService


class CustomerDialog(QDialog):
    """Add/Edit buyer form dialog — styled."""

    def __init__(self, parent=None, customer=None):
        super().__init__(parent)
        self.setWindowTitle("Add Buyer" if not customer else "Edit Buyer")
        self.setFixedWidth(420)
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {Colors.BG};
                font-family: '{Fonts.FAMILY}';
            }}
        """)

        layout = QFormLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. Ramesh Kumar")
        self.name_edit.setStyleSheet(Theme.input_style())

        self.phone_edit = QLineEdit()
        self.phone_edit.setPlaceholderText("e.g. 9876543210")
        self.phone_edit.setStyleSheet(Theme.input_style())

        self.address_edit = QLineEdit()
        self.address_edit.setPlaceholderText("e.g. MG Road, Bangalore")
        self.address_edit.setStyleSheet(Theme.input_style())

        if customer:
            self.name_edit.setText(customer.get("name") or "")
            self.phone_edit.setText(customer.get("phone") or "")
            self.address_edit.setText(customer.get("address") or "")

        name_lbl = QLabel("Name *")
        name_lbl.setStyleSheet(Theme.label())
        phone_lbl = QLabel("Phone")
        phone_lbl.setStyleSheet(Theme.label())
        addr_lbl = QLabel("Address")
        addr_lbl.setStyleSheet(Theme.label())

        layout.addRow(name_lbl, self.name_edit)
        layout.addRow(phone_lbl, self.phone_edit)
        layout.addRow(addr_lbl, self.address_edit)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.cancel_btn = IconButton("Cancel")
        self.cancel_btn.setStyleSheet(Theme.btn_secondary())
        self.cancel_btn.clicked.connect(self.reject)

        self.save_btn = IconButton("💾  Save")
        self.save_btn.setStyleSheet(Theme.btn_primary())
        self.save_btn.clicked.connect(self.accept)

        btn_row.addStretch()
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        layout.addRow(btn_row)

    def get_data(self):
        return {
            "name": self.name_edit.text().strip(),
            "phone": self.phone_edit.text().strip(),
            "address": self.address_edit.text().strip(),
        }


class DuesDialog(QDialog):
    """What one buyer owes, bill by bill, with a reminder that opens in WhatsApp (you press send)."""

    def __init__(self, parent, customer: dict, owed: dict):
        super().__init__(parent)
        self._customer, self._owed = customer, owed
        self.setWindowTitle(f"Dues: {customer.get('name', '')}")
        self.setMinimumWidth(480)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(10)
        v.addWidget(QLabel(f"{customer.get('name', '')} owes {inr(owed['owed'])}", styleSheet=Theme.subheading()))
        t = QTableWidget(len(owed["bills"]), 3)
        t.setHorizontalHeaderLabels(["Bill", "Date", "Still to pay"])
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        Theme.style_table(t)
        for r, s in enumerate(owed["bills"]):
            for c, text in enumerate([s.get("invoice_number") or "", str(s.get("created_at") or "")[:10], inr(dues.due_of(s))]):
                t.setItem(r, c, QTableWidgetItem(text))
        v.addWidget(t)
        if any(s.get("balance_due") is None and s.get("payment_status") == "partial" for s in owed["bills"]):
            v.addWidget(QLabel("A part-paid bill is counted in full: this server does not say how much was paid.", styleSheet=f"color: {Colors.TEXT_SECONDARY};"))
        row = QHBoxLayout()
        row.addStretch()
        close = QPushButton("Close")
        close.setStyleSheet(Theme.btn_secondary())
        close.clicked.connect(self.accept)
        self.remind_btn = QPushButton("💬  Remind on WhatsApp")
        self.remind_btn.setStyleSheet(Theme.btn_primary())
        self.remind_btn.clicked.connect(self._remind)
        row.addWidget(close)
        row.addWidget(self.remind_btn)
        v.addLayout(row)

    def link(self) -> str | None:
        return dues.reminder_for(self._customer, self._owed)

    def _remind(self):
        send_reminder(self, self.link())


def send_reminder(parent, link: str | None):
    if not link:
        QMessageBox.information(parent, "Reminder", "This buyer has no usable phone number.")
        return
    webbrowser.open(link)  # opens the chat with the words typed in; nothing is sent until you press send


class CustomersScreen(QWidget):

    def __init__(self):
        super().__init__()
        self._customer_service = CustomerService()
        self._all_customers: list[dict] = []
        self._dues: dict = {}
        self._bills_known = True
        self._unnamed = 0.0
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)

        # Header row
        header_row = QHBoxLayout()
        header = QLabel("Buyers")
        header.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        header_row.addWidget(header)
        header_row.addStretch()

        self.add_btn = IconButton("➕  Add Buyer")
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setStyleSheet(Theme.btn_primary())
        self.add_btn.clicked.connect(self.add_customer)
        header_row.addWidget(self.add_btn)

        # RBAC: Hide add button for unauthorized roles
        self._can_edit = Session.can("sales:customer:write")
        self.add_btn.setVisible(self._can_edit)

        layout.addLayout(header_row)

        # Search
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search buyers by name or phone...")
        self.search_input.setStyleSheet(Theme.input_style())
        self.search_input.textChanged.connect(self._filter_table)
        layout.addWidget(self.search_input)

        self.owing_box = QCheckBox("Only those who owe money, longest unpaid first")
        self.owing_box.toggled.connect(lambda _: self._filter_table(self.search_input.text()))
        self.owing_box.setVisible(Session.can("sales:sale:read"))
        layout.addWidget(self.owing_box)
        self.owing_note = QLabel(wordWrap=True, styleSheet=f"color: {Colors.TEXT_SECONDARY};")
        self.owing_note.hide()
        layout.addWidget(self.owing_note)

        self.saved_note = QLabel(wordWrap=True, styleSheet=f"color: {Colors.ORANGE};")
        self.saved_note.hide()
        layout.addWidget(self.saved_note)

        # Table — NO UUID ID column, NO "Created At"
        self.table = QTableWidget()

        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(["Name", "Phone", "Address", "Owes", "Open since", "Actions"])

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(5, 250)

        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        Theme.style_table(self.table)

        layout.addWidget(self.table)

    def _fetch(self):
        """The buyers, and the bills (to show who owes what)."""
        customers = self._customer_service.get_all_or_saved()
        try:
            sales = SalesService().get_sales() if Session.can("sales:sale:read") else []
        except Exception:  # offline or refused: the list still shows, without the dues
            sales = None
        return customers, sales

    @handle_permissions
    def refresh_data(self):
        self._show_customers(self._fetch())

    def refresh_async(self):
        """Same as refresh_data, but the list is fetched in the background."""
        load_async(self, self._fetch, self._show_customers)

    def _show_customers(self, data):
        customers, sales = data if isinstance(data, tuple) else (data, [])
        saved_at = self._customer_service.saved_at
        self.saved_note.setText(f"{saved_lists.note(saved_at)} Money owed is not shown." if saved_at else "")
        self.saved_note.setVisible(bool(saved_at))
        self._bills_known = sales is not None and not saved_at
        # ponytail: get_sales stops at the newest 1000 bills; ask the server for dues when a shop passes that
        self._dues = dues.dues_by_customer(sales or [])
        self._unnamed = sum(dues.due_of(s) for s in sales or [] if not s.get("customer_id"))
        self._all_customers = customers or []
        self._filter_table(self.search_input.text())

    def _populate_table(self, customers: list[dict]):
        self.table.setRowCount(0)
        for row, c in enumerate(customers):
            self.table.insertRow(row)
            self.table.setRowHeight(row, 42)
            self.table.setItem(row, 0, QTableWidgetItem(c["name"]))
            self.table.setItem(row, 1, QTableWidgetItem(c.get("phone", "") or ""))
            self.table.setItem(row, 2, QTableWidgetItem(c.get("address", "") or ""))
            owed = self._dues.get(str(c.get("id")))
            owes = QTableWidgetItem(inr(owed["owed"]) if owed else "")
            owes.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if owed:
                owes.setForeground(Qt.GlobalColor.darkRed)
            self.table.setItem(row, 3, owes)
            self.table.setItem(row, 4, QTableWidgetItem(f"{owed['days']} days" if owed else ""))

            # Action buttons — compact style for table cells
            actions = QWidget()
            actions_layout = QHBoxLayout(actions)
            actions_layout.setContentsMargins(4, 4, 4, 4)
            actions_layout.setSpacing(6)

            edit_btn = IconButton("✏️ Edit")
            edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            edit_btn.setFixedHeight(28)
            edit_btn.setStyleSheet(Theme.btn_table_action())
            edit_btn.clicked.connect(lambda _, cust=c: self.edit_customer(cust))

            del_btn = IconButton("🗑️")
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.setFixedSize(36, 28)
            del_btn.setStyleSheet(f"""
                QPushButton {{
                    color: {Colors.RED};
                    border: 1px solid {Colors.BORDER};
                    border-radius: 4px;
                    padding: 2px;
                    background: {Colors.CARD_BG};
                }}
                QPushButton:hover {{
                    background: {Colors.ERROR_BG};
                }}
            """)
            del_btn.clicked.connect(lambda _, cust=c: self.delete_customer(cust))

            if owed and self.owing_box.isChecked():
                remind_btn = IconButton("💬 Remind")
                remind_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                remind_btn.setFixedHeight(28)
                remind_btn.setStyleSheet(Theme.btn_table_action())
                remind_btn.clicked.connect(lambda _, cust=c, o=owed: send_reminder(self, dues.reminder_for(cust, o)))
                actions_layout.addWidget(remind_btn)
            if owed:
                due_btn = IconButton("💬 Dues")
                due_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                due_btn.setFixedHeight(28)
                due_btn.setStyleSheet(Theme.btn_table_action())
                due_btn.setToolTip("Unpaid bills and a WhatsApp reminder")
                due_btn.clicked.connect(lambda _, cust=c, o=owed: self.show_dues(cust, o))
                actions_layout.addWidget(due_btn)
            if self._can_edit and not self.owing_box.isChecked():
                actions_layout.addWidget(edit_btn)
                if Session.can("sales:customer:delete"):
                    actions_layout.addWidget(del_btn)

            self.table.setCellWidget(row, 5, actions)

    def show_dues(self, customer: dict, owed: dict):
        """The buyer's unpaid bills, and a WhatsApp reminder to send them."""
        DuesDialog(self, customer, owed).exec()

    def _filter_table(self, text: str):
        query = text.strip().lower()
        rows = self._all_customers
        owing_only = self.owing_box.isChecked()
        if owing_only:
            rows = dues.owing(rows, self._dues)
            self.owing_note.setText(self._owing_words(rows))
        self.owing_note.setVisible(owing_only)
        if query:
            rows = [c for c in rows if query in c["name"].lower() or query in (c.get("phone", "") or "")]
        self._populate_table(rows)

    def _owing_words(self, rows: list[dict]) -> str:
        if not self._bills_known:
            return "The bills could not be loaded, so who owes is not known. Try again with internet."
        total = sum(self._dues[str(c.get("id"))]["owed"] for c in rows)
        words = f"{len(rows)} buyer{'' if len(rows) == 1 else 's'} owe{'s' if len(rows) == 1 else ''} {inr(total)}."
        if self._unnamed > 0:
            words += f" Another {inr(self._unnamed)} is on bills with no buyer."
        return words

    @handle_permissions
    def add_customer(self):
        dialog = CustomerDialog(self)
        if run_form(dialog, lambda data: self._customer_service.create(**data), [(dialog.name_edit, "Name")], "Could not add the buyer"):
            toast(self, "Buyer added")
            self.refresh_data()

    @handle_permissions
    def edit_customer(self, customer: dict):
        dialog = CustomerDialog(self, customer)
        if run_form(
            dialog, lambda data: self._customer_service.update(str(customer["id"]), **data),
            [(dialog.name_edit, "Name")], "Could not update the buyer",
        ):
            toast(self, "Buyer updated")
            self.refresh_data()

    @handle_permissions
    def delete_customer(self, customer: dict):
        confirm = QMessageBox.question(
            self,
            "Confirm Delete",
            f"Are you sure you want to delete {customer['name']}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm == QMessageBox.StandardButton.Yes:
            if self._customer_service.delete(str(customer["id"])):
                QMessageBox.information(self, "Buyer deleted", "Buyer deleted.")
                self.refresh_data()
            else:
                QMessageBox.critical(self, "Error", "Failed to delete buyer.")
