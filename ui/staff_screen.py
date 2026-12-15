"""
ui/staff_screen.py

Staff accounts (owner only): add someone, change their details, role and daily
wage, switch an account off (they can no longer sign in) or back on, and email a code to
someone who needs to set a password. Nobody types another person's password: a new
person, or one who forgot theirs, is emailed a code and chooses their own. Everyone can
change their own password.
"""

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.icons import IconButton
from ui.card_print_dialog import CardPrintDialog
from ui.hr_setup import ProfileDialog
from services.card_service import CardService
from services.money import inr
from services.api_client import APIError, ForbiddenError
from services.iam_service import BUILTIN_ROLES, IamService
from services.places_service import PlacesService
from services.session import Session
from services.staff_service import StaffService
from ui.components.glass import AsyncWorker
from ui.errors import handle_permissions
from ui.forms import run_form, toast
from ui.item_scan import open_file
from ui.theme import Colors, Fonts, Theme
from ui.workers import load_async

ROLES = BUILTIN_ROLES  # the dropdown's fallback; the server's own list is used when it gives one
ROLE_WORDS = {value: label for label, value in ROLES}
MIN_PASSWORD = 8


def _line(text="", placeholder="", password=False) -> QLineEdit:
    e = QLineEdit(text or "")
    e.setPlaceholderText(placeholder)
    e.setStyleSheet(Theme.input_style())
    if password:
        e.setEchoMode(QLineEdit.EchoMode.Password)
    return e


def _buttons(dialog, ok_text="Save"):
    row = QHBoxLayout()
    row.addStretch()
    cancel = IconButton("Cancel")
    cancel.setStyleSheet(Theme.btn_secondary())
    cancel.clicked.connect(dialog.reject)
    ok = IconButton(ok_text)
    ok.setStyleSheet(Theme.btn_primary())
    ok.clicked.connect(dialog._check)
    row.addWidget(cancel)
    row.addWidget(ok)
    return row


def password_problem(new: str, repeat: str) -> str | None:
    if len(new) < MIN_PASSWORD:
        return f"The password needs at least {MIN_PASSWORD} characters."
    if new != repeat:
        return "The two passwords do not match."
    return None


PAY_TYPES = [("Daily wage", "daily", " / day"), ("Weekly wage", "weekly", " / week"), ("Monthly salary", "monthly", " / month"), ("Hourly", "hourly", " / hour")]
EMPLOYMENT = [("Full time", "full_time"), ("Part time", "part_time")]


