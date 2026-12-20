"""
ui/labour_screen.py

Daily labour (coolies): tick who came on the day's sheet, pay what is owed (daily or weekly,
by cash, UPI or bank), and keep the list of workers.
"""

from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import (
    QCheckBox,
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
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from services import demolition_service as ds
from services import labour_service as ls
from services.money import inr
from services.places_service import PlacesService
from services.sales_service import BillPdfError, SalesService
from services.safety_service import READ as SAFETY_READ
from services.session import Session
from ui.forms import toast
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme
from ui.safety_dialogs import open_register
from ui.till_screen import reason
from ui.workers import load_async, run_async


def _button(text: str, primary: bool = False) -> IconButton:
    b = IconButton(text)
    b.setStyleSheet(Theme.btn_primary() if primary else Theme.btn_secondary())
    return b


def _row_button(text: str, slot) -> IconButton:
    b = IconButton(text)
    b.setStyleSheet(Theme.btn_table_action())
    b.clicked.connect(lambda _=False: slot())
    return b


def _table(headers: list[str], stretch: int = 0) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(46)
    Theme.style_table(t)
    return t


def _money(value=0, maximum=100000) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(0, maximum)
    s.setDecimals(2)
    s.setPrefix("₹ ")
    s.setValue(float(value or 0))
    s.setStyleSheet(Theme.input_style())
    return s


class WorkerDialog(QDialog):
    def __init__(self, parent, places: list, worker: dict | None = None):
        super().__init__(parent)
        w = worker or {}
        self.setWindowTitle("Edit worker" if worker else "Add worker")
        self.setMinimumWidth(420)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)
        self.name, self.phone, self.notes = QLineEdit(w.get("name") or ""), QLineEdit(w.get("phone") or ""), QLineEdit(w.get("notes") or "")
        self.place = QComboBox()
        for p in places:
            self.place.addItem(p["name"], p["id"])
        self.place.setCurrentIndex(max(0, self.place.findData(w.get("place_id"))))
        self.rate = _money(w.get("day_rate"))
        self.cycle = QComboBox()
        for label, value in ls.CYCLES:
            self.cycle.addItem(label, value)
        self.cycle.setCurrentIndex(max(0, self.cycle.findData(w.get("pay_cycle") or "daily")))
        self.active = QCheckBox("Still working with us")
        self.active.setChecked(w.get("is_active", True))
        for x in (self.name, self.phone, self.notes, self.place, self.cycle):
            x.setStyleSheet(Theme.input_style())
        for label, widget in (
            ("Name *", self.name), ("Phone", self.phone), ("Works at *", self.place), ("Rate for a day *", self.rate),
            ("Paid", self.cycle), ("Notes", self.notes), ("", self.active),
        ):
            form.addRow(label, widget)
        row = QHBoxLayout()
        row.addStretch()
        cancel, ok = _button("Cancel"), _button("Save", primary=True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        form.addRow(row)

    def problem(self) -> str:
        if len(self.name.text().strip()) < 2:
            return "Enter the name."
        if not self.place.currentData():
            return "Add a place first."
        return "" if self.rate.value() > 0 else "Enter the rate for a day."

    def _accept(self):
        if self.problem():
            QMessageBox.warning(self, "Worker", self.problem())
            return
        self.accept()

    def data(self) -> dict:
        return {
            "name": self.name.text().strip(), "phone": self.phone.text().strip() or None, "place_id": self.place.currentData(),
            "day_rate": f"{self.rate.value():.2f}", "pay_cycle": self.cycle.currentData(), "is_active": self.active.isChecked(),
            "notes": self.notes.text().strip() or None,
        }


class SheetLine:
    """The widgets of one worker's row on the day's sheet, and what they held when loaded."""

    def __init__(self, row: dict):
        self.worker, day = row["worker"], row.get("day") or {}
        self.paid = bool(day.get("payment_id"))
        self.portion = QComboBox()
        for label, value in ls.PORTIONS:
            self.portion.addItem(label, value)
        have = ls.d(day.get("portion"))
        index = next((i for i, (_l, v) in enumerate(ls.PORTIONS) if ls.d(v) == have), -1)
        if index < 0:  # a part of a day entered elsewhere: keep it selectable
            self.portion.addItem(f"{have:f} day", str(have))
            index = self.portion.count() - 1
        self.portion.setCurrentIndex(index)
        self.rate = _money(day.get("rate") or self.worker["day_rate"])
        self.extra = _money(day.get("extra"))
        self.note = QLineEdit(day.get("note") or "")
        self.note.setStyleSheet(Theme.input_style())
        self.before = self.state()
        for w in (self.portion, self.rate, self.extra, self.note):
            w.setEnabled(not self.paid and Session.can(ls.MARK))

    def state(self) -> tuple:
        portion = self.portion.currentData()
        if ls.d(portion) == 0:
            return ("0",)  # not marked: the rest does not matter
        return (portion, round(self.rate.value(), 2), round(self.extra.value(), 2), self.note.text().strip())

    def amount(self):
        return ls.day_amount(self.portion.currentData(), self.rate.value(), self.extra.value())

    def changed(self) -> bool:
        return not self.paid and self.state() != self.before

    def body(self, place_id: str, day: str, building_id: str | None = None) -> dict:
        extra = {"building_id": building_id} if building_id else {}  # left out: it stays as it was
        return {
            **extra,
            "worker_id": self.worker["id"], "place_id": place_id, "work_date": day, "portion": self.portion.currentData(),
            "rate": f"{self.rate.value():.2f}", "extra": f"{self.extra.value():.2f}", "note": self.note.text().strip() or None,
        }


class LabourScreen(QWidget):
    def __init__(self, svc=None, places=None, demolition=None):
        super().__init__()
        self._svc, self._places_svc = svc or ls.LabourService(), places or PlacesService()
        self._demolition = demolition or ds.DemolitionService()
        self._places: list[dict] = []
        self._workers: list[dict] = []
        self.lines: list[SheetLine] = []
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    # ------------------------------------------------------------------ layout
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Daily labour")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        self.accidents_btn = _button("⚠  Accident register")
        self.accidents_btn.clicked.connect(lambda _=False: open_register(self))
        self.accidents_btn.setVisible(Session.can(SAFETY_READ))
        head.addWidget(self.accidents_btn)
        refresh = _button("🔄  Refresh")
        refresh.clicked.connect(self.refresh_async)
        head.addWidget(refresh)
        root.addLayout(head)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        today = QWidget()
        v = QVBoxLayout(today)
        bar = QHBoxLayout()
        self.place = QComboBox()
        self.place.setStyleSheet(Theme.input_style())
        self.day = QDateEdit(QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("ddd dd MMM yyyy")
        self.day.setMaximumDate(QDate.currentDate())
        bar.addWidget(self.place)
        bar.addWidget(self.day)
        self.building = QComboBox()
        self.building.setStyleSheet(Theme.input_style())
        self.building.setToolTip("Marks saved now count on this demolition building")
        self.building.addItem("No demolition building", None)
        self.building.setVisible(Session.can(ds.READ))
        bar.addWidget(self.building)
        bar.addStretch()
        self.all_btn = _button("Everyone full day")
        self.all_btn.clicked.connect(self._all_full)
        self.save_btn = _button("Save the day", primary=True)
        self.save_btn.clicked.connect(self._save_day)
        bar.addWidget(self.all_btn)
        bar.addWidget(self.save_btn)
        self.register_btn = _button("🖨  Print month register")
        self.register_btn.setToolTip("The muster roll and wage register for this place, for the month of the date chosen")
        self.register_btn.clicked.connect(self._print_register)
        bar.addWidget(self.register_btn)
        v.addLayout(bar)
        self.sheet = _table(["Worker", "Worked", "Rate", "Extra", "Note", "For the day"], stretch=4)
        v.addWidget(self.sheet, 1)
        self.total = QLabel()
        self.total.setStyleSheet("font-weight: 600;")
        v.addWidget(self.total)
        self.tabs.addTab(today, "Today's sheet")

        owe = QWidget()
        v = QVBoxLayout(owe)
        self.dues = _table(["Worker", "Place", "Paid", "Days", "Owed", "Days from", "", ""])
        self.paid = _table(["Paid on", "Worker", "Days", "Amount", "How", "", ""], stretch=1)
        v.addWidget(self.dues, 2)
        v.addWidget(QLabel("Recent payments"))
        v.addWidget(self.paid, 1)
        self.tabs.addTab(owe, "To pay")

        people = QWidget()
        v = QVBoxLayout(people)
        bar = QHBoxLayout()
        bar.addStretch()
        self.add_btn = _button("➕  Add worker", primary=True)
        self.add_btn.clicked.connect(lambda _=False: self._edit_worker(None))
        bar.addWidget(self.add_btn)
        v.addLayout(bar)
        self.people = _table(["Name", "Phone", "Place", "Day rate", "Paid", "Status", ""])
        v.addWidget(self.people, 1)
        self.tabs.addTab(people, "Workers")

        self.add_btn.setVisible(Session.can(ls.WRITE))
        for b in (self.all_btn, self.save_btn):
            b.setVisible(Session.can(ls.MARK))
        self.place.currentIndexChanged.connect(lambda _i: self.load_sheet())
        self.day.dateChanged.connect(lambda _d: self.load_sheet())

    # ------------------------------------------------------------------ loading
    def _fetch(self):
        places = [p for p in self._places_svc.places() if p.get("is_active", True) and Session.can(ls.READ, p["id"])]
        buildings = []
        if Session.can_any(ds.READ):
            try:
                buildings = [b for b in self._demolition.buildings() if b["status"] != "closed"]
            except Exception:  # an older server: coolies still work without it
                buildings = []
        return places, self._svc.workers(include_off=True), self._svc.dues(), self._svc.payments(), buildings

    def refresh_data(self):
        self._show(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)

    def _place_name(self, place_id) -> str:
        return next((p["name"] for p in self._places if p["id"] == place_id), "")

    def _print_register(self, _checked=False):
        place = self.place.currentData()
        if not place:
            QMessageBox.information(self, "Month register", "There is no place to print for yet.")
            return
        sales = SalesService()
        try:
            sales.open_pdf(sales.fetch_and_save_muster(place, self.day.date().toString("yyyy-MM")))
        except BillPdfError as exc:
            QMessageBox.warning(self, "Month register", str(exc))

    def _show(self, data):
        self._places, self._workers, dues, payments, buildings = data
        chosen = self.building.currentData()
        self.building.clear()
        self.building.addItem("No demolition building", None)
        for b in buildings:
            self.building.addItem(f"{b['code']}  {b['name']}", b["id"])
        self.building.setCurrentIndex(max(0, self.building.findData(chosen)))
        self.building.setVisible(bool(buildings))
        keep = self.place.currentData()
        self.place.blockSignals(True)
        self.place.clear()
        for p in self._places:
            self.place.addItem(p["name"], p["id"])
        if keep is None:  # open on a place that has workers
            keep = next((w["place_id"] for w in self._workers if w.get("is_active", True)), None)
        self.place.setCurrentIndex(max(0, self.place.findData(keep)))
        self.place.blockSignals(False)
        self._show_dues(dues)
        self._show_payments(payments)
        self._show_workers()
        self.load_sheet()

    def load_sheet(self):
        place, day = self.place.currentData(), self.day.date().toString("yyyy-MM-dd")
        if not place:
            self._show_sheet([])
            return

        def done(rows):
            if (place, day) == (self.place.currentData(), self.day.date().toString("yyyy-MM-dd")):
                self._show_sheet(rows)

        run_async(lambda: self._svc.sheet(place, day), done, self._failed)

    def _show_sheet(self, rows: list):
        self.lines = [SheetLine(r) for r in rows]
        self.sheet.setRowCount(len(self.lines))
        for r, line in enumerate(self.lines):
            name = line.worker["name"] + ("  (paid)" if line.paid else "")
            self.sheet.setItem(r, 0, QTableWidgetItem(name))
            for c, w in ((1, line.portion), (2, line.rate), (3, line.extra), (4, line.note)):
                self.sheet.setCellWidget(r, c, w)
            self.sheet.setItem(r, 5, QTableWidgetItem(""))
            line.portion.currentIndexChanged.connect(lambda _i: self._recount())
            line.rate.valueChanged.connect(lambda _v: self._recount())
            line.extra.valueChanged.connect(lambda _v: self._recount())
        self._recount()

    def _recount(self):
        total, came = ls.d(0), 0
        for r, line in enumerate(self.lines):
            amount = line.amount()
            self.sheet.item(r, 5).setText(inr(amount) if amount else "")
            total += amount
            came += 1 if amount else 0
        self.total.setText(
            f"{came} came, {inr(total)} for the day" if self.lines else "No workers at this place yet: add them under Workers."
        )

    # ------------------------------------------------------------------ the day
    def _all_full(self, _checked=False):
        for line in self.lines:
            if not line.paid and ls.d(line.portion.currentData()) == 0 and line.worker.get("is_active", True):
                line.portion.setCurrentIndex(line.portion.findData("1"))

    def _save_day(self, _checked=False):
        place, day = self.place.currentData(), self.day.date().toString("yyyy-MM-dd")
        bodies = [line.body(place, day, self.building.currentData()) for line in self.lines if line.changed()]
        if not bodies:
            toast(self, "Nothing has changed")
            return

        def work():
            for body in bodies:
                self._svc.mark(body)

        self.save_btn.setEnabled(False)

        def done(_r):
            self.save_btn.setEnabled(True)
            toast(self, "Saved")
            self.refresh_async()

        def failed(exc):  # some rows may have been saved: reload to show what the server has
            self.save_btn.setEnabled(True)
            self._failed(exc)
            self.refresh_async()

        run_async(work, done, failed)

    # ------------------------------------------------------------------ paying
    def _show_dues(self, dues: list):
        self.dues.setRowCount(len(dues))
        for r, x in enumerate(dues):
            values = [
                x["name"], self._place_name(x["place_id"]), "Weekly" if x["pay_cycle"] == "weekly" else "Daily",
                f"{ls.d(x['days']).normalize():f}", inr(x["amount"]), f"{x['from_date']} to {x['upto']}",
                "Due now" if x["due_now"] else "At week end",
            ]
            for c, text in enumerate(values):
                self.dues.setItem(r, c, QTableWidgetItem(text))
            if Session.can(ls.PAY, x["place_id"]):
                self.dues.setCellWidget(r, 7, _row_button("Pay", lambda row=x: self._pay(row)))

    def _pay(self, due: dict):
        label, ok = QInputDialog.getItem(
            self, "Pay", f"Pay {due['name']} {inr(due['amount'])} for {due['from_date']} to {due['upto']}.\nPaid by:",
            [m for m, _v in ls.METHODS], 0, False,
        )
        if not ok:
            return
        body = {
            "worker_id": due["worker_id"], "place_id": due["place_id"], "upto": due["upto"],
            "method": dict(ls.METHODS)[label], "expected": str(due["amount"]),
        }

        def done(p):
            extra = " It was taken out of the open till." if (p or {}).get("from_till") else ""
            QMessageBox.information(self, "Paid", f"{due['name']} was paid {inr(due['amount'])}.{extra}")
            self.refresh_async()

        run_async(lambda: self._svc.pay(body), done, lambda e: (self._failed(e), self.refresh_async()))

    def _show_payments(self, payments: list):
        self.paid.setRowCount(len(payments))
        for r, p in enumerate(payments):
            values = [
                p["paid_on"], p["name"], f"{ls.d(p['days']).normalize():f}", inr(p["amount"]),
                p["method"].upper() if p["method"] == "upi" else p["method"].title(), "Undone" if p["voided"] else "",
            ]
            for c, text in enumerate(values):
                self.paid.setItem(r, c, QTableWidgetItem(text))
            if not p["voided"] and Session.can(ls.PAY, p["place_id"]):
                self.paid.setCellWidget(r, 6, _row_button("Undo", lambda row=p: self._undo(row)))
            else:
                self.paid.removeCellWidget(r, 6)

    def _undo(self, payment: dict):
        why, ok = QInputDialog.getText(self, "Undo payment", f"Why undo {inr(payment['amount'])} to {payment['name']}? (kept on record)")
        if not ok:
            return
        if len(why.strip()) < 3:
            QMessageBox.warning(self, "Undo payment", "Say why, in a few words.")
            return
        run_async(lambda: self._svc.undo(payment["id"], why.strip()), lambda _r: self.refresh_async(), self._failed)

    # ------------------------------------------------------------------ workers
    def _show_workers(self):
        self.people.setRowCount(len(self._workers))
        for r, w in enumerate(self._workers):
            values = [
                w["name"], w.get("phone") or "", self._place_name(w["place_id"]), inr(w["day_rate"]),
                "Weekly" if w["pay_cycle"] == "weekly" else "Daily", "Active" if w.get("is_active", True) else "Switched off",
            ]
            for c, text in enumerate(values):
                self.people.setItem(r, c, QTableWidgetItem(text))
            if Session.can(ls.WRITE, w["place_id"]):
                self.people.setCellWidget(r, 6, _row_button("Edit", lambda row=w: self._edit_worker(row)))

    def _edit_worker(self, worker: dict | None):
        places = [p for p in self._places if Session.can(ls.WRITE, p["id"])]
        dialog = WorkerDialog(self, places, worker)
        if not dialog.exec():
            return
        data = dialog.data()
        run_async(
            lambda: self._svc.save_worker(data, worker["id"] if worker else None),
            lambda _r: (toast(self, "Saved"), self.refresh_async()),
            self._failed,
        )

    def _failed(self, exc):
        QMessageBox.warning(self, "Daily labour", reason(exc))
