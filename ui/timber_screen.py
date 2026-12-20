"""
ui/timber_screen.py

The timber yard: every lot of logs and sawn timber with its size, cubic feet, bay, seasoning and
papers. Book a lot in (the volume shows as you type), move it, saw logs into planks, issue pieces
to a job, write off waste, set the pieces after a stock count, and read the lot's ledger. A depot manager sees only
their own yard (the server filters, and the buttons follow what each yard allows).
"""

from decimal import Decimal

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from services import timber_service as ts
from services.places_service import PlacesService
from services.session import Session
from services.timber_service import TimberService
from ui.components.interactive import action_buttons
from ui.forms import toast
from ui.icons import IconButton
from ui.item_scan import open_file
from ui.theme import Colors, Fonts, Theme
from ui.till_screen import reason
from ui.timber_prices import PriceListDialog
from ui.timber_register import RegisterDialog
from ui.workers import load_async, run_async

COLS = ["Lot", "Species", "Grade", "Size", "Pieces", "Volume", "Yard", "Seasoning", "Papers", "Status", ""]
C_LOT, C_ACTIONS = 0, 10


def _spin(maximum=10000, decimals=2, suffix="") -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(0, maximum)
    box.setDecimals(decimals)
    box.setSuffix(suffix)
    box.setStyleSheet(Theme.input_style())
    return box


def _line(placeholder="") -> QLineEdit:
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setStyleSheet(Theme.input_style())
    return e


def _combo(items=()) -> QComboBox:
    c = QComboBox()
    for label, value in items:
        c.addItem(label, value)
    c.setStyleSheet(Theme.input_style())
    return c


def _buttons(dialog, ok_text="Save") -> tuple:
    row = QHBoxLayout()
    row.addStretch()
    cancel, ok = IconButton("Cancel"), IconButton(ok_text)
    cancel.setStyleSheet(Theme.btn_secondary())
    ok.setStyleSheet(Theme.btn_primary())
    cancel.clicked.connect(dialog.reject)
    row.addWidget(cancel)
    row.addWidget(ok)
    return row, ok


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    Theme.style_table(t)
    return t


