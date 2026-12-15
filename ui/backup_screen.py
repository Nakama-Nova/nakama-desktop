"""
ui/backup_screen.py

The owner's view of the Google Drive backup (backend /backup): when it last ran, when it runs
next, and "Back up now". The server does the copying; restoring is done on a new server.
"""

from datetime import date, datetime, timedelta

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from services.api_client import APIClient, APIError
from services.session import Session
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme
from ui.till_screen import reason
from ui.workers import load_async, run_async

RUN = "system:backup:run"
WAITING = "A backup has been asked for. It starts within a few minutes: press Refresh to see it."
OLD_SERVER = "The server needs an update before this screen can show the backup."


def when(stamp: str) -> str:
    """The server's time as "today, 12:00" on this computer."""
    at = datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone()
    today = date.today()
    names = {today: "today", today - timedelta(1): "yesterday", today + timedelta(1): "tomorrow"}
    return f"{names.get(at.date()) or at.strftime('%d %b %Y')}, {at.strftime('%H:%M')}"


class BackupScreen(QWidget):
    def __init__(self, api=None):
        super().__init__()
        self._api = api or APIClient()
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        title = QLabel("Backup to Google Drive")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        self.last = QLabel("Last backup: ...")
        self.next = QLabel()
        self.warning = QLabel()
        self.warning.setStyleSheet(f"color: {Colors.DANGER}; font-weight: bold;")
        self.note = QLabel()
        self.note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        for label in (title, self.last, self.next, self.warning, self.note):
            label.setWordWrap(True)
            root.addWidget(label)
        row = QHBoxLayout()
        self.run_btn = IconButton("Back up now")
        self.run_btn.setStyleSheet(Theme.btn_primary())
        self.run_btn.clicked.connect(self._back_up)
        self.run_btn.setVisible(Session.can(RUN))
        self.run_btn.setEnabled(False)
        refresh = IconButton("🔄  Refresh")
        refresh.setStyleSheet(Theme.btn_secondary())
        refresh.clicked.connect(self.refresh_async)
        row.addWidget(self.run_btn)
        row.addWidget(refresh)
        row.addStretch()
        root.addLayout(row)
        root.addStretch()
        self.warning.hide()

    def _fetch(self):
        try:
            return self._api._get("/backup/status", Session.get_token(), quiet=True)
        except APIError as exc:
            if exc.status_code == 404:
                return None  # a server from before backups were shown here
            raise

    def refresh_data(self):
        self._show(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)

    def _show(self, status):
        if status is None:
            self.last.setText(OLD_SERVER)
            self.next.clear()
            self.note.clear()
            self.warning.hide()
            self.run_btn.setEnabled(False)
            return
        good = status.get("last_good")
        files = (good or {}).get("files_count") or 0
        self.last.setText(
            f"Last backup: {when(good['finished_at'])} (database, settings, {files} files)"
            if good
            else "Last backup: none yet"
        )
        self.next.setText(f"Next backup: {when(status['next_at'])}")
        self.warning.setText(status.get("warning") or "")
        self.warning.setVisible(bool(status.get("warning")))
        self.note.setText(WAITING if status.get("pending") else "")
        self.run_btn.setEnabled(not status.get("pending"))

    def _back_up(self, _checked=False):
        self.run_btn.setEnabled(False)  # one press, one request

        def failed(exc):
            self.run_btn.setEnabled(True)
            self.note.setText(f"The backup could not be asked for: {reason(exc)}")

        run_async(
            lambda: self._api._post("/backup/request", Session.get_token(), json={}, quiet=True),
            self._show,
            failed,
        )
