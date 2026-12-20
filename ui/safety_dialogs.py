"""
ui/safety_dialogs.py

The accident register: what happened, who was hurt, what was done and whether it is closed.
Entries are never deleted; a later visit adds treatment, days lost and the fix, then closes
it. The printed register is for the inspector and the owner.
"""

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
)

from services.safety_service import KINDS, ROLES, SEVERITIES, WRITE
from services.session import Session
from ui.expenses_screen import date_edit, iso
from ui.supplier_pay_dialogs import _button, _fill, _table
from ui.theme import Theme
from ui.till_screen import reason


def _line(placeholder="") -> QLineEdit:
    w = QLineEdit()
    w.setPlaceholderText(placeholder)
    w.setStyleSheet(Theme.input_style())
    return w


def _text(placeholder="", height=64) -> QPlainTextEdit:
    w = QPlainTextEdit()
    w.setPlaceholderText(placeholder)
    w.setFixedHeight(height)
    w.setStyleSheet(Theme.input_style())
    return w


def _none(text: str) -> str | None:
    return text.strip() or None


def _combo(options) -> QComboBox:
    box = QComboBox()
    box.setStyleSheet(Theme.input_style())
    for label, value in options:
        box.addItem(label, value)
    return box


class IncidentDialog(QDialog):
    """A new entry. `places` are the plant units; `buildings` the demolition buildings."""

    def __init__(self, parent, places: list[dict], buildings: list[dict] | None = None):
        super().__init__(parent)
        self.setWindowTitle("New accident or near miss")
        self.setMinimumWidth(560)
        self.setStyleSheet(Theme.content_bg())
        form = QFormLayout(self)
        self.on = date_edit()
        self.time = _line("optional, e.g. 14:30")
        self.kind = _combo(KINDS)
        self.severity = _combo(SEVERITIES)
        self.place = _combo([("Not at a particular place", None)] + [(p["name"], p["id"]) for p in places])
        self.building = _combo([("Not on a demolition site", None)] + [(f"{b.get('code', '')}  {b['name']}".strip(), b["id"]) for b in (buildings or [])])
        self.person = _line("name of the person hurt or involved")
        self.role = _combo([(r, r.lower()) for r in ROLES])
        self.what = _text("what happened, in a few lines")
        self.injury = _line("optional, e.g. cut on the left hand")
        self.treatment = _line("optional, e.g. bandaged on site")
        self.days = QSpinBox()
        self.days.setRange(0, 3650)
        self.days.setSuffix(" days lost")
        self.days.setStyleSheet(Theme.input_style())
        self.told = _line("optional, e.g. ESIC, labour inspector, police")
        self.action = _text("what will be done so it does not happen again", 54)
        for label, widget in (
            ("Date", self.on), ("Time", self.time), ("What kind", self.kind), ("How serious", self.severity), ("Place", self.place),
            ("Demolition site", self.building), ("Person", self.person), ("Who is that", self.role), ("What happened *", self.what),
            ("Injury", self.injury), ("Treatment", self.treatment), ("Work missed", self.days), ("Reported to", self.told), ("Fix", self.action),
        ):  # fmt: skip
            form.addRow(label, widget)
        self.building.setVisible(len(self.building) > 1)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(_button("Cancel", Theme.btn_secondary(), self.reject))
        row.addWidget(_button("Save entry", Theme.btn_primary(), self._check))
        form.addRow(row)

    def _check(self):
        if not self.what.toPlainText().strip():
            QMessageBox.warning(self, "Check the form", "Say what happened.")
        else:
            self.accept()

    def get_data(self) -> dict:
        return {
            "occurred_on": iso(self.on),
            "occurred_time": _none(self.time.text()),
            "kind": self.kind.currentData(),
            "severity": self.severity.currentData(),
            "place_id": self.place.currentData(),
            "building_id": self.building.currentData(),
            "person_name": _none(self.person.text()),
            "person_role": self.role.currentData(),
            "what_happened": self.what.toPlainText().strip(),
            "injury": _none(self.injury.text()),
            "treatment": _none(self.treatment.text()),
            "days_lost": self.days.value(),
            "reported_to": _none(self.told.text()),
            "corrective_action": _none(self.action.toPlainText()),
        }