class WageHistoryDialog(QDialog):
    """The pay rates a person has had, and a new rate from a date. Pay already paid out never moves."""

    def __init__(self, parent, user: dict, svc: StaffService | None = None):
        super().__init__(parent)
        self._user, self._svc = user, svc or StaffService()
        self.setWindowTitle(f"Salary history: {user.get('full_name') or user.get('username')}")
        self.setMinimumSize(560, 420)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(10)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["From", "Pay type", "Amount", "Note"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        Theme.style_table(self.table)
        v.addWidget(self.table, 1)
        v.addWidget(QLabel("New rate", styleSheet=Theme.subheading()))
        row = QHBoxLayout()
        self.pay_type = QComboBox()
        for label, value, _suffix in PAY_TYPES:
            self.pay_type.addItem(label, value)
        self.amount = QDoubleSpinBox()
        self.amount.setRange(0, 1_000_000)
        self.amount.setPrefix("₹")
        self.since = QDateEdit(QDate.currentDate())
        self.since.setCalendarPopup(True)
        self.note = QLineEdit(placeholderText="Why (optional)")
        for w in (self.pay_type, self.amount, self.since, self.note):
            w.setStyleSheet(Theme.input_style())
            row.addWidget(w)
        v.addLayout(row)
        buttons = QHBoxLayout()
        buttons.addStretch()
        close = QPushButton("Close")
        close.setStyleSheet(Theme.btn_secondary())
        close.clicked.connect(self.accept)
        self.add_btn = QPushButton("Save new rate")
        self.add_btn.setStyleSheet(Theme.btn_primary())
        self.add_btn.clicked.connect(self._add)
        buttons.addWidget(close)
        buttons.addWidget(self.add_btn)
        v.addLayout(buttons)
        self._load()

    def _load(self):
        rows = self._svc.wages(self._user["id"])
        words = {value: label for label, value, _s in PAY_TYPES}
        self.table.setRowCount(len(rows))
        for r, w in enumerate(rows):
            for c, text in enumerate([str(w.get("effective_from") or "")[:10], words.get(w.get("pay_type"), w.get("pay_type") or ""), f"₹{float(w.get('amount') or 0):,.2f}", w.get("note") or ""]):
                self.table.setItem(r, c, QTableWidgetItem(text))

    def _add(self):
        if self.amount.value() <= 0:
            QMessageBox.warning(self, "Salary", "Enter the new amount.")
            return
        data = {"pay_type": self.pay_type.currentData(), "amount": round(self.amount.value(), 2), "effective_from": self.since.date().toString("yyyy-MM-dd")}
        if self.note.text().strip():
            data["note"] = self.note.text().strip()
        self._svc.add_wage(self._user["id"], data)
        self.note.clear()
        self._load()


def qr_image(text: str, scale: int = 8, quiet: int = 3):
    """The text as a black-on-white QR picture (a QImage), with a quiet border so a phone can scan it."""
    import segno
    from PyQt6.QtGui import QColor, QImage, QPainter

    rows = [list(r) for r in segno.make(text, error="m").matrix]
    n = len(rows) + 2 * quiet
    image = QImage(n * scale, n * scale, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    p = QPainter(image)
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                p.fillRect((x + quiet) * scale, (y + quiet) * scale, scale, scale, QColor("black"))
    p.end()
    return image


class CardCodeDialog(QDialog):
    """The new attendance card as a QR to print or save. The server shows the code once, so this is the only look."""

    def __init__(self, parent, name: str, code: str):
        super().__init__(parent)
        self.code = code
        self.setWindowTitle(f"Attendance card: {name}")
        self.setStyleSheet(f"background-color: {Colors.BG};")
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        self.image = qr_image(code)
        pic = QLabel()
        pic.setPixmap(QPixmap.fromImage(self.image))
        pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(pic)
        note = QLabel("This is shown once. Save or print it now and put it on their ID card; making another replaces it.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        box.addWidget(note)
        row = QHBoxLayout()
        save = IconButton("💾  Save image")
        save.setStyleSheet(Theme.btn_secondary())
        save.clicked.connect(self._save)
        close = IconButton("Done")
        close.setStyleSheet(Theme.btn_primary())
        close.clicked.connect(self.accept)
        row.addStretch()
        row.addWidget(save)
        row.addWidget(close)
        box.addLayout(row)

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save the card QR", "attendance-card.png", "PNG image (*.png)")
        if path and not self.image.save(path):
            QMessageBox.warning(self, "Save the card QR", "The image could not be saved there.")


class RfidDialog(QDialog):
    """Link the chip inside a card: tap it on a reader that types, or type the number printed on it."""

    def __init__(self, parent, name: str):
        super().__init__(parent)
        self.setWindowTitle(f"Link a chip: {name}")
        self.setMinimumWidth(400)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        self.uid = QLineEdit()
        self.uid.setPlaceholderText("04:A3:1F:9B  (any format)")
        self.label = QLineEdit()
        self.label.setPlaceholderText("optional, for example Blue card")
        for w in (self.uid, self.label):
            w.setStyleSheet(Theme.input_style())
        form.addRow(QLabel("Chip number *", styleSheet=Theme.label()), self.uid)
        form.addRow(QLabel("Label", styleSheet=Theme.label()), self.label)
        note = QLabel("A chip belongs to one person at a time. A cancelled chip can be given to someone else.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        form.addRow(note)
        row = QHBoxLayout()
        row.addStretch()
        cancel = IconButton("Cancel")
        cancel.setStyleSheet(Theme.btn_secondary())
        cancel.clicked.connect(self.reject)
        save = IconButton("Link chip")
        save.setStyleSheet(Theme.btn_primary())
        save.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(save)
        form.addRow(row)

    def get_data(self) -> dict:
        return {"uid": self.uid.text().strip(), "label": self.label.text().strip() or None}


class CredentialsDialog(QDialog):
    """One person's cards: the QR on the ID card and any RFID chips, live and cancelled."""

    KINDS = {"qr": "QR code", "rfid": "RFID chip"}

    def __init__(self, parent, user: dict, svc, issue_qr):
        super().__init__(parent)
        self._user, self._svc, self._issue_qr = user, svc, issue_qr
        self._rows: list[dict] = []
        self.name = user.get("full_name") or user["username"]
        self.setWindowTitle(f"Cards and chips: {self.name}")
        self.setMinimumSize(560, 360)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        self.note = QLabel("Loading…")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        box.addWidget(self.note)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Kind", "Label", "Added", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        Theme.style_table(self.table)
        box.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.qr_btn = IconButton("🔑  New QR code")
        self.qr_btn.setStyleSheet(Theme.btn_secondary())
        self.qr_btn.clicked.connect(self._new_qr)
        self.rfid_btn = IconButton("➕  Link a chip")
        self.rfid_btn.setStyleSheet(Theme.btn_secondary())
        self.rfid_btn.clicked.connect(self._link)
        self.cancel_btn = IconButton("🚫  Cancel selected")
        self.cancel_btn.setStyleSheet(Theme.btn_secondary())
        self.cancel_btn.clicked.connect(self._cancel)
        done = IconButton("Done")
        done.setStyleSheet(Theme.btn_primary())
        done.clicked.connect(self.accept)
        for b in (self.qr_btn, self.rfid_btn, self.cancel_btn):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(done)
        box.addLayout(row)
        self.reload()

    def reload(self):
        worker = AsyncWorker(lambda: self._svc.credentials(self._user["id"]), self)
        worker.success.connect(self._show)
        worker.error.connect(self._failed)
        self._worker = worker
        worker.start()

    def _failed(self, _exc):
        self.note.setText("This server cannot list cards and chips yet. New QR codes still work.")
        self.rfid_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)

    def _show(self, rows: list):
        self._rows = rows
        live = sum(1 for r in rows if not r.get("revoked_at"))
        self.note.setText(f"{self.name} has {live} working card or chip{'s' if live != 1 else ''}. A cancelled one stops working at once and stays on file.")
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            cells = [
                self.KINDS.get(r.get("kind"), r.get("kind") or ""),
                r.get("label") or "",
                str(r.get("created_at") or "")[:10],
                "Cancelled" if r.get("revoked_at") else "Working",
            ]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if r.get("revoked_at"):
                    item.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(i, c, item)

    def _new_qr(self):
        self._issue_qr(self._user)
        self.reload()

    @handle_permissions
    def _link(self, _checked=False):
        d = RfidDialog(self, self.name)
        made = run_form(d, lambda data: self._svc.link_rfid(self._user["id"], data["uid"], data["label"]), [(d.uid, "The chip number")], "Could not link the chip")
        if made:
            toast(self, "Chip linked")
            self.reload()

    @handle_permissions
    def _cancel(self, _checked=False):
        row = self.table.currentRow()
        if not 0 <= row < len(self._rows) or self._rows[row].get("revoked_at"):
            QMessageBox.information(self, "Cancel", "Select a working card or chip first.")
            return
        ask = QMessageBox.question(
            self, "Cancel", f"Cancel this {self.table.item(row, 0).text()} for {self.name}?\n\nIt stops working at once.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ask == QMessageBox.StandardButton.Yes and self._svc.revoke_credential(self._user["id"], self._rows[row]["id"]):
            toast(self, "Cancelled")
            self.reload()


def pay_text(u: dict) -> str:
    """What the list shows for someone's pay: owners draw none; others by how they are paid."""
    if u.get("role") == "owner":
        return "—"
    kind = u.get("pay_type")
    if kind in ("weekly", "monthly", "hourly") and u.get("pay_amount") is not None:
        unit = {"weekly": "week", "monthly": "month", "hourly": "hour"}[kind]
        return f"{inr(float(u['pay_amount']), 0)} / {unit}"
    return inr(float(u.get("base_daily_wage") or 0), 0)


class StaffDialog(QDialog):
    """Add a person (they are emailed a code to choose their own password) or edit one (role
    locked for yourself)."""

    def __init__(self, parent, user: dict | None = None, is_me: bool = False, roles=None, pay_types: bool = False, places=None):
        super().__init__(parent)
        self._adding = user is None
        pay_types = pay_types and (user is None or user.get("pay_type") is not None)  # pay hidden (null) for me: leave it alone
        self._pay_types = pay_types  # the server knows pay types (weekly, monthly, hourly), part time, salary history
        self._user = user or {}
        user = user or {}
        self.setWindowTitle("Add staff" if self._adding else "Edit staff")
        self.setMinimumWidth(420)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)

        self.username = _line(user.get("username"), "used to sign in, e.g. asha")
        self.username.setEnabled(self._adding)
        self.full_name = _line(user.get("full_name"), "e.g. Asha Kumari")
        self.email = _line(user.get("email"), "name@example.com")
        self.phone = _line(user.get("phone"), "optional")
        self.role = QComboBox()
        for label, value in roles or ROLES:
            self.role.addItem(label, value)
        if user.get("role") and self.role.findData(user["role"]) < 0:  # a role the list did not carry
            self.role.addItem(user["role"], user["role"])
        self.role.setCurrentIndex(
            max(0, self.role.findData(user.get("role") or "worker"))
        )
        self.role.setStyleSheet(Theme.input_style())
        if is_me:
            self.role.setEnabled(False)
            self.role.setToolTip("You cannot change your own role")
        self.wage = QDoubleSpinBox()
        self.wage.setRange(0, 100000)
        self.wage.setPrefix("₹")
        self.wage.setSuffix(" / day")
        self.wage.setValue(float(user.get("base_daily_wage") or 0))
        self.wage.setStyleSheet(Theme.input_style())
        self.pay_type, self.employment = QComboBox(), QComboBox()
        for label, value, _suffix in PAY_TYPES:
            self.pay_type.addItem(label, value)
        for label, value in EMPLOYMENT:
            self.employment.addItem(label, value)
        for w in (self.pay_type, self.employment):
            w.setStyleSheet(Theme.input_style())
        if pay_types:
            self.pay_type.setCurrentIndex(max(0, self.pay_type.findData(user.get("pay_type") or "daily")))
            self.employment.setCurrentIndex(max(0, self.employment.findData(user.get("employment") or "full_time")))
            self.wage.setRange(0, 1_000_000)
            self.wage.setValue(float(user.get("pay_amount") or user.get("base_daily_wage") or 0))
            self.pay_type.currentIndexChanged.connect(self._pay_suffix)
            self._pay_suffix()
        self.full_pay = None  # older servers do not know it: leave it out
        if pay_types and "paid_without_attendance" in user:
            self.full_pay = QCheckBox("Paid the full salary even when attendance is not marked")
            self.full_pay.setChecked(bool(user.get("paid_without_attendance")))
            self.full_pay.setToolTip("A weekly or monthly salary normally counts only the days marked present. Switch this on for someone nobody marks.")
        self.history_btn = QPushButton("Salary history…")
        self.history_btn.setStyleSheet(Theme.btn_secondary())
        self.history_btn.clicked.connect(lambda _c=False: WageHistoryDialog(self, self._user).exec())
        self.overtime = QDoubleSpinBox()
        self.overtime.setRange(0, 10000)
        self.overtime.setPrefix("₹")
        self.overtime.setSuffix(" / hour")
        self.overtime.setSpecialValueText("not set")
        self.overtime.setValue(float(user.get("overtime_rate_per_hour") or 0))
        self.overtime.setStyleSheet(Theme.input_style())

        self.place = None
        if places is not None:  # the server knows home places: who may see this person depends on it
            self.place = QComboBox()
            self.place.addItem("Not set (the whole business)", None)
            for p in places:
                self.place.addItem(p.get("name") or "Place", p.get("id"))
            self.place.setCurrentIndex(max(0, self.place.findData(user.get("plant_unit_id"))))
            self.place.setStyleSheet(Theme.input_style())
            self.place.setToolTip("Where they work. A manager of one place sees only the people who work there.")
        for label, w in [
            ("Username *", self.username),
            ("Name", self.full_name),
            ("Email *", self.email),
            ("Phone", self.phone),
            ("Role", self.role),
            *([("Works at", self.place)] if self.place is not None else []),
            *([("Pay type", self.pay_type), ("Works", self.employment)] if pay_types else []),
            ("Pay amount" if pay_types else "Daily wage", self.wage),
            ("Overtime rate", self.overtime),
        ]:
            form.addRow(QLabel(label, styleSheet=Theme.label()), w)
        if self.full_pay is not None:
            form.addRow(self.full_pay)
        if pay_types and not self._adding:
            form.addRow(self.history_btn)
        if self._adding:
            note = QLabel("They will be emailed a code to choose their own password. You never see it.")
            note.setWordWrap(True)
            note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
            form.addRow(note)
        self.owner_note = QLabel("Owners draw no pay: they are left out of wages and statutory pay.")
        self.owner_note.setWordWrap(True)
        self.owner_note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        form.addRow(self.owner_note)
        form.addRow(_buttons(self))
        self._pay_rows = [self.wage, self.overtime]
        self._pay_rows += [self.pay_type, self.employment] if pay_types else []
        self._pay_rows += [w for w in (self.full_pay, self.history_btn if pay_types and not self._adding else None) if w]
        self._form = form
        self.role.currentIndexChanged.connect(self._role_changed)
        self._role_changed()

    def _is_owner(self) -> bool:
        return self.role.currentData() == "owner"

    def _role_changed(self, _i=0):
        owner = self._is_owner()
        for w in self._pay_rows:
            self._form.setRowVisible(w, not owner)
        self._form.setRowVisible(self.owner_note, owner)

    def _pay_suffix(self, _i=0):
        self.wage.setSuffix({v: suffix for _l, v, suffix in PAY_TYPES}[self.pay_type.currentData()])

    def _check(self):
        problem = None
        if self._adding and not self.username.text().strip():
            problem = "Enter a username."
        elif "@" not in self.email.text():
            problem = "Enter a valid email."
        if problem:
            QMessageBox.warning(self, "Check the form", problem)
        else:
            self.accept()

    def get_data(self) -> dict:
        data = {
            "full_name": self.full_name.text().strip() or None,
            "email": self.email.text().strip(),
            "phone": self.phone.text().strip() or None,
            "base_daily_wage": self.wage.value(),
            "overtime_rate_per_hour": self.overtime.value() or None,
        }
        if self._pay_types:  # the server has pay types: send the type and the rate for it
            data["pay_type"], data["employment"], data["pay_amount"] = self.pay_type.currentData(), self.employment.currentData(), self.wage.value()
            if self.pay_type.currentData() == "daily":
                data["base_daily_wage"] = self.wage.value()
            else:
                data.pop("base_daily_wage")  # the server works the daily figure out from the rate
        if self.full_pay is not None:
            data["paid_without_attendance"] = self.full_pay.isChecked()
        if self._is_owner():  # owners draw no pay: any old figure is cleared
            data["overtime_rate_per_hour"] = None
            if self._pay_types:
                data.update(pay_type="daily", pay_amount=0)
            data["base_daily_wage"] = 0
            if self.full_pay is not None:
                data["paid_without_attendance"] = False
        if self.place is not None:
            data["plant_unit_id"] = self.place.currentData()  # None clears it; left out, the server keeps it
        if self.role.isEnabled():
            data["role"] = self.role.currentData()
        if self._adding:
            data["username"] = self.username.text().strip()
        return data


class PasswordDialog(QDialog):
    """Set someone's password (owner) or your own (needs the current one)."""

    def __init__(self, parent, title: str, ask_current: bool = False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)
        self.current = _line("", "", True) if ask_current else None
        self.new = _line("", f"at least {MIN_PASSWORD} characters", True)
        self.repeat = _line("", "", True)
        if self.current:
            form.addRow(QLabel("Current password", styleSheet=Theme.label()), self.current)
        form.addRow(QLabel("New password", styleSheet=Theme.label()), self.new)
        form.addRow(QLabel("Repeat", styleSheet=Theme.label()), self.repeat)
        form.addRow(_buttons(self))

    def _check(self):
        problem = password_problem(self.new.text(), self.repeat.text())
        if problem:
            QMessageBox.warning(self, "Check the form", problem)
        else:
            self.accept()


def change_my_password(parent, service: StaffService | None = None) -> bool:
    """The dialog behind the sidebar's Password button. True if it changed."""
    svc = service or StaffService()
    d = PasswordDialog(parent, "Change my password", ask_current=True)
    if d.exec() != QDialog.DialogCode.Accepted:
        return False
    svc.change_my_password(d.current.text(), d.new.text())
    QMessageBox.information(parent, "Password", "Your password was changed.")
    return True


class ExtraRolesDialog(QDialog):
    """Extra roles for one person, on top of their main role, each for everywhere or for one
    place. Saving replaces their extra roles. When the server can list the current ones they are
    shown to start with; when it cannot (an older server), the list starts empty and the note
    says that saving replaces what is there."""

    def __init__(self, parent, user: dict, roles: list, places: list, current: list | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"Extra roles: {user.get('full_name') or user['username']}")
        self.setMinimumWidth(460)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self._roles, self._places = roles, places
        self._rows: list[tuple[QComboBox, QComboBox]] = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(24, 20, 24, 20)
        if current is not None:
            text = (
                "Roles given here add to their main role. These are the extra roles they have now; "
                "remove any they should lose, add any they should gain, and save. They will be signed out."
            )
        else:
            text = (
                "Roles given here add to their main role. This server cannot show the extra roles they have now, "
                "and saving replaces them: add every one they should keep. Leave the list empty to remove all."
            )
        note = QLabel(text)
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        self._layout.addWidget(note)
        self._rows_box = QVBoxLayout()
        self._layout.addLayout(self._rows_box)
        add = IconButton("➕  Add a role")
        add.setStyleSheet(Theme.btn_secondary())
        add.clicked.connect(lambda _=False: self._add_row())
        self._layout.addWidget(add)
        self._layout.addLayout(_buttons(self))
        for held in current or []:
            self._add_row(held.get("role_key"), held.get("plant_unit_id"))

    def _add_row(self, role_key: str | None = None, place_id: str | None = None):
        row = QHBoxLayout()
        role, place = QComboBox(), QComboBox()
        for label, key in self._roles:
            role.addItem(label, key)
        if role_key is not None and role.findData(role_key) < 0:
            role.addItem(role_key, role_key)  # a role this list does not name: keep it, do not drop it
        place.addItem("Everywhere", None)
        for p in self._places:
            place.addItem(p.get("name") or "Place", p.get("id"))
        if role_key is not None:
            role.setCurrentIndex(max(0, role.findData(role_key)))
        if place_id is not None:
            at = place.findData(str(place_id))
            if at < 0:  # a place this list does not name: keep it, do not drop it
                place.addItem("A place", str(place_id))
                at = place.count() - 1
            place.setCurrentIndex(at)
        for w in (role, place):
            w.setStyleSheet(Theme.input_style())
            row.addWidget(w, 1)
        remove = IconButton("✕")
        remove.setStyleSheet(Theme.btn_table_action())
        row.addWidget(remove)
        self._rows.append((role, place))
        self._rows_box.addLayout(row)

        def drop():
            self._rows.remove((role, place))
            for w in (role, place, remove):
                w.hide()
                w.deleteLater()
            self._rows_box.removeItem(row)

        remove.clicked.connect(lambda _=False: drop())

    def _check(self):
        self.accept()

    def assignments(self) -> list[dict]:
        return [{"role_key": r.currentData(), "plant_unit_id": p.currentData()} for r, p in self._rows]


class StaffScreen(QWidget):
    COL_NAME, COL_USER, COL_ROLE, COL_PHONE, COL_WAGE, COL_STATUS, COL_ACTIONS = range(7)

    def __init__(self):
        super().__init__()
        self._svc = StaffService()
        self._pay_types = False
        self._rows: list[dict] = []
        self._me: str | None = None
        self._roles = list(ROLES)  # (label, key), from the server when it lists roles
        self._role_words = dict(ROLE_WORDS)
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)
        head = QHBoxLayout()
        title = QLabel("Staff")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        refresh = IconButton("🔄  Refresh")
        refresh.setStyleSheet(Theme.btn_secondary())
        refresh.clicked.connect(self.refresh_data)
        head.addWidget(refresh)
        self.add_btn = IconButton("➕  Add staff")
        self.add_btn.setStyleSheet(Theme.btn_primary())
        self.add_btn.clicked.connect(self._add)
        self.add_btn.setVisible(Session.can("people:user:create"))
        head.addWidget(self.add_btn)
        layout.addLayout(head)

        hint = QLabel(
            "Switching someone off stops them signing in; their history stays. The daily wage"
            " is what attendance uses to work out wages. Owners draw no pay."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        layout.addWidget(hint)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Name", "Username", "Role", "Phone", "Pay", "Status", ""]
        )
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(self.COL_NAME, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(self.COL_ACTIONS, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(self.COL_ACTIONS, 200)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        Theme.style_table(self.table)
        layout.addWidget(self.table)

    def _fetch(self):
        me = self._svc.me().get("id")
        users = sorted(self._svc.users(), key=lambda u: (not u["is_active"], u["username"]))
        self._pay_types = any("pay_type" in u for u in users)  # an older server does not have them
        self._home_places = any("plant_unit_id" in u for u in users)
        return me, users, IamService().role_choices()

    @handle_permissions
    def refresh_data(self, _checked=False):
        self._show(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)

    def _show(self, data):
        self._me, self._rows, self._roles = data
        self._role_words = {key: label for label, key in self._roles}
        self.table.setRowCount(len(self._rows))
        for r, u in enumerate(self._rows):
            name = u.get("full_name") or u["username"]
            values = [
                name + ("  (you)" if u["id"] == self._me else ""),
                u["username"],
                self._role_words.get(u.get("role"), u.get("role") or ""),
                u.get("phone") or "",
                pay_text(u),
                "Active" if u.get("is_active") else "Switched off",
            ]
            for c, text in enumerate(values):
                cell = QTableWidgetItem(text)
                if c == self.COL_WAGE:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if not u.get("is_active"):
                    cell.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(r, c, cell)
            self.table.setCellWidget(r, self.COL_ACTIONS, self._actions(u))
            self.table.setRowHeight(r, 52)

    def _actions(self, u: dict) -> QWidget:
        """Edit, and everything else under More: a row of eight buttons could not be read."""
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(4, 4, 4, 4)
        h.setSpacing(6)
        is_me = u["id"] == self._me
        items = [("Email code", self._send_code)]
        if not is_me and Session.can("iam:user_role:assign"):
            items.append(("Extra roles", self._extra_roles))
        if not is_me:  # you cannot switch yourself off
            items.append(("Switch on" if not u.get("is_active") else "Switch off", self._toggle))
        if not is_me and getattr(self, "_home_places", False) and Session.can("people:user:update"):
            items.append(("Cards and chips", self._cards_and_chips))
        if is_me or Session.can("people:user:id_card"):
            items.append(("ID card", self._id_card))  # the printed card from the server
        if Session.can("people:user:update"):
            items.append(("Attendance QR", self._scan_card))  # the QR card that marks attendance
        items.append(("Record", self._record))
        if u.get("two_step") and Session.can("people:user:reset_password"):
            items.append(("Turn off two-step sign-in", self._two_step_off))  # they lost their phone
        edit, more = IconButton("✏️ Edit"), QPushButton("More")
        menu = QMenu(more)
        for text, slot in items:
            menu.addAction(text).triggered.connect(lambda _=False, uu=u, sl=slot: sl(uu))
        more.setMenu(menu)
        edit.clicked.connect(lambda _=False, uu=u: self._edit(uu))
        for b in (edit, more):
            b.setFixedHeight(30)
            b.setStyleSheet(Theme.btn_table_action())
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            h.addWidget(b)
        h.addStretch()
        return box

    @handle_permissions
    def _add(self, _checked=False):
        d = StaffDialog(self, roles=self._roles, pay_types=self._pay_types, places=self._home_choices())

        def create(data):
            try:
                return self._svc.create(data) or True
            except APIError as e:
                if e.status_code not in (502, 503):
                    raise
                e.reported = True  # explained below, not by the general error pop-up
                return {"email_failed": APIError._plain(e.detail), "who": data["full_name"] or data["username"]}

        made = run_form(d, create, failed="Could not add the person")
        if made:
            if isinstance(made, dict) and made.get("email_failed"):
                QMessageBox.warning(
                    self,
                    "Added, but the email did not go",
                    f"{made['who']} was added, but the email with the code "
                    f"could not be sent ({made['email_failed']}).\n\n"
                    "Use Email code on their row to try again once email works.",
                )
            else:
                toast(self, "Person added")
            self.refresh_data()

    @handle_permissions
    def _edit(self, u: dict):
        d = StaffDialog(self, u, is_me=u["id"] == self._me, roles=self._roles, pay_types=self._pay_types, places=self._home_choices())
        if run_form(d, lambda data: self._svc.update(u["id"], data) or True, failed="Could not save the person"):
            toast(self, "Saved")
            self.refresh_data()

    def _home_choices(self):
        """The places to choose from, or None when this server has no home places (or none can be read)."""
        if not getattr(self, "_home_places", False):
            return None
        try:
            return PlacesService().places()
        except Exception:  # the list is optional: leaving the field out keeps what the server has
            return None

    @handle_permissions
    def _card_code(self, u: dict):
        name = u.get("full_name") or u["username"]
        ask = QMessageBox.question(
            self, "Card code",
            f"Make a new attendance card code for {name}?\n\nThe card they use now stops working at once.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ask != QMessageBox.StandardButton.Yes:
            return
        code = self._svc.issue_card(u["id"])
        if code:
            CardCodeDialog(self, name, code).exec()

    @handle_permissions
    def _cards_and_chips(self, u: dict):
        CredentialsDialog(self, u, self._svc, self._card_code).exec()

    @handle_permissions
    def _id_card(self, u: dict):
        try:
            open_file(str(self._svc.id_card_pdf(u)))
        except RuntimeError as exc:
            QMessageBox.warning(self, "ID card", str(exc))

    def _record(self, u: dict):
        ProfileDialog(self, u).exec()
        self.refresh_data()

    @handle_permissions
    def _scan_card(self, u: dict):
        name = u.get("full_name") or u["username"]
        ask = QMessageBox.question(
            self,
            "Attendance card",
            f"Make a new attendance card for {name}?\n\nAny card they have now stops working.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ask != QMessageBox.StandardButton.Yes:
            return
        code = CardService().issue(u["id"])
        role = next((label for label, key in self._roles if key == u.get("role")), None)
        CardPrintDialog(self, {"name": name, "role": role or str(u.get("role", "")).title(), "code": code}).exec()

    def _extra_roles(self, u: dict):
        try:
            places = PlacesService().places()
        except Exception:  # the place list is optional: "Everywhere" still works
            places = []
        d = ExtraRolesDialog(self, u, self._roles, places, current=IamService().user_roles(u["id"]))
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            IamService().set_user_roles(u["id"], d.assignments())
        except ForbiddenError as e:  # the server says why, e.g. "You cannot grant what you do not hold"
            QMessageBox.warning(self, "Not allowed", e.reason or "You don't have permission for this.")
            return
        QMessageBox.information(self, "Roles saved", f"{u['username']} will be signed out and must sign in again.")

    @handle_permissions
    def _two_step_off(self, u: dict):
        name = u.get("full_name") or u["username"]
        ask = QMessageBox.question(
            self, "Two-step sign-in",
            f"Turn off two-step sign-in for {name}? Use this if they lost their phone. "
            "They are signed out everywhere and sign in with just their password.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ask == QMessageBox.StandardButton.Yes:
            self._svc.two_step_off_for(u["id"])
            toast(self, "Two-step sign-in turned off")
            self.refresh_data()

    @handle_permissions
    def _send_code(self, u: dict):
        self._svc.send_invite(u["id"])
        QMessageBox.information(
            self,
            "Code sent",
            f"A code was emailed to {u.get('email') or u['username']}.\n\n"
            "They enter it under Forgot password? on the sign-in screen and choose their own password.",
        )

    @handle_permissions
    def _toggle(self, u: dict):
        turning_off = bool(u.get("is_active"))
        ask = QMessageBox.question(
            self,
            "Switch off" if turning_off else "Switch on",
            (f"Switch off {u['username']}? They will not be able to sign in."
             if turning_off else f"Let {u['username']} sign in again?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ask == QMessageBox.StandardButton.Yes:
            self._svc.update(u["id"], {"is_active": not turning_off})
            self.refresh_data()
