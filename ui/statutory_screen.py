"""
ui/statutory_screen.py

Statutory pay: pick a person, set what they earn each month (basic, DA, HRA, other, and the PF,
ESI and professional-tax switches), then work out a month: gross, PF, ESI, professional tax and
net pay, with the employer's side below. It only calculates; nothing is paid from here. The rates
are on a button, where the owner can also change them and the professional tax tables.
"""

from decimal import Decimal, InvalidOperation

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import statutory_service as ss
from services.money import inr
from services.places_service import PlacesService
from services.session import Session
from services.staff_service import StaffService
from services.statutory_service import StatutoryService
from ui.field_dialog import FieldDialog
from ui.forms import toast
from ui.icons import IconButton
from ui.pt_slabs_dialog import PtSlabsDialog
from ui.theme import Colors, Fonts, Theme
from ui.till_screen import reason
from ui.workers import load_async, run_async

NOTICE = (
    "Check the rates with your accountant before using these figures for real pay (see “Rates”). "
    "Income tax (TDS), gratuity and bonus are not worked out yet, and nothing here pays anyone."
)


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


def _money_box() -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(0, 99_999_999)
    box.setDecimals(2)
    box.setPrefix("₹ ")
    box.setStyleSheet(Theme.input_style())
    return box


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    Theme.style_table(t)
    return t


def breakdown_rows(p: dict) -> list[tuple[str, str, bool]]:
    """(label, amount, bold) for the month's pay, top to bottom. The same rows the table shows."""
    e, pf, esi = p["earned"], p["pf"], p["esi"]
    rows = [
        (f"Paid for {_d(p['paid_days']).normalize():f} of {p['basis_days']} days", "", True),
        ("Basic", inr(e["basic"]), False), ("Dearness allowance", inr(e["da"]), False),
        ("House rent allowance", inr(e["hra"]), False), ("Other allowance", inr(e["other_allowance"]), False),
        ("Gross pay", inr(p["gross"]), True),
        (f"PF, employee (on {inr(pf['wage'])})", f"- {inr(pf['employee'])}", False),
        ("ESI, employee" + ("" if esi["applies"] else " (not applicable)"), f"- {inr(esi['employee'])}", False),
        ("Professional tax" + (" (half-yearly: estimated from this month's pay)" if p.get("pt_estimated") else ""), f"- {inr(p['professional_tax'])}", False),
        ("Income tax (TDS)", "not worked out yet", False),
        ("Net pay", inr(p["net_pay"]), True),
        ("Employer pays on top", "", True),
        ("PF pension (EPS)", inr(pf["employer_eps"]), False), ("PF (EPF)", inr(pf["employer_epf"]), False),
        ("EDLI", inr(pf["edli"]), False), ("PF administration", inr(pf["admin"]), False),
        ("ESI, employer", inr(esi["employer"]), False),
        ("Cost to the business", inr(p["employer_cost"]), True),
    ]
    return rows


