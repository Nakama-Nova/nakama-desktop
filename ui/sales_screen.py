"""
ui/sales_screen.py

Billing POS screen — simplified for non-technical users.
- "Item ID" column hidden (users don't need UUIDs)
- Labels: "Buyer Phone", "Buyer Name"
- Button text: "✅ Create Bill"
- Remove item button per row
"""

import uuid

import requests
from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QMessageBox,
    QSpinBox,
    QDoubleSpinBox,
    QComboBox,
    QCompleter,
    QComboBox,
    QFrame,
    QScrollArea,
)
from PyQt6.QtCore import Qt, QStringListModel, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut


from ui.icons import IconButton
from services import demolition_service as ds
from ui.recovered_line_dialog import RecoveredLineDialog
from ui.timber_line_dialog import TimberLineDialog
from services import timber_bill as tb
from ui.theme import Theme, Colors, Fonts
from ui.components.place_picker import PlacePicker, fetch_places, selling_places
from ui.errors import handle_permissions
from ui.sales_history_screen import METHODS, is_cancelled
from ui.receipt_dialog import ReceiptDialog, send_on_whatsapp, shop_details
from ui.eway_dialog import may_need_eway
from ui.receipt_render import receipt_from_sale
from ui.workers import load_async, run_async
from ui.components.glass import AsyncWorker, GlassCard, ResponsiveSplitWorkspace, ScrollableGlassPanel
from ui.theme import tabular, tabular_font
from services.api_client import ForbiddenError
from services.sales_service import BillPdfError, SalesService
from services.session import Session
from services.smart_search import smart_score
from services.card_service import looks_like_card
from services.till_service import OPEN_ACTION, TillService
from services.customer_service import CustomerService
from services.inventory_service import InventoryService
from ui.components.scanner_listener import BarcodeScannerListener
from services.event_bus import EventBus, SALE_CREATED
from services import app_settings, i18n
from services.money import inr
from services.upi import valid_vpa
from services import gst
from services.billing import change_or_balance, discount_amount, payment_status, received_total