# ---------------------------------------------------------------------------- dialogs
class ReceiveDialog(QDialog):
    """Book a lot into a yard. The cubic feet are worked out live from the measurements."""

    def __init__(self, parent, species: list, grades: list, places: list):
        super().__init__(parent)
        self.setWindowTitle("Receive a lot")
        self.setMinimumWidth(460)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(10)
        self.species = _combo((s["name"], s["id"]) for s in species if s.get("is_active", True))
        self.grade = _combo([("(no grade)", None)] + [(g["name"], g["id"]) for g in grades if g.get("is_active", True)])
        self.form_kind = _combo([("Sawn pieces (planks, scantlings)", "sawn"), ("Logs", "log")])
        self.length = _spin(100, 2, " ft")
        self.width = _spin(1000, 2, " in")
        self.thick = _spin(1000, 2, " in")
        self.girth = _spin(1000, 2, " in")
        self.pieces = QSpinBox()
        self.pieces.setRange(1, 100000)
        self.pieces.setStyleSheet(Theme.input_style())
        self.volume = QLabel()
        self.volume.setStyleSheet("font-weight: 600;")
        self.yard = _combo((p["name"], p["id"]) for p in places)
        self.bay = _line("Stack or rack, e.g. Stack 3")
        self.season = _combo(ts.SEASONING)
        self.permit = _line("Transit permit or supplier invoice number")
        self.has_expiry = QCheckBox("Papers expire on")
        self.expiry = QDateEdit(QDate.currentDate().addMonths(1))
        self.expiry.setCalendarPopup(True)
        self.expiry.setEnabled(False)
        self.has_expiry.toggled.connect(self.expiry.setEnabled)
        self.cost = _spin(99_999_999, 2)
        self.cost.setPrefix("₹ ")
        self.notes = _line()
        for label, w in [
            ("Species *", self.species), ("Grade", self.grade), ("Kind", self.form_kind),
            ("Length", self.length), ("Width", self.width), ("Thickness", self.thick), ("Girth", self.girth),
            ("Pieces *", self.pieces), ("Volume", self.volume), ("Yard *", self.yard), ("Bay", self.bay),
            ("Seasoning", self.season), ("Permit no.", self.permit), ("", self.has_expiry), ("", self.expiry),
            ("What the lot cost", self.cost), ("Notes", self.notes),
        ]:
            form.addRow(QLabel(label, styleSheet=Theme.label()), w)
        self._rows = {"width": self.width, "thick": self.thick, "girth": self.girth}
        row, self.ok = _buttons(self, "Receive")
        self.ok.clicked.connect(self._check)
        form.addRow(row)
        for w in (self.length, self.width, self.thick, self.girth, self.pieces):
            w.valueChanged.connect(self._volume)
        self.form_kind.currentIndexChanged.connect(self._kind)
        self._kind()

    def _kind(self, *_):
        sawn = self.form_kind.currentData() == "sawn"
        for box, show in ((self.width, sawn), (self.thick, sawn), (self.girth, not sawn)):
            box.setEnabled(show)
        self._volume()

    @staticmethod
    def _q(box) -> Decimal:
        return Decimal(str(round(box.value(), 2))).quantize(Decimal("0.01"))

    def measures(self) -> dict:
        sawn = self.form_kind.currentData() == "sawn"
        out = {"form": self.form_kind.currentData(), "length_ft": self._q(self.length)}
        if sawn:
            out["width_in"] = self._q(self.width)
            out["thickness_in"] = self._q(self.thick)
        else:
            out["girth_in"] = self._q(self.girth)
        return out

    def cft(self) -> Decimal:
        return ts.lot_cft(self.pieces.value(), **self.measures())

    def _volume(self, *_):
        cft = self.cft()
        self.volume.setText(f"{cft:.3f} cft  ({ts.to_m3(cft):.3f} m³)" if cft > 0 else "fill in the measurements")

    def _check(self, _checked=False):
        if self.species.currentData() is None or self.yard.currentData() is None:
            QMessageBox.warning(self, "Receive", "Pick the species and the yard. Add species with “Species and grades”.")
        elif self.cft() <= 0:
            QMessageBox.warning(self, "Receive", "Fill in the measurements so the volume can be worked out.")
        else:
            self.accept()

    def get_data(self) -> dict:
        data = {
            **{k: str(v) for k, v in self.measures().items()},
            "species_id": self.species.currentData(), "pieces": self.pieces.value(),
            "place_id": self.yard.currentData(), "seasoning": self.season.currentData(),
        }
        if self.grade.currentData():
            data["grade_id"] = self.grade.currentData()
        for key, box in (("bay", self.bay), ("permit_no", self.permit), ("notes", self.notes)):
            if box.text().strip():
                data[key] = box.text().strip()
        if self.has_expiry.isChecked():
            data["permit_expiry"] = self.expiry.date().toString("yyyy-MM-dd")
        if self.cost.value() > 0:
            data["cost_total"] = str(self._q(self.cost))
        return data