class RatesDialog(QDialog):
    """The statutory rates in force today. Someone allowed to change them picks a usual figure or
    types one, says from which month it applies, and saves only what changed."""

    def __init__(self, parent, rates: list, svc=None, states: list | None = None):
        super().__init__(parent)
        self.setWindowTitle("Statutory rates in force")
        self.setMinimumSize(560, 480)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self._svc, self._rows, self._states = svc, rates, states
        self.boxes: dict = {}
        editable = svc is not None and Session.can(ss.RATES)
        root = QVBoxLayout(self)
        note = QLabel(
            "Pick a figure or type one, choose the month it starts, and save. Earlier months keep the old figure."
            if editable
            else "These come from the server. Only the owner can change them; an old month always recomputes with the figure it used."
        )
        note.setWordWrap(True)
        root.addWidget(note)
        self.table = _table(["Rate", "Value"])
        self.table.setRowCount(len(rates))
        for r, row in enumerate(rates):
            value = f"{_d(row['value']).normalize():f}"
            self.table.setItem(r, 0, QTableWidgetItem(ss.RATE_LABELS.get(row["key"], row["key"])))
            self.table.setItem(r, 1, QTableWidgetItem("" if editable else value))
            if editable:
                box = QComboBox()
                box.setEditable(True)
                box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                choices = ss.RATE_CHOICES.get(row["key"], [])
                box.addItems(choices if value in choices else [value, *choices])
                box.setCurrentText(value)
                self.table.setCellWidget(r, 1, box)
                self.boxes[row["key"]] = box
        root.addWidget(self.table)
        bottom = QHBoxLayout()
        if editable:
            today = QDate.currentDate()
            self.from_month = QDateEdit(QDate(today.year(), today.month(), 1))
            self.from_month.setDisplayFormat("MMMM yyyy")
            self.from_month.setCalendarPopup(True)
            bottom.addWidget(QLabel("Changes apply from"))
            bottom.addWidget(self.from_month)
            slabs = IconButton("Professional tax tables")
            slabs.setStyleSheet(Theme.btn_secondary())
            slabs.clicked.connect(self._slabs)
            bottom.addWidget(slabs)
        bottom.addStretch()
        close = IconButton("Close")
        close.setStyleSheet(Theme.btn_secondary())
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        if editable:
            self.save_btn = IconButton("Save changes")
            self.save_btn.setStyleSheet(Theme.btn_primary())
            self.save_btn.clicked.connect(self._save)
            bottom.addWidget(self.save_btn)
        root.addLayout(bottom)

    def changes(self) -> tuple[dict, str]:
        """({key: new figure} for the boxes that differ, "") or ({}, what is wrong)."""
        out = {}
        for row in self._rows:
            key = row["key"]
            if key not in self.boxes:
                continue
            label = ss.RATE_LABELS.get(key, key)
            try:
                value = Decimal(self.boxes[key].currentText().replace(",", "").strip())
            except InvalidOperation:
                return {}, f"{label}: type a number."
            if not value.is_finite() or value < 0 or (key.endswith("_pct") and value > 100):
                return {}, f"{label}: that figure is out of range."
            if value != _d(row["value"]):
                out[key] = f"{value:f}"
        return out, ""

    def _slabs(self, _checked=False):
        PtSlabsDialog(self, self._svc, self._states).exec()

    def _save(self, _checked=False):
        changed, problem = self.changes()
        if not problem and not changed:
            problem = "Nothing has been changed."
        if problem:
            QMessageBox.warning(self, "Statutory rates", problem)
            return
        since = self.from_month.date().toString("yyyy-MM-01")
        run_async(
            lambda: self._svc.save_rates(since, changed),
            lambda _r: (toast(self, "Saved"), self.accept()),
            lambda exc: QMessageBox.warning(self, "Statutory rates", reason(exc)),
        )


def files_summary(d: dict) -> str:
    """The month's two files in plain words."""
    lines = [
        f"ESI: {d['esi_people']} people, wages {inr(d['esi_wages'])}. From staff {inr(d['esi_employee'])}, from the shop {inr(d['esi_employer'])}.",
        f"PF: {d['pf_people']} people. From staff {inr(d['pf_employee'])}, from the shop {inr(d['pf_employer'])}.",
    ]
    for key, words in (
        ("missing_esi_number", "Left out of ESI, no ESI number"),
        ("missing_uan", "Left out of PF, no PF number (UAN)"),
        ("no_days_marked", "No days marked in Attendance"),
    ):
        if d.get(key):
            lines.append(f"{words}: {', '.join(d[key])}")
    return "\n\n".join(lines)