class QtyStepper(QFrame):
    """[ - 2 + ]: a quantity the counter can change with one tap, instead of a tiny spin box."""

    valueChanged = pyqtSignal(int)

    def __init__(self, value: int = 1, maximum: int = 9999):
        super().__init__()
        self._value, self._max = value, maximum
        self.setObjectName("qty")
        self.setFixedHeight(32)
        self.setStyleSheet(
            f"QFrame#qty {{ background: {Colors.CARD_BG}; border: 1px solid {Colors.INPUT_BORDER}; border-radius: 6px; }}"
            f"QFrame#qty QPushButton {{ background: transparent; border: none; color: {Colors.TEXT_SECONDARY};"
            f" font-size: 16px; min-width: 28px; max-width: 28px; }}"
            f"QFrame#qty QPushButton:hover {{ background: {Colors.SIDEBAR_HOVER}; color: {Colors.TEXT_PRIMARY}; }}"
            f"QFrame#qty QLabel {{ border: none; background: transparent; font-weight: 700; color: {Colors.TEXT_PRIMARY}; }}"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.minus = QPushButton("\u2212")
        self.minus.setToolTip("One less")
        self.minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.minus.clicked.connect(lambda: self.setValue(self._value - 1))
        self.label = QLabel(str(value))
        tabular(self.label)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setMinimumWidth(34)
        self.plus = QPushButton("+")
        self.plus.setToolTip("One more")
        self.plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.plus.clicked.connect(lambda: self.setValue(self._value + 1))
        for w in (self.minus, self.label, self.plus):
            row.addWidget(w)

    def value(self) -> int:
        return self._value

    def setValue(self, value: int) -> None:
        value = max(1, min(self._max, int(value)))
        if value != self._value:
            self._value = value
            self.label.setText(str(value))
            self.valueChanged.emit(value)


class CartItem:
    __slots__ = ("item_id", "name", "price", "gst_pct", "quantity", "timber")

    def __init__(
        self, item_id: str, name: str, price: float, gst_pct: float, quantity: int = 1, timber: dict | None = None
    ):
        self.item_id = item_id
        self.name = name
        self.price = price
        self.gst_pct = gst_pct
        self.quantity = quantity
        # a line with its own money: timber from a lot (timber_line_dialog) or something
        # recovered from a demolished building (recovered_line_dialog)
        self.timber = timber

    @property
    def base(self) -> float:
        """Before GST: price x quantity, or for timber the rate x billed units plus any charge."""
        return self.timber["base"] if self.timber else self.price * self.quantity

    @property
    def line_total(self) -> float:
        return self.base * (1 + self.gst_pct / 100)


class SalesScreen(QWidget):
    # The id of the bill being rung up (see _client_id_for_cart).
    _bill_key = None
    _bill_client_id = None
    """Billing / POS screen."""

    COL_NAME = 0
    COL_PRICE = 1
    COL_QTY = 2
    COL_GST = 3
    COL_TOTAL = 4
    COL_REMOVE = 5

    def __init__(self):
        super().__init__()
        self._sales_service = SalesService()
        self._customer_service = CustomerService()
        self._inventory_service = InventoryService()
        self._all_items: list[dict] = []
        self._cart: list[CartItem] = []
        self._held: dict = {}  # item id -> units set aside for confirmed orders

        self.setStyleSheet(Theme.content_bg())
        self._build_ui()
        # items load when the screen is first opened (refresh_data), not while the
        # window is still being built, so starting the app never waits on the server

    def _build_ui(self):
        """Counter layout: items on the left, the buyer and the bill's total always in view on
        the right, so Create bill never scrolls away."""
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 24, 32, 24)
        root.setSpacing(12)

        header = QLabel("New bill")
        header.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        root.addWidget(header)
        hint = QLabel("Search or scan to add items. The server numbers the bill once it is saved.")
        hint.setStyleSheet(f"font-size: {Fonts.BODY}px; color: {Colors.TEXT_SECONDARY};")
        root.addWidget(hint)

        # ── Left: add items, then the lines of the bill (a glass card) ──
        items_card = GlassCard(padding=(16, 16, 16, 16), spacing=12, lift=False)
        left = items_card.body

        item_row = QHBoxLayout()
        item_row.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Smart search by name, wood, category, or scan tag")
        self.search_input.setStyleSheet(Theme.input_style())
        self.search_input.setMinimumHeight(40)
        self._completer = QCompleter()
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.search_input.setCompleter(self._completer)
        self.search_input.textChanged.connect(self._update_smart_completer)
        self.search_input.returnPressed.connect(self._add_item_to_cart)
        self._scanner = BarcodeScannerListener(self, ignore_widgets=(self.search_input,))
        self._scanner.scanned.connect(self._on_barcode_scanned)
        if i18n.language() == "en":
            item_row.addWidget(self.search_input, 1)
        else:  # longer button words leave the search box no room on a small screen
            left.addWidget(self.search_input)

        add_btn = IconButton("Add item")
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setMinimumHeight(40)
        add_btn.setStyleSheet(Theme.btn("primary", "md"))
        add_btn.clicked.connect(self._add_item_to_cart)
        item_row.addWidget(add_btn)
        self.timber_btn = IconButton("Add timber")
        self.timber_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.timber_btn.setMinimumHeight(40)
        self.timber_btn.setStyleSheet(Theme.btn("secondary", "md", outline=True))
        self.timber_btn.clicked.connect(self._add_timber)
        item_row.addWidget(self.timber_btn)
        self.recovered_btn = IconButton("Add recovered")
        self.recovered_btn.setToolTip("Doors, teak, scrap and other things taken out of a demolished building")
        self.recovered_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recovered_btn.setMinimumHeight(40)
        self.recovered_btn.setStyleSheet(Theme.btn("secondary", "md", outline=True))
        self.recovered_btn.clicked.connect(self._add_recovered)
        item_row.addWidget(self.recovered_btn)
        left.addLayout(item_row)

        # The last few products put on a bill here, one tap to add again
        self.recent_row = QWidget()
        recent_layout = QHBoxLayout(self.recent_row)
        recent_layout.setContentsMargins(0, 0, 0, 0)
        recent_layout.setSpacing(8)
        recent_label = QLabel("Recently sold")
        recent_label.setStyleSheet(f"font-size: {Fonts.BODY_SM}px; color: {Colors.TEXT_MUTED};")
        recent_layout.addWidget(recent_label)
        self._recent_layout = recent_layout
        self.recent_row.hide()
        left.addWidget(self.recent_row)

        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(
            ["Item", "Price", "Qty", "GST", "Amount", ""]
        )
        for col, tip in ((1, "Price before GST"), (4, "Amount with GST")):
            self.table.horizontalHeaderItem(col).setToolTip(tip)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(self.COL_NAME, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(self.COL_REMOVE, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(self.COL_REMOVE, 52)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        Theme.style_table(self.table)
        # Sized by the column modes above, not by the generic column-shrinking: on a narrow window
        # the item name gives way (it is cut with ...), the money and the quantity never are.
        self.table.setProperty("elastic", True)
        self.table.setStyleSheet(
            self.table.styleSheet() + "QTableWidget { background: transparent; border: none; }"
        )
        left.addWidget(self.table, 1)

        # ── Right: buyer, totals, Create bill. The details scroll; the total and the buttons stay
        # pinned under them (a ScrollableGlassPanel), so Create bill is never out of view. Beside the
        # items on a wide window, under them on a narrow one (a ResponsiveSplitWorkspace). ──
        panel = ScrollableGlassPanel()
        col = panel.body
        foot = panel.footer
        self.workspace = ResponsiveSplitWorkspace(items_card, panel)
        root.addWidget(self.workspace, 1)

        buyer_lbl = QLabel("Buyer")
        buyer_lbl.setStyleSheet(Theme.subheading())
        col.addWidget(buyer_lbl)
        self.phone_input = QLineEdit()
        self.phone_input.setPlaceholderText("Phone number")
        self.phone_input.setStyleSheet(Theme.input_style())
        self.phone_input.setMinimumHeight(38)
        col.addWidget(self.phone_input)
        self.customer_input = QLineEdit()
        self.customer_input.setPlaceholderText("Name (fills in when the phone is found)")
        self.customer_input.setStyleSheet(Theme.input_style())
        self.customer_input.setMinimumHeight(38)
        col.addWidget(self.customer_input)
        self.gstin_input = QLineEdit()
        self.gstin_input.setPlaceholderText("Buyer's GSTIN (only for a business buyer)")
        self.gstin_input.setStyleSheet(Theme.input_style())
        self.gstin_input.setMinimumHeight(38)
        self.gstin_input.setMaxLength(15)
        self.gstin_input.textChanged.connect(self._gstin_changed)
        col.addWidget(self.gstin_input)
        self.gstin_note = QLabel("")
        self.gstin_note.setWordWrap(True)
        self.gstin_note.setVisible(False)
        col.addWidget(self.gstin_note)
        self.search_btn = IconButton("Find buyer by phone")
        self.search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_btn.setStyleSheet(Theme.btn("secondary", "sm", outline=True))
        self.search_btn.clicked.connect(self._handle_customer_lookup)
        col.addWidget(self.search_btn)
        self.buyer_note = QLabel("")
        self.buyer_note.setWordWrap(True)
        self.buyer_note.hide()
        col.addWidget(self.buyer_note)

        # Where the goods go decides the tax: shown only once the shop has a GSTIN
        self.state_box = QWidget()
        state_col = QVBoxLayout(self.state_box)
        state_col.setContentsMargins(0, 0, 0, 0)
        state_lbl = QLabel("Goods going to")
        state_lbl.setStyleSheet(f"font-size: {Fonts.BODY}px; color: {Colors.TEXT_SECONDARY};")
        self.state_pick = QComboBox()
        self.state_pick.setStyleSheet(Theme.input_style())
        state_col.addWidget(state_lbl)
        state_col.addWidget(self.state_pick)
        self.state_box.setVisible(False)
        col.addWidget(self.state_box)

        # Where the bill is sold from: shown only when more than one place can sell
        self.place_box = QWidget()
        place_col = QVBoxLayout(self.place_box)
        place_col.setContentsMargins(0, 0, 0, 0)
        place_col.setSpacing(4)
        place_lbl = QLabel("Sold from")
        place_lbl.setStyleSheet(Theme.label())
        self.place_pick = PlacePicker("sale")
        place_col.addWidget(place_lbl)
        place_col.addWidget(self.place_pick)
        self.place_box.setVisible(False)
        col.addWidget(self.place_box)
        # A reminder, never a block: a counter with a till and no open shift is told so
        self.till_hint = QLabel()
        self.till_hint.setWordWrap(True)
        self.till_hint.setStyleSheet(f"color: {Colors.WARNING};")
        self.till_hint.setVisible(False)
        col.addWidget(self.till_hint)
        self.counter_btn = IconButton("Counter mode (F11)")
        self.counter_btn.setToolTip("Full screen for the till: F11 or Esc to leave. Ctrl+2 New Bill, Ctrl+3 Till.")
        self.counter_btn.setStyleSheet(Theme.btn("secondary", "sm", outline=True))
        self.counter_btn.clicked.connect(lambda _c=False: self.counter_mode_requested.emit())
        col.addWidget(self.counter_btn)
        self.place_pick.currentIndexChanged.connect(lambda _i: self._till_hint_refresh())

        col.addSpacing(6)
        self.subtotal_lbl = self._money_row(col, "Subtotal")
        self.cgst_lbl = self._money_row(col, "CGST")
        self.sgst_lbl = self._money_row(col, "SGST")
        self.igst_lbl = self._money_row(col, "IGST")
        self._show_tax_rows(False)
        self.state_pick.currentIndexChanged.connect(lambda _i: self._update_totals())
        self.phone_input.textChanged.connect(lambda _t: self._update_totals())

        # Discount: rupees or per cent off the bill total (the server takes the rupees off items + GST)
        drow = QHBoxLayout()
        drow_lbl = QLabel("Give discount")
        drow_lbl.setStyleSheet(f"font-size: {Fonts.BODY}px; color: {Colors.TEXT_SECONDARY};")
        self.discount_in = QDoubleSpinBox()
        self.discount_in.setRange(0, 10_000_000)
        self.discount_in.setDecimals(2)
        self.discount_in.setStyleSheet(Theme.input_style())
        self.discount_in.valueChanged.connect(self._update_totals)
        self.discount_kind = QComboBox()
        self.discount_kind.addItem("₹", "amount")
        self.discount_kind.addItem("%", "percent")
        self.discount_kind.setStyleSheet(Theme.input_style())
        self.discount_kind.currentIndexChanged.connect(self._update_totals)
        drow.addWidget(drow_lbl)
        drow.addWidget(self.discount_in, 1)
        drow.addWidget(self.discount_kind)
        col.addLayout(drow)
        self.discount_lbl = self._money_row(col, "Discount")

        total_row = QHBoxLayout()
        total_name = QLabel("Total")
        total_name.setStyleSheet(f"font-size: {Fonts.BODY}px; font-weight: 600; color: {Colors.TEXT_SECONDARY};")
        self.grandtotal_lbl = QLabel(inr(0))
        self.grandtotal_lbl.setStyleSheet(
            f"font-size: 30px; font-weight: 700; color: {Colors.TEXT_PRIMARY};"
        )
        self.grandtotal_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tabular(self.grandtotal_lbl)
        total_row.addWidget(total_name)
        total_row.addWidget(self.grandtotal_lbl, 1)
        foot.addLayout(total_row)

        # How the buyer paid. Cash is the usual counter sale; "Not paid yet" leaves the bill open.
        pay_lbl = QLabel("Paid by")
        pay_lbl.setStyleSheet(Theme.label())
        col.addWidget(pay_lbl)
        self.pay_pick = QComboBox()
        for label, value in METHODS:
            self.pay_pick.addItem(label, value)
        self.pay_pick.addItem("Not paid yet", None)
        self.pay_pick.setCurrentIndex(self._default_payment_index())
        self.pay_pick.setStyleSheet(Theme.input_style())
        self.pay_pick.setMinimumHeight(38)
        col.addWidget(self.pay_pick)
        rrow = QHBoxLayout()
        rrow_lbl = QLabel("Received")
        rrow_lbl.setStyleSheet(f"font-size: {Fonts.BODY}px; color: {Colors.TEXT_SECONDARY};")
        self.received_in = QDoubleSpinBox()
        self.received_in.setRange(0, 10_000_000)
        self.received_in.setDecimals(2)
        self.received_in.setPrefix("₹")
        self.received_in.setStyleSheet(Theme.input_style())
        self.received_in.valueChanged.connect(self._received_changed)
        self.pay_pick.currentIndexChanged.connect(self._pay_pick_changed)
        self.upi_btn = IconButton("Show UPI QR")
        self.upi_btn.setStyleSheet(Theme.btn("secondary", "sm", outline=True))
        self.upi_btn.setVisible(False)
        self.upi_btn.clicked.connect(self._show_upi)
        col.addWidget(self.upi_btn)
        self.razorpay_btn = IconButton("Take by Razorpay")
        self.razorpay_btn.setToolTip("Cards, UPI and net banking. Shows a QR and makes the bill once paid. Razorpay charges a fee.")
        self.razorpay_btn.setStyleSheet(Theme.btn("secondary", "sm", outline=True))
        self.razorpay_btn.setVisible(False)  # shown once the server says online payments are on
        self.razorpay_btn.clicked.connect(self._take_razorpay)
        col.addWidget(self.razorpay_btn)
        rrow.addWidget(rrow_lbl)
        rrow.addWidget(self.received_in, 1)
        col.addLayout(rrow)
        self.split_box = QVBoxLayout()
        col.addLayout(self.split_box)
        self.split_btn = QPushButton("➕  Split payment (another method)")
        self.split_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.split_btn.setStyleSheet(Theme.btn("secondary", "sm", outline=True))
        self.split_btn.clicked.connect(self._add_split_row)
        col.addWidget(self.split_btn)
        self.pay_note = QLabel("")
        self.pay_note.setStyleSheet(f"font-size: {Fonts.BODY}px; font-weight: 600;")
        self.pay_note.setAlignment(Qt.AlignmentFlag.AlignRight)
        col.addWidget(self.pay_note)

        self.invoice_btn = IconButton("Create bill")
        self.invoice_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.invoice_btn.setMinimumHeight(48)
        self.invoice_btn.setStyleSheet(Theme.btn("primary", "lg"))
        self.invoice_btn.clicked.connect(self._generate_invoice)
        self.invoice_btn.setToolTip("Ctrl+Enter")
        foot.addWidget(self.invoice_btn)

        # Quiet on purpose: next to Create bill it must not be the easy button to hit
        self.clear_btn = IconButton("Clear bill")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {Colors.TEXT_SECONDARY};"
            f" font-size: {Fonts.BODY}px; padding: 6px; }}"
            f"QPushButton:hover {{ color: {Colors.RED}; }}"
        )
        self.clear_btn.clicked.connect(self._clear_cart)
        foot.addWidget(self.clear_btn)

        # Quiet too: a paper receipt (80 mm roll, A5, A4) of the bill just made, even a provisional one made offline
        self.receipt_btn = IconButton("🧾  Print last receipt")
        self.receipt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.receipt_btn.setStyleSheet(self.clear_btn.styleSheet().replace(Colors.RED, Colors.TEXT_PRIMARY))
        self.receipt_btn.setEnabled(False)
        self.receipt_btn.clicked.connect(self._print_last_receipt)
        foot.addWidget(self.receipt_btn)

        self.whatsapp_btn = IconButton("💬  Send last bill on WhatsApp")
        self.whatsapp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.whatsapp_btn.setStyleSheet(self.receipt_btn.styleSheet())
        self.whatsapp_btn.setEnabled(False)
        self.whatsapp_btn.clicked.connect(self._send_last_bill)
        foot.addWidget(self.whatsapp_btn)

        self._bill_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        self._bill_shortcut.activated.connect(self._generate_invoice)

        # ── RBAC Enforcement ──────────────────────────
        self._enforce_rbac()

    @staticmethod
    def _money_row(layout, name: str) -> QLabel:
        """A 'Subtotal ........ amount' line; returns the amount label."""
        row = QHBoxLayout()
        label = QLabel(name)
        label.setStyleSheet(f"font-size: {Fonts.BODY}px; color: {Colors.TEXT_SECONDARY};")
        value = QLabel(inr(0))
        value.setStyleSheet(f"font-size: {Fonts.BODY}px; color: {Colors.TEXT_PRIMARY};")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tabular(value)
        row.addWidget(label)
        row.addWidget(value, 1)
        layout.addLayout(row)
        value.title = label  # to hide the whole line
        return value

    def _enforce_rbac(self):
        from services.session import Session

        self.recovered_btn.setVisible(bool(Session.can(ds.WRITE)))
        # Acharis and Workers cannot create bills
        can_bill = Session.can("sales:sale:create")

        # self.btn_new_bill.setEnabled(can_bill) # This button doesn't exist in SalesScreen
        self.search_btn.setEnabled(can_bill)

        if not can_bill:
            self.subtitle_lbl = QLabel("You do not have permission to create bills.")
            self.subtitle_lbl.setStyleSheet(
                f"color: {Colors.RED}; font-size: {Fonts.BODY}px;"
            )
            self.layout().insertWidget(1, self.subtitle_lbl)

    # ------------------------------------------------------------------
    # Data Loading
    # ------------------------------------------------------------------
    @handle_permissions
    def _load_items(self):
        self._apply_items(self._inventory_service.get_items(allow_cached=True))

    def _apply_items(self, items):
        if not items:
            return
        self._all_items = items
        self._show_recent()
        names = [item["name"] for item in items] + [item["sku"] for item in items if item.get("sku")]
        self._completer.setModel(QStringListModel(names))

    def refresh_data(self):
        self._load_items()
        load_async(self, self._fetch_context, self._show_context)
        self._load_tax_state()
        self._load_razorpay()

    def refresh_async(self, _checked=False):
        """The items (the last saved list when offline), the places and the holds, all in the
        background: the window never waits for the server."""
        load_async(self, self._fetch_context, self._show_context)
        self._load_tax_state()
        self._load_razorpay()

    # ------------------------------------------------------------------
    # Razorpay at the counter
    # ------------------------------------------------------------------
    _counter_paid: dict | None = None  # money Razorpay already has for the bill on screen

    def _load_razorpay(self):
        run_async(self._sales_service.razorpay_on, lambda on: self.razorpay_btn.setVisible(on is True), lambda _e: None)

    @handle_permissions
    def _take_razorpay(self, _checked=False):
        if self._bill_in_flight or not self._ready_to_bill():
            return
        if self._split_rows:
            QMessageBox.information(self, "Razorpay", "Razorpay takes the whole bill. Remove the split payment first.")
            return
        if not self._sales_service.is_online():
            QMessageBox.information(self, "Razorpay", "Razorpay needs an internet connection.")
            return
        total = round(self._total, 2)
        started = self._sales_service.counter_start(total)
        if started["paid"]:  # taken earlier, and no bill was made from it
            answer = QMessageBox.question(
                self, "Already paid",
                f"Razorpay already has {inr(total)} ({started['payment_id']}) with no bill made for it.\n\n"
                "Use it for this bill?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            paid = started
        else:
            if not started.get("url"):
                QMessageBox.warning(self, "Razorpay", "Razorpay did not return a payment link URL.")
                return
            from ui.razorpay_dialog import RazorpayDialog

            dialog = RazorpayDialog(self, started, self._sales_service)
            dialog.exec()
            paid = dialog.paid
        if paid:
            self._counter_paid = {"id": paid["id"], "total": self._total}
            self._generate_invoice()

    # ------------------------------------------------------------------
    # IGST: goods going to another state
    # ------------------------------------------------------------------
    _shop_state: str | None = None
    _buyer_gstin: tuple = ("", "")  # (phone, GSTIN) of the buyer last looked up

    def _load_tax_state(self):
        # offline or an older server: keep what was known
        run_async(self._sales_service.tax_state, self._show_tax_state, lambda _e: None)

    def _show_tax_state(self, data: dict):
        self._shop_state = (data or {}).get("shop_state")
        chosen = self.state_pick.currentData()
        self.state_pick.blockSignals(True)
        self.state_pick.clear()
        self.state_pick.addItem("", None)
        for code, name in sorted(gst.STATES.items(), key=lambda kv: kv[1]):
            if code <= "38":
                self.state_pick.addItem(name, code)
        self.state_pick.setCurrentIndex(max(0, self.state_pick.findData(chosen)))
        self.state_pick.blockSignals(False)
        self.state_box.setVisible(bool(self._shop_state))
        self._update_totals()

    def _supply_away(self) -> bool:
        """Will this bill carry IGST? The server decides; this shows the same beforehand."""
        if not self._shop_state:
            return False
        phone, known = self._buyer_gstin
        gstin = gst.clean(self.gstin_input.text()) or (known if phone == self.phone_input.text().strip() else "")
        automatic = gstin[:2] if gstin[:2] in gst.STATES else self._shop_state
        if self.state_pick.count():
            self.state_pick.setItemText(0, f"Automatic: {gst.STATES.get(automatic, automatic)}")
        return (self.state_pick.currentData() or automatic) != self._shop_state

    def _show_tax_rows(self, away: bool):
        for value, shown in ((self.cgst_lbl, not away), (self.sgst_lbl, not away), (self.igst_lbl, away)):
            value.setVisible(shown)
            value.title.setVisible(shown)

    def _fetch_context(self):
        return self._inventory_service.get_items(allow_cached=True), fetch_places(), self._inventory_service.held()

    def _show_context(self, data):
        items, places, held = data
        self._apply_items(items)
        self._show_places(places)
        if held is not None:  # unreadable: keep what was known
            self._held = held

    def _sellable_now(self, item_data: dict) -> int | None:
        """What can be sold of this item now (the shelf minus what is held for confirmed orders),
        or None when nothing is held. The server is the judge; this only explains it early."""
        held = int(self._held.get(str(item_data["id"]), 0))
        if not held:
            return None
        return int(item_data.get("current_stock") or 0) - held

    def _show_places(self, places):
        """Ask where a bill is sold from only when there is a choice; with one shop the server
        fills it in. A failed read (None) leaves the picker as it was."""
        if places is None:
            return
        sellers = selling_places(places)
        self.place_pick.set_places(sellers)
        self.place_box.setVisible(len(sellers) >= 2)
        self._sellers = sellers
        self._till_hint_refresh()

    def _till_target(self) -> dict | None:
        """The counter this bill will be rung at, when it has a till this person may open."""
        sellers = getattr(self, "_sellers", [])
        pid = self._sold_from()
        place = next((p for p in sellers if p["id"] == pid), None) if pid else (sellers[0] if len(sellers) == 1 else None)
        if place and place.get("has_till") and Session.can(OPEN_ACTION, place["id"]):
            return place
        return None

    def _till_hint_refresh(self) -> None:
        place = self._till_target()
        if place is None:
            self.till_hint.setVisible(False)
            return
        run_async(
            lambda: TillService().current(place["id"]),
            lambda shift, p=place: self._till_hint_show(p, shift),
            lambda _e: self.till_hint.setVisible(False),
        )

    def _till_hint_show(self, place: dict, shift) -> None:
        if self._till_target() != place:
            return  # the place changed while we asked
        must = place.get("require_till")
        self.till_hint.setText(
            f"No till is open at {place['name']}. "
            + ("Bills here are refused until you open it on the Till page." if must else "Open it on the Till page so today's cash adds up.")
        )
        self.till_hint.setVisible(shift is None)

    def _sold_from(self) -> str | None:
        return self.place_pick.place_id() if not self.place_box.isHidden() else None

    # ------------------------------------------------------------------
    # Customer lookup
    # ------------------------------------------------------------------
    def _handle_customer_lookup(self, _checked=False):
        """Find the buyer by phone, on a worker thread: the button says it is looking, the window
        stays alive, and the answer is used only if the phone on screen is still the one asked about."""
        phone = self.phone_input.text().strip()
        if not phone:
            QMessageBox.warning(self, "Missing Info", "Please enter a phone number.")
            return
        worker = AsyncWorker(lambda: self._customer_service.search_by_phone(phone), self)
        worker.loading.connect(self._lookup_loading)
        worker.success.connect(lambda customer, p=phone: self._lookup_done(p, customer))
        worker.error.connect(lambda exc, p=phone: self._lookup_failed(p, exc))
        self._lookup_worker = worker  # keeps it alive until it answers
        worker.start()

    def _lookup_loading(self, on: bool) -> None:
        self.search_btn.setEnabled(not on)
        self.search_btn.setText("Finding…" if on else "Find buyer by phone")

    def _lookup_failed(self, phone: str, exc) -> None:
        if self.phone_input.text().strip() != phone:
            return
        if isinstance(exc, ForbiddenError):
            QMessageBox.warning(self, "Access Denied", "You don’t have permission to perform this action.")
        elif isinstance(exc, requests.RequestException) and (saved := self._customer_service.saved_by_phone(phone)):
            self._lookup_done(phone, saved)
            self._note(f"{saved.get('name')} is already a buyer (from the saved list, no connection).", "good")
        else:  # no connection (or the server would not say): the sale carries on with a typed name
            self._note("Can't look up buyers while offline. Type the name; it is saved with the bill.", "muted")
        self.customer_input.setFocus()

    def _lookup_done(self, phone: str, customer) -> None:
        if self.phone_input.text().strip() != phone:
            return
        self._buyer_gstin = (phone, gst.clean((customer or {}).get("gstin")))
        self._update_totals()
        if customer:
            name = customer.get("name", "")
            self.customer_input.setText(name)
            self._note(f"{name} is already a buyer.", "good")
            customer_id = customer.get("id")
            if customer_id:  # how many bills they have had, without holding up the sale
                run_async(
                    lambda: SalesService().get_sales(customer_id=str(customer_id)),
                    lambda sales, n=name, p=phone: self._show_history(n, p, sales),
                    lambda _exc: None,
                )
        else:
            self._note("No buyer has this number yet. The name you type is saved as a new buyer.", "warn")
            self.customer_input.setFocus()

    def _note(self, text: str, tone: str) -> None:
        """A line under the buyer fields, instead of a pop-up in the middle of a sale."""
        colour = {"good": Colors.SUCCESS, "warn": Colors.ORANGE, "muted": Colors.TEXT_MUTED}[tone]
        self.buyer_note.setText(text)
        self.buyer_note.setStyleSheet(f"font-size: {Fonts.BODY_SM}px; color: {colour};")
        self.buyer_note.setVisible(bool(text))

    def _show_history(self, name: str, phone: str, sales) -> None:
        """The earlier-bills count, if this is still the buyer on screen."""
        if self.phone_input.text().strip() != phone or sales is None:
            return
        earlier = sum(1 for s in sales if not is_cancelled(s))
        self._note(
            f"{name} is already a buyer, with {earlier} earlier bill{'s' if earlier != 1 else ''}."
            if earlier
            else f"{name} is already a buyer, with no earlier bills.",
            "good",
        )

    # ------------------------------------------------------------------
    # Cart operations
    # ------------------------------------------------------------------
    def _update_smart_completer(self, text: str) -> None:
        from PyQt6.QtCore import QStringListModel

        q = (text or "").strip()
        if not q:
            names = [i["name"] for i in self._all_items]
        else:
            scored = [
                (
                    smart_score(
                        q,
                        i.get("name"),
                        i.get("sku"),
                        i.get("category"),
                        i.get("wood_type"),
                    ),
                    i["name"],
                )
                for i in self._all_items
            ]
            names = [n for s, n in sorted(scored, key=lambda pair: pair[0], reverse=True) if s > 0]
        self._completer.setModel(QStringListModel(names, self._completer))

    def _find_item_by_name(self, name: str) -> dict | None:
        name_lower = name.strip().lower()
        return next(
            (i for i in self._all_items if i["name"].lower() == name_lower), None
        )

    def _find_item(self, text: str) -> dict | None:
        """The product a typed name or a scanned code means: exact name, exact SKU, or top smart match."""
        found = self._find_item_by_name(text)
        if found is not None:
            return found
        code = text.strip().lower()
        if not code:
            return None
        sku_hit = next((i for i in self._all_items if (i.get("sku") or "").strip().lower() == code), None)
        if sku_hit is not None:
            return sku_hit
        best_score = 0
        best_item = None
        for i in self._all_items:
            s = smart_score(text, i.get("name"), i.get("sku"), i.get("category"), i.get("wood_type"))
            if s > best_score:
                best_score = s
                best_item = i
        return best_item if best_score > 0 else None

    def _item_detail(self, item_id: str) -> str:
        """SKU and size for a bill line's tooltip, from the product list (empty if not known)."""
        item = next((i for i in self._all_items if str(i.get("id")) == str(item_id)), None)
        if item is None:
            return ""
        bits = [item.get("sku") or ""]
        dims = item.get("dimensions_mm")
        if isinstance(dims, dict):
            sizes = [dims.get(k) for k in ("width", "height", "depth") if dims.get(k)]
            if sizes:
                bits.append(" × ".join(f"{float(v):g}" for v in sizes) + " mm")
        return "  ·  ".join(b for b in bits if b)

    def _on_barcode_scanned(self, code: str) -> None:
        if looks_like_card(code):
            QMessageBox.information(
                self,
                "Staff ID card",
                "That looks like a staff ID card QR. Switch to Attendance to mark presence.",
            )
            return
        item_data = self._find_item(code)
        if item_data is None:
            QMessageBox.warning(self, "Not Found", f"No item with the name or code '{code}'.")
            return
        self._add_item(item_data)

    def _add_item_to_cart(self):
        name = self.search_input.text().strip()
        if not name:
            return

        item_data = self._find_item(name)
        if item_data is None:
            QMessageBox.warning(self, "Not Found", f"No item with the name or code '{name}'.")
            return
        self._add_item(item_data)
        self.search_input.setFocus()  # ready for the next scan

    def _add_item(self, item_data: dict) -> None:
        """Put one more of this product on the bill (the search box and the chips both land here)."""
        item_id = str(item_data["id"])
        existing = next((c for c in self._cart if c.item_id == item_id), None)
        sellable = self._sellable_now(item_data)
        if sellable is not None and (existing.quantity if existing else 0) + 1 > sellable:
            held = int(self._held.get(item_id, 0))
            QMessageBox.warning(
                self,
                "Stock set aside",
                f"{item_data['name']}: {held} {'is' if held == 1 else 'are'} set aside for confirmed orders, "
                f"so only {max(sellable, 0)} can be sold now.\n\nThe rest is promised to a customer.",
            )
            return
        if existing:
            existing.quantity += 1
        else:
            self._cart.append(
                CartItem(
                    item_id=item_id,
                    name=item_data["name"],
                    price=float(item_data.get("selling_price", 0) or 0.0),
                    gst_pct=float(item_data.get("gst_percent", 0.0) or 0.0),
                )
            )

        self.search_input.clear()
        self._remember_recent(item_id)
        self._refresh_table()

    def _add_timber(self, _checked=False) -> None:
        """Pick timber from the yard's lots and put it on the bill (sold by cft, rft, piece or kg)."""
        place = self._sold_from()
        run_async(
            lambda: self._sales_service.timber_lots(place),
            self._timber_lots_loaded,
            lambda exc: QMessageBox.warning(self, "Timber", f"The yard's timber could not be loaded.\n\n{exc}"),
        )

    def _timber_lots_loaded(self, lots: list) -> None:
        if not lots:
            QMessageBox.information(
                self, "Timber", "There is no timber in stock at this place. Receive a lot in Timber depot first."
            )
            return
        dialog = TimberLineDialog(self, lots)
        if not dialog.exec():
            return
        t = dialog.line()
        self._timber_seq += 1
        self._cart.append(
            CartItem(
                item_id=f"timber-{self._timber_seq}", name=t["name"], price=t["rate"], gst_pct=t["gst"],
                quantity=t["pieces"], timber=t,
            )
        )
        self._refresh_table()

    _timber_seq = 0

    def _add_recovered(self, _checked=False) -> None:
        """Pick something recovered from a demolished building and put it on the bill."""
        run_async(
            lambda: ds.DemolitionService().for_sale(),
            self._recovered_loaded,
            lambda exc: QMessageBox.warning(self, "Recovered items", f"The list could not be loaded.\n\n{exc}"),
        )

    def _recovered_loaded(self, items: list) -> None:
        taken = {c.item_id for c in self._cart}
        items = [x for x in items if f"demo-{x['id']}" not in taken]
        if not items:
            QMessageBox.information(
                self, "Recovered items", "Nothing unsold is left to add. List what came out under Demolition first."
            )
            return
        dialog = RecoveredLineDialog(self, items)
        if not dialog.exec():
            return
        line = dialog.line()
        self._cart.append(
            CartItem(
                item_id=f"demo-{line['server']['demo_item_id']}", name=line["name"], price=line["price"],
                gst_pct=line["gst"], quantity=1, timber=line,
            )
        )
        self._refresh_table()

    def _remember_recent(self, item_id: str) -> None:
        try:
            ids = [item_id] + [i for i in app_settings.get("recent_items") if i != item_id]
            app_settings.set_value("recent_items", ids[:5])
        except OSError:
            pass  # a preference that could not be saved is not worth stopping a sale for
        self._show_recent()

    def _show_recent(self) -> None:
        """Chips for the products most recently put on a bill (hidden until there are any)."""
        while self._recent_layout.count() > 1:  # keep the "Recently sold" label
            item = self._recent_layout.takeAt(1)
            old = item.widget()
            if old is not None:
                old.hide()
                old.setParent(None)  # gone at once, not when Qt gets round to deleting it
                old.deleteLater()
        by_id = {str(i["id"]): i for i in self._all_items}
        shown = 0
        for item_id in app_settings.get("recent_items"):
            data = by_id.get(item_id)
            if data is None:
                continue
            name = data["name"]
            chip = QPushButton(name if len(name) <= 26 else name[:25] + "…")
            chip.setToolTip(f"Add {name}")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setStyleSheet(
                f"QPushButton {{ background: {Colors.CARD_BG}; color: {Colors.TEXT_SECONDARY};"
                f" border: 1px solid {Colors.INPUT_BORDER}; border-radius: 14px; padding: 4px 12px;"
                f" font-size: {Fonts.BODY_SM}px; }}"
                f"QPushButton:hover {{ border-color: {Colors.BRAND_GOLD}; color: {Colors.TEXT_PRIMARY}; }}"
            )
            chip.clicked.connect(lambda _=False, d=data: self._add_item(d))
            self._recent_layout.addWidget(chip)
            shown += 1
        self._recent_layout.addStretch()
        self.recent_row.setVisible(shown > 0)

    def _remove_item(self, row: int):
        if 0 <= row < len(self._cart):
            self._cart.pop(row)
            self._refresh_table()

    def _default_payment_index(self) -> int:
        """Settings: a new bill starts as Cash or as Not paid yet."""
        return self.pay_pick.count() - 1 if app_settings.get("default_payment") == "none" else 0

    def apply_settings(self) -> None:
        """Settings were saved: an empty bill takes the new starting choice at once."""
        if not self._cart:
            self.pay_pick.setCurrentIndex(self._default_payment_index())

    def _clear_cart(self):
        self._bill_key = None
        self._counter_paid = None
        self._note("", "muted")
        self.pay_pick.setCurrentIndex(self._default_payment_index())  # back to the usual for the next bill
        self._cart.clear()
        self._clear_split_rows()
        self.gstin_input.clear()
        self._buyer_gstin = ("", "")
        self.state_pick.setCurrentIndex(0)
        self._received_touched = False  # the next bill starts as "paid in full, cash, no discount"
        self.discount_in.setValue(0)
        self._refresh_table()

    # ------------------------------------------------------------------
    # Table rendering
    # ------------------------------------------------------------------
    def _refresh_table(self):
        self.table.setRowCount(len(self._cart))

        for row, ci in enumerate(self._cart):
            self.table.setRowHeight(row, 42)
            name_cell = QTableWidgetItem(ci.name)
            name_cell.setToolTip(self._item_detail(ci.item_id) or ci.name)
            self.table.setItem(row, self.COL_NAME, name_cell)
            self.table.setItem(
                row, self.COL_PRICE,
                self._number_cell(
                    f"{inr(ci.price)}/{tb.SHORT[ci.timber['unit']]}" if ci.timber and "unit" in ci.timber else inr(ci.price)
                ),
            )
            self.table.setItem(row, self.COL_GST, self._number_cell(f"{ci.gst_pct:g}%"))
            self.table.setItem(row, self.COL_TOTAL, self._number_cell(inr(ci.line_total), bold=True))

            # Quantity: - n +  (a timber line shows its pieces and units; remove it to change them)
            if ci.timber:
                tag = QLabel(ci.timber.get("tag") or f"{ci.quantity} pc · {ci.timber['qty']:g} {tb.SHORT[ci.timber['unit']]}")
                tag.setStyleSheet(f"font-size: {Fonts.BODY_SM}px; color: {Colors.TEXT_SECONDARY};")
                self.table.setCellWidget(row, self.COL_QTY, tag)
            else:
                stepper = QtyStepper(ci.quantity)
                stepper.valueChanged.connect(lambda val, idx=row: self._on_qty_changed(idx, val))
                self.table.setCellWidget(row, self.COL_QTY, stepper)

            # Remove button — visible with border
            rm_btn = IconButton("✕")
            rm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            rm_btn.setFixedSize(32, 30)
            rm_btn.setStyleSheet(f"""
                QPushButton {{
                    color: {Colors.RED};
                    border: 1px solid {Colors.BORDER};
                    border-radius: 4px;
                    font-size: 14px;
                    font-weight: bold;
                    background: {Colors.CARD_BG};
                }}
                QPushButton:hover {{
                    background: {Colors.ERROR_BG};
                    color: {Colors.RED};
                }}
            """)
            rm_btn.clicked.connect(lambda _, r=row: self._remove_item(r))
            self.table.setCellWidget(row, self.COL_REMOVE, rm_btn)

        self._update_totals()

    @staticmethod
    def _number_cell(text: str, bold: bool = False) -> QTableWidgetItem:
        """A money or percent cell: right-aligned so the digits line up down the column."""
        cell = QTableWidgetItem(text)
        cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        font = tabular_font(cell.font())  # fixed-width figures: amounts line up down the column
        font.setBold(bold)
        cell.setFont(font)
        return cell

    def _on_qty_changed(self, row: int, value: int):
        if row < len(self._cart):
            self._cart[row].quantity = value
            self.table.setItem(row, self.COL_TOTAL, self._number_cell(inr(self._cart[row].line_total), bold=True))
            self._update_totals()

    # ------------------------------------------------------------------
    # Totals
    # ------------------------------------------------------------------
    def _update_totals(self):
        subtotal = sum(c.base for c in self._cart)
        total_gst = sum(c.base * c.gst_pct / 100 for c in self._cart)
        gross = subtotal + total_gst
        discount = discount_amount(gross, self.discount_kind.currentData(), self.discount_in.value())
        grand_total = gross - discount
        self._discount, self._total = discount, grand_total
        # GST is on what is paid, so a discount shrinks the tax too (as the server bills it)
        total_gst *= grand_total / gross if gross else 0
        cgst = sgst = total_gst / 2
        before_gst = subtotal - (grand_total - total_gst)

        self.subtotal_lbl.setText(inr(subtotal))
        self.cgst_lbl.setText(inr(cgst))
        self.sgst_lbl.setText(inr(sgst))
        self.igst_lbl.setText(inr(total_gst))
        self._show_tax_rows(self._supply_away())
        self.discount_lbl.setText(f"-{inr(before_gst)}" if discount else inr(0))
        self.grandtotal_lbl.setText(inr(grand_total))
        if not self._received_touched:  # until the cashier types an amount, the customer pays it all
            self.received_in.blockSignals(True)
            self.received_in.setValue(round(grand_total, 2))
            self.received_in.blockSignals(False)
        self._show_pay_note()

    _received_touched = False
    _discount = 0.0
    _total = 0.0

    _split_rows: list = []

    def _add_split_row(self):
        """Another payment on the same bill (part cash, part UPI...): a method and an amount."""
        self._received_touched = True  # the cashier is now dividing the money: stop filling it in
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        method = QComboBox()
        for label, value in METHODS:
            method.addItem(label, value)
        method.setStyleSheet(Theme.input_style())
        amount = QDoubleSpinBox()
        amount.setRange(0, 10_000_000)
        amount.setDecimals(2)
        amount.setPrefix("₹")
        amount.setStyleSheet(Theme.input_style())
        amount.setValue(max(0.0, round(self._total - self._received(), 2)))
        amount.valueChanged.connect(self._received_changed)
        h.addWidget(method)
        h.addWidget(amount, 1)
        self.split_box.addWidget(row)
        self._split_rows = [*self._split_rows, (method, amount, row)]
        self._show_pay_note()

    def _clear_split_rows(self):
        for _m, _a, row in self._split_rows:
            row.setParent(None)
            row.deleteLater()
        self._split_rows = []

    def _received(self) -> float:
        """Everything handed over: the first amount plus any split rows."""
        return received_total(self.received_in.value(), *[a.value() for _m, a, _r in self._split_rows])

    _last_bill = None

    def _remember_bill(self, sale: dict, provisional: bool):
        """Keep the bill just made (before the cart is cleared) so its receipt can be printed."""
        items = sale.get("items") or [
            {"item_name": c.name, "quantity": c.quantity, "price_at_sale": c.price, "gst_percent": c.gst_pct} for c in self._cart
        ]
        sale = {
            **sale, "customer_name": self.customer_input.text().strip(), "customer_phone": self.phone_input.text().strip(),
            "customer_gstin": gst.clean(self.gstin_input.text()) or None,
        }
        self._last_bill = (sale, items, provisional)
        self.receipt_btn.setEnabled(True)
        self.whatsapp_btn.setEnabled(True)

    def _last_receipt(self) -> dict:
        sale, items, provisional = self._last_bill
        return receipt_from_sale(sale, items, shop_details(), provisional)

    def _print_last_receipt(self):
        if self._last_bill:
            ReceiptDialog(self, self._last_receipt()).exec()

    def _send_last_bill(self):
        if self._last_bill:
            send_on_whatsapp(self._last_receipt())

    def _gstin_changed(self, text: str):
        """Tell the cashier at once if a GSTIN is mistyped, or which state it belongs to."""
        problem, state = gst.gstin_problem(text), gst.state_of(text)
        self._update_totals()
        if not text.strip() or (problem and len(text.strip()) < 15):
            self.gstin_note.setVisible(False)
        elif problem:
            self.gstin_note.setStyleSheet(f"color: {Colors.DANGER}; font-size: {Fonts.BODY}px;")
            self.gstin_note.setText(problem)
            self.gstin_note.setVisible(True)
        else:
            self.gstin_note.setStyleSheet(f"color: {Colors.SUCCESS}; font-size: {Fonts.BODY}px;")
            self.gstin_note.setText(f"GSTIN looks right. State: {state}.")
            self.gstin_note.setVisible(True)

    def _upi_ready(self) -> bool:
        return self.pay_pick.currentData() == "upi" and valid_vpa(app_settings.get("shop_upi_id"))

    def _show_upi(self, _checked=False):
        from ui.upi_dialog import UpiDialog

        amount = self.received_in.value() or self._total
        try:
            UpiDialog(self, app_settings.get("shop_upi_id"), app_settings.get("shop_upi_name"), amount).exec()
        except ValueError as exc:
            QMessageBox.information(self, "UPI", str(exc))

    def _pay_pick_changed(self, _i=0):
        self.upi_btn.setVisible(self._upi_ready())
        paying = self.pay_pick.currentData() is not None  # "Not paid yet": nothing handed over
        self.received_in.setEnabled(paying)
        self.split_btn.setEnabled(paying)
        self._show_pay_note()

    def _received_changed(self, _v=0):
        self._received_touched = True
        self._show_pay_note()

    def _show_pay_note(self):
        kind, rupees = change_or_balance(self._total, self._received())
        if not self._cart or rupees == 0 or self.pay_pick.currentData() is None:
            self.pay_note.setText("")
            return
        word, colour = ("Hand back", Colors.SUCCESS) if kind == "change" else ("Balance to pay", Colors.ORANGE)
        self.pay_note.setStyleSheet(f"font-size: {Fonts.BODY}px; font-weight: 600; color: {colour};")
        self.pay_note.setText(f"{word} {inr(rupees)}")

    def _payment(self) -> dict:
        """What to tell the server about payment: the method and paid / part paid, or just "pending"."""
        if self._counter_paid and self._counter_paid["total"] == self._total:
            return {"payment_method": "razorpay", "payment_status": "paid", "counter_payment_id": self._counter_paid["id"]}
        method = self.pay_pick.currentData()
        if method is None:  # "Not paid yet"
            return {"payment_status": "pending"}
        status = payment_status(self._total, self._received())
        if self._split_rows:  # more than one way: the server gets each payment
            rows = [(self.pay_pick.currentData(), self.received_in.value())] + [(m.currentData(), a.value()) for m, a, _r in self._split_rows]
            return {"payments": [{"amount": round(v, 2), "method": m} for m, v in rows if v > 0], "payment_status": status}
        return {"payment_method": method, "payment_status": status}

    # ------------------------------------------------------------------
    # Offline billing
    # ------------------------------------------------------------------
    def _client_id_for_cart(self, phone: str) -> str:
        """One id per distinct bill. If the connection drops after the server
        recorded it, the offline copy carries the same id and the server skips
        it instead of billing the buyer twice. Changing the cart makes a new bill."""
        pay = self._payment()
        key = (phone, tuple((c.item_id, c.quantity, str(c.timber and c.timber["server"])) for c in self._cart), self._discount, pay.get("payment_method"), pay["payment_status"], str(pay.get("payments")))
        if key != self._bill_key:
            self._bill_key, self._bill_client_id = key, str(uuid.uuid4())
        return self._bill_client_id

    def _save_offline(self, customer_name: str, phone: str, client_id: str) -> bool:
        pay = self._payment()
        if "counter_payment_id" in pay:  # a bill saved on this computer would lose the Razorpay payment
            QMessageBox.warning(
                self,
                "Paid, but no bill yet",
                "Razorpay has the money, but there is no connection to make the bill.\n\n"
                "Do not take it again. When the connection is back, press Create bill.",
            )
            return False
        if any(c.timber for c in self._cart):
            QMessageBox.warning(
                self,
                "Timber needs a connection",
                "Timber and recovered items come off stock when the bill is saved, so this bill cannot be saved offline.\n\n"
                "Press Create bill again when the connection is back (it will not be billed twice).",
            )
            return False
        chosen_state = self._shop_state and self.state_pick.currentData()
        if self._discount or "payments" in pay or chosen_state:  # the sync carries none yet: a bill saved now would lose them
            QMessageBox.warning(
                self,
                "This needs a connection",
                "There is no connection, and a discount, a split payment or a chosen delivery state cannot be saved offline yet.\n\n"
                "Take it off to save this bill on this computer, or press Create bill again "
                "when the connection is back (it will not be billed twice).",
            )
            return False
        lines = [
            {"item_id": c.item_id, "quantity": c.quantity, "price": c.price}
            for c in self._cart
        ]
        ref = self._sales_service.queue_offline_sale(
            lines, customer_name, phone, client_id, self._sold_from(),
            payment_method=pay.get("payment_method"), payment_status=pay["payment_status"],
        )
        paid_note = (
            "\n\nHow it was paid is kept with it. A server that has not been updated yet shows it as "
            "not paid until you correct it in Bill History."
            if pay["payment_status"] != "pending"
            else ""
        )
        self._remember_bill({"invoice_number": ref, "total_amount": self._total, "payment_status": pay["payment_status"], "payment_method": pay.get("payment_method")}, True)
        QMessageBox.information(
            self,
            "Saved offline",
            f"No internet, so this bill is saved on this computer (ref {ref}).\n\n"
            "It is sent automatically when the connection is back, and the "
            "official bill number is given then. A printed bill is not "
            "available until then." + paid_note,
        )
        self._clear_cart()
        self.customer_input.clear()
        self.phone_input.clear()
        return True

    # ------------------------------------------------------------------
    # Invoice generation: checked here, sent from a worker thread, finished here
    # ------------------------------------------------------------------
    _bill_in_flight = False
    counter_mode_requested = pyqtSignal()  # the Counter mode button: the window goes full screen
    bill_finished = pyqtSignal(str)  # how it ended: created, offline, buyer_failed, server_refused, no_invoice, failed

    @handle_permissions
    def _generate_invoice(self):
        if self._bill_in_flight:
            return  # this bill is already on its way: a second press (or Ctrl+Enter) must not send it twice
        if not self._ready_to_bill():
            return
        phone = self.phone_input.text().strip()
        customer_name = self.customer_input.text().strip()

        client_id = self._client_id_for_cart(phone)
        request = self._bill_request(customer_name, phone, client_id)
        worker = AsyncWorker(lambda: self._bill_in_background(request), self)
        worker.loading.connect(self._bill_busy)
        worker.success.connect(lambda outcome, r=request: self._bill_done(outcome, r))
        worker.error.connect(lambda exc, r=request: self._bill_failed(exc, r))
        self._bill_worker = worker  # kept until it answers
        self._bill_in_flight = True
        worker.start()

    def _ready_to_bill(self) -> bool:
        """The buyer, the lines and the GSTIN are in order; says what is missing otherwise."""
        phone = self.phone_input.text().strip()
        customer_name = self.customer_input.text().strip()

        if not phone:
            QMessageBox.warning(
                self, "Missing Info", "Please enter the buyer's phone number."
            )
            return False
        if not customer_name:
            QMessageBox.warning(self, "Missing Info", "Please enter the buyer's name.")
            return False
        if not self._cart:
            QMessageBox.warning(self, "Empty Bill", "Please add at least one item.")
            return False
        problem = gst.gstin_problem(self.gstin_input.text())
        if problem:
            QMessageBox.warning(self, "Buyer's GSTIN", problem + "\n\nCorrect it, or clear it for a buyer without one.")
            return False
        return True

    def _bill_request(self, customer_name: str, phone: str, client_id: str) -> dict:
        """Everything the worker needs, copied now, so it never reads a widget."""
        gstin = gst.clean(self.gstin_input.text())
        place = self._sold_from()
        pay = self._payment()
        extra = {"location_id": place} if place else {}  # one shop: the server fills it in
        extra.update(pay)
        if self._shop_state and self.state_pick.currentData():
            extra["place_of_supply"] = self.state_pick.currentData()
        if self._discount:
            extra["discount"] = self._discount
        return {
            "name": customer_name,
            "phone": phone,
            "client_id": client_id,
            "gstin": [gstin] if gstin else [],
            "items": [c.timber["server"] if c.timber else {"item_id": c.item_id, "quantity": c.quantity} for c in self._cart],
            "extra": extra,
            "pay": pay,
        }

    def _bill_in_background(self, request: dict) -> dict:
        """The network part of Create bill, on a worker thread: no widgets, no dialogs, and what
        happened comes back as plain data. A refused sale queues the server's own reason, which the
        GUI thread shows first, as it did when this ran in the foreground."""
        if not self._sales_service.is_online():
            return {"kind": "offline"}
        try:
            customer_id = self._customer_service.ensure_customer(request["name"], request["phone"], *request["gstin"])
            if customer_id is None:
                return {"kind": "buyer_failed"}
            sale = self._sales_service.create_sale(
                items=request["items"], customer_id=customer_id, client_id=request["client_id"], **request["extra"]
            )
        except requests.RequestException:
            # The connection dropped after the online check. The server may or may not have recorded
            # the bill; the shared client_id covers both.
            return {"kind": "offline"}
        if sale is None:
            return {"kind": "server_refused"}
        invoice_number = sale.get("invoice_number")
        if not invoice_number:
            return {"kind": "no_invoice", "sale": sale}
        outcome = {"kind": "created", "sale": sale, "pdf": None, "pdf_error": None}
        try:
            outcome["pdf"] = self._sales_service.fetch_and_save_pdf(invoice_number)
        except BillPdfError as exc:  # the bill is saved; only its PDF failed
            outcome["pdf_error"] = str(exc)
        return outcome

    def _bill_busy(self, on: bool) -> None:
        """While the bill is on its way the panel is locked (nothing can change what is being sent)."""
        self.workspace.setEnabled(not on)
        self.invoice_btn.setText("Creating bill…" if on else "Create bill")

    def _bill_done(self, outcome: dict, request: dict) -> None:
        kind = outcome["kind"]
        try:
            if kind == "offline":
                self._save_offline(request["name"], request["phone"], request["client_id"])
            elif kind == "buyer_failed":
                QMessageBox.critical(self, "Error", "Could not create buyer record. Check connection.")
            elif kind == "server_refused":
                QMessageBox.critical(self, "Error", "Failed to create bill. Check backend connection.")
            elif kind == "no_invoice":
                QMessageBox.critical(self, "Error", "Bill created but invoice number missing.")
            elif kind == "created":
                self._bill_created(outcome, request["pay"])
        finally:
            self._bill_in_flight = False
            self.bill_finished.emit(kind)

    def _bill_failed(self, exc, request: dict) -> None:
        """The worker raised instead of answering: refused, signed out, or something unexpected."""
        from services.api_client import SessionExpiredError
        from ui.workers import _default_error

        kind = "failed"
        try:
            if isinstance(exc, ForbiddenError):
                QMessageBox.warning(
                    self, "Access Denied", "You don’t have permission to perform this action.", QMessageBox.StandardButton.Ok
                )
            elif isinstance(exc, SessionExpiredError):
                pass  # the expiry hook has already told the user and gone to sign-in
            elif isinstance(exc, requests.RequestException):
                kind = "offline"
                self._save_offline(request["name"], request["phone"], request["client_id"])
            else:
                _default_error(exc)
        finally:
            self._bill_in_flight = False
            self.bill_finished.emit(kind)

    def _bill_created(self, outcome: dict, pay: dict) -> None:
        sale_data = outcome["sale"]
        invoice_number = sale_data["invoice_number"]
        if outcome["pdf_error"] is not None:
            QMessageBox.warning(
                self,
                "Bill saved, PDF not shown",
                f"Bill {invoice_number} was saved, but its PDF could not be opened.\n\n{outcome['pdf_error']}\n\n"
                "You can open it again from Bill History.",
            )
        elif outcome["pdf"] is not None and app_settings.get("open_bill_pdf"):  # Settings: some counters would rather not
            try:
                self._sales_service.open_pdf(outcome["pdf"])
            except BillPdfError as exc:
                QMessageBox.warning(
                    self,
                    "Bill saved, PDF not shown",
                    f"Bill {invoice_number} was saved, but its PDF could not be opened.\n\n{exc}\n\n"
                    "You can open it again from Bill History.",
                )

        note = ""
        kind, rupees = change_or_balance(self._total, self._received())
        if "counter_payment_id" in pay:  # Razorpay took the whole bill, whatever the Received box says
            rupees = 0
        if pay["payment_status"] != "pending" and kind == "change" and rupees and pay.get("payment_method") == "cash":
            note = f"\n\nHand back {inr(rupees)}."
        elif kind == "balance" and rupees:
            note = f"\n\nBalance to collect: {inr(rupees)}."
        # An older server would ignore the discount or the payment and bill in full: say so, never silently.
        if (self._discount and not float(sale_data.get("discount") or 0)) or (
            sale_data.get("payment_status") and sale_data["payment_status"] != pay["payment_status"]
        ):
            note += (
                "\n\n⚠️ The server did not record the discount or payment as entered. "
                "Check this bill in Bill History and correct it."
            )
        if may_need_eway(sale_data):
            note += "\n\n🚚 This timber may need an e-way bill before it leaves: Bill History, then E-way."
        QMessageBox.information(
            self,
            "Bill created",
            f"Bill {invoice_number} created successfully!{note}",
        )

        self._remember_bill(sale_data, False)
        EventBus.emit(SALE_CREATED)
        self._clear_cart()
        self.customer_input.clear()
        self.phone_input.clear()
