"""Workshop jobs: what is being made, where each stands, its designs and the yard timber in it."""

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services import production_service as ps
from services import timber_service as ts
from services.inventory_service import InventoryService
from services.money import inr
from services.session import Session
from ui.components.interactive import action_buttons
from ui.forms import toast
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme
from ui.till_screen import reason
from ui.workers import load_async, run_async

COLS = ["Job", "What", "Quantity", "Needed by", "Status", ""]


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    t.verticalHeader().setVisible(False)
    Theme.style_table(t)
    return t


class NewJobDialog(QDialog):
    """A product from the list, or any words for a one-off piece."""

    def __init__(self, parent, items: list):
        super().__init__(parent)
        self._ids = {i["name"]: i["id"] for i in items}
        self.setWindowTitle("New job")
        self.setMinimumWidth(440)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        form = QFormLayout(self)
        form.setContentsMargins(24, 20, 24, 20)
        self.what = QComboBox()
        self.what.setEditable(True)
        self.what.addItems(sorted(self._ids))
        self.what.setCurrentText("")
        self.what.lineEdit().setPlaceholderText("Choose a product, or describe a one-off piece")
        self.quantity = QSpinBox()
        self.quantity.setRange(1, 10000)
        self.dated = QCheckBox("Needed by")
        self.by = QDateEdit(QDate.currentDate().addDays(14))
        self.by.setCalendarPopup(True)
        self.by.setDisplayFormat("dd-MM-yyyy")
        self.by.setEnabled(False)
        self.dated.toggled.connect(self.by.setEnabled)
        for w in (self.what, self.quantity, self.by):
            w.setStyleSheet(Theme.input_style())
        form.addRow("Make", self.what)
        form.addRow("Quantity", self.quantity)
        form.addRow(self.dated, self.by)
        row = QHBoxLayout()
        row.addStretch()
        cancel, ok = IconButton("Cancel"), IconButton("Create job")
        cancel.setStyleSheet(Theme.btn_secondary())
        ok.setStyleSheet(Theme.btn_primary())
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._check)
        row.addWidget(cancel)
        row.addWidget(ok)
        form.addRow(row)

    def _check(self, _checked=False):
        if not self.what.currentText().strip():
            QMessageBox.warning(self, "New job", "Say what is to be made.")
            return
        self.accept()

    def get_data(self) -> dict:
        text = self.what.currentText().strip()
        data = {"item_id": self._ids[text]} if text in self._ids else {"custom_desc": text}
        data["target_quantity"] = self.quantity.value()
        if self.dated.isChecked():
            data["expected_by"] = self.by.date().toString("yyyy-MM-dd")
        return data


class WoodDialog(QDialog):
    """The yard timber in one job, and giving unused pieces back."""

    def __init__(self, parent, svc, job: dict):
        super().__init__(parent)
        self._svc, self._job = svc, job
        self._lots: list[dict] = []
        self.setWindowTitle(f"Timber in {job['job_number']}")
        self.setMinimumSize(720, 360)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.addWidget(QLabel("Wood is added from the Timber screen: Issue a lot and choose this job."))
        self.table = _table(["Lot", "Wood", "Pieces", "Cft", "Cost"])
        root.addWidget(self.table, 1)
        self.total = QLabel()
        self.total.setWordWrap(True)
        root.addWidget(self.total)
        row = QHBoxLayout()
        self.back_btn = IconButton("Give back unused pieces")
        close = IconButton("Close")
        for b in (self.back_btn, close):
            b.setStyleSheet(Theme.btn_secondary())
        self.back_btn.setVisible(Session.can(ts.ISSUE))
        self.back_btn.clicked.connect(self._give_back)
        close.clicked.connect(self.accept)
        row.addWidget(self.back_btn)
        row.addStretch()
        row.addWidget(close)
        root.addLayout(row)
        self._load()

    def _warn(self, exc):
        QMessageBox.warning(self, "Timber in the job", reason(exc))

    def _load(self):
        run_async(lambda: self._svc.wood(self._job["id"]), self._show, self._warn)

    def _show(self, data: dict):
        self._lots = (data or {}).get("lots", [])
        self.table.setRowCount(len(self._lots))
        for r, x in enumerate(self._lots):
            cost = inr(x["cost"]) if x.get("cost") is not None else "-"
            for c, text in enumerate((x["lot_code"], x["species"], str(x["pieces"]), str(x["cft"]), cost)):
                self.table.setItem(r, c, QTableWidgetItem(text))
        text = f"{(data or {}).get('cft', 0)} cft"
        if (data or {}).get("cost") is not None:
            text += f", costing {inr(data['cost'])}"
        missing = (data or {}).get("without_cost", 0)
        if missing:
            text += f". {missing} lot(s) have no cost entered, so the total leaves them out."
        self.total.setText(text if self._lots else "No timber has been issued to this job.")

    def _give_back(self, _checked=False):
        r = self.table.currentRow()
        if not 0 <= r < len(self._lots):
            QMessageBox.information(self, "Give back", "Choose the lot in the list first.")
            return
        lot = self._lots[r]
        pieces, ok = QInputDialog.getInt(self, f"Give back to {lot['lot_code']}", "Pieces", lot["pieces"], 1, lot["pieces"])
        if ok:
            run_async(lambda: self._svc.give_back(lot["lot_id"], self._job["id"], pieces), lambda _l: self._load(), self._warn)