class FollowUpDialog(QDialog):
    """Add what was done afterwards to an entry, and close it when finished."""

    def __init__(self, parent, row: dict):
        super().__init__(parent)
        self.setWindowTitle(f"Follow up {row['number']}")
        self.setMinimumWidth(520)
        self.setStyleSheet(Theme.content_bg())
        form = QFormLayout(self)
        self.severity = _combo(SEVERITIES)
        self.severity.setCurrentIndex(max(0, self.severity.findData(row.get("severity"))))
        self.injury = _line()
        self.injury.setText(row.get("injury") or "")
        self.treatment = _line()
        self.treatment.setText(row.get("treatment") or "")
        self.days = QSpinBox()
        self.days.setRange(0, 3650)
        self.days.setSuffix(" days lost")
        self.days.setValue(int(row.get("days_lost") or 0))
        self.days.setStyleSheet(Theme.input_style())
        self.told = _line()
        self.told.setText(row.get("reported_to") or "")
        self.action = _text("", 70)
        self.action.setPlainText(row.get("corrective_action") or "")
        self.status = _combo([("Still open", "open"), ("Closed: nothing more to do", "closed")])
        self.status.setCurrentIndex(self.status.findData(row.get("status") or "open"))
        for label, widget in (("How serious", self.severity), ("Injury", self.injury), ("Treatment", self.treatment), ("Work missed", self.days), ("Reported to", self.told), ("Fix", self.action), ("Status", self.status)):
            form.addRow(label, widget)
        row_box = QHBoxLayout()
        row_box.addStretch()
        row_box.addWidget(_button("Cancel", Theme.btn_secondary(), self.reject))
        row_box.addWidget(_button("Save", Theme.btn_primary(), self.accept))
        form.addRow(row_box)

    def get_data(self) -> dict:
        return {
            "severity": self.severity.currentData(),
            "injury": _none(self.injury.text()),
            "treatment": _none(self.treatment.text()),
            "days_lost": self.days.value(),
            "reported_to": _none(self.told.text()),
            "corrective_action": _none(self.action.toPlainText()),
            "status": self.status.currentData(),
        }


class AccidentsDialog(QDialog):
    """The register: every entry, newest first; add one, follow one up, print the register."""

    def __init__(self, parent, svc, sales, places: list[dict], buildings: list[dict] | None = None):
        super().__init__(parent)
        self._svc, self._sales, self._places, self._buildings = svc, sales, places, buildings or []
        self._rows: list[dict] = []
        self.setWindowTitle("Accident register")
        self.setMinimumSize(820, 460)
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        self.table = _table(["Number", "Date", "Where", "Who", "What", "How serious", "Status"])
        self.table.doubleClicked.connect(lambda _i: self.follow_up())
        root.addWidget(self.table)
        row = QHBoxLayout()
        new = _button("New entry…", Theme.btn_primary(), self.new)
        follow = _button("Follow up…", Theme.btn_secondary(), self.follow_up)
        new.setVisible(Session.can(WRITE))
        follow.setVisible(Session.can(WRITE))
        row.addWidget(new)
        row.addWidget(follow)
        row.addWidget(_button("Print the register", Theme.btn_secondary(), self.print_it))
        row.addStretch()
        row.addWidget(_button("Close", Theme.btn_secondary(), self.accept))
        root.addLayout(row)
        self.load()

    def load(self):
        try:
            self._rows = self._svc.incidents()
        except Exception as exc:
            QMessageBox.warning(self, "Accident register", reason(exc))
            return
        kinds, severities = {v: k for k, v in KINDS}, {v: k for k, v in SEVERITIES}
        names = {p["id"]: p["name"] for p in self._places}
        _fill(self.table, [
            [r["number"], str(r["occurred_on"]), names.get(r.get("place_id"), ""), r.get("person_name") or "", f"{kinds.get(r['kind'], r['kind'])}: {r['what_happened']}"[:90], severities.get(r["severity"], r["severity"]), "Closed" if r["status"] == "closed" else "Open"]
            for r in self._rows
        ])  # fmt: skip

    def _current(self) -> dict | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        QMessageBox.information(self, "Accident register", "Choose an entry in the list first.")
        return None

    def new(self):
        d = IncidentDialog(self, self._places, self._buildings)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._svc.record(d.get_data())
        except Exception as exc:
            QMessageBox.warning(self, "Accident register", reason(exc))
            return
        self.load()

    def follow_up(self):
        x = self._current()
        if not x or not Session.can(WRITE):
            return
        d = FollowUpDialog(self, x)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._svc.update(x["id"], d.get_data())
        except Exception as exc:
            QMessageBox.warning(self, "Accident register", reason(exc))
            return
        self.load()

    def print_it(self):
        try:
            self._sales.open_pdf(self._sales.fetch_and_save_accident_register())
        except Exception as exc:
            QMessageBox.warning(self, "Accident register", reason(exc))


def open_register(parent) -> None:
    """Open the register from a screen: it loads the places and demolition buildings itself."""
    from services import demolition_service as ds
    from services.places_service import PlacesService
    from services.safety_service import SafetyService
    from services.sales_service import SalesService

    try:
        places = [p for p in PlacesService().places() if p.get("is_active", True)]
    except Exception as exc:
        QMessageBox.warning(parent, "Accident register", reason(exc))
        return
    try:
        buildings = ds.DemolitionService().buildings() if Session.can(ds.READ) else []
    except Exception:
        buildings = []
    AccidentsDialog(parent, SafetyService(), SalesService(), places, buildings).exec()
