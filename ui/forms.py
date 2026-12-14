"""
ui/forms.py

Forms that never lose what was typed.

Before, a form closed the moment Save was pressed and the save ran afterwards: if the server
refused it (a duplicate tag, a bad phone number, no connection) the form was already gone and
everything typed in it with it. `run_form` keeps the dialog open instead:

    made = run_form(dialog, lambda data: service.create(**data), required=[(dialog.name_edit, "Name")])

  * empty required fields are outlined in red, shaken once, and the first one is focused;
  * the save runs in the background while the dialog stays open ("Saving…", buttons locked);
  * if it fails, the dialog stays exactly as it was, a notice at the top says why in the
    server's own words, and the field the server named (if it named one) is outlined;
  * a field's outline clears as soon as it is edited.

It returns what `submit` returned once the save worked, or None when the user cancelled.
`submit` runs on a worker thread, so it must only call services, never touch a widget.
A dialog may define `problems()` returning [(widget, message)] for checks of its own, and
`field_map` ({server field: widget}) when its widgets are not named after the server's fields.

`toast(parent, text)` is the quiet way to say a save worked: a small card that glides in, waits
about two seconds and fades, instead of a dialog the user has to click away.
"""

import json

from PyQt6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QSequentialAnimationGroup, Qt, QTimer
from PyQt6.QtWidgets import (
    QBoxLayout,
    QDialog,
    QFormLayout,
    QGraphicsOpacityEffect,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QWidget,
)

from services import api_client
from ui.theme import Colors, Fonts, soft
from ui.language import source_text

_CHANGED = ("textChanged", "valueChanged", "currentIndexChanged", "dateChanged", "toggled")


# ---------------------------------------------------------------------------------- one field
def _qt_class(widget: QWidget) -> str:
    for cls in type(widget).__mro__:
        if cls.__module__.startswith("PyQt6.QtWidgets"):
            return cls.__name__
    return "QWidget"


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _shake(widget: QWidget) -> None:
    """A quick left-right nudge (about 0.2 s) that says "this one"."""
    start = widget.pos()
    group = QSequentialAnimationGroup(widget)
    for dx in (-6, 6, -4, 4, 0):
        step = QPropertyAnimation(widget, b"pos", group)
        step.setDuration(40)
        step.setEndValue(QPoint(start.x() + dx, start.y()))
        group.addAnimation(step)
    widget._shake = group  # kept alive while it runs
    group.start()


def flag(widget: QWidget, message: str = "") -> None:
    """Outline `widget` as the problem, say why in its tooltip, and shake it."""
    widget.setProperty("invalid", True)
    widget.setToolTip(message or widget.toolTip())
    _repolish(widget)
    if not widget.property("_unflag_wired"):
        widget.setProperty("_unflag_wired", True)
        for name in _CHANGED:
            signal = getattr(widget, name, None)
            if signal is not None:
                signal.connect(lambda *_a, w=widget: _safe_unflag(w))
                break
    if widget.isVisible():
        _shake(widget)


def unflag(widget: QWidget) -> None:
    if widget.property("invalid"):
        widget.setProperty("invalid", False)
        _repolish(widget)


def _safe_unflag(widget: QWidget) -> None:
    try:
        unflag(widget)
    except RuntimeError:  # the form closed first
        pass


def _is_empty(widget: QWidget) -> bool:
    if isinstance(widget, QLineEdit):
        return not widget.text().strip()
    if isinstance(widget, QPlainTextEdit):
        return not widget.toPlainText().strip()
    if hasattr(widget, "currentData") and hasattr(widget, "count"):  # a combo box with nothing chosen
        return widget.count() == 0 or widget.currentData() in (None, "")
    return False