class DesignDialog(QDialog):
    """The designs of the product a job makes: the picture, and where on the piece it goes."""

    def __init__(self, parent, svc, job: dict):
        super().__init__(parent)
        self._svc, self._job = svc, job
        self._designs: list[dict] = []
        self.setWindowTitle(f"Designs for {job['job_number']}: {ps.what(job)}")
        self.setMinimumSize(820, 520)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QHBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        self.list = QListWidget()
        self.list.setFixedWidth(240)
        self.list.currentRowChanged.connect(self._pick)
        root.addWidget(self.list)
        side = QVBoxLayout()
        self.picture = QLabel("Loading...")
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setWordWrap(True)
        self.picture.setMinimumSize(520, 380)
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setTextFormat(Qt.TextFormat.PlainText)
        side.addWidget(self.picture, 1)
        side.addWidget(self.about)
        root.addLayout(side, 1)
        run_async(lambda: self._svc.designs(job["id"]), self._show, self._warn)

    def _warn(self, exc):
        self.picture.setText(reason(exc))

    def _show(self, designs):
        self._designs = designs or []
        for d in self._designs:
            note = "" if d["status"] == "ready" else f", {d['status']}"
            self.list.addItem(f"{d['name']} ({d['sku']}){note}")
        if self._designs:
            self.list.setCurrentRow(0)
        else:
            self.picture.setText("This product has no design yet. Link one on the Designs screen.")

    def _pick(self, row: int):
        if not 0 <= row < len(self._designs):
            return
        design = self._designs[row]
        lines = ([design["description"]] if design.get("description") else []) + design["carved"]
        self.about.setText("\n".join(lines))
        if not design["has_image"]:
            self.picture.setText("No picture for this design.")
            return
        self.picture.setText("Loading...")
        run_async(lambda: (design["id"], self._svc.design_image(self._job["id"], design["id"])), self._draw, self._warn)

    def _draw(self, result):
        design_id, data = result
        row = self.list.currentRow()
        if not 0 <= row < len(self._designs) or self._designs[row]["id"] != design_id:
            return  # another design was chosen while this one loaded
        image = QPixmap()
        if not image.loadFromData(data):
            self.picture.setText("The picture could not be opened.")
            return
        self.picture.setPixmap(image.scaled(self.picture.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))


