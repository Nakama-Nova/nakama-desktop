"""
ui/actions.py

Keyboard and mouse actions that work the same on every screen.

In a table: right-click (or the menu key) offers the row's own buttons, its details and Copy;
Enter does what double-click does; Ctrl+C copies the chosen rows, ready to paste into a sheet.
In the window: Ctrl+N presses the screen's add button, Alt+Left / Alt+Right (and the mouse's
side buttons) go back and forward, Ctrl+PageUp / PageDown step through the sidebar, F1 lists
everything.

Only buttons that are on screen and enabled are ever pressed, so a role cannot reach through
the keyboard anything it cannot reach with a click.
"""

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QContextMenuEvent, QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDialog,
    QGridLayout,
    QLabel,
    QMenu,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ui.theme import Colors, Fonts, Spacing, Theme
from ui.language import source_text

SHORTCUTS = [
    ("Ctrl+N", "Add something new on this screen"),
    ("Ctrl+F", "Search this screen"),
    ("F5", "Refresh"),
    ("Ctrl+K", "Go to a screen by name"),
    ("Ctrl+1 … Ctrl+9", "Open the first nine screens in the side panel"),
    ("Ctrl+PageUp / PageDown", "Previous or next screen in the side panel"),
    ("Alt+Left / Alt+Right", "Back or forward (also the mouse's side buttons)"),
    ("Enter", "Open the chosen row (same as double-click)"),
    ("Ctrl+C", "Copy the chosen rows"),
    ("Right-click or menu key", "Everything you can do with a row"),
    ("Ctrl+Enter", "Make the bill (New Bill)"),
    ("F11", "Counter mode, full screen"),
    ("Ctrl+J", "Assistant"),
    ("Ctrl+,", "Settings"),
    ("F1", "This list"),
]


# ------------------------------------------------------------------ tables
def row_buttons(table: QTableWidget, row: int) -> list[tuple[str, QAbstractButton]]:
    """(words, button) for the buttons a screen put into this row."""
    found = []
    for column in range(table.columnCount()):
        cell = table.cellWidget(row, column)
        if cell is None:
            continue
        inside = [cell] if isinstance(cell, QAbstractButton) else cell.findChildren(QAbstractButton)
        for button in inside:
            words = (button.text() or button.toolTip()).replace("&", "").strip()
            if words and not button.isHidden():
                found.append((words, button))
    return found


def rows_text(table: QTableWidget) -> str:
    """The chosen rows as tab-separated lines; more than one gets the headings on top."""
    from ui.components.row_details import row_fields

    rows = sorted({i.row() for i in table.selectedIndexes()}) or ([table.currentRow()] if table.currentRow() >= 0 else [])
    lines = [row_fields(table, r) for r in rows]
    if not lines:
        return ""
    head = ["\t".join(h for h, _ in lines[0])] if len(lines) > 1 else []
    plain = ["\t".join("" if v == "—" else v.replace("\n", " ") for _, v in line) for line in lines]
    return "\n".join(head + plain)


def copy_rows(table: QTableWidget) -> None:
    text = rows_text(table)
    if text:
        QGuiApplication.clipboard().setText(text)


def row_menu(table: QTableWidget, row: int, column: int = -1) -> QMenu:
    from ui.components.row_details import open_details

    if row not in {i.row() for i in table.selectedIndexes()}:
        table.selectRow(row)
    menu = QMenu(table)
    buttons = row_buttons(table, row)
    for words, button in buttons:
        action = menu.addAction(words)
        action.setEnabled(button.isEnabled())
        action.triggered.connect(lambda _=False, b=button: b.click())
    if buttons:
        menu.addSeparator()
    menu.addAction("View details", lambda: open_details(table, row))
    item = table.item(row, column) if column >= 0 else None
    if item and item.text().strip():
        menu.addAction(f"Copy “{item.text().strip()[:30]}”", lambda t=item.text(): QGuiApplication.clipboard().setText(t))
    menu.addAction("Copy row\tCtrl+C", lambda: copy_rows(table))
    return menu


class TableKeys(QObject):
    def eventFilter(self, table, event):
        kind = event.type()
        if kind == QEvent.Type.KeyPress:
            if event.matches(QKeySequence.StandardKey.Copy):
                copy_rows(table)
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() in (
                Qt.KeyboardModifier.NoModifier,
                Qt.KeyboardModifier.KeypadModifier,
            ):
                if table.currentRow() >= 0:
                    table.cellDoubleClicked.emit(table.currentRow(), max(0, table.currentColumn()))
                    return True
        elif kind == QEvent.Type.ContextMenu and event.reason() == QContextMenuEvent.Reason.Keyboard:
            index = table.currentIndex()
            if index.isValid() and table.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu:
                table.customContextMenuRequested.emit(table.visualRect(index).center())
                return True
        return False


