"""A plain form built from a list of fields, for the many small "add one of these" windows."""

from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QWidget,
)

from ui.icons import IconButton
from ui.theme import Colors, Theme


class _OptionalDate(QWidget):
    def __init__(self, value: str | None):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.on = QCheckBox("Set a date")  # words, so it can be found whatever the theme
        self.date = QDateEdit(QDate.fromString(value, "yyyy-MM-dd") if value else QDate.currentDate())
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("dd MMM yyyy")
        self.date.setStyleSheet(Theme.input_style())
        self.on.setChecked(bool(value))
        self.date.setVisible(bool(value))  # a locked date box looked like a broken one
        self.on.toggled.connect(self.date.setVisible)
        row.addWidget(self.on)
        row.addWidget(self.date, 1)
        row.addStretch()


class FieldDialog(QDialog):
    """fields: (key, label, kind[, choices]). kind: "text", "money", "number" (3 decimals),
    "date", "date?" (may be left out) or "choice" with [(label, value)]. A label ending in
    " *" is required. data() is what the server takes: empty text and zero optional numbers
    become None."""

    def __init__(self, parent, title: str, fields: list, values: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self._fields, self.widgets = fields, {}
        values = values or {}
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)
        for key, label, kind, *rest in fields:
            value = values.get(key)
            if kind == "choice":
                w = QComboBox()
                for text, v in rest[0]:
                    w.addItem(text, v)
                if key in values:
                    w.setCurrentIndex(max(0, w.findData(value)))
            elif kind in ("money", "number"):
                w = QDoubleSpinBox()
                w.setRange(0, 999_999_999)
                w.setDecimals(2 if kind == "money" else 3)
                if kind == "money":
                    w.setPrefix("₹ ")
                w.setValue(float(value or 0))
            elif kind == "date":
                w = QDateEdit(QDate.fromString(value, "yyyy-MM-dd") if value else QDate.currentDate())
                w.setCalendarPopup(True)
            elif kind == "date?":
                w = _OptionalDate(value)
            elif kind == "long":
                w = QPlainTextEdit("" if value is None else str(value))
                w.setFixedHeight(84)
                w.setTabChangesFocus(True)
            else:
                w = QLineEdit("" if value is None else str(value))
            if not isinstance(w, _OptionalDate):
                w.setStyleSheet(Theme.input_style())
            self.widgets[key] = w
            form.addRow(label, w)
        row = QHBoxLayout()
        row.addStretch()
        cancel, ok = IconButton("Cancel"), IconButton("Save")
        cancel.setStyleSheet(Theme.btn_secondary())
        ok.setStyleSheet(Theme.btn_primary())
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        form.addRow(row)

    def data(self) -> dict:
        out = {}
        for key, label, kind, *_rest in self._fields:
            w = self.widgets[key]
            if kind == "choice":
                out[key] = w.currentData()
            elif kind in ("money", "number"):
                value = w.value()
                places = 2 if kind == "money" else 3
                out[key] = f"{value:.{places}f}" if value or label.endswith(" *") else None
            elif kind == "date":
                out[key] = w.date().toString("yyyy-MM-dd")
            elif kind == "date?":
                out[key] = w.date.date().toString("yyyy-MM-dd") if w.on.isChecked() else None
            elif kind == "long":
                out[key] = w.toPlainText().strip()[:2000] or None
            else:
                out[key] = w.text().strip() or None
        return out

    def problem(self) -> str:
        data = self.data()
        for key, label, kind, *_rest in self._fields:
            if not label.endswith(" *"):
                continue
            empty = float(data[key] or 0) <= 0 if kind in ("money", "number") else not data[key]
            if empty:
                return f"Fill in: {label[:-2]}."
        return ""

    def _accept(self):
        if self.problem():
            QMessageBox.warning(self, self.windowTitle(), self.problem())
            return
        self.accept()