class PiecesDialog(QDialog):
    """Issue, write off or count: a number of pieces and the reason."""

    def __init__(self, parent, title: str, lot: dict, count: bool = False, jobs: list | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"{title}: {lot['lot_code']}")
        self.setMinimumWidth(380)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        form.addRow(QLabel(f"{lot['pieces']} piece(s) in the book, {lot['cft']} cft"))
        self.pieces = QSpinBox()
        self.pieces.setStyleSheet(Theme.input_style())
        if count:
            self.pieces.setRange(0, 100000)
            self.pieces.setValue(int(lot["pieces"]))
            form.addRow("Pieces counted", self.pieces)
        else:
            self.pieces.setRange(1, max(1, int(lot["pieces"])))
            form.addRow("Pieces", self.pieces)
        self.job = None
        if jobs:
            self.job = _combo([("No job", None)] + [(f"{j['job_number']}  {j['what']}".strip(), j["id"]) for j in jobs])
            form.addRow("Job", self.job)
        self.note = _line("Not needed when a job is chosen" if jobs else "Which job, or why (at least 3 letters)")
        form.addRow("Note", self.note)
        row, ok = _buttons(self, title)
        ok.clicked.connect(self._check)
        form.addRow(row)

    def _check(self, _checked=False):
        note = self.note.text().strip()
        if len(note) < 3 and (note or not self.job_id()):
            QMessageBox.warning(self, "Note", "Say which job it is for, or why.")
            return
        self.accept()

    def job_id(self) -> str | None:
        return self.job.currentData() if self.job else None

    def get_data(self) -> tuple:
        return self.pieces.value(), self.note.text().strip()


class SawDialog(QDialog):
    """Saw some logs of a lot: the sizes that came out. The waste shows as you type."""

    MAX_SIZES = 20  # the server's limit

    def __init__(self, parent, lot: dict):
        super().__init__(parent)
        self._lot = lot
        self.rows: list[tuple] = []  # (pieces, length, width, thickness) for each size
        self.setWindowTitle(f"Saw logs: {lot['lot_code']}")
        self.setMinimumSize(640, 500)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(10)
        root.addWidget(QLabel(f"{ts.size_text(lot)}: {lot['pieces']} log(s), {lot['cft']} cft"))
        top = QFormLayout()
        self.pieces = QSpinBox()
        self.pieces.setRange(1, max(1, int(lot["pieces"])))
        self.pieces.setStyleSheet(Theme.input_style())
        self.pieces.valueChanged.connect(self._result)
        top.addRow("Logs to saw", self.pieces)
        root.addLayout(top)
        self.table = _table(["Pieces", "Length", "Width", "Thickness"])
        root.addWidget(self.table, 1)
        self.add_btn = IconButton("➕  Another size")
        self.add_btn.setStyleSheet(Theme.btn_secondary())
        self.add_btn.clicked.connect(self._add_size)
        root.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.result_label = QLabel()
        self.result_label.setStyleSheet("font-weight: 600;")
        root.addWidget(self.result_label)
        self.note = _line("Note (optional)")
        self.note.setMaxLength(120)
        root.addWidget(self.note)
        root.addWidget(QLabel("Each size becomes its own lot. Sawing cannot be undone.", styleSheet=Theme.label()))
        row, ok = _buttons(self, "Saw")
        ok.clicked.connect(self._check)
        root.addLayout(row)
        self._add_size()

    def _add_size(self, _checked=False):
        count = QSpinBox()
        count.setRange(0, 100000)
        count.setStyleSheet(Theme.input_style())
        boxes = (count, _spin(100, 2, " ft"), _spin(1000, 2, " in"), _spin(1000, 2, " in"))
        if self.rows:  # the next size is usually the same length
            boxes[1].setValue(self.rows[-1][1].value())
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, box in enumerate(boxes):
            self.table.setCellWidget(r, c, box)
            box.valueChanged.connect(self._result)
        self.table.setRowHeight(r, max(boxes[0].sizeHint().height(), boxes[1].sizeHint().height()) + 12)
        self.rows.append(boxes)
        self.add_btn.setEnabled(len(self.rows) < self.MAX_SIZES)
        self._result()

    def _taken(self) -> Decimal:
        if self.pieces.value() == int(self._lot["pieces"]):
            return Decimal(str(self._lot["cft"]))  # the last log takes what is left, as the server does
        return ts.lot_cft(self.pieces.value(), form="log", length_ft=self._lot["length_ft"], girth_in=self._lot["girth_in"])

    def _sizes(self) -> tuple[list, bool]:
        """The filled sizes, and whether any row is only half filled. A row with no pieces and no
        width or thickness is empty (its length may be carried over from the row above)."""
        sizes, half = [], False
        for count, length, width, thick in self.rows:
            if not (count.value() or width.value() or thick.value()):
                continue
            if not (count.value() and length.value() and width.value() and thick.value()):
                half = True
                continue
            sizes.append({"pieces": count.value(), **{
                key: f"{box.value():.2f}"
                for key, box in (("length_ft", length), ("width_in", width), ("thickness_in", thick))
            }})
        return sizes, half

    def _sawn(self) -> Decimal:
        return sum((ts.lot_cft(form="sawn", **s) for s in self._sizes()[0]), Decimal("0.000"))

    def _result(self, *_):
        taken, sawn = self._taken(), self._sawn()
        if sawn > taken:
            text = f"Sawn {sawn:.3f} cft is more than the {taken:.3f} cft in the logs"
        else:
            share = (sawn / taken * 100) if taken else Decimal(0)
            text = f"Sawn {sawn:.3f} cft of {taken:.3f} cft: waste {taken - sawn:.3f} cft ({share:.0f}% yield)"
        self.result_label.setText(text)

    def _check(self, _checked=False):
        sizes, half = self._sizes()
        if half:
            QMessageBox.warning(self, "Saw logs", "Fill in every measure of each size, or clear the row.")
        elif not sizes:
            QMessageBox.warning(self, "Saw logs", "Enter at least one size that came out.")
        elif self._sawn() > self._taken():
            QMessageBox.warning(self, "Saw logs", "That is more wood than the logs hold. Check the sizes, or saw more logs.")
        else:
            self.accept()

    def get_data(self) -> tuple:
        return self.pieces.value(), self._sizes()[0], self.note.text().strip() or None


