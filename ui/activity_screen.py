"""
ui/activity_screen.py

The owner's activity log: pick a day (and a person, or a word) and read who did what, to the
second, from which computer and place. "Set this computer's place" tells the log where this
PC sits.
"""

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import activity_service as acts
from services.api_client import APIError
from services.places_service import PlacesService
from services.session import Session
from services.staff_service import StaffService
from ui.forms import toast
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme
from ui.till_screen import reason
from ui.workers import load_async, run_async

HEADERS = ["Time", "Who", "What", "Result", "Computer", "Place", "Address", "Details"]
LIMIT = 500
NOT_SET = "Not set"


class ActivityScreen(QWidget):
    def __init__(self, svc=None, staff=None, places=None):
        super().__init__()
        self._svc = svc or acts.ActivityService()
        self._staff, self._places_svc = staff or StaffService(), places or PlacesService()
        self._places: list[dict] = []
        self._lines: list[dict] = []
        self._names: dict = {}
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Activity")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        self.delete_btn = IconButton("🗑️  Delete selected")
        self.delete_btn.setStyleSheet(Theme.btn_secondary())
        self.delete_btn.clicked.connect(self._delete_selected)
        self.place_btn = IconButton("Set this computer's place")
        self.place_btn.setStyleSheet(Theme.btn_secondary())
        self.place_btn.clicked.connect(self._set_place)
        refresh = IconButton("🔄  Refresh")
        refresh.setStyleSheet(Theme.btn_secondary())
        refresh.clicked.connect(self.refresh_async)
        head.addWidget(self.delete_btn)
        head.addWidget(self.place_btn)
        head.addWidget(refresh)
        root.addLayout(head)
        row = QHBoxLayout()
        self.day = QDateEdit(QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("dd MMM yyyy")
        self.person = QComboBox()
        self.person.addItem("Everyone", None)
        self.person.setStyleSheet(Theme.input_style())
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find: sale, delete, login, a name or a computer (Enter)")
        self.search.setStyleSheet(Theme.input_style())
        row.addWidget(self.day)
        row.addWidget(self.person)
        row.addWidget(self.search, 1)
        root.addLayout(row)
        self.note = QLabel()
        self.note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(self.note)
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        Theme.style_table(self.table)
        root.addWidget(self.table, 1)
        self.older_btn = IconButton("Load older lines")
        self.older_btn.setStyleSheet(Theme.btn_secondary())
        self.older_btn.setVisible(False)
        self.older_btn.clicked.connect(self._older)
        root.addWidget(self.older_btn)
        self.table.cellDoubleClicked.connect(self._details)
        self.place_btn.setVisible(Session.can(acts.DEVICES))
        self.day.dateChanged.connect(lambda _d: self.refresh_async())
        self.person.currentIndexChanged.connect(lambda _i: self.refresh_async())
        self.search.returnPressed.connect(self.refresh_async)

    # ------------------------------------------------------------------ loading
    def _query(self) -> tuple:
        return (self.day.date().toString("yyyy-MM-dd"), self.person.currentData(), self.search.text().strip() or None)

    def _older(self, _checked=False):
        query, have = self._query(), len(self._lines)

        def add(more):
            if query == self._query() and have == len(self._lines):  # not changed meanwhile
                self._fill(self._lines + more, len(more))

        load_async(self, lambda: self._svc.lines(*query, LIMIT, have), add)

    def _fetch(self):
        try:
            lines = self._svc.lines(*self._query(), LIMIT)
        except APIError as exc:
            body = f"{exc} {getattr(exc, 'response_text', '') or ''}"
            if exc.status_code == 403 and "MFA" in body:
                return {"mfa_required": True}
            raise
        try:
            people = self._staff.users()
        except Exception:  # the filter is a convenience; the log itself still shows
            people = []
        try:
            places = self._places_svc.places()
        except Exception:
            places = []
        return lines, people, places

    def refresh_data(self):
        self._show(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)

    def _prompt_mfa(self):
        code, ok = QInputDialog.getText(
            self,
            "Owner verification",
            "Enter the 6-digit code from your authenticator app to view Activity:",
            QLineEdit.EchoMode.Normal,
        )
        if not ok or not code.strip():
            self.note.setText("Activity locked — enter your MFA code and press Refresh.")
            return
        run_async(
            lambda: self._svc.unlock(code.strip()),
            lambda _tok: self.refresh_async(),
            lambda exc: QMessageBox.warning(self, "Activity MFA", reason(exc)),
        )

    def _delete_selected(self, _checked=False):
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
        ids = [self._lines[r]["id"] for r in rows if 0 <= r < len(self._lines) and self._lines[r].get("id")]
        if not ids:
            QMessageBox.information(self, "Delete selected", "Select one or more activity rows first.")
            return
        if QMessageBox.question(
            self,
            "Delete activity records",
            f"Permanently remove {len(ids)} activity record(s)?",
        ) != QMessageBox.StandardButton.Yes:
            return
        run_async(
            lambda: self._svc.delete_lines(ids),
            lambda _n: (toast(self, "Removed"), self.refresh_async()),
            lambda exc: QMessageBox.warning(self, "Delete activity", reason(exc)),
        )

    def _show(self, data):
        if isinstance(data, dict) and data.get("mfa_required"):
            self._fill([], 0)
            self._prompt_mfa()
            return
        lines, people, self._places = data
        keep = self.person.currentData()
        self.person.blockSignals(True)
        self.person.clear()
        self.person.addItem("Everyone", None)
        for u in sorted(people, key=lambda u: u["username"]):
            self.person.addItem(u.get("full_name") or u["username"], u["id"])
        self.person.setCurrentIndex(max(0, self.person.findData(keep)))
        self.person.blockSignals(False)
        self._names = {u["id"]: u.get("full_name") or u["username"] for u in people}
        self._fill(lines, len(lines))

    def _fill(self, lines: list, last_page: int):
        self._lines, names = lines, self._names
        places = {p["id"]: p.get("name") for p in self._places}
        self.table.setRowCount(len(lines))
        for r, x in enumerate(lines):
            where = places.get(x.get("place_id")) or ""
            if x.get("latitude") is not None:
                where = f"{where} ({float(x['latitude']):.4f}, {float(x['longitude']):.4f})".strip()
            values = [
                acts.local_time(x["at"]),
                names.get(x.get("user_id")) or x.get("who") or "",
                x["action"] + (f"  [{x['target']}]" if x.get("target") else ""),
                acts.result_text(int(x["status"])),
                x.get("device_name") or "",
                where,
                x.get("ip") or "",
                acts.sent_text(x.get("details"), 60),
            ]
            for c, text in enumerate(values):
                cell = QTableWidgetItem(text)
                if c == 7:
                    cell.setData(Qt.ItemDataRole.UserRole, acts.sent_text(x.get("details")))
                    cell.setToolTip(acts.sent_text(x.get("details"), 600))
                if c == 2:
                    cell.setToolTip(f"{x['method']} {x['path']}\n{x.get('target') or ''}")
                if c == 3 and int(x["status"]) >= 400:
                    cell.setForeground(Qt.GlobalColor.red)
                self.table.setItem(r, c, cell)
        more = last_page >= LIMIT
        self.older_btn.setVisible(more)
        self.note.setText(f"{len(lines)} line(s)" + (": the newest first, there are older ones" if more else "")
                          + "  ·  the last 90 days are shown")

    def _details(self, row: int, _column: int = 0):
        """Everything kept about one line (double-click it)."""
        values = [self.table.item(row, c).text() for c in range(7)]
        sent = self.table.item(row, 7).data(Qt.ItemDataRole.UserRole) or "nothing"
        lines = [f"{head}: {value}" for head, value in zip(HEADERS, values) if value]
        QMessageBox.information(self, "Activity line", "\n".join(lines) + f"\n\nSent: {sent}")

    # ------------------------------------------------------------------ this computer
    def _set_place(self, _checked=False):
        choices = [NOT_SET] + [p["name"] for p in self._places]
        name, ok = QInputDialog.getItem(self, "This computer", "Where does this computer sit?", choices, 0, False)
        if not ok:
            return
        place = next((p["id"] for p in self._places if p["name"] == name), None)
        run_async(
            lambda: self._svc.set_device(acts.device_id(), acts.device_name(), place),
            lambda _r: toast(self, "Saved"),
            lambda exc: QMessageBox.warning(self, "This computer", reason(exc)),
        )