class FilesDialog(QDialog):
    """The month's ESI sheet and PF file, to upload on the government websites."""

    FILES = {"esi": ("ESI-{}.csv", "Spreadsheet (*.csv)"), "pf": ("PF-ECR-{}.txt", "Text file (*.txt)")}

    def __init__(self, parent, svc):
        super().__init__(parent)
        self._svc = svc
        self.setWindowTitle("ESI and PF files")
        self.setMinimumWidth(560)
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        today = svc.today()
        self.month = QDateEdit(QDate(today.year, today.month, 1).addMonths(-1))
        self.month.setDisplayFormat("MMMM yyyy")
        self.month.setStyleSheet(Theme.input_style())
        self.month.dateChanged.connect(lambda _d: self.load())
        row = QHBoxLayout()
        row.addWidget(QLabel("Month"))
        row.addWidget(self.month)
        row.addStretch()
        root.addLayout(row)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)
        note = QLabel("Check the files with your accountant before the first upload. Nothing is sent from here. For ESI, copy the rows into the template the ESIC website gives.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {Colors.WARNING};")
        root.addWidget(note)
        buttons = QHBoxLayout()
        self.esi_btn = IconButton("Save ESI sheet")
        self.pf_btn = IconButton("Save PF file")
        close = IconButton("Close")
        for b, kind in ((self.esi_btn, "esi"), (self.pf_btn, "pf")):
            b.setStyleSheet(Theme.btn_primary())
            b.clicked.connect(lambda _c=False, k=kind: self.save(k))
            buttons.addWidget(b)
        buttons.addStretch()
        close.setStyleSheet(Theme.btn_secondary())
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        root.addLayout(buttons)
        self.load()

    def month_value(self) -> str:
        return ss.month_text(self.month.date().year(), self.month.date().month())

    def load(self):
        try:
            self.summary.setText(files_summary(self._svc.month_files(self.month_value())))
        except Exception as exc:  # say why in the window, not a pop-up
            self.summary.setText(reason(exc))

    def save(self, kind: str):
        month = self.month_value()
        name, filters = self.FILES[kind]
        path, _ = QFileDialog.getSaveFileName(self, "Save the file", name.format(month), filters)
        if not path:
            return
        try:
            out = self._svc.save_file(kind, month, path)
        except Exception as exc:
            QMessageBox.warning(self, "ESI and PF files", reason(exc))
            return
        QMessageBox.information(self, "ESI and PF files", f"Saved to {out}")


