"""The staff notice (what the system records and why): read it, then Accept, or sign out."""

from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout

from ui.icons import IconButton
from ui.theme import Colors, Theme


class NoticeDialog(QDialog):
    """Accepted: the dialog's result is Accepted. Anything else means sign out."""

    def __init__(self, parent, notice: dict):
        super().__init__(parent)
        self.setWindowTitle("Staff notice")
        self.setMinimumSize(640, 520)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        title = QLabel(notice["title"])
        title.setWordWrap(True)
        title.setStyleSheet("font-weight: 700; font-size: 16px;")
        root.addWidget(title)
        self.text = QPlainTextEdit(notice["text"])
        self.text.setReadOnly(True)
        self.text.setStyleSheet(Theme.input_style())
        root.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.leave = IconButton("Sign out")
        self.leave.setStyleSheet(Theme.btn_secondary())
        self.ok = IconButton("I have read this: Accept")
        self.ok.setStyleSheet(Theme.btn_primary())
        for b in (self.leave, self.ok):
            b.setAutoDefault(False)  # a stray Enter must not accept it
        self.leave.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        row.addWidget(self.leave)
        row.addStretch()
        row.addWidget(self.ok)
        root.addLayout(row)
