"""
"Two-step sign-in" in the account menu: switch on (or off) the 6-digit code from an
authenticator app. This computer stays signed in; the code is asked at the next sign-in.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QDialog, QInputDialog, QLabel, QLineEdit, QMessageBox, QVBoxLayout

from services.api_client import APIError
from services.staff_service import StaffService
from ui.icons import IconButton
from ui.theme import Colors, Theme

TITLE = "Two-step sign-in"


def qr_pixmap(rows: list, scale: int = 5) -> QPixmap:
    """The server's QR code (rows of "0" and "1") with the white margin scanners need."""
    side = (len(rows) + 8) * scale
    picture = QPixmap(side, side)
    picture.fill(QColor("white"))
    painter = QPainter(picture)
    for y, row in enumerate(rows):
        for x, dot in enumerate(row):
            if dot == "1":
                painter.fillRect((x + 4) * scale, (y + 4) * scale, scale, scale, QColor("black"))
    painter.end()
    return picture


def _words(error: Exception) -> str:
    return APIError._plain(error.detail) if isinstance(error, APIError) else str(error)


class SetupDialog(QDialog):
    """Scan the code, type what the app shows. Stays open until the code is right."""

    def __init__(self, parent, made: dict, service):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self._svc = service
        self.recovery_codes = None
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(10)
        box.addWidget(QLabel("1. Open Google Authenticator on your phone, tap +, and scan this:"))
        picture = QLabel()
        picture.setPixmap(qr_pixmap(made["qr"]))
        box.addWidget(picture, alignment=Qt.AlignmentFlag.AlignCenter)
        key = QLabel(f"Can't scan? Type this key: {made['secret']}")
        key.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        key.setWordWrap(True)
        box.addWidget(key)
        box.addWidget(QLabel("2. Type the 6-digit code the app shows:"))
        self.code = QLineEdit()
        self.code.setMaxLength(7)
        self.code.setStyleSheet(Theme.input_style())
        box.addWidget(self.code)
        self.problem = QLabel("")
        self.problem.setStyleSheet(f"color: {Colors.DANGER};")
        self.problem.setWordWrap(True)
        box.addWidget(self.problem)
        self.ok = IconButton("Switch on")
        self.ok.setStyleSheet(Theme.btn_primary())
        self.ok.clicked.connect(self.confirm)
        box.addWidget(self.ok)

    def confirm(self):
        try:
            self.recovery_codes = self._svc.two_step_enable(self.code.text().strip())
        except Exception as e:
            self.problem.setText(_words(e))
            return
        self.accept()


def two_step_sign_in(parent, service: StaffService | None = None) -> None:
    svc = service or StaffService()
    try:
        on = bool(svc.me().get("two_step"))
        question = (
            "Two-step sign-in is ON.\nEnter your password to switch it off:"
            if on
            else "Signing in on a new device will also ask for a code from your phone.\n"
            "Enter your password to set it up:"
        )
        password, ok = QInputDialog.getText(parent, TITLE, question, QLineEdit.EchoMode.Password)
        if not ok or not password:
            return
        if on:
            svc.two_step_disable(password)
            QMessageBox.information(parent, TITLE, "Two-step sign-in is off.")
            return
        d = SetupDialog(parent, svc.two_step_setup(password), svc)
    except Exception as e:
        QMessageBox.warning(parent, TITLE, _words(e))
        return
    if d.exec() != QDialog.DialogCode.Accepted:
        return
    done = QMessageBox(parent)
    done.setWindowTitle(TITLE)
    done.setText(
        "Two-step sign-in is ON.\n\nWrite these recovery codes on paper and keep them safe. "
        "If you lose your phone, each one signs you in once. They are not shown again.\n\n"
        + "\n".join(d.recovery_codes)
    )
    done.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    done.exec()
