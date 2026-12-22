import os
import sys

import requests
from pathlib import Path

# Installed build: the program folder may be read-only, so keep the local database,
# invoices and the .env (server address) in the user's own folder. Must run before
# the imports below, which read ./.env and ./data when they load.
if getattr(sys, "frozen", False):
    _home = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "VrikshaStudios"
    _home.mkdir(parents=True, exist_ok=True)
    os.chdir(_home)

# The look (light or dark) is chosen in Settings and read here, before any screen is imported:
# screens take their colours from the palette as they are built.
from services import app_settings  # noqa: E402
from ui.theme import Colors, apply_theme, native_dark_palette  # noqa: E402

apply_theme(app_settings.get("theme"))

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox
from ui.login_window import LoginWindow
from ui.assets import icon_path
from ui.fonts import load_brand_fonts
from ui.gc_thread import collect_on_gui_thread
from ui import language
from ui.theme import Theme
from services.api_client import APIClient, ForbiddenError, APIError, SessionExpiredError
from services import activity_service
from services.session import Session


def exception_hook(exctype, value, traceback):
    """Global handler for unhandled exceptions."""
    if issubclass(exctype, SessionExpiredError):
        return  # already reported: the user was signed out with an explanation
    if issubclass(exctype, requests.Timeout):
        QMessageBox.warning(
            QApplication.activeWindow(),
            "Server not answering",
            "The server is taking too long to answer. Check the connection and try again.",
        )
    elif issubclass(exctype, requests.RequestException):
        QMessageBox.warning(
            QApplication.activeWindow(), "No connection", "Cannot reach the server. Check the connection and try again."
        )
    elif issubclass(exctype, ForbiddenError):
        QMessageBox.warning(QApplication.activeWindow(), "Permission Denied 🛡️", str(value))
    elif issubclass(exctype, APIError):
        if not value.reported:
            QMessageBox.critical(QApplication.activeWindow(), "Server Error ❌", str(value))
    else:
        sys.__excepthook__(exctype, value, traceback)


def main():
    sys.excepthook = exception_hook

    if sys.platform == "win32":
        # Without its own id Windows groups the taskbar button under python.exe and shows its icon.
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NakamaNova.VrikshaDesk")
    language.apply_text_size(app_settings.get("text_size"))
    app = QApplication(sys.argv)
    collect_on_gui_thread(app)  # before any background job: Qt objects die on this thread only
    language.install(app, app_settings.get("language"))
    app.setWindowIcon(QIcon(str(icon_path())))
    load_brand_fonts()
    if Colors.DARK_MODE:  # the parts a style sheet cannot reach (message boxes, menus, the calendar)
        app.setStyle("Fusion")
        app.setPalette(native_dark_palette())
    Theme.install(app)

    from ui.splash import BootSplash

    splash = BootSplash()
    splash.start(app)
    splash.set_message("Checking session…", app)

    # An expired login is kept only when the server is down: the counter still bills
    # offline, and the server turns the stale token away once it is reachable.
    if Session.restore(allow_expired=lambda: not APIClient().health_check()):
        splash.set_message("Loading workspace…", app)
        from ui.main_window import MainWindow

        window = MainWindow()
    else:
        splash.set_message("Opening sign-in…", app)
        window = LoginWindow()
    activity_service.enable_reporting()  # screens opened and signing out, for the owner's log
    window.show()
    splash.finish(window)
    if hasattr(window, "welcome"):  # signed in already: show what is new
        window.welcome()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
