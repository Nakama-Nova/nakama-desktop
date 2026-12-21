"""
ui/estimates_screen.py

Estimates: work out a price for an enquiry from its costs, hand the customer a quotation,
and turn a yes into an order (furniture, carving) or a demolition job.
"""

import webbrowser

from PyQt6.QtCore import QDate, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import app_settings
from services import dues
from services import estimate_service as es
from services.letters_service import LettersService
from services.money import inr
from services.session import Session
from ui.forms import toast
from ui.loans_screen import _button, _choice, _date, _Form, _iso, _line, _money, _number, _row_button, _table
from ui.theme import Fonts, Theme
from ui.till_screen import reason
from ui.workers import load_async, run_async


# the usual inputs are taller than a table row: less padding inside the lines table
CELL = "QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { padding: 2px 6px; min-height: 28px; }"


def _pair(first: QWidget, label: str, second: QWidget) -> QHBoxLayout:
    """Two short fields on one row."""
    row = QHBoxLayout()
    row.addWidget(first, 1)
    row.addWidget(QLabel(label))
    row.addWidget(second, 1)
    return row


class EstimateDialog(_Form):
    TITLE = "Estimate"
    COLUMNS = ["What kind of cost", "Description", "Quantity", "Unit", "Rate", ""]

    def __init__(self, parent, estimate: dict | None = None, prices: list = ()):
        super().__init__(parent)
        self.setMinimumWidth(880)
        self.resize(880, 720)  # may shrink: a 768 px laptop screen has less
        e = estimate or {}
        self._estimate = e
        self.kind = _choice(es.KINDS, e.get("kind"))
        self.title = _line("What is being priced, e.g. Teak dining table")
        self.party = _line("Customer's name")
        self.phone = _line("Phone number")
        self.address = _line("Address (optional)")
        self.title.setText(e.get("title") or "")
        self.party.setText(e.get("party_name") or "")
        self.phone.setText(e.get("party_phone") or "")
        self.address.setText(e.get("party_address") or "")
        self.form.addRow("Kind", self.kind)
        self.form.addRow("For *", self.title)
        self.form.addRow("Customer *", _pair(self.party, "Phone", self.phone))
        self.form.addRow("Address", self.address)
        self.lines = _table(self.COLUMNS)
        self.lines.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 170), (2, 130), (3, 90), (4, 160), (5, 60)):
            self.lines.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.lines.setColumnWidth(column, width)
        self.lines.verticalHeader().setDefaultSectionSize(52)
        self.lines.setMinimumHeight(140)
        self.form.addRow(self.lines)
        add = _button("➕  Add line")
        add.clicked.connect(lambda _=False: self.add_line())
        reclaimed = _button("⚖️  Add reclaimed (kg)")
        reclaimed.clicked.connect(lambda _=False: self._add_reclaimed())
        self.prices = list(prices)
        self.price_pick = _choice(
            [("➕  Add timber from the price list…", None)] + [(es.price_words(p), n) for n, p in enumerate(self.prices)]
        )
        self.price_pick.setVisible(bool(self.prices))
        self.price_pick.activated.connect(self._from_price_list)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(reclaimed)
        row.addWidget(self.price_pick, 1)
        self.form.addRow(row)

        # Quick timber size calculator: W(in) x T(in) x L(ft) x Nos -> cft
        self._sz_w = _number(2, 120)
        self._sz_w.setSuffix('"')
        self._sz_w.setValue(2)
        self._sz_t = _number(2, 120)
        self._sz_t.setSuffix('"')
        self._sz_t.setValue(3)
        self._sz_l = _number(2, 120)
        self._sz_l.setSuffix(" ft")
        self._sz_l.setValue(6)
        self._sz_n = QSpinBox()
        self._sz_n.setRange(1, 10000)
        self._sz_n.setSuffix(" nos")
        self._sz_n.setValue(1)
        self._sz_n.setStyleSheet(Theme.input_style())
        add_sz = _button("📐  Add size (cft)")
        add_sz.clicked.connect(self._add_timber_size)
        sz_row = QHBoxLayout()
        for w in (self._sz_w, QLabel("×"), self._sz_t, QLabel("×"), self._sz_l, QLabel("×"), self._sz_n, add_sz):
            sz_row.addWidget(w)
        sz_row.addStretch()
        self.form.addRow("Timber size", sz_row)

        self.profit = _number(2, 1000)
        self.profit.setSuffix(" %")
        self.profit.setValue(float(e.get("profit_percent") or 0))
        self.gst = _number(2, 28)
        self.gst.setSuffix(" %")
        self.gst.setValue(float(e.get("gst_percent") or 0))
        self.quoted = _money()
        self.quoted.setSpecialValueText("Work it out for me")
        self.quoted.setValue(float(e.get("quoted_amount") or 0))
        self.days = QSpinBox()
        self.days.setRange(1, 365)
        self.days.setSuffix(" days")
        self.days.setStyleSheet(Theme.input_style())
        self.days.setValue(e.get("valid_days") or app_settings.get("quotation_valid_days"))
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText(
            "Detailed description, sizes (e.g. 2\" × 3\" × 6 ft × 8 nos), wood species, or reclaimed weight notes (shown on quotation)"
        )
        self.notes.setPlainText(e.get("notes") or "")
        self.notes.setMinimumHeight(90)
        self.notes.setStyleSheet(Theme.input_style())
        self.form.addRow("Profit", _pair(self.profit, "GST", self.gst))
        self.form.addRow("My own price, before GST", _pair(self.quoted, "Quotation valid for", self.days))
        self.form.addRow("Sizes & description", self.notes)
        self._buttons()
        for line in e.get("lines") or [{}]:
            self.add_line(line)
        self.kind.currentIndexChanged.connect(self._kind_changed)

    def _add_timber_size(self):
        w, t, l, n = self._sz_w.value(), self._sz_t.value(), self._sz_l.value(), self._sz_n.value()
        cft = round((w * t * l / 144.0) * n, 3)
        if cft <= 0:
            return
        for row in reversed(range(self.lines.rowCount())):
            if not self.lines.cellWidget(row, 1).text().strip() and not self.lines.cellWidget(row, 4).value():
                self.lines.removeRow(row)
        self.add_line({
            "section": "wood",
            "description": f"Timber {w:g}\" × {t:g}\" × {l:g} ft × {n} nos",
            "quantity": cft,
            "unit": "cft",
            "rate": 0,
        })

    def _add_reclaimed(self):
        for row in reversed(range(self.lines.rowCount())):
            if not self.lines.cellWidget(row, 1).text().strip() and not self.lines.cellWidget(row, 4).value():
                self.lines.removeRow(row)
        self.add_line({
            "section": "wood",
            "description": "Reclaimed old wood (by weight)",
            "quantity": 1,
            "unit": "kg",
            "rate": 0,
        })

    def _sections(self) -> list:
        return es.SECTIONS + ([es.RECOVERED] if self.kind.currentData() == "demolition" else [])

    def add_line(self, line: dict | None = None):
        line = line or {}
        row = self.lines.rowCount()
        self.lines.insertRow(row)
        section = _choice(self._sections(), line.get("section"))
        description = _line("Description or size (e.g. 2\"×3\"×6ft × 8 nos, or reclaimed kg)")
        description.setText(line.get("description") or "")
        quantity = _number(3, 9_999_999)
        quantity.setValue(float(line.get("quantity") or 1))
        unit = _line("pc / cft / kg")
        unit.setText(line.get("unit") or "pc")
        rate = _money()
        rate.setValue(float(line.get("rate") or 0))
        # what this screen does not show (piece, species, grade) is sent back untouched
        section.setProperty("kept", {k: line[k] for k in ("piece", "species_id", "grade_id", "form") if line.get(k)})
        remove = _row_button("✕", lambda: self._remove(remove))
        for column, widget in enumerate((section, description, quantity, unit, rate, remove)):
            if widget is not remove:
                widget.setStyleSheet(widget.styleSheet() + CELL)
            self.lines.setCellWidget(row, column, widget)

    def _from_price_list(self, _index=0):
        n = self.price_pick.currentData()
        self.price_pick.setCurrentIndex(0)
        if n is None:
            return
        # the empty line a new estimate starts with is not wanted next to a filled one
        for row in reversed(range(self.lines.rowCount())):
            if not self.lines.cellWidget(row, 1).text().strip() and not self.lines.cellWidget(row, 4).value():
                self.lines.removeRow(row)
        self.add_line(es.price_line(self.prices[n]))

    def _remove(self, button):
        for row in range(self.lines.rowCount()):
            if self.lines.cellWidget(row, 5) is button:
                self.lines.removeRow(row)
                return

    def _kind_changed(self):
        for row in range(self.lines.rowCount()):
            box = self.lines.cellWidget(row, 0)
            chosen = box.currentData()
            box.clear()
            for label, value in self._sections():
                box.addItem(label, value)
            box.setCurrentIndex(max(0, box.findData(chosen)))

    def _rows(self) -> list:
        """The lines that have something typed in them."""
        out = []
        for row in range(self.lines.rowCount()):
            section, description, quantity, unit, rate = (self.lines.cellWidget(row, c) for c in range(5))
            if not description.text().strip() and not rate.value():
                continue
            out.append({
                **section.property("kept"),
                "section": section.currentData(),
                "description": description.text().strip(),
                "quantity": f"{quantity.value():.3f}",
                "unit": unit.text().strip() or "pc",
                "rate": f"{rate.value():.2f}",
            })
        return out

    def problem(self) -> str:
        if len(self.title.text().strip()) < 3:
            return "Say what is being priced."
        if not self.party.text().strip():
            return "Say who the estimate is for."
        rows = self._rows()
        if not rows:
            return "Add at least one line."
        if any(not r["description"] or float(r["quantity"]) <= 0 for r in rows):
            return "Every line needs a description and a quantity."
        return ""

    def data(self) -> dict:
        e = self._estimate
        return {
            "kind": self.kind.currentData(),
            "title": self.title.text().strip(),
            "customer_id": e.get("customer_id"),
            "building_id": e.get("building_id"),
            "direction": e.get("direction"),
            "party_name": self.party.text().strip(),
            "party_phone": self.phone.text().strip() or None,
            "party_address": self.address.text().strip() or None,
            "lines": self._rows(),
            "profit_percent": f"{self.profit.value():.2f}",
            "gst_percent": f"{self.gst.value():.2f}",
            "quoted_amount": f"{self.quoted.value():.2f}" if self.quoted.value() > 0 else None,
            "valid_days": self.days.value(),
            "notes": self.notes.toPlainText().strip() or None,
        }


