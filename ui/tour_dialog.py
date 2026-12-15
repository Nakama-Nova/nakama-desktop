"""The quick tour: a small window that walks through what is new, or how to use each screen, one
screen at a time. It does not block the program, so each thing can be tried while its step is
showing."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme


class TourDialog(QDialog):
    def __init__(self, parent, steps: list[dict], show_page, done, title: str = "What's new"):
        """show_page(menu label or None) opens and highlights it; done() runs once, however
        the tour is left."""
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.Tool)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self._steps, self._show_page, self._done, self._at = steps, show_page, done, 0
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)
        self.count = QLabel()
        self.count.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        self.heading = QLabel()
        self.heading.setWordWrap(True)
        self.heading.setStyleSheet(Theme.heading(Fonts.HEADING_SM) if hasattr(Fonts, "HEADING_SM") else "font-weight: 700;")
        self.text = QLabel()
        self.text.setWordWrap(True)
        for w in (self.count, self.heading, self.text):
            root.addWidget(w)
        row = QHBoxLayout()
        self.skip, self.back, self.next = IconButton("Skip"), IconButton("Back"), IconButton("Next")
        for b in (self.skip, self.back):
            b.setStyleSheet(Theme.btn_secondary())
        self.next.setStyleSheet(Theme.btn_primary())
        self.skip.clicked.connect(self.reject)
        self.back.clicked.connect(lambda _=False: self.go(self._at - 1))
        self.next.clicked.connect(lambda _=False: self.go(self._at + 1))
        row.addWidget(self.skip)
        row.addStretch()
        row.addWidget(self.back)
        row.addWidget(self.next)
        root.addLayout(row)
        self.finished.connect(self._left)
        self.go(0)

    def go(self, index: int):
        if index >= len(self._steps):
            self.accept()
            return
        self._at = max(0, index)
        step = self._steps[self._at]
        about = step.get("group") or f"version {step['version']}"
        self.count.setText(f"Step {self._at + 1} of {len(self._steps)}  ·  {about}")
        self.heading.setText(step["title"])
        self.text.setText(step["text"])
        self.back.setEnabled(self._at > 0)
        self.next.setText("Done" if self._at == len(self._steps) - 1 else "Next")
        self._show_page(step["page"])

    def _left(self, _result):
        self._show_page(None)  # take the highlight off
        done, self._done = self._done, None
        if done:
            done()
