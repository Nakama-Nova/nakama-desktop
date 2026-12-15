"""
ui/language.py

Shows the screens' fixed words in the chosen language, and applies the text size.

The screens stay written in English. Each widget's words are looked up (services/i18n.py) as it
appears and when the program changes them: labels, buttons, box hints, tooltips, window titles,
tabs, column headings, menus and the choices of a list whose value is kept apart from its words.
Table rows, typed text and editable lists are never touched.

Code that needs a button's English words asks source_text(button), not button.text().

The text size is Qt's scale factor, so words, boxes and icons grow together and nothing is
squeezed. Both are read when the program starts.
"""

import os
import subprocess
import sys

from PyQt6 import QtWidgets
from PyQt6.QtCore import QEvent, QObject

from services import i18n
from services.i18n import tr

TEXT_SIZES = (("Normal", "normal"), ("Large", "large"), ("Largest", "largest"))
_SCALE = {"large": "1.15", "largest": "1.3"}
_SOURCE = "source_text"


def apply_text_size(size: str) -> None:
    """Call before the QApplication is made."""
    if size in _SCALE:
        os.environ["QT_SCALE_FACTOR"] = _SCALE[size]


def restart() -> None:
    """Start the program again (the language and text size are read at start), and leave."""
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    env.pop("QT_SCALE_FACTOR", None)
    arguments = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
    subprocess.Popen([sys.executable, *arguments], env=env)
    QtWidgets.QApplication.quit()


def source_text(widget) -> str:
    """The widget's words in English."""
    return widget.property(_SOURCE) or widget.text()


def _translate(widget) -> None:
    for get, put in (("toolTip", "setToolTip"), ("windowTitle", "setWindowTitle"), ("placeholderText", "setPlaceholderText")):
        if hasattr(widget, get) and hasattr(widget, put):
            old = getattr(widget, get)()
            if old and tr(old) != old:
                getattr(widget, put)(old)  # the patched setter translates
    if isinstance(widget, (QtWidgets.QLabel, QtWidgets.QAbstractButton)):
        old = widget.text()
        if old and tr(old) != old:
            widget.setText(old)
    elif isinstance(widget, QtWidgets.QGroupBox):
        widget.setTitle(tr(widget.title()))
    elif isinstance(widget, QtWidgets.QTabWidget):
        for i in range(widget.count()):
            widget.setTabText(i, tr(widget.tabText(i)))
    elif isinstance(widget, (QtWidgets.QTableWidget, QtWidgets.QTreeWidget)):
        table = isinstance(widget, QtWidgets.QTableWidget)
        for i in range(widget.columnCount()):
            head = widget.horizontalHeaderItem(i) if table else widget.headerItem()
            if head is None:
                continue
            column = () if table else (i,)
            head.setText(*column, tr(head.text(*column)))
    elif isinstance(widget, QtWidgets.QComboBox) and not widget.isEditable():
        for i in range(widget.count()):
            if widget.itemData(i) is not None:
                widget.setItemText(i, tr(widget.itemText(i)))
    elif isinstance(widget, QtWidgets.QMenu):
        for action in widget.actions():
            action.setText(tr(action.text()))


class _Words(QObject):
    def eventFilter(self, widget, event):
        if event.type() in (QEvent.Type.Polish, QEvent.Type.Show) and widget.isWidgetType() and i18n.language() != "en":
            _translate(widget)
        return False


def _patch(cls, name: str, change) -> None:
    original = getattr(cls, name)

    def patched(self, *args):
        original(self, *change(self, args))

    setattr(cls, name, patched)


def _words(_self, args):
    return tuple(tr(a) if isinstance(a, str) else a for a in args)


def _shown(widget, args):
    """setText on a label or button: keep the English beside the words shown."""
    text = args[0]
    shown = tr(text)
    if shown != text:
        widget.setProperty(_SOURCE, text)
    elif widget.property(_SOURCE) and text != widget.text():
        widget.setProperty(_SOURCE, None)
    return (shown,)


def _choice(combo, args):
    """addItem(words, value): the value is what the program reads, so the words can change."""
    has_value = len(args) > 1 and isinstance(args[0], str)  # None is a value too ("All projects")
    return _words(combo, args) if has_value and not combo.isEditable() else args


_installed = False


def install(app, code: str) -> None:
    """Show the program in this language from here on. English changes nothing."""
    global _installed
    i18n.set_language(code)
    if _installed or i18n.language() == "en":
        return
    _installed = True
    w = QtWidgets
    for cls in (w.QLabel, w.QAbstractButton):
        _patch(cls, "setText", _shown)
    for cls, name in (
        (w.QLineEdit, "setPlaceholderText"),
        (w.QPlainTextEdit, "setPlaceholderText"),
        (w.QTextEdit, "setPlaceholderText"),
        (w.QWidget, "setToolTip"),
        (w.QWidget, "setWindowTitle"),
        (w.QStatusBar, "showMessage"),
        (w.QTabWidget, "addTab"),
    ):
        _patch(cls, name, _words)
    for cls, name in ((w.QTableWidget, "setHorizontalHeaderLabels"), (w.QTreeWidget, "setHeaderLabels")):
        _patch(cls, name, lambda _s, args: ([tr(a) for a in args[0]],))
    _patch(w.QComboBox, "addItem", _choice)
    app._words = _Words(app)
    app.installEventFilter(app._words)