class MoveDialog(QDialog):
    def __init__(self, parent, lot: dict, places: list):
        super().__init__(parent)
        self.setWindowTitle(f"Move {lot['lot_code']}")
        self.setMinimumWidth(360)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        self.yard = _combo((p["name"], p["id"]) for p in places)
        self.yard.setCurrentIndex(max(0, self.yard.findData(lot["place_id"])))
        self.bay = _line("Stack or rack")
        self.bay.setText(lot.get("bay") or "")
        form.addRow("Yard", self.yard)
        form.addRow("Bay", self.bay)
        row, ok = _buttons(self, "Move")
        ok.clicked.connect(self.accept)
        form.addRow(row)

    def get_data(self) -> tuple:
        return self.yard.currentData(), self.bay.text().strip() or None


class LedgerDialog(QDialog):
    """Everything that ever happened to a lot."""

    def __init__(self, parent, lot: dict, place_names: dict, on_print=None):
        super().__init__(parent)
        self.setWindowTitle(f"{lot['lot_code']}: ledger")
        self.setMinimumSize(640, 380)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.addWidget(QLabel(f"{ts.size_text(lot)}, received {lot['received_pieces']} piece(s), {lot['received_cft']} cft. "
                              f"Now {lot['pieces']} piece(s), {lot['cft']} cft."))
        self.table = _table(["When", "What", "Pieces", "cft", "Note"])
        rows = lot.get("movements") or []
        self.table.setRowCount(len(rows))
        for r, m in enumerate(rows):
            what = m["kind"].replace("_", " ").title()
            if m["kind"] == "move" and m.get("to_place_id"):
                what += f" to {place_names.get(m['to_place_id'], '')}"
            for c, text in enumerate((str(m["created_at"])[:16].replace("T", " "), what, f"{m['pieces_delta']:+d}", f"{Decimal(str(m['cft_delta'])):+.3f}", m.get("note") or "")):
                self.table.setItem(r, c, QTableWidgetItem(text))
        root.addWidget(self.table)
        close = IconButton("Close")
        close.setStyleSheet(Theme.btn_secondary())
        close.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch()
        if on_print:
            self.print_btn = IconButton("🖨  Print")
            self.print_btn.setStyleSheet(Theme.btn_secondary())
            self.print_btn.clicked.connect(lambda _=False: on_print(lot))
            buttons.addWidget(self.print_btn)
        buttons.addWidget(close)
        root.addLayout(buttons)


