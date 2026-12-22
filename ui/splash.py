"""
ui/splash.py

Smooth branded splash screen shown while Vriksha Studios Desk loads fonts, theme,
local database, and the main window — replacing the jarring blank/flash startup.
"""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from ui.assets import icon_path
from ui.theme import Colors, Fonts


class BootSplash(QWidget):
    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.SplashScreen
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(420, 260)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)

        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background-color: {Colors.CARD_BG}; "
            f"border: 1px solid {Colors.CARD_BORDER}; border-radius: 16px; }}"
        )
        box = QVBoxLayout(card)
        box.setContentsMargins(28, 26, 28, 24)
        box.setSpacing(10)
        box.setAlignment(Qt.AlignmentFlag.AlignCenter)

        logo = QLabel()
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pix = QPixmap(str(icon_path()))
        if not pix.isNull():
            logo.setPixmap(
                pix.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        box.addWidget(logo)

        title = QLabel("Vriksha Studios Desk")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            f"color: {Colors.TEXT_PRIMARY}; font-size: {Fonts.HEADING_LG}px; font-weight: 700; border: none;"
        )
        box.addWidget(title)

        self.status = QLabel("Starting workspace…")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet(
            f"color: {Colors.TEXT_SECONDARY}; font-size: {Fonts.BODY}px; border: none;"
        )
        box.addWidget(self.status)

        self.bar = QProgressBar()
        self.bar.setRange(0, 0)  # smooth animated pulse
        self.bar.setFixedHeight(6)
        self.bar.setTextVisible(False)
        self.bar.setStyleSheet(
            f"QProgressBar {{ background-color: {Colors.BG}; border: none; border-radius: 3px; }}"
            f"QProgressBar::chunk {{ background-color: {Colors.BRAND_BROWN}; border-radius: 3px; }}"
        )
        box.addWidget(self.bar)
        root.addWidget(card)

        self._opacity = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._opacity)
        self._alpha = 0.0
        self._opacity.setOpacity(0.0)
        self._fade_timer = QTimer(self)
        self._fade_timer.timeout.connect(self._step_fade)

    def _step_fade(self):
        self._alpha = min(1.0, self._alpha + 0.15)
        self._opacity.setOpacity(self._alpha)
        if self._alpha >= 1.0:
            self._fade_timer.stop()

    def start(self, app):
        screen = app.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(
                geo.center().x() - self.width() // 2,
                geo.center().y() - self.height() // 2,
            )
        self.show()
        self._fade_timer.start(16)
        app.processEvents()

    def set_message(self, text: str, app=None):
        self.status.setText(text)
        if app is not None:
            app.processEvents()

    def finish(self, window):
        self._fade_timer.stop()
        self.close()
        self.deleteLater()
        window.raise_()
        window.activateWindow()
