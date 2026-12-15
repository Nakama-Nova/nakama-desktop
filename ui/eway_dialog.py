"""E-way bill for a timber bill: whether it needs one, what to enter on the government site, and
the vehicle, distance and number kept with the bill."""

import json

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
)

from services.money import inr
from services.session import Session
from ui.forms import toast
from ui.icons import IconButton
from ui.theme import Colors, Theme
from ui.till_screen import reason
from ui.workers import run_async

SITE = "https://ewaybillgst.gov.in"
STATES = [("Karnataka", "29"), ("Kerala", "32"), ("Tamil Nadu", "33"), ("Andhra Pradesh", "37"),
          ("Telangana", "36"), ("Maharashtra", "27"), ("Odisha", "21"), ("Goa", "30"), ("Puducherry", "34")]


def may_need_eway(sale: dict) -> bool:
    """Timber worth more than the lowest limit. The server says for certain (some states allow more)."""
    return float(sale.get("total_amount") or 0) > 50000 and any(i.get("timber_unit") for i in sale.get("items") or [])


def has_timber(sale: dict) -> bool:
    return any(i.get("timber_unit") for i in sale.get("items") or [])


def _day(value) -> str:
    year, month, day = str(value or "--")[:10].split("-")
    return f"{day}/{month}/{year}"


def figures_text(s: dict) -> str:
    """What the government form asks for, in its order."""
    head = (f"This bill needs an e-way bill (over {inr(s['limit'])})." if s["needed"]
            else f"No e-way bill needed: it is not over {inr(s['limit'])}.")
    lines = [
        head, "",
        f"Document: tax invoice {s['invoice_number']}, dated {_day(s['invoice_date'])}",
        f"From GSTIN: {s.get('from_gstin') or '(not set)'}",
        f"To GSTIN: {s.get('to_gstin') or 'URP (buyer not registered)'}",
        f"To: {s.get('to_name') or '-'}, {s.get('to_address') or '-'}  PIN {s.get('to_pincode') or '-'}",
        "",
    ]
    for x in s["lines"]:
        lines.append(f"{x['name']}\n    HSN {x['hsn'] or '-'}, {float(x['quantity']):g} {x['unit']}, "
                     f"taxable {inr(x['taxable'])}, GST {float(x['gst_percent']):g}%")
    lines += ["", f"Taxable {inr(s['taxable'])}   CGST {inr(s['cgst'])}   SGST {inr(s['sgst'])}"
              + (f"   IGST {inr(s['igst'])}" if float(s.get("igst") or 0) else ""),
              f"Invoice value {inr(s['value'])}"]
    return "\n".join(lines)


class EwayDialog(QDialog):
    def __init__(self, parent, sale: dict, service):
        super().__init__(parent)
        self._svc, self._id = service, str(sale["id"])
        self._number = sale.get("invoice_number") or "bill"
        self.setWindowTitle(f"E-way bill: {sale.get('invoice_number', '')}")
        self.setMinimumSize(620, 660)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        self.warnings = QLabel()
        self.warnings.setWordWrap(True)
        self.warnings.setStyleSheet(Theme.alert("warning"))
        self.warnings.hide()
        root.addWidget(self.warnings)
        self.figures = QPlainTextEdit()
        self.figures.setReadOnly(True)
        self.figures.setStyleSheet(Theme.input_style())
        root.addWidget(self.figures, 1)

        form = QFormLayout()
        self.state = QComboBox()
        for label, code in STATES:
            self.state.addItem(label, code)
        self.vehicle = QLineEdit()
        self.vehicle.setPlaceholderText("e.g. KA 01 AB 1234")
        self.distance = QSpinBox()
        self.distance.setRange(0, 4000)
        self.distance.setSuffix(" km")
        self.number = QLineEdit()
        self.number.setPlaceholderText("The 12-digit number the site gives you")
        for label, w in (("Going to", self.state), ("Vehicle", self.vehicle), ("Distance", self.distance), ("E-way bill no.", self.number)):
            w.setStyleSheet(Theme.input_style())
            form.addRow(QLabel(label, styleSheet=Theme.label()), w)
        root.addLayout(form)

        row = QHBoxLayout()
        site = IconButton("Open the government site")
        close = IconButton("Close")
        self.save_btn = IconButton("Save")
        self.file_btn = IconButton("Save upload file")
        for b in (site, close, self.file_btn):
            b.setStyleSheet(Theme.btn_secondary())
        self.save_btn.setStyleSheet(Theme.btn_primary())
        site.clicked.connect(lambda _=False: QDesktopServices.openUrl(QUrl(SITE)))
        close.clicked.connect(self.accept)
        self.save_btn.clicked.connect(self._save)
        self.file_btn.clicked.connect(self._save_file)
        row.addWidget(site)
        row.addWidget(self.file_btn)
        row.addStretch()
        row.addWidget(close)
        row.addWidget(self.save_btn)
        root.addLayout(row)
        self.save_btn.setVisible(Session.can("sales:sale:create"))
        self.save_btn.setEnabled(False)
        self.file_btn.setEnabled(False)
        run_async(lambda: self._svc.eway(self._id), self._show, self._failed)

    def _failed(self, exc):
        QMessageBox.warning(self, "E-way bill", reason(exc))

    def _show(self, s: dict):
        self.figures.setPlainText(figures_text(s))
        self.warnings.setText("\n".join(s.get("warnings") or []))
        self.warnings.setVisible(bool(s.get("warnings")))
        code = s.get("to_state")
        if code and self.state.findData(code) < 0:
            self.state.addItem(f"State {code}", code)
        self.state.setCurrentIndex(max(0, self.state.findData(code)))
        self.vehicle.setText(s.get("vehicle_no") or "")
        self.distance.setValue(int(s.get("distance_km") or 0))
        self.number.setText(s.get("eway_bill_no") or "")
        self.save_btn.setEnabled(True)
        self.file_btn.setEnabled(True)

    def _typed(self) -> dict:
        return {
            "vehicle_no": self.vehicle.text().strip() or None,
            "distance_km": self.distance.value() or None,
            "eway_bill_no": self.number.text().strip() or None,
            "to_state": self.state.currentData(),
        }

    def _save(self, _checked=False):
        data = self._typed()

        def done(s):
            self._show(s)
            toast(self, "Saved with the bill")

        run_async(lambda: self._svc.save_eway(self._id, data), done, self._failed)

    def _save_file(self, _checked=False):
        data, keep = self._typed(), Session.can("sales:sale:create")

        def fetch():
            if keep:  # the file is made from what the server holds
                self._svc.save_eway(self._id, data)
            return self._svc.eway_file(self._id)

        run_async(fetch, self._write, self._failed)

    def _write(self, content: dict):
        name = "eway-" + self._number.replace("/", "-") + ".json"
        path, _ = QFileDialog.getSaveFileName(self, "Save the upload file", name, "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as out:
                json.dump(content, out, indent=1)
        except OSError as e:
            QMessageBox.warning(self, "E-way bill", f"Could not save the file: {e.strerror}")
            return
        toast(self, "File saved. Upload it on the site under Bulk Generation.")