class MastersDialog(QDialog):
    """Species and grades: add new ones. Existing ones keep their names (lots point at them)."""

    def __init__(self, parent, svc: TimberService, species: list, grades: list):
        super().__init__(parent)
        self._svc = svc
        self.changed = False
        self.setWindowTitle("Species and grades")
        self.setMinimumSize(420, 420)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        tabs = QTabWidget()
        Theme.style_tabs(tabs)
        self.species_t, self.species_name, self.species_local = self._tab(tabs, "Species", ["Name", "Local name"], "Name", "Local name (optional)")
        self.grades_t, self.grade_name, _unused = self._tab(tabs, "Grades", ["Name"], "Grade, e.g. Premium, A, B", None)
        root.addWidget(tabs)
        close = IconButton("Close")
        close.setStyleSheet(Theme.btn_secondary())
        close.clicked.connect(self.accept)
        root.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        self._fill(species, grades)

    def _tab(self, tabs, title, headers, first, second):
        page = QWidget()
        v = QVBoxLayout(page)
        table = _table(headers)
        v.addWidget(table)
        row = QHBoxLayout()
        a = _line(first)
        row.addWidget(a, 1)
        b = None
        if second:
            b = _line(second)
            row.addWidget(b, 1)
        add = IconButton("Add")
        add.setStyleSheet(Theme.btn_primary())
        add.clicked.connect(lambda _c=False, t=title: self._add(t))
        row.addWidget(add)
        v.addLayout(row)
        tabs.addTab(page, title)
        return table, a, b

    def _fill(self, species, grades):
        self.species_t.setRowCount(len(species))
        for r, s in enumerate(species):
            self.species_t.setItem(r, 0, QTableWidgetItem(s["name"]))
            self.species_t.setItem(r, 1, QTableWidgetItem(s.get("local_name") or ""))
        self.grades_t.setRowCount(len(grades))
        for r, g in enumerate(grades):
            self.grades_t.setItem(r, 0, QTableWidgetItem(g["name"]))

    def _add(self, title: str):
        species = title == "Species"
        name = (self.species_name if species else self.grade_name).text().strip()
        if not name:
            return
        data = {"name": name, **({"local_name": self.species_local.text().strip() or None} if species else {"sort_order": self.grades_t.rowCount() + 1})}
        call = self._svc.save_species if species else self._svc.save_grade

        def done(_row):
            self.changed = True
            (self.species_name if species else self.grade_name).clear()
            run_async(lambda: (self._svc.species(), self._svc.grades()), lambda sg: self._fill(*sg), None)

        run_async(lambda: call(data), done, lambda e: QMessageBox.warning(self, "Species and grades", reason(e)))


