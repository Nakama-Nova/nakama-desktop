"""
ui/attendance_screen.py

Workforce/Attendance screen. Simple UI for Check In / Check Out.
"""

from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QComboBox,
    QLineEdit,
    QMessageBox,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from datetime import datetime

import requests

from ui.icons import IconButton
from ui.attendance_sheet import MonthSheetDialog
from ui.card_scan_dialog import CardScanDialog, reason
from ui.components.scanner_listener import BarcodeScannerListener
from ui.readers_dialog import ReadersDialog
from ui.hr_setup import HolidaysDialog, ShiftsDialog
from ui.theme import Theme, Colors, Fonts
from services.card_service import CardService, looks_like_card
from services.offline_queue import OfflineQueue
from services.places_service import PlacesService
from services.workforce_service import AttendanceService
from services.session import Session
from services.smart_search import smart_match
from ui.errors import handle_permissions
from ui.workers import load_async, run_async


class AttendanceScreen(QWidget):
    def __init__(self):
        super().__init__()
        self._service = AttendanceService()
        self._card_svc = CardService()
        self._places: list = []
        # user id -> id of that person's attendance record with no check-out yet
        self._open_by_user: dict[str, str] = {}
        self._build_ui()
        self._scanner = BarcodeScannerListener(self)
        self._scanner.scanned.connect(self._on_card_scanned)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(20)

        # Header
        header = QLabel("Attendance")
        header.setStyleSheet(f"font-size: 24px; font-weight: bold; color: {Colors.TEXT_PRIMARY};")
        layout.addWidget(header)

        # Action Bar (Check In / Check Out)
        self.action_card = QWidget()
        self.action_card.setStyleSheet(f"background-color: {Colors.CARD_BG}; border-radius: 12px; border: 1px solid {Colors.CARD_BORDER};")
        action_layout = QHBoxLayout(self.action_card)
        action_layout.setContentsMargins(20, 20, 20, 20)

        is_admin = Session.can("attendance:record:read_all")

        if is_admin:
            action_layout.addWidget(QLabel("Select Worker:"))
            self.user_combo = QComboBox()
            self.user_combo.setFixedWidth(200)
            self.user_combo.currentIndexChanged.connect(self._update_check_out_button)
            action_layout.addWidget(self.user_combo)
            
            self.btn_check_in = IconButton("✅ Check In")
            self.btn_check_in.clicked.connect(self._handle_check_in)
            action_layout.addWidget(self.btn_check_in)
            if Session.can("shifts:shift:manage"):
                self.btn_shifts = IconButton("🕘 Shifts")
                self.btn_shifts.clicked.connect(lambda _c=False: ShiftsDialog(self).exec())
                action_layout.addWidget(self.btn_shifts)
            if Session.can("holidays:holiday:manage"):
                self.btn_holidays = IconButton("📅 Holidays")
                self.btn_holidays.clicked.connect(lambda _c=False: HolidaysDialog(self).exec())
                action_layout.addWidget(self.btn_holidays)
            if Session.can("attendance:presence:mark"):
                self.btn_scan = IconButton("🪪 Scan ID cards")
                self.btn_scan.setToolTip("Mark people present by scanning the QR on their ID card")
                self.btn_scan.clicked.connect(self._open_scan)
                action_layout.addWidget(self.btn_scan)
            if Session.can("access:reader:manage"):
                self.btn_readers = IconButton("📟 Card readers")
                self.btn_readers.setToolTip("Scanners at a place: add one, switch a lost one off, see what they scanned")
                self.btn_readers.clicked.connect(lambda _c=False: ReadersDialog(self).exec())
                action_layout.addWidget(self.btn_readers)
            self.btn_sheet = IconButton("📅 Month sheet")
            self.btn_sheet.setToolTip("Everyone's month on one grid, with a CSV for the accountant")
            self.btn_sheet.clicked.connect(self._open_sheet)
            action_layout.addWidget(self.btn_sheet)
        else:
            action_layout.addWidget(
                QLabel("Your attendance history. The owner, a manager or the counter records check-in and check-out.")
            )
            action_layout.addStretch()

        self.btn_check_out = IconButton("🚪 Check Out")
        self.btn_check_out.clicked.connect(self._handle_check_out)
        self.btn_check_out.setEnabled(False)  # Enabled if the selected worker is checked in
        self.btn_check_out.setVisible(is_admin)  # the server refuses it for other roles
        action_layout.addWidget(self.btn_check_out)

        layout.addWidget(self.action_card)

        # History Table
        hist_row = QHBoxLayout()
        hist_row.addWidget(QLabel("Recent Attendance History"))
        hist_row.addStretch()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Smart search staff by name, date, or location…")
        self.search_input.setStyleSheet(Theme.input_style())
        self.search_input.setMinimumWidth(280)
        self.search_input.textChanged.connect(self._filter_table)
        self.search_input.returnPressed.connect(self._check_search_as_scan)
        hist_row.addWidget(self.search_input)
        layout.addLayout(hist_row)
        self.scan_status = QLabel("")
        self.scan_status.setVisible(False)
        self.scan_status.setStyleSheet(f"font-weight: 600; color: {Colors.SUCCESS};")
        layout.addWidget(self.scan_status)
        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels(["Date", "User", "Check In", "Check Out", "Hours", "Wage", "Where"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        # loaded when the screen is opened (the main window calls refresh_data), not
        # while the window is being built, so starting the app never waits on the server

    def _check_search_as_scan(self) -> None:
        code = self.search_input.text().strip()
        if looks_like_card(code):
            self.search_input.clear()
            self._on_card_scanned(code)

    def _on_card_scanned(self, code: str) -> None:
        if not looks_like_card(code) or not Session.can("attendance:presence:mark"):
            return
        if not self._places:
            try:
                all_places = PlacesService().places()
                self._places = [p for p in all_places if p.get("is_active", True) and Session.can("attendance:presence:mark", p["id"])]
            except Exception:
                self._places = []
        if not self._places:
            self.scan_status.setStyleSheet(f"font-weight: 600; color: {Colors.RED};")
            self.scan_status.setText("No permitted place found to mark attendance.")
            self.scan_status.setVisible(True)
            return
        place = self._places[0]
        run_async(
            lambda: self._card_svc.scan(code, place),
            lambda rec: self._card_scan_ok(rec, place["name"]),
            lambda exc: self._card_scan_err(exc, code, place),
        )

    def _card_scan_ok(self, rec: dict, place_name: str) -> None:
        who = (rec.get("user") or {}).get("full_name") or "Staff member"
        self.scan_status.setStyleSheet(f"font-weight: 600; color: {Colors.SUCCESS};")
        self.scan_status.setText(f"✅ {who} marked present at {place_name}")
        self.scan_status.setVisible(True)
        self.refresh_async()

    def _card_scan_err(self, exc: Exception, code: str = "", place: dict | None = None) -> None:
        if isinstance(exc, (requests.RequestException, ConnectionError, TimeoutError, OSError)) and code and place:
            OfflineQueue().enqueue("attendance_scan", {"code": code, "place": place})
            self.scan_status.setStyleSheet(f"font-weight: 600; color: {Colors.WARNING};")
            self.scan_status.setText("🕒 Server unreachable — scan saved offline and will auto-sync.")
            self.scan_status.setVisible(True)
            return
        self.scan_status.setStyleSheet(f"font-weight: 600; color: {Colors.RED};")
        self.scan_status.setText(reason(exc))
        self.scan_status.setVisible(True)

    def _filter_table(self, query: str):
        q = (query or "").strip()
        for r in range(self.table.rowCount()):
            date_txt = self.table.item(r, 0).text() if self.table.item(r, 0) else ""
            user_txt = self.table.item(r, 1).text() if self.table.item(r, 1) else ""
            where_txt = self.table.item(r, 6).text() if self.table.item(r, 6) else ""
            self.table.setRowHidden(r, bool(q) and not smart_match(q, user_txt, date_txt, where_txt))
        if q and self._is_admin():
            for idx in range(self.user_combo.count()):
                if smart_match(q, self.user_combo.itemText(idx)):
                    self.user_combo.setCurrentIndex(idx)
                    break

    def _open_scan(self, _checked=False):
        CardScanDialog(self).exec()
        self.refresh_async()

    def _open_sheet(self, _checked=False):
        MonthSheetDialog(self, self._service, self._service.get_users()).exec()

    @staticmethod
    def _is_admin() -> bool:
        return Session.can("attendance:record:read_all")

    def _fetch(self):
        """(people, records): everyone's for the owner, manager and sales, only your own otherwise."""
        OfflineQueue().flush(
            {"attendance_scan": lambda p: self._card_svc.scan(p["code"], p["place"])}
        )
        if Session.can("attendance:presence:mark"):
            try:
                all_places = PlacesService().places()
                self._places = [p for p in all_places if p.get("is_active", True) and Session.can("attendance:presence:mark", p["id"])]
            except Exception:
                pass
        if self._is_admin():
            return self._service.get_users(), self._service.get_all_attendance()
        return [], self._service.get_my_attendance()

    @handle_permissions
    def refresh_data(self):
        self._show(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)

    def _show(self, data):
        users, records = data
        is_admin = self._is_admin()

        # 1. Fill the people list if admin (keeping whoever was selected)
        if is_admin:
            selected = self.user_combo.currentData()
            self.user_combo.blockSignals(True)
            self.user_combo.clear()
            for u in users:
                self.user_combo.addItem(u.get("full_name") or u.get("username"), u.get("id"))
            if selected is not None:
                idx = self.user_combo.findData(selected)
                if idx >= 0:
                    self.user_combo.setCurrentIndex(idx)
            self.user_combo.blockSignals(False)

        # 2. Show the attendance history
        self.table.setRowCount(len(records))
        open_records: dict[str, dict] = {}

        for i, r in enumerate(records):
            status = r.get("status")
            check_in = r.get("check_in")
            check_out = r.get("check_out")
            
            # Formatting
            date_str = r.get("date", "")
            user_str = r.get("user", {}).get("full_name") or "User"
            in_str = datetime.fromisoformat(check_in).strftime("%H:%M") if check_in else "-"
            out_str = datetime.fromisoformat(check_out).strftime("%H:%M") if check_out else "-"
            hours = str(r.get("total_hours", "0.00"))
            
            # Wage extraction (check nested DailyWage response)
            wage_data = r.get("wage_entry") or {}
            wage = str(wage_data.get("amount", "0.00"))

            self.table.setItem(i, 0, QTableWidgetItem(date_str))
            self.table.setItem(i, 1, QTableWidgetItem(user_str))
            self.table.setItem(i, 2, QTableWidgetItem(in_str))
            self.table.setItem(i, 3, QTableWidgetItem(out_str))
            self.table.setItem(i, 4, QTableWidgetItem(hours))
            self.table.setItem(i, 5, QTableWidgetItem(f"₹{wage}"))
            self.table.setItem(i, 6, self._where(r))

            # An open record belongs to one person: remember it per user, newest wins
            uid = str(r.get("user_id") or "")
            if not check_out and uid:
                best = open_records.get(uid)
                if best is None or (check_in or "") >= (best.get("check_in") or ""):
                    open_records[uid] = r

        self._open_by_user = {uid: r["id"] for uid, r in open_records.items()}
        self._update_check_out_button()

    @staticmethod
    def _where(record: dict) -> QTableWidgetItem:
        """Marked from a phone at a plant unit (on site), away from every unit (off site, for
        the owner to review), or without a position (a check-in at the desk)."""
        status = record.get("location_status")
        if status == "off_site":
            cell = QTableWidgetItem("Off site")
            cell.setToolTip("Marked from a phone that was outside every plant unit. The owner reviews these.")
            cell.setForeground(QColor(Colors.DANGER))
        elif status == "on_site":
            cell = QTableWidgetItem("On site")
        else:
            cell = QTableWidgetItem("-")
        return cell

    def _selected_user_id(self) -> str | None:
        combo = getattr(self, "user_combo", None)
        data = combo.currentData() if combo is not None else None
        return str(data) if data else None

    def _update_check_out_button(self, *_):
        """Check Out is for the worker chosen in the box, and only if they are in."""
        uid = self._selected_user_id()
        self.btn_check_out.setEnabled(uid is not None and uid in self._open_by_user)

    @handle_permissions
    def _handle_check_in(self):
        user_id = self.user_combo.currentData()
        if not user_id:
            return
        
        result = self._service.check_in(user_id)
        if result:
            QMessageBox.information(self, "Success", "Worker checked in successfully.")
            self.refresh_data()

    @handle_permissions
    def _handle_check_out(self):
        attendance_id = self._open_by_user.get(self._selected_user_id() or "")
        if not attendance_id:
            return  # the selected worker has nobody to check out

        result = self._service.check_out(attendance_id)
        if result:
            QMessageBox.information(self, "Success", f"Checked out. Hours: {result.get('total_hours')}")
            self.refresh_data()
