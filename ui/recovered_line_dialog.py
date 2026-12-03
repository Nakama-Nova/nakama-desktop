"""Add something recovered from a demolished building to the bill: which one, how much of it,
the price agreed for that much, GST (none unless the accountant says so) and, for scrap sold
over a weighbridge, the weight and slip."""

from decimal import Decimal

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
)

from services import demolition_service as ds
from services import timber_bill as tb
from services.money import inr
from ui.icons import IconButton
from ui.theme import Colors, Theme

GST = [("0", "no GST"), ("5", "wood waste"), ("18", "scrap and old wood")]


class RecoveredLineDialog(QDialog):
    def __init__(self, parent, items: list):
        super().__init__(parent)
        self.setWindowTitle("Add recovered item")
        self.setMinimumWidth(480)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)

        self.item = QComboBox()
        for x in items:
            self.item.addItem(f"{x['label']}  ({ds.number(x['quantity'])} {x['unit']})", x)
        self.qty = self._spin(3)
        self.price = self._spin(2)
        self.price.setPrefix("₹ ")
        self.price.setToolTip("The price for the whole quantity on this line, before GST")
        self.worth = QLabel()
        self.worth.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        self.gst = QComboBox()
        self.gst.setEditable(True)
        self.gst.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for rate, what in GST:
            self.gst.addItem(f"{rate} % - {what}")
        self.basis = QComboBox()
        for label, value in ds.BASES:
            self.basis.addItem(label, value)
        self.weight = self._spin(3)
        self.weight.setSuffix(" kg")
        self.slip = QLineEdit()
        self.slip.setMaxLength(40)
        self.slip.setPlaceholderText("weighbridge slip number")
        for w in (self.item, self.gst, self.basis, self.slip):
            w.setStyleSheet(Theme.input_style())
        self.total = QLabel()
        self.total.setStyleSheet("font-weight: 600;")
        for label, w in [
            ("What *", self.item),
            ("How much *", self.qty),
            ("Price for it *", self.price),
            ("", self.worth),
            ("GST", self.gst),
            ("How sold", self.basis),
            ("Weight", self.weight),
            ("Slip no.", self.slip),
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

        self.item.currentIndexChanged.connect(self._item_changed)
        self.basis.currentIndexChanged.connect(self._basis_changed)
        for w in (self.qty, self.price):
            w.valueChanged.connect(self._show_total)
        self.gst.currentTextChanged.connect(self._show_total)
        self._item_changed()
        self._basis_changed()

    @staticmethod
    def _spin(decimals: int) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(0, 100_000_000)
        s.setDecimals(decimals)
        s.setStyleSheet(Theme.input_style())
        return s

    def _current(self) -> dict:
        return self.item.currentData() or {}

    def _item_changed(self, _i=0):
        x = self._current()
        have = float(x.get("quantity") or 0)
        self.qty.setMaximum(have)
        self.qty.setValue(have)
        self.qty.setSuffix(f" {x.get('unit', '')}")
        self.price.setValue(0)
        self.worth.setText(f"All of it was valued at about {inr(x.get('estimated_value') or 0)}")
        self._show_total()

    def _basis_changed(self, _i=0):
        by_weight = self.basis.currentData() == "weight"
        for w in (self.weight, self.slip):
            w.setEnabled(by_weight)
        self._show_total()

    def _gst(self) -> float | None:
        return tb.gst_value(self.gst.currentText())

    def _show_total(self, _v=0):
        if self._gst() is None:
            self.total.setText("Enter a GST rate")
            return
        base, tax = tb.amounts(self.price.value(), 1, 0, self._gst())
        self.total.setText(f"{inr(base + tax)}  ({inr(base)} + GST {inr(tax)})")

    def _problem(self) -> str:
        if not self._current():
            return "Pick what is being sold."
        if self.qty.value() <= 0:
            return "Enter how much is sold."
        if self.price.value() <= 0:
            return "Enter the price agreed."
        if self._gst() is None:
            return "Pick a GST rate or type one between 0 and 100."
        if self.basis.currentData() == "weight" and self.weight.value() <= 0:
            return "Sold by weight: enter the kg from the weighbridge slip."
        return ""

    def _accept(self):
        problem = self._problem()
        if problem:
            QMessageBox.warning(self, self.windowTitle(), problem)
            return
        self.accept()

    def line(self) -> dict:
        """What the bill needs: the cart's display fields and the server's line."""
        x = self._current()
        qty = Decimal(str(self.qty.value())).quantize(Decimal("0.001"))
        price = tb.q2(self.price.value())
        server = {
            "demo_item_id": x["id"],
            "quantity": 1,
            "demo_qty": str(qty),
            "rate": str(price),
            "demo_gst": str(tb.q2(self._gst())),
        }
        text = f"{x['label']}: {ds.number(qty)} {x['unit']}"
        if self.basis.currentData():
            server["sale_basis"] = self.basis.currentData()
        if self.basis.currentData() == "weight":
            server["weight_kg"] = str(Decimal(str(self.weight.value())).quantize(Decimal("0.001")))
            text += f", {ds.number(server['weight_kg'])} kg"
            if self.slip.text().strip():
                server["weigh_slip"] = self.slip.text().strip()
                text += f" (slip {server['weigh_slip']})"
        return {
            "server": server,
            "name": text,
            "base": float(price),
            "price": float(price),
            "gst": self._gst(),
            "tag": f"{ds.number(qty)} {x['unit']}",
        }
