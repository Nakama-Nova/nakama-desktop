"""
ui/demolition_partners.py

The Partners tab of a demolition building. A partner shares its profit or loss by a fixed
percentage or by the money each put in; a lender only gets their money back. Shows what each
put in or took out, and where that leaves us with them.
"""

from PyQt6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import demolition_service as ds
from services.money import inr
from services.session import Session
from ui.field_dialog import FieldDialog
from ui.forms import toast
from ui.icons import IconButton
from ui.theme import Theme
from ui.till_screen import reason
from ui.workers import run_async

TITLE = "Partners"
KINDS = [("Partner: fixed percentage", "percent"), ("Partner: by money put in", "invested"), ("Debt: we return it", "debt")]
PARTNER = [
    ("name", "Name *", "text"), ("kind", "Terms", "choice", KINDS),
    ("share_percent", "Fixed percentage only: share %", "number"),
]
MONEY = [
    ("paid_on", "Date", "date"), ("direction", "Which way", "choice", [("Partner gave us", "in"), ("We gave the partner", "out")]),
    ("amount", "Amount *", "money"), ("method", "By", "choice", ds.METHODS), ("note", "Note", "text"),
]


def _result(value) -> str:
    amount = ds.d(value)
    return f"{'profit' if amount >= 0 else 'loss'} {inr(abs(amount))}"


def partner_data(data: dict) -> tuple[dict, str]:
    """The form's answers as the server takes them, or what is wrong."""
    if data["kind"] != "percent":
        return {**data, "share_percent": None}, ""
    if not data.get("share_percent"):
        return {}, "Enter their share in percent."
    return {**data, "share_percent": f"{float(data['share_percent']):.2f}"}, ""


def terms(p: dict) -> str:
    if p["kind"] == "debt":
        return "Debt"
    return f"{ds.number(p['share_percent'])}%" + (" by money" if p["kind"] == "invested" else "")


def owes(balance) -> str:
    amount = ds.d(balance)
    if amount == 0:
        return "Settled"
    return f"We owe {inr(amount)}" if amount > 0 else f"Owes us {inr(-amount)}"


def _table(headers: list[str], stretch: int) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    t.setStyleSheet(Theme.table_style())
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return t