def table_actions(table: QTableWidget) -> None:
    keys = TableKeys(table)
    table.installEventFilter(keys)


# ------------------------------------------------------------------ the window
ADD_NAMES = ("add_btn", "new_btn", "receive_btn", "add_place_btn")
ADD_WORDS = ("add ", "new ")


def _usable(button, page) -> bool:
    return isinstance(button, QAbstractButton) and button.isVisibleTo(page) and button.isEnabled()


def add_button(page: QWidget):
    """The screen's own "add" button, if there is one this person can press now."""
    for owner in [page, *page.findChildren(QWidget)]:
        for name in ADD_NAMES:
            button = getattr(owner, "__dict__", {}).get(name)
            if _usable(button, page):
                return button
    for button in page.findChildren(QPushButton):
        words = source_text(button).strip().lstrip("➕＋+ ️").lower()
        if words.startswith(ADD_WORDS) and "qr" not in words and not _in_table(button) and _usable(button, page):
            return button
    return None


def _in_table(widget) -> bool:
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QTableWidget):
            return True
        parent = parent.parentWidget()
    return False


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard and mouse")
        self.setStyleSheet(f"QDialog {{ background: {Colors.CARD_BG}; }}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(Spacing.XL, Spacing.LG, Spacing.XL, Spacing.LG)
        grid = QGridLayout()
        grid.setHorizontalSpacing(Spacing.XL)
        grid.setVerticalSpacing(Spacing.SM)
        for row, (key, does) in enumerate(SHORTCUTS):
            name = QLabel(key)
            name.setStyleSheet(f"color: {Colors.TEXT_PRIMARY}; font-weight: 600; font-size: {Fonts.BODY}px;")
            words = QLabel(does)
            words.setStyleSheet(f"color: {Colors.TEXT_SECONDARY}; font-size: {Fonts.BODY}px;")
            grid.addWidget(name, row, 0)
            grid.addWidget(words, row, 1)
        outer.addLayout(grid)
        close = QPushButton("Close")
        close.setStyleSheet(Theme.btn_primary())
        close.clicked.connect(self.accept)
        outer.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)


class WindowActions(QObject):
    """Back and forward between screens, add, and the mouse's side buttons, for the main window."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.back_pages: list[int] = []
        self.forward_pages: list[int] = []
        self.shortcuts = []
        for key, slot in {
            "Ctrl+N": self.add,
            "Alt+Left": self.back,
            "Alt+Right": self.forward,
            "Ctrl+PgUp": lambda: self.step(-1),
            "Ctrl+PgDown": lambda: self.step(1),
            "F1": self.help,
        }.items():
            shortcut = QShortcut(QKeySequence(key), window)
            shortcut.activated.connect(slot)
            self.shortcuts.append(shortcut)
        QApplication.instance().installEventFilter(self)

    def visited(self, leaving: int, going: int) -> None:
        """The window is about to move from one screen to another."""
        if leaving != going and leaving >= 0:
            self.back_pages = [*self.back_pages, leaving][-50:]
            self.forward_pages = []

    def _travel(self, back: bool) -> None:
        source = self.back_pages if back else self.forward_pages
        if not source:
            return
        here, there = self.window.content_stack.currentIndex(), source[-1]
        behind, ahead = list(self.back_pages), list(self.forward_pages)
        self.window._switch_page(there)
        # travelling is not a new visit: move one page across from one pile to the other
        if back:
            self.back_pages, self.forward_pages = behind[:-1], [*ahead, here]
        else:
            self.back_pages, self.forward_pages = [*behind, here], ahead[:-1]

    def back(self) -> None:
        self._travel(True)

    def forward(self) -> None:
        self._travel(False)

    def step(self, by: int) -> None:
        pages = list(self.window._nav_mapping)
        here = self.window.content_stack.currentIndex()
        if pages:
            at = pages.index(here) if here in pages else 0
            self.window._switch_page(pages[(at + by) % len(pages)])

    def add(self) -> None:
        button = add_button(self.window.content_stack.currentWidget())
        if button is not None:
            button.click()
        else:
            self.window.statusBar().showMessage("Nothing to add on this screen.", 4000)

    def help(self) -> None:
        ShortcutsDialog(self.window).exec()

    def eventFilter(self, target, event):
        if event.type() == QEvent.Type.MouseButtonPress and event.button() in (
            Qt.MouseButton.BackButton,
            Qt.MouseButton.ForwardButton,
        ):
            if isinstance(target, QWidget) and target.window() is self.window:
                self.back() if event.button() == Qt.MouseButton.BackButton else self.forward()
                return True
        return False
