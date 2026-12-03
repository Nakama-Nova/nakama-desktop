"""Keyboard and mouse actions: a row's buttons on right-click, Enter, Copy, Ctrl+N, back and forward."""

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from services.enums import UserRole
from services.session import Session
from ui import actions
from ui.components.row_details import make_inspectable
from ui.main_window import MainWindow


def table_with_buttons(pressed):
    t = QTableWidget(2, 3)
    t.setHorizontalHeaderLabels(["Name", "Amount", ""])
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    for r, (name, amount) in enumerate([("Teak", "₹100.00"), ("Sal", "₹50.00")]):
        t.setItem(r, 0, QTableWidgetItem(name))
        t.setItem(r, 1, QTableWidgetItem(amount))
        box = QWidget()
        h = QHBoxLayout(box)
        edit, void = QPushButton("Edit"), QPushButton("Cancel entry")
        void.setEnabled(False)
        edit.clicked.connect(lambda _=False, n=name: pressed.append(n))
        h.addWidget(edit)
        h.addWidget(void)
        t.setCellWidget(r, 2, box)
    make_inspectable(t)
    return t


def key(widget, code, mods=Qt.KeyboardModifier.NoModifier):
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, code, mods))


def test_right_click_offers_the_rows_own_buttons(qapp):
    pressed = []
    t = table_with_buttons(pressed)
    menu = actions.row_menu(t, 1, 0)
    offered = {a.text(): a for a in menu.actions() if a.text()}
    assert list(offered) == ["Edit", "Cancel entry", "View details", "Copy “Sal”", "Copy row\tCtrl+C"]
    assert not offered["Cancel entry"].isEnabled()  # greyed out as the button is
    offered["Edit"].trigger()
    assert pressed == ["Sal"]


def test_ctrl_c_copies_the_chosen_rows_and_enter_does_the_double_click(qapp):
    t = table_with_buttons([])
    opened = []
    t.cellDoubleClicked.disconnect()
    t.cellDoubleClicked.connect(lambda r, c: opened.append(r))
    t.selectRow(0)
    key(t, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert QGuiApplication.clipboard().text() == "Teak\t₹100.00"
    t.selectionModel().select(t.model().index(1, 0), t.selectionModel().SelectionFlag.Select | t.selectionModel().SelectionFlag.Rows)
    assert actions.rows_text(t) == "Name\tAmount\nTeak\t₹100.00\nSal\t₹50.00"
    t.setCurrentCell(1, 0)
    key(t, Qt.Key.Key_Return)
    assert opened == [1]


def test_add_presses_only_a_button_that_can_be_pressed(qapp):
    page = QWidget()
    lay = QVBoxLayout(page)
    qr, add = QPushButton("New QR code"), QPushButton("➕  Add expense")
    lay.addWidget(qr)
    lay.addWidget(add)
    assert actions.add_button(page) is add
    add.setEnabled(False)
    assert actions.add_button(page) is None
    add.setEnabled(True)
    add.setVisible(False)  # hidden from this role
    assert actions.add_button(page) is None


def test_back_forward_and_stepping_through_screens(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_role", UserRole.OWNER)
    monkeypatch.setattr(MainWindow, "_refresh_current", lambda self: None)
    w = MainWindow()
    a = w.actions_
    start = w.content_stack.currentIndex()
    first, second = list(w._nav_mapping)[1:3]
    w._switch_page(first)
    w._switch_page(second)
    a.back()
    assert w.content_stack.currentIndex() == first
    a.back()
    assert w.content_stack.currentIndex() == start
    a.forward()
    assert w.content_stack.currentIndex() == first
    press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(1, 1), QPointF(1, 1), Qt.MouseButton.BackButton, Qt.MouseButton.BackButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(w.content_stack, press)
    assert w.content_stack.currentIndex() == start
    a.step(1)
    assert w.content_stack.currentIndex() == list(w._nav_mapping)[1]
    a.step(-1)
    assert w.content_stack.currentIndex() == start
    w.close()


def test_the_help_list_names_every_window_shortcut(qapp):
    listed = " ".join(k for k, _ in actions.SHORTCUTS)
    for shortcut in ("Ctrl+N", "Alt+Left", "Ctrl+PageUp", "F1", "F5", "Ctrl+F", "Ctrl+K", "F11", "Ctrl+J", "Ctrl+,"):
        assert shortcut in listed
