"""Add timber to the bill: pick a lot, say how many pieces and how it is sold (cubic foot,
running foot, piece or kg), the rate, and any charge (cutting, planing, carriage)."""

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSpinBox,
)

from services import timber_bill as tb
from services.money import inr
from ui.icons import IconButton
from ui.offcut_fields import OffcutFields
from ui.theme import Colors, Theme


def _spin(maximum: float, decimals: int, suffix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(0, maximum)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setStyleSheet(Theme.input_style())
    return s


class TimberLineDialog(QDialog):
    def __init__(self, parent, lots: list):
        super().__init__(parent)
        self.setWindowTitle("Add timber")
        self.setMinimumWidth(480)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self._qty_touched = False
        self._filling = False
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)

        self.lot = QComboBox()
        self.lot.setStyleSheet(Theme.input_style())
        for lot in lots:
            self.lot.addItem(f"{lot['label']}  ({lot['pieces']} pc, {tb.d(lot['cft']):.2f} cft left)", lot)
        self.pieces = QSpinBox()
        self.pieces.setRange(1, 100000)
        self.pieces.setStyleSheet(Theme.input_style())
        self.unit = QComboBox()
        self.unit.setStyleSheet(Theme.input_style())
        for label, value in tb.UNITS:
            self.unit.addItem(label, value)
        self.offcut = OffcutFields("Cut to size: keep the offcut in stock")
        self.qty = _spin(1_000_000, 3)
        self.qty.setToolTip("What is billed. Worked out from the pieces; change it for a cut piece, or type the weight for kg")
        self.rate = _spin(10_000_000, 2)
        self.rate.setPrefix("₹ ")
        self.charge = _spin(10_000_000, 2)
        self.charge.setPrefix("₹ ")
        self.charge_note = QLineEdit()
        self.charge_note.setPlaceholderText("e.g. cutting, planing, carriage")
        self.charge_note.setMaxLength(80)
        self.charge_note.setStyleSheet(Theme.input_style())
        self.gst = QComboBox()
        self.gst.setEditable(True)
        self.gst.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for rate, what in tb.GST_CHOICES:
            self.gst.addItem(f"{rate} % - {what}")
        self.gst.setStyleSheet(Theme.input_style())
        self.gst.setToolTip("Pick a rate or type one. Check the rate for each product with your accountant")
        self.total = QLabel()
        self.total.setStyleSheet("font-weight: 600;")
        sz_row = QHBoxLayout()
        self._sz_w = _spin(120, 2, ' "')
        self._sz_t = _spin(120, 2, ' "')
        self._sz_l = _spin(100, 2, " ft")
        self._sz_n = QSpinBox()
        self._sz_n.setRange(1, 9999)
        self._sz_n.setValue(1)
        self._sz_n.setSuffix(" nos")
        fill_btn = IconButton("Fill qty")
        fill_btn.setStyleSheet(Theme.btn_secondary())
        fill_btn.clicked.connect(self._fill_size_cft)
        for w_item in (self._sz_w, self._sz_t, self._sz_l, self._sz_n, fill_btn):
            sz_row.addWidget(w_item)

        for label, w in [
            ("Lot *", self.lot),
            ("Pieces *", self.pieces),
            ("Sold by *", self.unit),
            ("Cutting", self.offcut),
            ("Size → CFT", sz_row),
            ("Billed quantity *", self.qty),
            ("Rate per unit *", self.rate),
            ("Extra charge", self.charge),
            ("Charge for", self.charge_note),
            ("GST", self.gst),
            ("Line total", self.total),
        ]:
            form.addRow(label, w)
        row = QHBoxLayout()
        row.addStretch()
        cancel, ok = IconButton("Cancel"), IconButton("Add to bill")
        cancel.setStyleSheet(Theme.btn_secondary())
        ok.setStyleSheet(Theme.btn_primary())
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        form.addRow(row)

        self.lot.currentIndexChanged.connect(self._lot_changed)
        self.pieces.valueChanged.connect(self._refill)
        self.unit.currentIndexChanged.connect(self._unit_changed)
        self.offcut.changed.connect(self._refill)
        self.qty.valueChanged.connect(self._qty_edited)
        for w in (self.rate, self.charge):
            w.valueChanged.connect(self._show_total)
        self.gst.currentTextChanged.connect(self._show_total)
        self._lot_changed()

    def _current(self) -> dict:
        return self.lot.currentData() or {}

    def _lot_changed(self, _i=0):
        self.offcut.set_form(self._current().get("form"))
        self.offcut.on.setChecked(False)
        self.pieces.setMaximum(max(1, int(self._current().get("pieces", 1))))
        self._qty_touched = False
        self._fill_rate()
        self._refill()

    def _unit_changed(self, _i=0):
        self._qty_touched = False
        self._fill_rate()
        self._refill()

    def _fill_rate(self):
        """The price list's rate for this lot and unit, or empty: never the last lot's rate.
        Only a new lot or unit refills it, so a rate the cashier typed stays."""
        self.rate.setValue(float((self._current().get("prices") or {}).get(self.unit.currentData()) or 0))

    def _qty_edited(self, _v=0):
        if not self._filling:
            self._qty_touched = True
        self._show_total()

    def _fill_size_cft(self):
        cft = round((self._sz_w.value() * self._sz_t.value() * self._sz_l.value() / 144.0) * self._sz_n.value(), 3)
        if cft <= 0:
            return
        idx = self.unit.findData("cft")
        if idx >= 0:
            self.unit.setCurrentIndex(idx)
        self.qty.setValue(cft)

    def _refill(self, _v=0):
        """The billed quantity follows the pieces and the unit until the cashier types one."""
        if not self._qty_touched:
            self._filling = True
            derived = tb.billed_after_offcut(
                self.unit.currentData(), self.pieces.value(), self._current(), self.offcut.value()
            )
            self.qty.setValue(float(derived) if derived is not None else 0)
            self._filling = False
        self._show_total()

    def _gst(self) -> float | None:
        return tb.gst_value(self.gst.currentText())

    def _show_total(self, _v=0):
        if self._gst() is None:
            self.total.setText("Enter a GST rate")
            return
        base, tax = tb.amounts(self.rate.value(), self.qty.value(), self.charge.value(), self._gst())
        self.total.setText(f"{inr(base + tax)}  ({inr(base)} + GST {inr(tax)})")

    def _problem(self) -> str:
        if not self._current():
            return "Pick a lot."
        if self.offcut.problem():
            return self.offcut.problem()
        if self.qty.value() <= 0:
            return "Enter the billed quantity (weigh it for kg)."
        if self.rate.value() <= 0:
            return "Enter the rate."
        if self._gst() is None:
            return "Pick a GST rate or type one between 0 and 100."
        return ""

    def _accept(self):
        problem = self._problem()
        if problem:
            QMessageBox.warning(self, "Add timber", problem)
            return
        self.accept()

    def line(self) -> dict:
        """What the bill needs: the cart's display fields and the server's line."""
        lot, unit = self._current(), self.unit.currentData()
        server = tb.request_line(
            lot["id"],
            self.pieces.value(),
            unit,
            self.rate.value(),
            self.qty.value(),
            self.charge.value(),
            self.charge_note.text().strip(),
            self._gst(),
            self.offcut.value(),
        )
        base, _ = tb.amounts(self.rate.value(), self.qty.value(), self.charge.value(), self._gst())
        words = f"{lot['label']}: {self.pieces.value()} pc, {self.qty.value():g} {tb.SHORT[unit]}"
        if self.offcut.value():
            words += " (cut to size)"
        if self.charge.value():
            words += f" + {self.charge_note.text().strip() or 'charges'}"
        return {
            "server": server,
            "name": words,
            "rate": self.rate.value(),
            "unit": unit,
            "base": float(base),
            "pieces": self.pieces.value(),
            "qty": self.qty.value(),
            "gst": self._gst(),
        }
