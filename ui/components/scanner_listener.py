"""
ui/components/scanner_listener.py

Detects rapid HID keyboard-wedge barcode/QR scanner bursts when a screen is visible,
even if the search box does not currently have focus.
"""

import time

from PyQt6.QtCore import QEvent, QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QApplication, QWidget


class BarcodeScannerListener(QObject):
    """Emits `scanned(code)` when a rapid scanner burst ends with Enter/Return."""

    scanned = pyqtSignal(str)

    def __init__(self, owner: QWidget, *, ignore_widgets: tuple[QWidget, ...] = (), max_gap_s: float = 0.08):
        super().__init__(owner)
        self._owner = owner
        self._ignore = ignore_widgets
        self._max_gap_s = max_gap_s
        self._buf = ""
        self._last_ts = 0.0
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.KeyPress or not self._owner.isVisible():
            return False
        if not self._owner.isActiveWindow():
            return False

        app = QApplication.instance()
        focus = app.focusWidget() if app is not None else None
        if focus is not None and any(focus is w for w in self._ignore):
            self._buf = ""
            return False

        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
            return False

        now = time.monotonic()
        key = event.key()

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if len(self._buf) >= 3 and (now - self._last_ts) <= max(0.12, self._max_gap_s * 1.5):
                code = self._buf.strip()
                self._buf = ""
                if code:
                    self.scanned.emit(code)
                    return True
            self._buf = ""
            return False

        text = event.text()
        if text and text.isprintable():
            if (now - self._last_ts) > self._max_gap_s:
                self._buf = ""
            self._buf += text
            self._last_ts = now
        elif key not in (Qt.Key.Key_Shift, Qt.Key.Key_CapsLock):
            self._buf = ""

        return False
