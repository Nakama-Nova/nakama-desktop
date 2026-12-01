"""
ui/till_screen.py

The counter's till. Open a shift with the float you counted; watch the day's takings (the
X-report); put cash in or take it out with a reason; close by counting the drawer, note by
note, and get the Z-report to print. A cashier closes "blind": the drawer total the system
expects is shown only to people who manage tills, so the count is honest. Managers also see
past shifts and can reopen their Z-reports.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation

import requests
from PyQt6.QtCore import Qt
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.api_client import APIError, ForbiddenError
from services.money import inr
from services.places_service import PlacesService
from services.sales_service import BillPdfError, SalesService
from services.session import Session
from services.till_service import CASH_ACTION, DENOMINATIONS, MANAGE_ACTION, OPEN_ACTION, TillService, count_total
from ui import till_render
from ui.forms import toast
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme
from ui.workers import load_async, run_async

TILL_DIR = SalesService.INVOICE_DIR.parent / "tills"


def reason(exc: Exception) -> str:
    """Why a till action did not go through, in words for the person at the counter."""
    if isinstance(exc, ForbiddenError):
        return "You are not allowed to do this at this place."
    if isinstance(exc, APIError):
        return APIError._plain(exc.detail) or "The server refused it."
    if isinstance(exc, requests.RequestException):
        return "No connection to the server. Tills need the server; try again when it is back."
    return str(exc)


def _money_box() -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(0, 9_999_999)
    box.setDecimals(2)
    box.setPrefix("₹ ")
    box.setStyleSheet(Theme.input_style())
    return box


def _dec(box: QDoubleSpinBox) -> Decimal:
    return Decimal(str(round(box.value(), 2))).quantize(Decimal("0.01"))


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    Theme.style_table(t)
    return t


# ---------------------------------------------------------------------------- dialogs
class CashDialog(QDialog):
    """Cash put into or taken out of the drawer outside a sale."""

    def __init__(self, parent, kind: str):
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle("Put cash in" if kind == "pay_in" else "Take cash out")
        self.setMinimumWidth(380)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        self.amount = _money_box()
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("e.g. float top-up, tea and sugar, bank drop")
        self.reason.setStyleSheet(Theme.input_style())
        form.addRow("Amount", self.amount)
        form.addRow("Why", self.reason)
        row = QHBoxLayout()
        row.addStretch()
        cancel, self.ok = IconButton("Cancel"), IconButton("Save")
        cancel.setStyleSheet(Theme.btn_secondary())
        self.ok.setStyleSheet(Theme.btn_primary())
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self._check)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        form.addRow(row)

    def _check(self, _checked=False):
        if self.amount.value() <= 0 or len(self.reason.text().strip()) < 3:
            QMessageBox.warning(self, "Cash", "Give an amount and a reason (at least 3 letters).")
            return
        self.accept()

    def get_data(self) -> tuple:
        return self.kind, _dec(self.amount), self.reason.text().strip()


class CloseDialog(QDialog):
    """Count the drawer note by note. The total follows; type the total instead if you prefer."""

    def __init__(self, parent, expected: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Close the till")
        self.setMinimumWidth(420)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(10)
        hint = "Count everything in the drawer, including the float you started with."
        if expected is not None:
            hint += f" The system expects {inr(expected)}."
        info = QLabel(hint)
        info.setWordWrap(True)
        root.addWidget(info)
        grid = QGridLayout()
        self.counts: dict[str, QSpinBox] = {}
        for i, d in enumerate(DENOMINATIONS):
            box = QSpinBox()
            box.setRange(0, 100_000)
            box.setStyleSheet(Theme.input_style())
            box.valueChanged.connect(self._sum)
            self.counts[d] = box
            grid.addWidget(QLabel(f"₹ {d}"), i // 3, (i % 3) * 2)
            grid.addWidget(box, i // 3, (i % 3) * 2 + 1)
        root.addLayout(grid)
        form = QFormLayout()
        self.total = _money_box()
        self.note = QLineEdit()
        self.note.setPlaceholderText("Needed only if the count differs from what the system expects")
        self.note.setStyleSheet(Theme.input_style())
        form.addRow("Counted total", self.total)
        form.addRow("Note", self.note)
        root.addLayout(form)
        row = QHBoxLayout()
        row.addStretch()
        cancel, self.ok = IconButton("Cancel"), IconButton("Close the till")
        cancel.setStyleSheet(Theme.btn_secondary())
        self.ok.setStyleSheet(Theme.btn_primary())
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        root.addLayout(row)

    def _sum(self, *_):
        self.total.setValue(float(count_total({d: b.value() for d, b in self.counts.items()})))

    def get_data(self) -> tuple:
        """(counted total, breakdown or None, note). The breakdown goes only if it adds up."""
        breakdown = {d: b.value() for d, b in self.counts.items() if b.value()}
        total = _dec(self.total)
        try:
            adds_up = bool(breakdown) and count_total(breakdown) == total
        except InvalidOperation:
            adds_up = False
        return total, (breakdown if adds_up else None), self.note.text().strip()


class ZReportDialog(QDialog):
    """A till report on screen, with print and PDF. The same lines go to paper."""

    def __init__(self, parent, session: dict, place_name: str, who: dict | None = None, show_expected: bool = True):
        super().__init__(parent)
        self._lines = till_render.report_lines(session, place_name, who, show_expected)
        closed = session.get("status") == "closed"
        self.setWindowTitle("Z-report" if closed else "X-report")
        self.setMinimumSize(440, 560)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setStyleSheet("font-family: Consolas, monospace;")
        self.text.setPlainText(self._as_text())
        root.addWidget(self.text, 1)
        row = QHBoxLayout()
        row.addStretch()
        close = IconButton("Close")
        close.setStyleSheet(Theme.btn_secondary())
        close.clicked.connect(self.accept)
        self.print_btn = IconButton("🖨  Print…")
        self.print_btn.setStyleSheet(Theme.btn_secondary())
        self.print_btn.clicked.connect(self._print)
        self.pdf_btn = IconButton("📄  Save PDF and open")
        self.pdf_btn.setStyleSheet(Theme.btn_primary())
        self.pdf_btn.clicked.connect(self._pdf)
        for b in (close, self.print_btn, self.pdf_btn):
            row.addWidget(b)
        root.addLayout(row)

    def _as_text(self, cols: int = 44) -> str:
        out = []
        for kind, left, right in self._lines:
            if kind == "rule":
                out.append("-" * cols)
            elif kind == "blank":
                out.append("")
            elif kind == "title":
                out.append(left.center(cols))
            elif right:
                out.append(left[: cols - len(right) - 1].ljust(cols - len(right)) + right)
            else:
                out.append(left)
        return "\n".join(out)

    def _pdf(self, _checked=False):
        try:
            TILL_DIR.mkdir(parents=True, exist_ok=True)
            path = TILL_DIR / f"till-{datetime.now():%Y%m%d-%H%M%S}.pdf"
            till_render.save_pdf(str(path), self._lines)
            SalesService.open_pdf(path)
        except (OSError, BillPdfError) as exc:
            QMessageBox.warning(self, "Could not make the PDF", str(exc))

    def _print(self, _checked=False):
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        if QPrintDialog(printer, self).exec() == QDialog.DialogCode.Accepted:
            till_render.render(printer, self._lines)


# ---------------------------------------------------------------------------- the screen
class TillScreen(QWidget):
    HISTORY_COLS = ["Opened", "Place", "Status", "Sales", "Counted", "Difference"]

    def __init__(self, svc: TillService | None = None):
        super().__init__()
        self._svc = svc or TillService()
        self._places: list[dict] = []
        self._session: dict | None = None
        self._history: list[dict] = []
        self._busy = False
        self.setStyleSheet(Theme.content_bg())
        self._build_ui()

    # ------------------------------------------------------------------ layout
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(14)
        head = QHBoxLayout()
        title = QLabel("Till")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        head.addWidget(QLabel("Counter:"))
        self.place = QComboBox()
        self.place.setMinimumWidth(220)
        self.place.setStyleSheet(Theme.input_style())
        self.place.currentIndexChanged.connect(self._place_changed)
        head.addWidget(self.place)
        refresh = IconButton("🔄  Refresh")
        refresh.setStyleSheet(Theme.btn_secondary())
        refresh.clicked.connect(self.refresh_async)
        head.addWidget(refresh)
        root.addLayout(head)

        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(self.message)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        # page 0: no till open
        shut = QWidget()
        sv = QVBoxLayout(shut)
        sv.setSpacing(10)
        self.shut_label = QLabel()
        self.shut_label.setWordWrap(True)
        sv.addWidget(self.shut_label)
        form = QFormLayout()
        self.float_box = _money_box()
        form.addRow("Float counted into the drawer", self.float_box)
        sv.addLayout(form)
        self.open_btn = IconButton("▶  Open till")
        self.open_btn.setStyleSheet(Theme.btn_primary())
        self.open_btn.clicked.connect(self._open)
        sv.addWidget(self.open_btn, 0, Qt.AlignmentFlag.AlignLeft)
        sv.addStretch()
        self.stack.addWidget(shut)

        # page 1: till open
        live = QWidget()
        lv = QVBoxLayout(live)
        lv.setSpacing(10)
        self.live_label = QLabel()
        self.live_label.setStyleSheet(Theme.heading(Fonts.HEADING_SM) if hasattr(Fonts, "HEADING_SM") else "font-weight: 600;")
        lv.addWidget(self.live_label)
        tables = QHBoxLayout()
        self.methods = _table(["Takings by method", "Bills", "Net"])
        self.drawer = _table(["Cash drawer", "Amount"])
        tables.addWidget(self.methods, 1)
        tables.addWidget(self.drawer, 1)
        lv.addLayout(tables, 1)
        self.moves = _table(["Cash in and out", "Why", "Amount"])
        self.moves.setMaximumHeight(150)
        lv.addWidget(self.moves)
        bar = QHBoxLayout()
        self.in_btn = IconButton("➕  Cash in")
        self.out_btn = IconButton("➖  Cash out")
        self.x_btn = IconButton("📄  X-report")
        self.close_btn = IconButton("⏹  Close till")
        for b in (self.in_btn, self.out_btn, self.x_btn):
            b.setStyleSheet(Theme.btn_secondary())
        self.close_btn.setStyleSheet(Theme.btn_primary())
        self.in_btn.clicked.connect(lambda: self._cash("pay_in"))
        self.out_btn.clicked.connect(lambda: self._cash("pay_out"))
        self.x_btn.clicked.connect(self._x_report)
        self.close_btn.clicked.connect(self._close)
        for b in (self.in_btn, self.out_btn, self.x_btn):
            bar.addWidget(b)
        bar.addStretch()
        bar.addWidget(self.close_btn)
        lv.addLayout(bar)
        self.stack.addWidget(live)

        # past shifts, for people who manage tills
        self.history_title = QLabel("Past shifts (double-click for the Z-report)")
        self.history_title.setStyleSheet(Theme.label())
        self.history_table = _table(self.HISTORY_COLS)
        self.history_table.setMaximumHeight(210)
        self.history_table.cellDoubleClicked.connect(self._open_history)
        root.addWidget(self.history_title)
        root.addWidget(self.history_table)

    # ------------------------------------------------------------------ data
    def _place_id(self) -> str | None:
        return self.place.currentData()

    def _fetch(self):
        places = [p for p in PlacesService().places() if p.get("has_till") and p.get("is_active", True)]
        places = [p for p in places if Session.can(OPEN_ACTION, p["id"])]
        pid = self._place_id() or (places[0]["id"] if places else None)
        pid = pid if any(p["id"] == pid for p in places) else (places[0]["id"] if places else None)
        session = self._svc.current(pid) if pid else None
        history = []
        if Session.can(MANAGE_ACTION):
            try:
                history = self._svc.history(None)
            except (APIError, requests.RequestException):
                history = []
        return places, pid, session, history

    def refresh_data(self):
        self._show(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)

    def _show(self, data):
        places, pid, session, history = data
        self._places, self._session, self._history = places, session, history
        self.place.blockSignals(True)
        self.place.clear()
        for p in places:
            self.place.addItem(p["name"], p["id"])
        if pid:
            self.place.setCurrentIndex(max(0, self.place.findData(pid)))
        self.place.blockSignals(False)
        self._render()

    def _place_changed(self, _i=None):
        self.refresh_async()

    def _can(self, action: str) -> bool:
        return Session.can(action, self._place_id())

    def _name(self, place_id) -> str:
        return next((p["name"] for p in self._places if p["id"] == place_id), "")

    def _who(self) -> dict:
        me = Session.get_user_id()
        return {me: "you"} if me else {}

    def _render(self):
        pid = self._place_id()
        self.message.setText("")
        if not self._places:
            self.stack.setCurrentIndex(0)
            self.shut_label.setText("There is no counter you may open a till at. A place needs a till switched on (Places), and you need the right to open it.")
            self.open_btn.setEnabled(False)
            self.float_box.setEnabled(False)
        elif self._session is None:
            self.stack.setCurrentIndex(0)
            self.shut_label.setText(f"No till is open at {self._name(pid)}. Count the cash in the drawer and open it before the first bill.")
            self.open_btn.setEnabled(not self._busy)
            self.float_box.setEnabled(True)
        else:
            self.stack.setCurrentIndex(1)
            self._fill_live()
        self._fill_history()

    def _fill_live(self):
        s = self._session
        rep = s.get("report") or {}
        who = self._who().get(s.get("opened_by"), "another cashier")
        self.live_label.setText(
            f"{self._name(s['plant_unit_id'])}: open since {till_render.when(s.get('opened_at'))} ({who}). "
            f"{rep.get('sales_count', 0)} bill(s), {inr(rep.get('sales_total'))} sold."
        )
        methods = rep.get("by_method") or []
        self.methods.setRowCount(len(methods))
        for r, m in enumerate(methods):
            for c, text in enumerate((str(m["method"]).title(), str(m.get("count", 0)), inr(m.get("net")))):
                self.methods.setItem(r, c, QTableWidgetItem(text))
        show_expected = self._can(MANAGE_ACTION)
        rows = [("Opening float", rep.get("opening_float")), ("+ Cash received", rep.get("cash_received")),
                ("- Cash refunded", rep.get("cash_refunded")), ("+ Cash put in", rep.get("pay_in")),
                ("- Cash taken out", rep.get("pay_out"))]
        if show_expected:
            rows.append(("Should hold", rep.get("expected_cash")))
        self.drawer.setRowCount(len(rows))
        for r, (label, value) in enumerate(rows):
            self.drawer.setItem(r, 0, QTableWidgetItem(label))
            self.drawer.setItem(r, 1, QTableWidgetItem(inr(value)))
        moves = s.get("movements") or []
        self.moves.setRowCount(len(moves))
        for r, m in enumerate(moves):
            sign = "+" if m["kind"] == "pay_in" else "-"
            for c, text in enumerate((("Put in" if sign == "+" else "Taken out"), m["reason"], inr(m["amount"]))):
                self.moves.setItem(r, c, QTableWidgetItem(text))
        mine = s.get("opened_by") == Session.get_user_id()
        self.in_btn.setVisible(self._can(CASH_ACTION))
        self.out_btn.setVisible(self._can(CASH_ACTION))
        self.close_btn.setEnabled(mine or self._can(MANAGE_ACTION))
        self.close_btn.setToolTip("" if self.close_btn.isEnabled() else "Another cashier's till: a manager can close it")

    def _fill_history(self):
        show = Session.can(MANAGE_ACTION)
        self.history_title.setVisible(show)
        self.history_table.setVisible(show)
        if not show:
            return
        rows = self._history
        self.history_table.setRowCount(len(rows))
        for r, s in enumerate(rows):
            rep = s.get("report") or {}
            cells = [till_render.when(s.get("opened_at")), self._name(s["plant_unit_id"]), s["status"].title(),
                     inr(rep.get("sales_total")), inr(s.get("counted_cash")) if s.get("counted_cash") is not None else "",
                     inr(s.get("variance")) if s.get("variance") is not None else ""]
            for c, text in enumerate(cells):
                self.history_table.setItem(r, c, QTableWidgetItem(text))

    # ------------------------------------------------------------------ actions
    def _run(self, work, done, buttons=()):
        """Run a till call in the background; show the server's reason if it fails."""
        if self._busy:
            return
        self._busy = True
        for b in buttons:
            b.setEnabled(False)

        def finish():
            self._busy = False
            for b in buttons:
                b.setEnabled(True)

        def ok(value):
            finish()
            done(value)

        def failed(exc):
            finish()
            QMessageBox.warning(self, "Till", reason(exc))

        run_async(work, ok, failed)

    def _open(self, _checked=False):
        pid = self._place_id()
        if pid is None:
            return
        amount = _dec(self.float_box)
        self._run(lambda: self._svc.open(pid, amount), self._opened, (self.open_btn,))

    def _opened(self, session):
        self.float_box.setValue(0)
        toast(self, "Till opened")
        self.refresh_async()

    def _cash(self, kind: str):
        if self._session is None:
            return
        d = CashDialog(self, kind)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        _kind, amount, why = d.get_data()
        sid = self._session["id"]
        self._run(lambda: self._svc.cash(sid, kind, amount, why), lambda _s: (toast(self, "Saved"), self.refresh_async()), (self.in_btn, self.out_btn))

    def _x_report(self, _checked=False):
        if self._session:
            ZReportDialog(self, self._session, self._name(self._session["plant_unit_id"]), self._who(), self._can(MANAGE_ACTION)).exec()

    def _close(self, _checked=False):
        if self._session is None:
            return
        rep = self._session.get("report") or {}
        expected = rep.get("expected_cash") if self._can(MANAGE_ACTION) else None
        d = CloseDialog(self, expected)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        counted, breakdown, note = d.get_data()
        sid, name = self._session["id"], self._name(self._session["plant_unit_id"])
        self._run(lambda: self._svc.close(sid, counted, breakdown, note), lambda z: self._closed(z, name), (self.close_btn,))

    def _closed(self, session: dict, place_name: str):
        toast(self, "Till closed")
        self.refresh_async()
        ZReportDialog(self, session, place_name, self._who(), True).exec()

    def _open_history(self, row: int, _col: int):
        if 0 <= row < len(self._history):
            s = self._history[row]
            ZReportDialog(self, s, self._name(s["plant_unit_id"]), self._who(), True).exec()