# ---------------------------------------------------------------------------- the screen
class TimberScreen(QWidget):
    def __init__(self, svc: TimberService | None = None):
        super().__init__()
        self._svc = svc or TimberService()
        self._places: list[dict] = []
        self._species: list[dict] = []
        self._grades: list[dict] = []
        self._lots: list[dict] = []
        self._busy = False
        self._open = open_file  # tests put their own here
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Timber yard")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        self.masters_btn = IconButton("🌳  Species and grades")
        self.receive_btn = IconButton("➕  Receive a lot")
        refresh = IconButton("🔄  Refresh")
        self.print_btn = IconButton("🖨  Print stock")
        self.print_btn.clicked.connect(self._print_stock)
        self.prices_btn = IconButton("₹  Price list")
        self.prices_btn.clicked.connect(self._prices)
        self.register_btn = IconButton("📒  Register")
        self.register_btn.clicked.connect(self._register)
        for b in (refresh, self.print_btn, self.register_btn, self.prices_btn, self.masters_btn):
            b.setStyleSheet(Theme.btn_secondary())
        self.receive_btn.setStyleSheet(Theme.btn_primary())
        refresh.clicked.connect(self.refresh_async)
        self.masters_btn.clicked.connect(self._masters)
        self.receive_btn.clicked.connect(self._receive)
        self.masters_btn.setVisible(Session.can(ts.MASTER))
        self.receive_btn.setVisible(Session.can(ts.RECEIVE))
        for b in (refresh, self.print_btn, self.register_btn, self.prices_btn, self.masters_btn, self.receive_btn):
            head.addWidget(b)
        root.addLayout(head)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(self.summary)

        filt = QHBoxLayout()
        self.f_yard = _combo([("All yards", None)])
        self.f_species = _combo([("All species", None)])
        self.f_season = _combo([("Any seasoning", None)] + ts.SEASONING)
        self.f_status = _combo([("In stock", "in_stock"), ("Everything", "all"), ("Used up", "used_up"), ("Written off", "written_off")])
        self.f_code = _line("Lot code")
        for w in (self.f_yard, self.f_species, self.f_season, self.f_status):
            w.currentIndexChanged.connect(self._filter_changed)
            filt.addWidget(w)
        self.f_code.returnPressed.connect(self._filter_changed)
        filt.addWidget(self.f_code, 1)
        root.addLayout(filt)

        self.table = _table(COLS)
        self.table.setColumnWidth(C_ACTIONS, 440)
        self.table.horizontalHeader().setSectionResizeMode(C_ACTIONS, QHeaderView.ResizeMode.Fixed)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._ledger(self._lots[r]) if 0 <= r < len(self._lots) else None)
        root.addWidget(self.table, 1)

    # ------------------------------------------------------------------ data
    def _fetch(self):
        places = [p for p in PlacesService().places() if p.get("is_active", True)]
        species, grades = self._svc.species(), self._svc.grades()
        lots = self._svc.lots(
            status=self.f_status.currentData() or "in_stock", place_id=self.f_yard.currentData(),
            species_id=self.f_species.currentData(), seasoning=self.f_season.currentData(),
            q=self.f_code.text().strip() or None,
        )
        return places, species, grades, lots, self._svc.summary(), getattr(self._svc, "yield_summary", lambda: None)()

    def refresh_data(self):
        self._show(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)

    def _filter_changed(self, *_):
        self.refresh_async()

    def _fill_filter(self, box: QComboBox, first: str, items):
        keep = box.currentData()
        box.blockSignals(True)
        box.clear()
        box.addItem(first, None)
        for label, value in items:
            box.addItem(label, value)
        box.setCurrentIndex(max(0, box.findData(keep)))
        box.blockSignals(False)

    def _show(self, data):
        self._places, self._species, self._grades, self._lots, summary, ysum = data
        self._fill_filter(self.f_yard, "All yards", ((p["name"], p["id"]) for p in self._places))
        self._fill_filter(self.f_species, "All species", ((s["name"], s["id"]) for s in self._species))
        names = self._names()
        by_species: dict = {}
        for row in summary:
            by_species[row["species"]] = by_species.get(row["species"], Decimal(0)) + Decimal(str(row["cft"]))
        base_text = (
            "In the yards now: " + ",  ".join(f"{n} {c:.1f} cft ({ts.to_m3(c):.2f} m³)" for n, c in sorted(by_species.items()))
            if by_species else "Nothing in the yards yet. Receive a lot to start."
        )
        if ysum and (ysum.get("logs_received_cft") or ysum.get("sawn_from_logs_cft") or ysum.get("issued_to_jobs_cft")):
            pct = ysum.get("overall_yield_percent")
            pct_str = f"{float(pct):.1f}%" if pct is not None else "—"
            base_text += (
                f"\nYield: logs received {float(ysum.get('logs_received_cft') or 0):.1f} cft"
                f" · sawn {float(ysum.get('sawn_from_logs_cft') or 0):.1f} cft ({pct_str})"
                f" · issued to jobs {float(ysum.get('issued_to_jobs_cft') or 0):.1f} cft"
            )
        self.summary.setText(base_text)
        self.table.setRowCount(len(self._lots))
        for r, lot in enumerate(self._lots):
            expired = lot.get("permit_expired")
            papers = (lot.get("permit_no") or "") + (" (expired)" if expired else "")
            cells = [
                lot["lot_code"], names["species"].get(lot["species_id"], ""), names["grade"].get(lot.get("grade_id"), ""),
                ts.size_text(lot), str(lot["pieces"]), f"{Decimal(str(lot['cft'])):.3f} cft ({Decimal(str(lot['m3'])):.2f} m³)",
                (names["place"].get(lot["place_id"], "") + (f", {lot['bay']}" if lot.get("bay") else "")),
                ts.SEASONING_LABEL.get(lot["seasoning"], lot["seasoning"]), papers, ts.STATUS_LABEL.get(lot["status"], lot["status"]),
            ]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c == 8 and expired:
                    item.setForeground(QColor(Colors.RED))
                self.table.setItem(r, c, item)
            self.table.setCellWidget(r, C_ACTIONS, self._row_buttons(lot))
            self.table.setRowHeight(r, 48)

    def _names(self) -> dict:
        return {
            "species": {s["id"]: s["name"] for s in self._species},
            "grade": {g["id"]: g["name"] for g in self._grades},
            "place": {p["id"]: p["name"] for p in self._places},
        }

    def _row_buttons(self, lot: dict) -> QWidget:
        pid, live = lot["place_id"], lot["status"] == "in_stock"
        acts = [("Ledger", lambda l=lot: self._ledger(l), "Everything that happened to this lot")]
        if live and Session.can(ts.MOVE, pid):
            acts += [("Move", lambda l=lot: self._move(l), "Another bay or yard"), ("Dry", lambda l=lot: self._season(l), "Change the seasoning")]
        if live and lot.get("form") == "log" and Session.can(ts.ISSUE, pid):
            acts.append(("Saw", lambda l=lot: self._saw(l), "Saw these logs into planks"))
        if live and Session.can(ts.ISSUE, pid):
            acts += [("Issue", lambda l=lot: self._take(l, "issue"), "Pieces to a job"),
                     ("Waste", lambda l=lot: self._take(l, "write-off"), "Lost, rotted or cut to waste"),
                     ("Count", lambda l=lot: self._count(l), "Set the pieces after a stock count")]
        if Session.can(ts.RECEIVE, pid):  # a used-up lot still has a bill to enter
            acts.append(("Cost", lambda l=lot: self._cost(l), "What the whole lot cost"))
        return action_buttons(acts)

    # ------------------------------------------------------------------ actions
    def _run(self, work, done=None):
        if self._busy:
            return
        self._busy = True

        def ok(value):
            self._busy = False
            (done or (lambda _v: None))(value)
            self.refresh_async()

        def failed(exc):
            self._busy = False
            QMessageBox.warning(self, "Timber yard", reason(exc))

        run_async(work, ok, failed)

    def _receive(self, _checked=False):
        d = ReceiveDialog(self, self._species, self._grades, self._places)
        if d.exec() == QDialog.DialogCode.Accepted:
            data = d.get_data()
            self._run(lambda: self._svc.receive(data), lambda lot: toast(self, f"Booked in as {lot['lot_code']}"))

    def _masters(self, _checked=False):
        d = MastersDialog(self, self._svc, self._species, self._grades)
        d.exec()
        if d.changed:
            self.refresh_async()

    def _prices(self, _checked=False):
        PriceListDialog(self, self._svc, self._species, self._grades).exec()

    def _ledger(self, lot: dict):
        try:
            full = self._svc.lot(lot["id"])
        except Exception as exc:  # no connection: say so, keep the screen
            QMessageBox.warning(self, "Timber yard", reason(exc))
            return
        LedgerDialog(self, full, self._names()["place"], self._print_ledger).exec()

    def _print_stock(self, _checked=False):
        """The stock list with the filters now on screen, opened as a PDF to print."""
        self._print(
            lambda: self._svc.save_stock_pdf(
                status=self.f_status.currentData() or "in_stock", place_id=self.f_yard.currentData(),
                species_id=self.f_species.currentData(), seasoning=self.f_season.currentData(),
                q=self.f_code.text().strip() or None,
            )
        )

    def _register(self, _checked=False):
        RegisterDialog(self, self._svc, self._places, self.f_yard.currentData()).exec()

    def _print_ledger(self, lot: dict):
        self._print(lambda: self._svc.save_ledger_pdf(lot))

    def _print(self, make):
        run_async(make, lambda path: self._open(str(path)), lambda exc: QMessageBox.warning(self, "Timber yard", reason(exc)))

    def _move(self, lot: dict):
        d = MoveDialog(self, lot, self._places)
        if d.exec() == QDialog.DialogCode.Accepted:
            yard, bay = d.get_data()
            self._run(lambda: self._svc.move(lot["id"], yard, bay), lambda _l: toast(self, "Moved"))

    def _season(self, lot: dict):
        labels = [k for k, _v in ts.SEASONING]
        label, ok = QInputDialog.getItem(self, f"Seasoning of {lot['lot_code']}", "Now", labels, labels.index(ts.SEASONING_LABEL.get(lot["seasoning"], "Green")), False)
        if ok:
            state = dict(ts.SEASONING)[label]
            self._run(lambda: self._svc.seasoning(lot["id"], state), lambda _l: toast(self, "Saved"))

    def _take(self, lot: dict, kind: str):
        jobs = []
        if kind == "issue":
            try:
                jobs = self._svc.open_jobs()
            except Exception:  # an older server: issue with a note, as before
                jobs = []
        d = PiecesDialog(self, "Issue" if kind == "issue" else "Write off", lot, jobs=jobs)
        if d.exec() == QDialog.DialogCode.Accepted:
            pieces, note = d.get_data()
            call = self._svc.issue if kind == "issue" else self._svc.write_off
            job = {"job_id": d.job_id()} if d.job_id() else {}
            self._run(lambda: call(lot["id"], pieces, note, **job), lambda _l: toast(self, "Saved"))

    def _saw(self, lot: dict):
        d = SawDialog(self, lot)
        if d.exec() == QDialog.DialogCode.Accepted:
            pieces, outputs, note = d.get_data()
            self._run(
                lambda: self._svc.convert(lot["id"], pieces, outputs, note),
                lambda made: toast(self, f"Sawn into {', '.join(x['lot_code'] for x in made['lots'])}; waste {made['waste_cft']} cft"),
            )

    def _cost(self, lot: dict):
        cost, ok = QInputDialog.getDouble(
            self, f"Cost of {lot['lot_code']}", "What the whole lot cost, ₹ (0 if not known)",
            float(lot.get("cost_total") or 0), 0, 99_999_999, 2,
        )
        if ok:
            self._run(lambda: self._svc.set_cost(lot["id"], f"{cost:.2f}" if cost else None), lambda _l: toast(self, "Cost saved"))

    def _count(self, lot: dict):
        d = PiecesDialog(self, "Count", lot, count=True)
        if d.exec() == QDialog.DialogCode.Accepted:
            pieces, note = d.get_data()
            self._run(lambda: self._svc.adjust(lot["id"], pieces, note), lambda _l: toast(self, "Count saved"))