class AcceptDialog(_Form):
    """What the server needs to know once the customer says yes."""

    TITLE = "Customer said yes"

    def __init__(self, parent, estimate: dict, places: list):
        super().__init__(parent)
        self._kind = estimate["kind"]
        self._new_building = self._kind == "demolition" and not estimate.get("building_id")
        self.day = _date(QDate.currentDate().addDays(30))
        self.day.setMinimumDate(QDate.currentDate())
        self.place = _choice([(p["name"], p["id"]) for p in places])
        self.client = _choice(es.CLIENTS)
        if self._new_building:
            self.form.addRow("Managed from", self.place)
            self.form.addRow("Client", self.client)
        elif self._kind in ("furniture", "carving"):
            self.form.addRow("Deliver by", self.day)
        words = {
            "demolition": "This adds the building under Demolition as won.",
            "timber": "This marks the estimate accepted. Bill the timber under New Bill.",
        }
        note = QLabel(words.get(self._kind, "This makes a new order under Orders."))
        note.setWordWrap(True)
        self.form.addRow(note)
        self._buttons()

    def problem(self) -> str:
        return "Add a place first, under Places." if self._new_building and not self.place.currentData() else ""

    def data(self) -> dict:
        if self._new_building:
            return {"place_id": self.place.currentData(), "client_kind": self.client.currentData()}
        if self._kind in ("furniture", "carving"):
            return {"expected_delivery": _iso(self.day)}
        return {}