class StatutoryScreen(QWidget):
    def __init__(self, svc: StatutoryService | None = None, staff: StaffService | None = None):
        super().__init__()
        self._svc, self._staff = svc or StatutoryService(), staff or StaffService()
        self._people: list[dict] = []
        self._places: dict = {}
        self._user: dict | None = None
        self._busy = False
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    # ------------------------------------------------------------------ layout
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Statutory pay")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        rates = IconButton("Rates")
        rates.setStyleSheet(Theme.btn_secondary())
        rates.clicked.connect(self._rates)
        refresh = IconButton("🔄  Refresh")
        refresh.setStyleSheet(Theme.btn_secondary())
        refresh.clicked.connect(self.refresh_async)
        self.files_btn = IconButton("ESI and PF files")
        self.files_btn.setStyleSheet(Theme.btn_secondary())
        self.files_btn.clicked.connect(lambda _c=False: FilesDialog(self, self._svc).exec())
        head.addWidget(self.files_btn)
        head.addWidget(rates)
        head.addWidget(refresh)
        root.addLayout(head)
        note = QLabel(NOTICE)
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {Colors.WARNING};")
        root.addWidget(note)

        body = QHBoxLayout()
        left = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a person")
        self.search.setStyleSheet(Theme.input_style())
        self.search.textChanged.connect(self._fill_people)
        self.people = QListWidget()
        self.people.setMaximumWidth(260)
        self.people.currentRowChanged.connect(self._picked)
        left.addWidget(self.search)
        left.addWidget(self.people, 1)
        body.addLayout(left)

        right = QVBoxLayout()
        self.who = QLabel("Pick a person on the left.")
        self.who.setStyleSheet(Theme.heading(Fonts.HEADING_SM) if hasattr(Fonts, "HEADING_SM") else "font-weight: 600;")
        right.addWidget(self.who)
        form = QFormLayout()
        self.basic, self.da, self.hra, self.other = (_money_box() for _ in range(4))
        self.pf = QCheckBox("PF applies")
        self.pf_full = QCheckBox("PF on the full basic + DA (not capped at the ceiling)")
        self.esi = QCheckBox("ESI applies (when the monthly gross is within the limit)")
        self.pt = QComboBox()
        for label, value in ss.PT_STATES:
            self.pt.addItem(label, value)
        self.pt.setStyleSheet(Theme.input_style())
        self.from_date = QDateEdit(QDate.currentDate())
        self.from_date.setCalendarPopup(True)
        for label, w in (("Basic", self.basic), ("Dearness allowance", self.da), ("House rent allowance", self.hra),
                         ("Other allowance", self.other), ("", self.pf), ("", self.pf_full), ("", self.esi),
                         ("Professional tax", self.pt), ("From", self.from_date)):
            form.addRow(label, w)
        right.addLayout(form)
        self.save_btn = IconButton("Save structure")
        self.save_btn.setStyleSheet(Theme.btn_primary())
        self.save_btn.clicked.connect(self._save)
        right.addWidget(self.save_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.history = QLabel()
        self.history.setWordWrap(True)
        self.history.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        right.addWidget(self.history)
        self.use_pay_btn = IconButton("Use the staff form's pay")
        self.use_pay_btn.setStyleSheet(Theme.btn_secondary())
        self.use_pay_btn.clicked.connect(lambda _=False: self._fill_from_staff())
        self.use_pay_btn.setVisible(False)
        right.addWidget(self.use_pay_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.details_btn = IconButton("Joining details")
        self.details_btn.setStyleSheet(Theme.btn_secondary())
        self.details_btn.setToolTip("What PF, ESI and tax papers need: PAN, bank, nominee and so on")
        self.details_btn.clicked.connect(lambda _=False: self._open_details())
        self.details_btn.setVisible(False)
        right.addWidget(self.details_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.details_note = QLabel()
        self.details_note.setWordWrap(True)
        self.details_note.setStyleSheet(f"color: {Colors.WARNING};")
        self.details_note.setVisible(False)
        right.addWidget(self.details_note)

        month_row = QHBoxLayout()
        today = QDate.currentDate()
        self.month = QDateEdit(QDate(today.year(), today.month(), 1))
        self.month.setDisplayFormat("MMMM yyyy")
        self.month.setCalendarPopup(True)
        self.manual = QCheckBox("Set the days paid myself")
        self.days = QDoubleSpinBox()
        self.days.setRange(0, 31)
        self.days.setDecimals(1)
        self.days.setSingleStep(0.5)
        self.days.setEnabled(False)
        self.manual.toggled.connect(self.days.setEnabled)
        self.work_btn = IconButton("Work out the month")
        self.work_btn.setStyleSheet(Theme.btn_primary())
        self.work_btn.clicked.connect(self._work_out)
        for w in (self.month, self.manual, self.days, self.work_btn):
            month_row.addWidget(w)
        month_row.addStretch()
        right.addLayout(month_row)
        self.result = _table(["", "Amount"])
        right.addWidget(self.result, 1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)
        self._structure_enabled(False)

    def _structure_enabled(self, on: bool):
        for w in (self.basic, self.da, self.hra, self.other, self.pf, self.pf_full, self.esi, self.pt, self.from_date, self.work_btn):
            w.setEnabled(on)
        self.save_btn.setEnabled(on and Session.can(ss.WRITE))
        self.save_btn.setVisible(Session.can(ss.WRITE))

    # ------------------------------------------------------------------ people
    def _fetch(self):
        people = [u for u in self._staff.users() if u.get("is_active", True) and u.get("role") != "owner"]  # owners draw no pay
        try:
            states = [s["state"] for s in self._svc.pt_states()]
        except Exception:  # offline or not allowed: the built-in list still lets a structure be set
            states = []
        try:
            places = {p["id"]: p for p in PlacesService().places()}
        except Exception:
            places = {}
        return people, states, places

    def refresh_data(self):
        self._people_loaded(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._people_loaded)

    def _people_loaded(self, data):
        people, states, places = data
        self._places = places
        keep = self.pt.currentData()
        self.pt.blockSignals(True)
        self.pt.clear()
        self.pt.addItem("None (no professional tax)", None)
        for state in states or ss.STATES:
            self.pt.addItem(state, state)
        self.pt.setCurrentIndex(max(0, self.pt.findData(keep)))
        self.pt.blockSignals(False)
        self._people = sorted(people, key=lambda u: (u.get("full_name") or u["username"]).lower())
        self._fill_people()

    def _name(self, u: dict) -> str:
        return u.get("full_name") or u["username"]

    def _fill_people(self, *_):
        needle = self.search.text().strip().lower()
        keep = self._user["id"] if self._user else None
        self.people.blockSignals(True)
        self.people.clear()
        for u in self._people:
            if needle and needle not in self._name(u).lower():
                continue
            item = QListWidgetItem(self._name(u))
            item.setData(Qt.ItemDataRole.UserRole, u)
            self.people.addItem(item)
            if u["id"] == keep:
                self.people.setCurrentItem(item)
        self.people.blockSignals(False)

    def _picked(self, row: int):
        item = self.people.item(row)
        self._user = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.result.setRowCount(0)
        self.use_pay_btn.setVisible(False)
        self.details_btn.setVisible(bool(self._user) and Session.can(ss.WRITE))
        self.details_note.setVisible(False)
        if self._user and Session.can(ss.WRITE):
            self._check_details(self._user["id"])
        if not self._user:
            self.who.setText("Pick a person on the left.")
            self._structure_enabled(False)
            return
        self.who.setText(self._name(self._user))
        self._structure_enabled(True)
        uid = self._user["id"]
        self._run(lambda: self._svc.history(uid), lambda rows: self._show_structure(uid, rows))

    def _show_structure(self, uid: str, rows: list):
        if not self._user or self._user["id"] != uid:
            return  # picked someone else meanwhile
        cur = rows[0] if rows else None
        for box, key in ((self.basic, "basic"), (self.da, "da"), (self.hra, "hra"), (self.other, "other_allowance")):
            box.setValue(float(_d(cur[key])) if cur else 0)
        self.pf.setChecked(cur["pf_applicable"] if cur else True)
        self.pf_full.setChecked(cur["pf_on_full_wage"] if cur else False)
        self.esi.setChecked(cur["esi_applicable"] if cur else True)
        state = cur.get("pt_state") if cur else self._home_state()  # a new structure starts from where they work
        if state and self.pt.findData(state) < 0:  # a state this structure already names stays selectable
            self.pt.addItem(state, state)
        self.pt.setCurrentIndex(max(0, self.pt.findData(state)))
        self.history.setText(
            "No salary structure yet: fill it in and save." if not rows else
            "Structures: " + ", ".join(f"from {r['effective_from']}: {inr(sum(_d(r[k]) for k in ('basic', 'da', 'hra', 'other_allowance')))}" for r in rows[:4])
        )
        if not rows and self._part_time():
            self.pf.setChecked(False)
            self.esi.setChecked(False)
        self._compare_with_staff(rows)
        if self._part_time():
            self.history.setText(self.history.text() + "\n" + ss.PART_TIME_NOTE)

    def _part_time(self) -> bool:
        return (self._user or {}).get("employment") == "part_time"

    def _check_details(self, uid: str):
        if self._part_time():
            return

        def show(details: dict):
            if not self._user or self._user["id"] != uid:
                return
            missing = details.get("missing") or []
            self.details_note.setText("Still needed from them: " + ", ".join(missing) + ".")
            self.details_note.setVisible(bool(missing))

        run_async(lambda: self._svc.details(uid), show, lambda _e: None)  # an older server: no note

    def _open_details(self):
        if not self._user:
            return
        uid, name = self._user["id"], self._name(self._user)

        def edit(values: dict):
            dialog = FieldDialog(self, f"Joining details: {name}", ss.DETAILS, values)
            if not dialog.exec():
                return
            data = dialog.data()

            def failed(exc):  # say why, and keep what was typed
                QMessageBox.warning(self, "Joining details", reason(exc))
                edit(data)

            run_async(lambda: self._svc.save_details(uid, data), lambda _r: (toast(self, "Saved"), self._check_details(uid)), failed)

        self._run(lambda: self._svc.details(uid), edit)

    def _monthly_pay(self) -> Decimal | None:
        """The monthly salary on the staff form, when that is how this person is paid."""
        u = self._user or {}
        amount = _d(u.get("pay_amount"))
        return amount if u.get("pay_type") == "monthly" and amount > 0 else None

    def _fill_from_staff(self):
        """Half as basic (the PF wage should be at least half of pay), the rest as other allowance."""
        pay = self._monthly_pay()
        if pay is None:
            return
        basic = (pay / 2).quantize(Decimal("0.01"))
        for box, value in ((self.basic, basic), (self.da, 0), (self.hra, 0), (self.other, pay - basic)):
            box.setValue(float(value))
        self.history.setText(
            f"Filled from the staff form's {inr(pay)} a month: half as basic, the rest as other allowance. "
            "Check the split, then Save structure."
        )
        self.use_pay_btn.setVisible(False)

    def _compare_with_staff(self, rows: list):
        pay = self._monthly_pay()
        self.use_pay_btn.setVisible(False)
        if pay is None:
            return
        if not rows:
            self._fill_from_staff()
            return
        total = sum(_d(rows[0][k]) for k in ("basic", "da", "hra", "other_allowance"))
        if total != pay:
            self.history.setText(
                self.history.text() + f"\nThe staff form says {inr(pay)} a month, but this structure totals {inr(total)}."
            )
            self.use_pay_btn.setVisible(Session.can(ss.WRITE))

    def _home_state(self) -> str | None:
        place = self._places.get((self._user or {}).get("plant_unit_id"))
        return (place or {}).get("state")

    # ------------------------------------------------------------------ actions
    def _run(self, work, done):
        def failed(exc):
            QMessageBox.warning(self, "Statutory pay", reason(exc))

        run_async(work, done, failed)

    def _structure_data(self) -> dict:
        def q(box):
            return str(Decimal(str(round(box.value(), 2))).quantize(Decimal("0.01")))

        return {
            "basic": q(self.basic), "da": q(self.da), "hra": q(self.hra), "other_allowance": q(self.other),
            "pf_applicable": self.pf.isChecked(), "pf_on_full_wage": self.pf_full.isChecked() and self.pf.isChecked(),
            "esi_applicable": self.esi.isChecked(), "pt_state": self.pt.currentData(),
            "effective_from": self.from_date.date().toString("yyyy-MM-dd"),
        }

    def _save(self, _checked=False):
        if not self._user:
            return
        uid, data = self._user["id"], self._structure_data()
        if _d(data["basic"]) <= 0 and QMessageBox.question(
            self, "Salary structure", "Basic is zero. Save it anyway?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self._run(lambda: self._svc.save_structure(uid, data), lambda _r: (toast(self, "Saved"), self._picked(self.people.currentRow())))

    def _work_out(self, _checked=False):
        if not self._user:
            return
        uid = self._user["id"]
        m = self.month.date()
        month = ss.month_text(m.year(), m.month())
        days = self.days.value() if self.manual.isChecked() else None
        self._run(lambda: self._svc.preview(uid, month, days), self._show_result)

    def _show_result(self, p: dict):
        rows = breakdown_rows(p)
        self.result.setRowCount(len(rows))
        for r, (label, amount, bold) in enumerate(rows):
            for c, text in enumerate((label, amount)):
                item = QTableWidgetItem(text)
                if bold:
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                self.result.setItem(r, c, item)
                if c == 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _rates(self, _checked=False):
        def show(rows):
            states = [self.pt.itemData(i) for i in range(self.pt.count()) if self.pt.itemData(i)]
            RatesDialog(self, rows, self._svc, states).exec()

        self._run(self._svc.rates, show)
