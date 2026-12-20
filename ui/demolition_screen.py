"""
ui/demolition_screen.py

Demolition contracts: the buildings on the left; for the chosen one its statement and three
lists: money (instalments and payments), costs (loads, machines...) and what came out.
Coolies are marked on Daily labour with the building chosen there.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from services import agreement_service as ag
from services import demolition_service as ds
from services.money import inr
from services.places_service import PlacesService
from services.safety_service import READ as SAFETY_READ
from services.timber_service import TimberService
from services.session import Session
from ui.demolition_agreement import AgreementPanel, SignatureDialog, WaitingDialog
from ui.demolition_partners import PartnerPanel
from ui.demolition_photos import PhotoWall, open_map
from ui.field_dialog import FieldDialog
from ui.forms import toast
from ui.icons import IconButton
from ui.item_scan import open_file
from ui.theme import Fonts, Theme
from ui.safety_dialogs import open_register
from ui.till_screen import reason
from ui.workers import load_async, run_async


def building_fields(places: list) -> list:
    return [
        ("name", "Building *", "text"), ("client_kind", "Contract with", "choice", ds.CLIENTS),
        ("client_name", "Owner or department", "text"), ("contact", "Phone", "text"), ("address", "Address", "text"),
        ("about", "About the building", "long"),
        ("order_no", "Tender or work order no.", "text"), ("agreement_date", "Agreed on", "date?"), ("deadline", "To be cleared by", "date?"),
        ("direction", "Who pays", "choice", ds.DIRECTIONS), ("agreed_amount", "Agreed amount", "money"),
        ("status", "Status", "choice", ds.STATUSES), ("place_id", "Managed from *", "choice", [(p["name"], p["id"]) for p in places]),
        ("tax_note", "Tax (what the accountant said)", "text"), ("notes", "Notes", "text"),
    ]


DUE = [("due_date", "Due on", "date"), ("amount", "Amount *", "money"), ("note", "Note", "text")]
PAYMENT = [
    ("paid_on", "Date", "date"), ("amount", "Amount *", "money"), ("purpose", "For", "choice", ds.PURPOSES),
    ("method", "By", "choice", ds.METHODS), ("reference", "Reference", "text"),
]
COST = [
    ("spent_on", "Date", "date"), ("kind", "For", "choice", ds.COSTS), ("amount", "Amount *", "money"), ("payee", "Paid to", "text"),
    ("method", "By", "choice", ds.METHODS), ("vehicle_no", "Vehicle no. (a load)", "text"), ("trips", "Trips", "text"), ("note", "Note", "text"),
]
FOUND = [
    ("kind", "What", "choice", ds.KINDS), ("wood", "Wood", "choice", ds.WOODS), ("description", "Description", "text"),
    ("quantity", "Quantity *", "number"), ("unit", "Measured in", "choice", ds.UNITS), ("estimated_value", "Worth about", "money"),
    ("state", "Now", "choice", ds.STATES), ("sold_on", "If sold: date", "date?"), ("sold_amount", "If sold: amount before tax", "money"),
    ("sold_tax", "If sold: tax", "money"), ("buyer", "If sold: buyer", "text"), ("sale_reference", "If sold: bill or receipt no.", "text"),
    ("sale_basis", "If sold: how", "choice", ds.BASES), ("weight_kg", "If sold by weight: kg", "number"),
    ("weigh_slip", "If sold by weight: weighbridge slip no.", "text"),
]


def depot_fields(species: list, grades: list, places: list) -> list:
    return [
        ("species_id", "Wood (species) *", "choice", [(x["name"], x["id"]) for x in species]),
        ("grade_id", "Grade", "choice", [("Not graded", None), *((x["name"], x["id"]) for x in grades)]),
        ("form", "Form", "choice", [("Sawn timber", "sawn"), ("Log", "log")]),
        ("pieces", "Pieces *", "number"), ("length_ft", "Length of one, feet *", "number"),
        ("width_in", "Sawn: width, inches", "number"), ("thickness_in", "Sawn: thickness, inches", "number"),
        ("girth_in", "Log: girth, inches", "number"),
        ("place_id", "Depot *", "choice", [(p["name"], p["id"]) for p in places]), ("bay", "Stack or rack", "text"),
    ]


def tidy(what: str, data: dict) -> tuple[dict, str]:
    """The form's answers as the server takes them, or what is wrong."""
    if what == "costs":
        trips = data.get("trips")
        if trips and not (trips.isdigit() and 0 < int(trips) <= 1000):
            return {}, "Trips is a whole number."
        data["trips"] = int(trips) if trips else None
    if what == "recovered":
        data["estimated_value"] = data.get("estimated_value") or "0"
        if data["state"] == "sold":
            if not (data["sold_on"] and data["sold_amount"] and data["sale_reference"]):
                return {}, "A sale needs its date, amount and bill or receipt number."
            if data.get("sale_basis") == "weight" and not data.get("weight_kg"):
                return {}, "Sold by weight: enter the kg from the weighbridge slip."
        else:
            for key in ("sold_on", "sold_amount", "sold_tax", "buyer", "sale_reference", "sale_basis", "weight_kg", "weigh_slip"):
                data[key] = None
    if what == "depot":
        pieces = float(data["pieces"])
        if pieces != int(pieces):
            return {}, "Pieces is a whole number."
        data["pieces"] = int(pieces)
        for key in ("length_ft", "width_in", "thickness_in", "girth_in"):
            data[key] = f"{float(data[key]):.2f}" if data[key] else None
        if data["form"] == "sawn":
            if not (data["width_in"] and data["thickness_in"]):
                return {}, "Sawn timber needs its width and thickness."
            data["girth_in"] = None
        else:
            if not data["girth_in"]:
                return {}, "A log needs its girth."
            data["width_in"] = data["thickness_in"] = None
    if what == "building":
        data["agreed_amount"] = data.get("agreed_amount") or "0"
    return data, ""


