"""The measures of a piece of timber that stays in, or comes back to, stock after cutting.
Used on the bill (the offcut kept) and on a return (what came back)."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QDoubleSpinBox, QHBoxLayout, QSpinBox, QVBoxLayout, QWidget

from ui.theme import Theme


class OffcutFields(QWidget):
    changed = pyqtSignal()

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.on = QCheckBox(label)
        root.addWidget(self.on)
        self.sizes = QWidget()
        row = QHBoxLayout(self.sizes)
        row.setContentsMargins(0, 0, 0, 0)

        def spin(prefix, suffix, tip):
            s = QDoubleSpinBox()
            s.setRange(0, 1000)
            s.setDecimals(2)
            s.setPrefix(prefix)
            s.setSuffix(suffix)
            s.setToolTip(tip)
            s.setStyleSheet(Theme.input_style())
            s.valueChanged.connect(lambda _v: self.changed.emit())
            row.addWidget(s)
            return s

        self.length = spin("L ", " ft", "Length of the piece")
        self.width = spin("W ", " in", "Sawn timber: width (0 = same as the lot)")
        self.thick = spin("T ", " in", "Sawn timber: thickness (0 = same as the lot)")
        self.girth = spin("G ", " in", "Logs: girth (0 = same as the lot)")
        self.pieces = QSpinBox()
        self.pieces.setRange(1, 100000)
        self.pieces.setSuffix(" pc")
        self.pieces.setStyleSheet(Theme.input_style())
        self.pieces.valueChanged.connect(lambda _v: self.changed.emit())
        row.addWidget(self.pieces)
        root.addWidget(self.sizes)
        self.sizes.setVisible(False)
        self.on.toggled.connect(self.sizes.setVisible)
        self.on.toggled.connect(lambda _on: self.changed.emit())

    def set_form(self, form: str | None):
        """Show the measures that apply: sawn timber has width and thickness, a log has girth."""
        self.width.setVisible(form != "log")
        self.thick.setVisible(form != "log")
        self.girth.setVisible(form != "sawn")

    def problem(self) -> str:
        return "Enter the length of the piece." if self.on.isChecked() and self.length.value() <= 0 else ""

    def value(self) -> dict | None:
        """What the server takes, or None when not ticked. Measures left at 0 are the lot's own."""
        if not self.on.isChecked():
            return None
        out = {"length_ft": f"{self.length.value():.2f}", "pieces": self.pieces.value()}
        for key, box in (("width_in", self.width), ("thickness_in", self.thick), ("girth_in", self.girth)):
            if box.value() > 0 and not box.isHidden():
                out[key] = f"{box.value():.2f}"
        return out