# ---------------------------------------------------------------------------------- the notice
class _Notice(QLabel):
    """The line at the top of a form that says what went wrong; slides open and fades in."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWordWrap(True)
        self.setStyleSheet(
            f"background: {soft(Colors.RED)}; color: {Colors.RED}; border: 1px solid {Colors.RED};"
            f" border-radius: 8px; padding: 8px 12px; font-size: {Fonts.BODY_SM}px;"
        )
        self._fade = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fade)
        self.hide()

    def say(self, text: str) -> None:
        self.setText(text)
        self._fade.setOpacity(0.0)
        self.show()
        anim = QPropertyAnimation(self._fade, b"opacity", self)
        anim.setDuration(140)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim = anim
        anim.start()


def _add_notice(dialog: QDialog) -> _Notice | None:
    layout = dialog.layout()
    notice = _Notice(dialog)
    if isinstance(layout, QFormLayout):
        layout.insertRow(0, notice)
    elif isinstance(layout, QBoxLayout):
        layout.insertWidget(0, notice)
    else:
        return None
    return notice


# ---------------------------------------------------------------------------------- the server's words
def explain(errors: list) -> tuple[str, dict]:
    """(a sentence for the notice, {field name: that field's message}) from the server's replies."""
    fields: dict = {}
    text = ""
    for err in errors:
        text = api_client.APIError._plain(err.detail)
        try:
            detail = json.loads(err.detail)["detail"]
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if isinstance(detail, list):
            for item in detail:
                if isinstance(item, dict) and item.get("loc"):
                    fields[str(item["loc"][-1])] = str(item.get("msg", "invalid"))
    return text, fields


def _widget_for(dialog: QDialog, name: str) -> QWidget | None:
    mapped = getattr(dialog, "field_map", {}).get(name)
    for candidate in (mapped, getattr(dialog, name, None), getattr(dialog, name + "_edit", None)):
        if isinstance(candidate, QWidget):
            return candidate
    return None


# ---------------------------------------------------------------------------------- run_form
def run_form(dialog: QDialog, submit, required=(), failed: str = "Could not save") -> object:
    """Show `dialog`; Save checks, then runs submit(dialog.get_data()) in the background and closes
    only when it worked. Returns submit's result, or None if the dialog was cancelled."""
    from ui.workers import run_async

    # the red outline works on any field, whether or not it carries the theme's input style
    rule = ";".join(
        f' {c}[invalid="true"] {{ border: 1.5px solid {Colors.RED}; }}'
        for c in ("QLineEdit", "QComboBox", "QSpinBox", "QDoubleSpinBox", "QDateEdit", "QPlainTextEdit")
    )
    dialog.setStyleSheet(dialog.styleSheet() + rule.replace(";", "\n"))
    notice = _add_notice(dialog)
    state = {"busy": False, "result": None}
    base_done = dialog.done

    def say(text: str, bad: list) -> None:
        for widget, message in bad:
            flag(widget, message)
        if bad:
            bad[0][0].setFocus()
        if notice is not None:
            notice.say(text)
        else:
            from PyQt6.QtWidgets import QMessageBox

            QMessageBox.warning(dialog, failed, text)

    buttons = [b for b in dialog.findChildren(QPushButton) if b.text().strip()]
    save = next((b for b in buttons if source_text(b).lower().lstrip(" 💾✓+").startswith(("save", "add", "create", "ok"))), None)

    def busy(on: bool) -> None:
        state["busy"] = on
        for b in buttons:
            b.setEnabled(not on)
        if save is not None:
            if on:
                save.setProperty("_label", save.text())
                save.setText("Saving…")
            elif save.property("_label"):
                save.setText(save.property("_label"))

    def check() -> list:
        bad = [(w, f"{label} is needed") for w, label in required if _is_empty(w)]
        extra = getattr(dialog, "problems", None)
        return bad + (list(extra()) if extra else [])

    def done(code: int) -> None:
        if code != QDialog.DialogCode.Accepted:
            if not state["busy"]:  # cancelling mid-save would lose the answer
                base_done(code)
            return
        if state["busy"]:
            return
        bad = check()
        if bad:
            names = ", ".join(m for _w, m in bad)
            say(f"Please check: {names}.", bad)
            return
        if notice is not None:
            notice.hide()
        data = dialog.get_data()
        reports: list = []
        busy(True)

        def refused(prefix: str, errors: list) -> None:
            why, fields = explain(errors)
            bad = [(w, m) for n, m in fields.items() if (w := _widget_for(dialog, n)) is not None]
            say(f"{prefix}: {why}. Nothing you typed was lost; fix it and save again." if why
                else f"{prefix}. Nothing you typed was lost; check the entries and save again.", bad)

        def ok(result) -> None:
            busy(False)
            if result in (None, False):
                refused(failed, reports)
                return
            state["result"], state["saved"] = result, True
            base_done(QDialog.DialogCode.Accepted)

        def bad_call(exc) -> None:
            busy(False)
            if isinstance(exc, api_client.SessionExpiredError):
                return  # the expiry hook has already told the user and gone to sign-in
            if isinstance(exc, api_client.ForbiddenError):
                say("You do not have permission to do this. Your entries are kept.", [])
            elif isinstance(exc, api_client.APIError):
                refused(failed, reports or [exc])
            else:
                say("Could not reach the server. Your entries are kept; save again when it is back.", [])

        run_async(lambda: submit(data), ok, bad_call, on_reports=reports.extend)

    dialog.done = done
    if dialog.exec() == QDialog.DialogCode.Accepted:
        if not state.get("saved"):  # closed by some other route than Save: check, then save it the plain way
            bad = check()
            if bad:
                say("Please check: " + ", ".join(m for _w, m in bad) + ".", bad)
                return None
            state["result"] = submit(dialog.get_data())
        return state["result"]
    return None


# ---------------------------------------------------------------------------------- toast
def toast(parent: QWidget | None, text: str, ms: int = 2200) -> None:
    """A small card at the bottom of the window: glides up, waits, fades. Never needs a click."""
    if parent is None:
        return
    window = parent.window()
    label = QLabel(text, window)
    label.setStyleSheet(
        f"background: {Colors.SIDEBAR_BG}; color: {Colors.SIDEBAR_TEXT}; border: 1px solid {Colors.CARD_BORDER};"
        f" border-radius: 10px; padding: 10px 18px; font-size: {Fonts.BODY}px; font-weight: 600;"
    )
    label.adjustSize()
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    x = (window.width() - label.width()) // 2
    end = QPoint(x, window.height() - label.height() - 36)
    label.move(end + QPoint(0, 14))
    fade = QGraphicsOpacityEffect(label)
    label.setGraphicsEffect(fade)
    label.show()
    label.raise_()
    glide = QPropertyAnimation(label, b"pos", label)
    glide.setDuration(160)
    glide.setEndValue(end)
    glide.setEasingCurve(QEasingCurve.Type.OutCubic)
    appear = QPropertyAnimation(fade, b"opacity", label)
    appear.setDuration(160)
    appear.setStartValue(0.0)
    appear.setEndValue(1.0)
    glide.start()
    appear.start()

    def leave() -> None:
        try:
            out = QPropertyAnimation(fade, b"opacity", label)
            out.setDuration(220)
            out.setStartValue(1.0)
            out.setEndValue(0.0)
            out.finished.connect(label.deleteLater)
            label._out = out
            out.start()
        except RuntimeError:  # the window closed while the toast was showing: nothing left to fade
            pass

    QTimer.singleShot(ms, leave)