def _button(text: str, primary: bool = False) -> IconButton:
    b = IconButton(text)
    b.setStyleSheet(Theme.btn_primary() if primary else Theme.btn_secondary())
    return b


def _table(headers: list[str], stretch: int) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(46)
    Theme.style_table(t)
    return t


class DemolitionScreen(QWidget):
    def __init__(self, svc=None, places=None, timber=None, agreements=None):
        super().__init__()
        self._svc, self._places_svc = svc or ds.DemolitionService(), places or PlacesService()
        self._timber = timber or TimberService()
        self._agreements = agreements or ag.AgreementService()
        self._open = open_file  # tests put their own here
        self._waiting: list[dict] = []
        self._places: list[dict] = []
        self._buildings: list[dict] = []
        self.current: dict | None = None  # the statement on show
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    # ------------------------------------------------------------------ layout
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Demolition")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        refresh = _button("🔄  Refresh")
        refresh.clicked.connect(self.refresh_async)
        self.add_btn = _button("➕  Add building", primary=True)
        self.add_btn.clicked.connect(lambda _=False: self._edit_building(None))
        self.waiting_btn = _button("Waiting for approval")
        self.waiting_btn.clicked.connect(lambda _=False: self._show_waiting())
        self.waiting_btn.setVisible(False)
        self.signature_btn = _button("My signature")
        self.signature_btn.clicked.connect(lambda _=False: SignatureDialog(self, self._agreements).exec())
        self.signature_btn.setVisible(Session.can(ag.SIGNATURE))
        self.print_all_btn = _button("Print all buildings")
        self.print_all_btn.clicked.connect(lambda _=False: self._print_list(self._svc.save_buildings_pdf))
        self.print_unsold_btn = _button("Print unsold items")
        self.print_unsold_btn.clicked.connect(lambda _=False: self._print_list(self._svc.save_unsold_pdf))
        self.print_unsold_btn.setVisible(bool(Session.can(ds.WRITE)))
        self.accidents_btn = _button("⚠  Accident register")
        self.accidents_btn.clicked.connect(lambda _=False: open_register(self))
        self.accidents_btn.setVisible(Session.can(SAFETY_READ))
        head.addWidget(self.waiting_btn)
        head.addWidget(self.signature_btn)
        head.addWidget(self.accidents_btn)
        head.addWidget(self.print_all_btn)
        head.addWidget(self.print_unsold_btn)
        head.addWidget(refresh)
        head.addWidget(self.add_btn)
        root.addLayout(head)
        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setMaximumWidth(280)
        self.list.currentRowChanged.connect(self._picked)
        body.addWidget(self.list)
        right = QVBoxLayout()
        top = QHBoxLayout()
        self.name = QLabel("Pick a building on the left.")
        self.name.setStyleSheet("font-weight: 700;")
        self.name.setWordWrap(True)
        self.edit_btn = _button("Edit")
        self.edit_btn.clicked.connect(lambda _=False: self._edit_building(self.current["building"]))
        self.map_btn = _button("Open on map")
        self.map_btn.clicked.connect(lambda _=False: open_map(self.current["building"]["latitude"], self.current["building"]["longitude"]))
        self.map_btn.setVisible(False)
        self.print_btn = _button("Print statement")
        self.print_btn.clicked.connect(lambda _=False: self._print())
        self.print_btn.setVisible(False)
        top.addWidget(self.name, 1)
        top.addWidget(self.print_btn)
        top.addWidget(self.map_btn)
        top.addWidget(self.edit_btn)
        self.delete_btn = _button("Delete")
        self.delete_btn.clicked.connect(lambda _=False: self._delete_building())
        top.addWidget(self.delete_btn)
        right.addLayout(top)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right.addWidget(self.summary)
        self.tabs = QTabWidget()
        right.addWidget(self.tabs, 1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        self.due_btn, self.pay_btn = _button("Add instalment"), _button("Add payment", primary=True)
        self.dues = _table(["Due on", "Amount", "Note"], 2)
        self.payments = _table(["Date", "Amount", "For", "By", "Reference", ""], 4)
        self._tab("Money", [self.due_btn, self.pay_btn], [QLabel("Instalments expected"), self.dues, QLabel("Payments"), self.payments])
        self.cost_btn = _button("Add cost", primary=True)
        self.costs = _table(["Date", "For", "Amount", "Paid to", "Vehicle / note", ""], 4)
        self._tab("Costs", [self.cost_btn], [self.costs])
        self.found_btn = _button("Add what came out", primary=True)
        self.found = _table(["What", "Description", "Quantity", "Worth about", "Now", "Sold for", "", ""], 1)
        self._tab("What came out", [self.found_btn], [self.found])
        self.partners = PartnerPanel(self._svc)
        self.tabs.addTab(self.partners, "Partners")
        self.photos = PhotoWall(self._svc, self.refresh_async)
        self.tabs.addTab(self.photos, "Pictures")
        self.agreement = AgreementPanel(self._agreements, self._count_waiting)
        self.tabs.addTab(self.agreement, "Agreement")
        self.due_btn.clicked.connect(lambda _=False: self._add("dues", "Instalment", DUE))
        self.pay_btn.clicked.connect(lambda _=False: self._add("payments", "Payment", PAYMENT))
        self.cost_btn.clicked.connect(lambda _=False: self._add("costs", "Cost", COST))
        self.found_btn.clicked.connect(lambda _=False: self._add("recovered", "What came out", FOUND))
        self.add_btn.setVisible(Session.can(ds.WRITE))
        self._enable()

    def _tab(self, name: str, buttons: list, widgets: list):
        page = QWidget()
        v = QVBoxLayout(page)
        row = QHBoxLayout()
        row.addStretch()
        for b in buttons:
            row.addWidget(b)
        v.addLayout(row)
        for w in widgets:
            v.addWidget(w, 1 if isinstance(w, QTableWidget) else 0)
        self.tabs.addTab(page, name)

    def _may(self, action: str) -> bool:
        return bool(self.current) and Session.can(action, self.current["building"]["place_id"])

    def _enable(self):
        self.print_btn.setVisible(bool(self.current))
        self.edit_btn.setVisible(self._may(ds.WRITE))
        self.delete_btn.setVisible(self._may(ds.DELETE))
        for b in (self.due_btn, self.pay_btn):
            b.setVisible(self._may(ds.MONEY))
        for b in (self.cost_btn, self.found_btn):
            b.setVisible(self._may(ds.WRITE))

    # ------------------------------------------------------------------ loading
    def _fetch(self):
        places = [p for p in self._places_svc.places() if p.get("is_active", True)]
        return places, self._svc.buildings()

    def refresh_data(self):
        self._show(self._fetch())
        self._count_waiting()

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)
        self._count_waiting()

    # ------------------------------------------------------ waiting for approval
    def _count_waiting(self):
        if Session.can(ag.APPROVE):  # an older server has none: the button just stays away
            run_async(self._agreements.waiting, self._show_count, lambda _e: self._show_count([]), lambda _r: None)

    def _show_count(self, rows: list):
        self._waiting = rows
        self.waiting_btn.setText(f"Waiting for approval ({len(rows)})")
        self.waiting_btn.setVisible(bool(rows))

    def _show_waiting(self):
        d = WaitingDialog(self, self._waiting)
        if not (d.exec() and d.chosen):
            return
        a = d.chosen
        for row in range(self.list.count()):
            if self.list.item(row).data(Qt.ItemDataRole.UserRole) == a["building_id"]:
                self.list.setCurrentRow(row)
        self.tabs.setCurrentWidget(self.agreement)
        self.agreement.read_and_approve(a)

    def _show(self, data):
        self._places, self._buildings = data
        keep = self.current["building"]["id"] if self.current else None
        self.list.blockSignals(True)
        self.list.clear()
        for b in self._buildings:
            item = QListWidgetItem(f"{b['code']}  {b['name']}\n{ds.word(ds.CLIENTS, b['client_kind'])} · {ds.word(ds.STATUSES, b['status'])}")
            item.setData(Qt.ItemDataRole.UserRole, b["id"])
            self.list.addItem(item)
            if b["id"] == keep:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        if keep:
            self.load(keep)
        elif self._buildings:
            self.list.setCurrentRow(0)

    def _picked(self, row: int):
        item = self.list.item(row)
        if item:
            self.load(item.data(Qt.ItemDataRole.UserRole))

    def load(self, building_id: str):
        def done(s):
            item = self.list.currentItem()
            if s and (item is None or item.data(Qt.ItemDataRole.UserRole) == s["building"]["id"]):
                self.show_statement(s)

        run_async(lambda: self._svc.statement(building_id), done, self._failed)

    def show_statement(self, s: dict):
        self.current = s
        b = s["building"]
        who = " · ".join(x for x in (b.get("client_name"), b.get("address"), b.get("order_no")) if x)
        self.name.setText(f"{b['code']}  {b['name']}" + (f"\n{who}" if who else ""))
        tax = f"\nTax: {b['tax_note']}" if b.get("tax_note") else ""
        about = f"{b['about']}\n\n" if b.get("about") else ""
        self.summary.setText(about + ds.summary(s) + tax)
        self.map_btn.setVisible(b.get("latitude") is not None)
        self.print_btn.setVisible(True)
        self.agreement.show_building(b)
        self.partners.show_building(b)
        self.photos.show_photos(b["id"], s.get("photos") or [], bool(Session.can(ds.WRITE, b["place_id"])))
        self._fill(self.dues, [[x["due_date"], inr(x["amount"]), x.get("note") or ""] for x in s["dues"]])
        self._fill(
            self.payments,
            [[x["paid_on"], inr(x["amount"]), ds.word(ds.PURPOSES, x["purpose"]), ds.word(ds.METHODS, x["method"]),
              (f"Undone: {x['void_reason']}" if x.get("voided_at") else x.get("reference") or "")] for x in s["payments"]],
        )
        self._fill(
            self.costs,
            [[x["spent_on"], ds.word(ds.COSTS, x["kind"]), inr(x["amount"]), x.get("payee") or "",
              (f"Undone: {x['void_reason']}" if x.get("voided_at") else
               " · ".join(str(v) for v in (x.get("vehicle_no"), f"{x['trips']} trip(s)" if x.get("trips") else None, x.get("note")) if v))]
             for x in s["costs"]],
        )
        self._fill(
            self.found,
            [[(ds.word(ds.WOODS, x["wood"]) + " " if x.get("wood") else "") + ds.word(ds.KINDS, x["kind"]), x.get("description") or "",
              f"{ds.number(x['quantity'])} {x['unit']}", inr(x["estimated_value"]), ds.word(ds.SHOWN_STATES, x["state"]),
              ds.sold_text(x)] for x in s["recovered"]],
        )
        for table, rows, what, action in ((self.payments, s["payments"], "payments", ds.MONEY), (self.costs, s["costs"], "costs", ds.WRITE)):
            for r, row in enumerate(rows):
                if not row.get("voided_at") and self._may(action):
                    self._row_button(table, r, 5, "Undo", lambda w=what, x=row: self._undo(w, x))
        if self._may(ds.WRITE):
            for r, row in enumerate(s["recovered"]):
                if row["state"] == "in_depot":  # it is a timber lot now: changed and sold there
                    continue
                self._row_button(self.found, r, 6, "Edit / sell", lambda x=row: self._edit_found(x))
                if row["state"] in ds.UNSOLD and (row["kind"] in ds.WOODEN or row.get("wood")):
                    self._row_button(self.found, r, 7, "To timber depot", lambda x=row: self._to_depot(x))
        self._enable()

    def _fill(self, table: QTableWidget, rows: list):
        table.setRowCount(0)
        table.setRowCount(len(rows))
        for r, values in enumerate(rows):
            for c, text in enumerate(values):
                table.setItem(r, c, QTableWidgetItem(str(text)))

    def _row_button(self, table, row: int, col: int, text: str, slot):
        b = IconButton(text)
        b.setStyleSheet(Theme.btn_table_action())
        b.clicked.connect(lambda _=False: slot())
        table.setCellWidget(row, col, b)

    # ------------------------------------------------------------------ changing
    def _ask(self, title: str, fields: list, what: str, values: dict | None = None) -> dict | None:
        dialog = FieldDialog(self, title, fields, values)
        while dialog.exec():
            data, problem = tidy(what, dialog.data())
            if not problem:
                return data
            QMessageBox.warning(self, title, problem)
        return None

    def _save(self, work):
        run_async(work, lambda _r: (toast(self, "Saved"), self.refresh_async()), self._failed)

    def _edit_building(self, building: dict | None):
        places = [p for p in self._places if Session.can(ds.WRITE, p["id"])]
        data = self._ask("Edit building" if building else "Add building", building_fields(places), "building", building)
        if data:
            self._save(lambda: self._svc.save_building(data, building["id"] if building else None))

    def _delete_building(self):
        if not self.current:
            return
        b = self.current["building"]
        yes = QMessageBox.StandardButton.Yes
        ask = QMessageBox.question(self, "Delete building", f"Delete {b['code']} {b['name']}? Only one with nothing recorded on it can be deleted.", yes | QMessageBox.StandardButton.No)
        if ask != yes:
            return

        def done(_result):
            self.current = None
            self.name.setText("Pick a building on the left.")
            self.summary.clear()
            self._enable()
            toast(self, "Deleted")
            self.refresh_async()

        run_async(lambda: self._svc.delete_building(b["id"]), done, self._failed)

    def _add(self, what: str, title: str, fields: list):
        if not self.current:
            return
        bid = self.current["building"]["id"]
        data = self._ask(title, fields, what)
        if data:
            self._save(lambda: self._svc.add(bid, what, data))

    def _edit_found(self, item: dict):
        data = self._ask("What came out", FOUND, "recovered", item)
        if data:
            self._save(lambda: self._svc.edit_recovered(item["id"], data))

    def _to_depot(self, item: dict):
        run_async(lambda: (self._timber.species(), self._timber.grades()), lambda got: self._ask_depot(item, *got), self._failed)

    def _ask_depot(self, item: dict, species: list, grades: list):
        species = [x for x in species if x.get("is_active", True)]
        if not species:
            QMessageBox.information(self, "To timber depot", "Add the kinds of wood in Timber depot first.")
            return
        here = self.current["building"]["place_id"]
        places = sorted((p for p in self._places if Session.can(ds.WRITE, p["id"])), key=lambda p: p["id"] != here)
        start = {
            "form": "log" if item["kind"] == "log" else "sawn",
            "pieces": item["quantity"] if item["unit"] == "pc" else 1,
        }
        data = self._ask("To timber depot", depot_fields(species, [g for g in grades if g.get("is_active", True)], places), "depot", start)
        if data:
            run_async(lambda: self._svc.to_timber(item["id"], data), self._moved, self._failed)

    def _moved(self, lot: dict):
        toast(self, f"Now in the depot as lot {lot['lot_code']}, {ds.number(lot['cft'])} cft")
        self.refresh_async()

    def _undo(self, what: str, row: dict):
        why, ok = QInputDialog.getText(self, "Undo", f"Why undo {inr(row['amount'])}? (kept on record)")
        if not ok:
            return
        if len(why.strip()) < 3:
            QMessageBox.warning(self, "Undo", "Say why, in a few words.")
            return
        self._save(lambda: self._svc.undo(what, row["id"], why.strip()))

    def _print(self):
        """The statement, ending with the signature lines, opened as a PDF to print."""
        if not self.current:
            return
        b = self.current["building"]
        run_async(lambda: self._svc.save_statement_pdf(b), lambda path: self._open(str(path)), self._failed)

    def _print_list(self, make):
        """A list of all buildings, or of what is unsold, opened as a PDF to print."""
        run_async(make, lambda path: self._open(str(path)), self._failed)

    def _failed(self, exc):
        QMessageBox.warning(self, "Demolition", reason(exc))