class ProductionScreen(QWidget):
    def __init__(self, svc=None):
        super().__init__()
        self._svc = svc or ps.ProductionService()
        self._jobs: list[dict] = []
        self._shown: list[dict] = []
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Production")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        self.filter = QComboBox()
        for label, value in [("Open jobs", "open"), ("Finished", "completed"), ("Cancelled", "cancelled"), ("Everything", "all")]:
            self.filter.addItem(label, value)
        self.filter.setStyleSheet(Theme.input_style())
        self.filter.currentIndexChanged.connect(self._fill)
        refresh = IconButton("🔄  Refresh")
        refresh.setStyleSheet(Theme.btn_secondary())
        refresh.clicked.connect(self.refresh_async)
        self.new_btn = IconButton("➕  New job")
        self.new_btn.setStyleSheet(Theme.btn_primary())
        self.new_btn.clicked.connect(self._new)
        for w in (self.filter, refresh, self.new_btn):
            head.addWidget(w)
        root.addLayout(head)
        self.table = _table(COLS)
        self.table.setColumnWidth(5, 380)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        root.addWidget(self.table, 1)

    # ------------------------------------------------------------------ data
    def refresh_data(self):
        self._show(self._svc.jobs())

    def refresh_async(self, _checked=False):
        self.new_btn.setVisible(Session.can(ps.CREATE))  # known only after signing in
        load_async(self, self._svc.jobs, self._show)

    def _show(self, jobs):
        self._jobs = jobs or []
        self._fill()

    def _fill(self, *_):
        wanted = self.filter.currentData()
        self._shown = [j for j in self._jobs if wanted == "all" or j["status"] == wanted or (wanted == "open" and j["status"] in ps.OPEN)]
        self.table.setRowCount(len(self._shown))
        for r, job in enumerate(self._shown):
            by = QDate.fromString(job.get("expected_by") or "", Qt.DateFormat.ISODate)
            cells = (job["job_number"], ps.what(job), str(job["target_quantity"]), by.toString("dd-MM-yyyy") or "-",
                     ps.STATUS_LABEL.get(job["status"], job["status"]))
            for c, text in enumerate(cells):
                self.table.setItem(r, c, QTableWidgetItem(text))
            acts = [("Timber", lambda j=job: self._wood(j), "The yard timber in this job")]
            if job.get("item_id"):
                acts.append(("Design", lambda j=job: self._designs(j), "The designs to carve, and where"))
            if job["status"] == "pending" and Session.can(ps.RUN):
                acts.append(("Start", lambda j=job: self._start(j), "Takes the product's materials out of stock"))
            if job["status"] == "in_progress" and Session.can(ps.RUN):
                acts.append(("Finish", lambda j=job: self._finish(j), "Adds what was made to stock"))
            if job["status"] in ps.OPEN and Session.can(ps.CANCEL):
                acts.append(("Cancel", lambda j=job: self._cancel(j), "Stop this job"))
            self.table.setCellWidget(r, 5, action_buttons(acts))
            self.table.setRowHeight(r, 52)

    # ------------------------------------------------------------------ actions
    def _run(self, call, done: str):
        run_async(call, lambda _r: (toast(self, done), self.refresh_async()),
                  lambda exc: QMessageBox.warning(self, "Production", reason(exc)))

    def _new(self, _checked=False):
        try:
            items = InventoryService().get_items() or []
        except Exception:  # a one-off piece can still be described
            items = []
        d = NewJobDialog(self, items)
        if d.exec() == QDialog.DialogCode.Accepted:
            data = d.get_data()
            self._run(lambda: self._svc.create(data), "Job created")

    def _designs(self, job: dict):
        DesignDialog(self, self._svc, job).exec()

    def _wood(self, job: dict):
        WoodDialog(self, self._svc, job).exec()

    def _start(self, job: dict):
        self._run(lambda: self._svc.start(job["id"]), "Started")

    def _finish(self, job: dict):
        n, ok = QInputDialog.getInt(self, f"Finish {job['job_number']}", "How many were made", job["target_quantity"], 1, 100000)
        if ok:
            self._run(lambda: self._svc.complete(job["id"], n), "Finished")

    def _cancel(self, job: dict):
        why, ok = QInputDialog.getText(self, f"Cancel {job['job_number']}", "Why (at least 3 letters)")
        if ok and len(why.strip()) >= 3:
            self._run(lambda: self._svc.cancel(job["id"], why.strip()), "Cancelled")
