"""
ui/inventory_window.py

Stock screen: every product with its stock level, a search box, and (for owner
and manager) the full product form, stock changes with a reason, the stock
history, photos for the website, and categories.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QDialog,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import pricing
from ui.icons import IconButton
from ui.components.bootstrap import Grid12
from ui.components.metric_card import MetricCard
from ui.components.pills import STOCK_TONES, PillDelegate
from services.money import inr
from services import saved_lists
from services.inventory_service import InventoryService
from services.session import Session
from services.smart_search import smart_match, smart_score
from ui.components.place_picker import fetch_places
from services.stock_service import StockService
from ui.errors import handle_permissions
from ui.item_form import ItemDialog
from ui.stock_dialogs import (
    CATEGORY_FIELDS,
    AdjustStockDialog,
    ManageRowsDialog,
    MovementsDialog,
    PhotosDialog,
)
from ui.label_print_dialog import LabelPrintDialog
from ui.item_scan import ItemScanDialog, view_3d
from ui.theme import Colors, Fonts, Spacing, Theme
from ui.workers import load_async
from ui.forms import run_form, toast


class InventoryWindow(QWidget):
    COL_NAME, COL_TYPE, COL_SKU, COL_PRICE, COL_GST, COL_STOCK, COL_STATUS, COL_ACTIONS = range(8)
    TYPE_WORDS = {"furniture": "Furniture", "sculpture": "Sculpture"}

    def __init__(self):
        super().__init__()
        self._inventory_service = InventoryService()
        self._stock = StockService()
        self._all_items: list[dict] = []
        self._held: dict = {}  # item id -> units set aside for confirmed orders
        # Owner and manager manage stock; everyone else reads it.
        self.can_edit = Session.can("items:item:write")
        # Owner and artisans can scan a sculpture into 3D and open the model
        self.can_scan = Session.can("restoration:project:access")
        self.has_actions = self.can_edit or self.can_scan

        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)

        header_row = QHBoxLayout()
        header = QLabel("Stock")
        header.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        header_row.addWidget(header)
        header_row.addStretch()

        def head_button(text, style, slot, visible=True):
            b = IconButton(text)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(style)
            b.clicked.connect(slot)
            b.setVisible(visible)
            header_row.addWidget(b)
            return b

        self.categories_btn = head_button(
            "🏷️  Categories", Theme.btn_secondary(), self._categories, self.can_edit
        )
        head_button("🏷️  Labels", Theme.btn_secondary(), self._print_labels, Session.can("items:item:read"))
        head_button("🔄  Refresh", Theme.btn_secondary(), self.refresh_async)
        self.add_btn = head_button(
            "➕  Add product", Theme.btn_primary(), self._add_item, self.can_edit
        )
        layout.addLayout(header_row)

        self.saved_note = QLabel(wordWrap=True, styleSheet=f"color: {Colors.ORANGE};")
        self.saved_note.hide()
        layout.addWidget(self.saved_note)

        # The shop's stock at a glance, before the list
        cards = Grid12(gap=Spacing.MD)
        self.card_products = MetricCard("Products", "0", Colors.BRAND_BROWN, icon="\U0001F4E6")
        self.card_low = MetricCard("Running low", "0", Colors.ORANGE, icon="\u26a0\ufe0f")
        self.card_out = MetricCard("Out of stock", "0", Colors.RED, icon="\U0001F6AB")
        self.card_value = MetricCard("Stock value", "\u20b90", Colors.GREEN, icon="\U0001F4B0")
        self.card_value.setToolTip("What the stock on the shelves would sell for, before GST")
        for card in (self.card_products, self.card_low, self.card_out, self.card_value):
            cards.add(card, lg=3, md=6, sm=12)
        layout.addWidget(cards)

        find_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search by name or code...")
        self.search_input.setStyleSheet(Theme.input_style())
        self.search_input.textChanged.connect(self._filter_table)
        find_row.addWidget(self.search_input, 1)
        self.type_filter = QComboBox()
        self.type_filter.addItem("All types", None)
        self.type_filter.addItem("Furniture", "furniture")
        self.type_filter.addItem("Sculptures", "sculpture")
        self.type_filter.setStyleSheet(Theme.input_style())
        self.type_filter.currentIndexChanged.connect(lambda _i: self._filter_table(self.search_input.text()))
        find_row.addWidget(self.type_filter)
        layout.addLayout(find_row)

        self.table = QTableWidget()
        cols = ["Product", "Type", "Code", "Price", "GST", "In stock", "Status"]
        if self.has_actions:
            cols.append("")
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(self.COL_NAME, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(64)
        if self.has_actions:
            self.table.horizontalHeader().setSectionResizeMode(
                self.COL_ACTIONS, QHeaderView.ResizeMode.Fixed
            )
            self.table.setColumnWidth(self.COL_ACTIONS, 300)  # five compact buttons; grows if a row has more
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        Theme.style_table(self.table)
        self.table.horizontalHeaderItem(self.COL_PRICE).setToolTip("Price with GST")
        self.table.setItemDelegateForColumn(self.COL_STATUS, PillDelegate(STOCK_TONES, self.table))
        self.table.setColumnHidden(self.COL_GST, True)  # the price already includes it; the rate is in the product's form
        self.table.verticalHeader().setDefaultSectionSize(52)
        self.table.verticalScrollBar().valueChanged.connect(self._ensure_actions)
        layout.addWidget(self.table)

    # ------------------------------------------------------------------ data
    @handle_permissions
    def refresh_data(self):
        """Auto-called on page switch or manual refresh."""
        items = self._inventory_service.get_items_or_saved()
        self._held = self._inventory_service.held() or {}
        self._show_items(items)

    def _fetch_stock(self):
        return self._inventory_service.get_items_or_saved(), self._inventory_service.held()

    def _show_stock(self, data):
        items, held = data
        self._held = held or {}  # units set aside for confirmed orders; none when unreadable
        self._show_items(items)

    def refresh_async(self, _checked=False):
        """Same as refresh_data, but the list is fetched in the background."""
        load_async(self, self._fetch_stock, self._show_stock)

    def _show_items(self, items):
        if items is None:
            QMessageBox.warning(
                self, "Connection Issue", "Could not load stock from server."
            )
            return
        saved_at = self._inventory_service.saved_at
        self.saved_note.setText(saved_lists.note(saved_at) if saved_at else "")
        self.saved_note.setVisible(bool(saved_at))
        self._all_items = items
        self._show_summary(items)
        self._filter_table(self.search_input.text())

    def _show_summary(self, items: list[dict]) -> None:
        out = sum(1 for i in items if int(i.get("current_stock") or 0) <= 0)
        low = sum(1 for i in items if 0 < int(i.get("current_stock") or 0) <= int(i.get("min_stock") or 0))
        value = sum(max(int(i.get("current_stock") or 0), 0) * float(i.get("selling_price") or 0) for i in items)
        self.card_products.set_value(len(items))
        self.card_low.set_value(low)
        self.card_out.set_value(out)
        self.card_value.set_value(inr(value, 0))

    ACTION_ROWS_AHEAD = 10  # rows beyond the visible ones that already have their buttons

    def _populate_table(self, items: list[dict]):
        """Fill the table quickly. The cells are cheap, the row of buttons is not (about 3 ms a
        row), so the buttons are made only for the rows on screen and as you scroll."""
        self._shown_items = items
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(0)  # the old rows' buttons go with them
            self.table.setRowCount(len(items))
            for row, item in enumerate(items):
                self._fill_row(row, item)
        finally:
            self.table.setUpdatesEnabled(True)
        if self.has_actions:
            self.table.setColumnWidth(self.COL_ACTIONS, 300)
            self._ensure_actions()

    def _ensure_actions(self, *_):
        """Make the buttons for the visible rows (and a few more each way) that lack them."""
        items = getattr(self, "_shown_items", [])
        if not self.has_actions or not items:
            return
        first = max(self.table.rowAt(0), 0)
        last = self.table.rowAt(max(self.table.viewport().height() - 1, 0))
        last = len(items) - 1 if last < 0 else last
        last = max(last, first + self.ACTION_ROWS_AHEAD)  # a window that is not shown yet has no height
        widest = 0
        for row in range(max(first - self.ACTION_ROWS_AHEAD, 0), min(last + self.ACTION_ROWS_AHEAD, len(items) - 1) + 1):
            box = self.table.cellWidget(row, self.COL_ACTIONS)
            if box is None:
                box = self._actions(items[row])
                self.table.setCellWidget(row, self.COL_ACTIONS, box)
            widest = max(widest, box.sizeHint().width())
        # wide enough for the widest row (a sculpture has seven buttons), so none is clipped
        self.table.setColumnWidth(self.COL_ACTIONS, max(self.table.columnWidth(self.COL_ACTIONS), widest + 8))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._ensure_actions()

    def _fill_row(self, row: int, item: dict):
        stock_val = int(item.get("current_stock") or 0)
        min_stock = int(item.get("min_stock") or 0)
        low = stock_val <= min_stock
        held = min(int(self._held.get(str(item.get("id")), 0)), max(stock_val, 0))

        values = [
            item["name"],
            self.TYPE_WORDS.get(item.get("item_type") or "furniture", "Furniture"),
            item.get("sku") or "",
            f"{inr(pricing.price_with_gst(item))}",
            f"{float(item.get('gst_percent') or 0):g}%" if float(item.get("gst_percent") or 0) else "-",
            f"{stock_val}  ·  {held} held" if held else str(stock_val),
            "Out of stock" if stock_val <= 0 else "Running low" if low else "In stock",
        ]
        for col, text in enumerate(values):
            cell = QTableWidgetItem(text)
            if col == self.COL_PRICE:
                cell.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            elif col in (self.COL_GST, self.COL_STOCK, self.COL_STATUS):
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if col == self.COL_STATUS:
                pass  # drawn as a pill by PillDelegate, from the text
            if col == self.COL_STOCK and held:
                cell.setForeground(QColor(Colors.ORANGE))
                cell.setToolTip(
                    f"{stock_val} on the shelf. {held} {'is' if held == 1 else 'are'} set aside for confirmed "
                    f"orders, so {max(stock_val - held, 0)} can be sold now."
                )
            self.table.setItem(row, col, cell)

    def _actions(self, item: dict) -> QWidget:
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(4, 4, 4, 4)
        h.setSpacing(6)
        box.setStyleSheet(Theme.btn_table_action())  # one parse for all the row's buttons
        buttons = []
        if self.can_edit:
            buttons += [
                ("✏️ Edit", self._edit_item),
                ("± Stock", self._adjust),
                ("🕘", self._history),
                ("🖼️", self._photos),
                ("🗑️", self._delete_item),
            ]
        if self.can_scan and item.get("item_type") == "sculpture":
            buttons += [("📷 3D scan", self._scan_3d), ("🧊 View 3D", self._view_3d)]
        for text, slot in buttons:
            b = IconButton(text)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(30)
            if text in ("🕘", "🖼️", "🗑️"):  # icon-only: a square button
                b.setFixedWidth(34)
            b.setToolTip(
                {"🕘": "Stock history", "🖼️": "Photos and 3D model shown on the website", "🗑️": "Delete"}.get(
                    text, ""
                )
            )
            b.clicked.connect(lambda _=False, it=item, s=slot: s(it))
            h.addWidget(b)
        h.addStretch()  # buttons keep their own width in the (widest-row) column
        return box

    # --------------------------------------------------------------- actions
    def _scan_3d(self, item: dict):
        ItemScanDialog(self, item).exec()

    def _view_3d(self, item: dict):
        view_3d(self, item)

    def _lookups(self):
        return self._stock.rows("categories")

    @handle_permissions
    def _add_item(self, _checked=False):
        dialog = ItemDialog(self, None, self._lookups(), default_type=self.type_filter.currentData())
        made = run_form(
            dialog, lambda data: self._inventory_service.create(**data),
            [(dialog.name, "The product's name")], "Could not save the product",
        )
        if made:
            self.refresh_data()
            ask = QMessageBox.question(
                self, "Saved",
                f"{made['name']} was saved with the code {made['sku']}.\n\nAdd its photos for the website now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ask == QMessageBox.StandardButton.Yes:
                self._photos(made)

    @handle_permissions
    def _edit_item(self, item: dict):
        dialog = ItemDialog(self, item, self._lookups())
        if run_form(
            dialog, lambda data: self._inventory_service.update(str(item["id"]), **data),
            [(dialog.name, "The product's name")], "Could not save the product",
        ):
            toast(self, "Product saved")
            self.refresh_data()

    @handle_permissions
    def _adjust(self, item: dict):
        dialog = AdjustStockDialog(
            self, item["name"], item.get("unit") or "pcs", item.get("current_stock", 0),
            places=fetch_places(),
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._stock.adjust_item(
                str(item["id"]), int(dialog.change()), dialog.notes(), dialog.place_id()
            )
            self.refresh_data()

    @handle_permissions
    def _history(self, item: dict):
        rows = self._stock.movements(item_id=str(item["id"]))
        MovementsDialog(self, f"Stock history: {item['name']}", rows).exec()

    @handle_permissions
    def _photos(self, item: dict):
        PhotosDialog(self, self._stock, item).exec()

    @handle_permissions
    def _delete_item(self, item: dict):
        confirm = QMessageBox.question(
            self,
            "Confirm Delete",
            f"Delete {item['name']}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm == QMessageBox.StandardButton.Yes:
            if self._inventory_service.delete(str(item["id"])):
                self.refresh_data()

    @handle_permissions
    def _print_labels(self, _checked=False):
        """Stickers for the rows you selected, or for everything the list shows now."""
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        shown = getattr(self, "_shown_items", [])
        items = [shown[r] for r in rows if r < len(shown)] or shown
        if not items:
            QMessageBox.information(self, "Labels", "There are no products to label.")
            return
        LabelPrintDialog(self, items).exec()

    def _categories(self, _checked=False):
        ManageRowsDialog(
            self, self._stock, "categories", "Categories", CATEGORY_FIELDS
        ).exec()

    def _filter_table(self, text: str):
        """Live smart filter as the user types in the search box."""
        query = (text or "").strip()
        kind = self.type_filter.currentData()
        items = [i for i in self._all_items if not kind or (i.get("item_type") or "furniture") == kind]
        if query:
            scored = [
                (
                    smart_score(
                        query,
                        i.get("name"),
                        i.get("sku"),
                        i.get("category"),
                        i.get("wood_type"),
                        i.get("short_desc"),
                    ),
                    i,
                )
                for i in items
            ]
            items = [i for score, i in sorted(scored, key=lambda pair: pair[0], reverse=True) if score > 0]
        self._populate_table(items)