class PartnerPanel(QWidget):
    def __init__(self, svc):
        super().__init__()
        self._svc = svc
        self._building: dict | None = None
        self.view: dict | None = None
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.ours_btn = IconButton("Our money")
        self.ours_btn.setStyleSheet(Theme.btn_secondary())
        self.ours_btn.clicked.connect(lambda _=False: self._add_ours())
        self.ours_btn.setVisible(False)
        self.add_btn = IconButton("Add partner or lender")
        self.add_btn.setStyleSheet(Theme.btn_primary())
        self.add_btn.clicked.connect(lambda _=False: self._edit(None))
        self.add_btn.setVisible(False)
        row.addWidget(self.summary, 1)
        row.addWidget(self.ours_btn)
        row.addWidget(self.add_btn)
        v.addLayout(row)
        self.partners = _table(["Name", "Terms", "Put in", "Taken out", "Share of result", "Stands", "", "", ""], 0)
        v.addWidget(self.partners, 1)
        v.addWidget(QLabel("Money in and out"))
        self.money = _table(["Date", "Partner", "Which way", "Amount", "By", "Note", ""], 5)
        v.addWidget(self.money, 1)

    def show_building(self, building: dict):
        if not self._building or self._building["id"] != building["id"]:
            self._clear()
        self._building = building
        self.add_btn.setVisible(self._may())
        run_async(lambda: self._svc.partners(building["id"]), self._show, self._failed)

    def _clear(self):
        self.view = None
        self.summary.clear()
        self.ours_btn.setVisible(False)
        self.partners.setRowCount(0)
        self.money.setRowCount(0)

    def _may(self) -> bool:
        return bool(self._building) and bool(Session.can(ds.MONEY, self._building["place_id"]))

    def _show(self, view: dict):
        if not view or view.get("building_id") != self._building["id"]:
            return  # another building was picked while this one was loading
        self.view = view
        if view["partners"]:
            self.summary.setText(
                f"Building so far: {_result(view['result'])}. Your part ({ds.number(view['our_percent'])}%): {_result(view['our_share'])}.\n"
                f"Counting what is unsold at its estimate: {_result(view['result_with_yard'])}, your part {_result(view['our_share_with_yard'])}."
            )
            if view["basis"] == "invested":
                self.summary.setText(self.summary.text() + (
                    "\nRecord your own money with “Our money”: until then the split is wrong."
                    if view["our_money_missing"] else f"\nYou put in {inr(view['our_invested'])}."
                ))
        else:
            self.summary.setText("No partners: this building is all yours.")
        self.ours_btn.setVisible(self._may() and view["basis"] == "invested")
        names = {p["id"]: p["name"] for p in view["partners"]}
        self._fill(self.partners, [[p["name"], terms(p), inr(p["put_in"]), inr(p["taken_out"]),
                                    "—" if p["kind"] == "debt" else _result(p["share"]), owes(p["balance"])] for p in view["partners"]])
        self._fill(self.money, [[m["paid_on"], names.get(m["partner_id"], "Us"), ds.word(MONEY[1][3], m["direction"]), inr(m["amount"]),
                                 ds.word(ds.METHODS, m["method"]), m.get("note") or ""] for m in view["money"]])
        if not self._may():
            return
        for r, p in enumerate(view["partners"]):
            for col, text, slot in ((6, "Money", self._add_money), (7, "Edit", self._edit), (8, "Remove", self._remove)):
                self._row_button(self.partners, r, col, text, lambda s=slot, x=p: s(x))
        for r, m in enumerate(view["money"]):
            self._row_button(self.money, r, 6, "Undo", lambda x=m: self._undo(x))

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

    def _ask(self, title: str, fields: list, values: dict | None = None) -> dict | None:
        dialog = FieldDialog(self, title, fields, values)
        return dialog.data() if dialog.exec() else None

    def _save(self, work):
        run_async(work, lambda _r: (toast(self, "Saved"), self.show_building(self._building)), self._failed)

    def _edit(self, partner: dict | None):
        bid = self._building["id"]
        title = "Edit" if partner else "Add partner or lender"
        dialog = FieldDialog(self, title, PARTNER, partner)
        while dialog.exec():
            data, problem = partner_data(dialog.data())
            if not problem:
                self._save(lambda: self._svc.save_partner(bid, data, partner["id"] if partner else None))
                return
            QMessageBox.warning(self, title, problem)

    def _add_money(self, partner: dict):
        data = self._ask(f"Money: {partner['name']}", MONEY)
        if data:
            self._save(lambda: self._svc.partner_money(partner["id"], data))

    def _add_ours(self):
        bid = self._building["id"]
        data = self._ask("Our money in this building", [
            ("paid_on", "Date", "date"), ("direction", "Which way", "choice", [("We put in", "in"), ("We took back", "out")]),
            ("amount", "Amount *", "money"), ("method", "By", "choice", ds.METHODS), ("note", "Note", "text"),
        ])
        if data:
            self._save(lambda: self._svc.our_money(bid, data))

    def _remove(self, partner: dict):
        yes = QMessageBox.StandardButton.Yes
        text = f"Remove {partner['name']}? Only a partner with no money recorded can be removed."
        if QMessageBox.question(self, TITLE, text, yes | QMessageBox.StandardButton.No) == yes:
            self._save(lambda: self._svc.remove_partner(partner["id"]))

    def _undo(self, money: dict):
        why, ok = QInputDialog.getText(self, "Undo", f"Why undo {inr(money['amount'])}? (kept on record)")
        if not ok:
            return
        if len(why.strip()) < 3:
            QMessageBox.warning(self, "Undo", "Say why, in a few words.")
            return
        self._save(lambda: self._svc.undo("partner-money", money["id"], why.strip()))

    def _failed(self, exc):
        QMessageBox.warning(self, TITLE, reason(exc))
