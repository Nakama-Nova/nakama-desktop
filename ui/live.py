"""
ui/live.py

What the window does when the server says something changed (services/live_events.py):
sync, ask for notifications, and reload the open screen if it shows that topic. A screen
being typed in, or covered by a dialog, is reloaded once the user is done.
"""

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit, QPlainTextEdit, QTextEdit

from services.live_events import LiveEvents

DEBOUNCE_MS = 700  # changes that arrive together cause one reload
BUSY_RETRY_MS = 2000

# menu entry: the topics its screen shows
SCREEN_TOPICS = {
    "Home": {"orders", "sales", "items", "raw_materials", "attendance"},
    "New Bill": {"items"},
    "Till": {"sales"},
    "Bill History": {"sales"},
    "Orders": {"orders"},
    "Buyers": {"sales"},
    "Stock": {"items"},
    "Materials": {"raw_materials"},
    "Places": {"items", "raw_materials"},
    "Purchases": {"purchases"},
    "3D Lab": {"scans", "items"},
    "Tasks": {"tasks"},
    "Attendance": {"attendance"},
    "Wages": {"attendance"},
    "Profit": {"orders", "sales", "purchases"},
    "Reports": {"sales", "items"},
}


def _editing(window, page) -> bool:
    """True while a reload could pull the ground from under the user."""
    if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
        return True
    box = window.focusWidget()  # kept while they are in another program, too
    if box is None or not page.isAncestorOf(box):
        return False
    if isinstance(box, QAbstractSpinBox):
        return not box.isReadOnly()
    if isinstance(box, QLineEdit):  # an empty box, like a search box left focused, holds nothing to lose
        return not box.isReadOnly() and bool(box.text())
    if isinstance(box, (QTextEdit, QPlainTextEdit)):
        return not box.isReadOnly() and bool(box.toPlainText())
    return False


class LiveRefresh(QObject):
    AUTOSTART = True  # tests switch it off

    _arrived = pyqtSignal(list)  # from the reader thread to the screen's thread

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._client: LiveEvents | None = None
        self._pending: set = set()  # heard, not yet acted on
        self._stale: set = set()  # the open screen still has to be reloaded for these
        self._stopped = False
        self._arrived.connect(self._collect)
        self._debounce = self._timer(DEBOUNCE_MS, self._flush)
        self._later = self._timer(BUSY_RETRY_MS, self.retry)

    def _timer(self, ms: int, slot) -> QTimer:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(ms)
        timer.timeout.connect(slot)
        return timer

    def start(self) -> None:
        if self.AUTOSTART:
            self._client = LiveEvents(self.heard)
            self._client.start()

    def stop(self) -> None:
        self._stopped = True
        if self._client is not None:
            self._client.stop()
        self._debounce.stop()
        self._later.stop()

    def heard(self, topics: list) -> None:
        """Safe to call from any thread."""
        self._arrived.emit(list(topics))

    def _collect(self, topics: list) -> None:
        if self._stopped:
            return
        self._pending.update(topics)
        if not self._debounce.isActive():  # not restarted: a busy shop must not put the reload off for ever
            self._debounce.start()

    def _flush(self) -> None:
        self._stale |= self._pending
        self._pending = set()
        self._window._sync_async()
        self._window.notifier.poll()
        self.retry()

    def retry(self) -> None:
        """Reload the open screen if it is out of date and the user is not busy in it."""
        if self._stopped or not self._stale:
            return
        page = self._window.content_stack.currentWidget()
        index = self._window.content_stack.currentIndex()
        label = next((name for _, name, i in self._window.NAV_ITEMS if i == index), "")
        if not self._stale & SCREEN_TOPICS.get(label, set()):
            self._stale.clear()  # opening another screen loads it afresh anyway
        elif _editing(self._window, page):
            self._later.start()
        else:
            self._stale.clear()
            self._window._refresh_current()