def total_text(e: dict) -> str:
    if e.get("direction") == "we_pay":
        return f"We pay {inr(e['total'])}"
    return inr(e["total"])


class EstimatesScreen(QWidget):
    HEADERS = ["Number", "Customer", "For", "Total", "Our profit", "Status", ""]

    def __init__(self, svc=None, letters=None):
        super().__init__()
        self._svc = svc or es.EstimateService()
        self._letters = letters or LettersService()
        self._rows: list[dict] = []
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Estimates")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        refresh = _button("🔄  Refresh")
        refresh.clicked.connect(self.refresh_async)
        head.addWidget(refresh)
        self.add_btn = _button("➕  New estimate", primary=True)
        self.add_btn.clicked.connect(lambda _=False: self._edit(None))
        head.addWidget(self.add_btn)
        root.addLayout(head)
        hint = QLabel("Work out a price from your costs, then give the customer the quotation. They see prices only.")
        hint.setWordWrap(True)
        root.addWidget(hint)
        self.table = _table(self.HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(6, 440)
        root.addWidget(self.table, 1)

    def refresh_data(self):
        self._show(self._svc.estimates())

    def refresh_async(self, _checked=False):
        load_async(self, self._svc.estimates, self._show)

    def _show(self, rows: list):
        self._rows = rows
        self.add_btn.setVisible(Session.can(es.WRITE))
        self.table.setRowCount(0)
        self.table.setRowCount(len(rows))
        for r, e in enumerate(rows):
            values = [
                e["number"], e["party_name"], e["title"], total_text(e),
                inr(e["expected_profit"]), es.STATUS_WORDS.get(e["status"], e["status"]),
            ]
            for c, text in enumerate(values):
                self.table.setItem(r, c, QTableWidgetItem(text))
            self.table.setCellWidget(r, 6, self._actions(e))

    def _actions(self, e: dict) -> QWidget:
        cell = QWidget()
        row = QHBoxLayout(cell)
        row.setContentsMargins(4, 2, 4, 2)
        if e["status"] == "open" and Session.can(es.WRITE):
            row.addWidget(_row_button("Edit", lambda: self._edit(e)))
            row.addWidget(_row_button("Quotation", lambda: self._quotation(e)))
            row.addWidget(_row_button("WhatsApp", lambda: webbrowser.open(dues.chat_link(e.get("party_phone"), dues.estimate_message(e)))))
            if e.get("kind") in ("furniture", "carving"):
                row.addWidget(_row_button("Convert to Order", lambda: self._convert_estimate(e)))
            row.addWidget(_row_button("Accept", lambda: self._accept_estimate(e)))
            row.addWidget(_row_button("Reject", lambda: self._reject(e)))
        row.addStretch()
        return cell

    def _run(self, work, then=None):
        def done(result):
            toast(self, "Saved")
            self.refresh_async()
            if then:
                then(result)

        run_async(work, done, lambda err: (QMessageBox.warning(self, "Estimates", reason(err)), self.refresh_async()))

    def _edit(self, e: dict | None):
        def ask(prices):
            dialog = EstimateDialog(self, e, prices)
            if dialog.exec():
                body = dialog.data()
                self._run(lambda: self._svc.save(body, e["id"] if e else None))

        run_async(self._svc.prices, ask, lambda err: ask([]))

    def _quotation(self, e: dict):
        def make():
            made = self._svc.quotation(e["id"])
            return self._letters.save_pdf({"id": made["letter_id"], "number": made["number"]})

        self._run(make, lambda path: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))

    def _accept_estimate(self, e: dict):
        def ask(places):
            dialog = AcceptDialog(self, e, places)
            if dialog.exec():
                body = dialog.data()
                self._run(lambda: self._svc.accept(e["id"], body))

        if e["kind"] == "demolition" and not e.get("building_id"):
            run_async(self._svc.places, ask, lambda err: QMessageBox.warning(self, "Estimates", reason(err)))
        else:
            ask([])

    def _convert_estimate(self, e: dict):
        if QMessageBox.question(self, "Estimates", f"Convert {e['number']} into a draft order now?") == QMessageBox.StandardButton.Yes:
            self._run(lambda: self._svc.convert(e["id"]))

    def _reject(self, e: dict):
        if QMessageBox.question(self, "Estimates", f"Close {e['number']} as rejected?") == QMessageBox.StandardButton.Yes:
            self._run(lambda: self._svc.reject(e["id"]))
