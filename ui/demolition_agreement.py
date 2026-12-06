"""
ui/demolition_agreement.py

The agreement tab of a private demolition building: write and rewrite the wording, send it to
the owner, read and approve it (the owner, with their uploaded signature), print it for the
other party and keep the copy both signed. Also each person's own signature window and the
list of agreements waiting for approval.
"""

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from services import agreement_service as ag
from services import demolition_service as ds
from services.session import Session
from ui.field_dialog import FieldDialog
from ui.forms import toast
from ui.icons import IconButton
from ui.item_scan import open_file
from ui.theme import Colors, Theme
from ui.till_screen import reason
from ui.workers import run_async

PICTURES = "Pictures (*.jpg *.jpeg *.png *.webp)"
SIGNED_FILES = "Pictures or PDF (*.jpg *.jpeg *.png *.webp *.pdf)"
GOVERNMENT = (
    "Government work is signed on the department's own agreement or work order, so none is "
    "written here. Keep a photo of theirs under Pictures, as a paper or slip."
)
INK = (
    "A signature picture on a printout is not a legal e-signature. Print it, have both sides "
    "sign in ink with two witnesses on stamp paper, then upload the signed copy."
)


def _button(text: str, primary: bool = False) -> IconButton:
    b = IconButton(text)
    b.setStyleSheet(Theme.btn_primary() if primary else Theme.btn_secondary())
    return b


def _note(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


def _wording(text: str = "", read_only: bool = False) -> QPlainTextEdit:
    box = QPlainTextEdit(text)
    box.setReadOnly(read_only)
    box.setStyleSheet(Theme.input_style())
    return box


class EditDialog(QDialog):
    """Rewrite the heading and every line of the wording."""

    def __init__(self, parent, a: dict, template=None):
        super().__init__(parent)
        self.setWindowTitle(f"Rewrite {a['number']}")
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self.resize(760, 640)
        self._template = template
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Heading"))
        self.title = QLineEdit(a["title"])
        self.title.setMaxLength(160)
        self.title.setStyleSheet(Theme.input_style())
        v.addWidget(self.title)
        v.addWidget(_note("Wording. Leave an empty line between paragraphs and fill in every ____ . The signature and witness lines are added on the printout."))
        self.body = _wording(a["body"])
        v.addWidget(self.body, 1)
        row = QHBoxLayout()
        self.reset_btn = _button("Start again from the template")
        self.reset_btn.setVisible(template is not None)
        self.reset_btn.clicked.connect(lambda _=False: self._reset())
        cancel, save = _button("Cancel"), _button("Save", primary=True)
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self._accept)
        row.addWidget(self.reset_btn)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(save)
        v.addLayout(row)

    def _reset(self):
        yes = QMessageBox.StandardButton.Yes
        if QMessageBox.question(self, "Start again", "Replace your wording with the template?", yes | QMessageBox.StandardButton.No) != yes:
            return

        def done(t):
            self.title.setText(t["title"])
            self.body.setPlainText(t["body"])

        run_async(self._template, done, lambda e: QMessageBox.warning(self, "Agreement", reason(e)))

    def data(self) -> tuple[str, str]:
        return self.title.text().strip(), self.body.toPlainText().strip()

    def problem(self) -> str:
        title, body = self.data()
        if len(title) < 3:
            return "Give it a heading."
        if not 20 <= len(body) <= 20000:
            return "The wording must be between 20 and 20,000 letters."
        return ""

    def _accept(self):
        if self.problem():
            QMessageBox.warning(self, self.windowTitle(), self.problem())
            return
        self.accept()


class ApproveDialog(QDialog):
    """The owner reads the whole wording, then approves and signs, or sends it back."""

    choice = ""  # "approve", "send-back" or "edit"

    def __init__(self, parent, a: dict, signature: bytes | None):
        super().__init__(parent)
        self.setWindowTitle(f"Read and approve {a['number']}")
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self.resize(760, 680)
        v = QVBoxLayout(self)
        head = _note(f"{a['title']}\n{a['building_code']} {a['building_name']} · with {a.get('party_name') or ''} · prepared by {a.get('prepared_by_name') or ''}")
        head.setStyleSheet("font-weight: 700;")
        v.addWidget(head)
        self.text = _wording(a["body"], read_only=True)
        v.addWidget(self.text, 1)
        self.signature = QLabel()
        picture = QPixmap()
        if signature and picture.loadFromData(signature):
            self.signature.setPixmap(picture.scaled(220, 70, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.signature.setText("You have not uploaded your signature yet: use My signature first.")
        v.addWidget(self.signature)
        v.addWidget(_note(INK))
        self.read = QCheckBox("I have read all of it and approve it with my signature")
        v.addWidget(self.read)
        row = QHBoxLayout()
        close, back, edit = _button("Close"), _button("Send back"), _button("Rewrite")
        self.approve_btn = _button("Approve and sign", primary=True)
        self._signed = bool(signature)
        self.approve_btn.setEnabled(False)
        self.read.toggled.connect(lambda on: self.approve_btn.setEnabled(on and self._signed))
        back.setVisible(a["status"] == "pending")
        close.clicked.connect(self.reject)
        for button, choice in ((back, "send-back"), (edit, "edit"), (self.approve_btn, "approve")):
            button.clicked.connect(lambda _=False, c=choice: self._choose(c))
        row.addWidget(close)
        row.addStretch()
        for b in (back, edit, self.approve_btn):
            row.addWidget(b)
        v.addLayout(row)

    def _choose(self, choice: str):
        self.choice = choice
        self.accept()


class SignatureDialog(QDialog):
    """My own signature: see it, upload a picture of it, or remove it."""

    def __init__(self, parent=None, svc=None):
        super().__init__(parent)
        self._svc = svc or ag.AgreementService()
        self.setWindowTitle("My signature")
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self.setMinimumWidth(460)
        v = QVBoxLayout(self)
        v.addWidget(_note("Sign on plain white paper with a dark pen, photograph it close up, crop it, and upload it. Only you can see it, and only your own approval or sending for approval puts it on a letter."))
        self.picture = QLabel("Loading...")
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setMinimumHeight(140)
        self.picture.setStyleSheet("background: white; color: #3A1B04; border: 1px solid #E6D9C2;")
        v.addWidget(self.picture)
        row = QHBoxLayout()
        self.remove_btn, upload, close = _button("Remove"), _button("Upload picture", primary=True), _button("Close")
        self.remove_btn.setVisible(False)
        self.remove_btn.clicked.connect(lambda _=False: self._remove())
        upload.clicked.connect(lambda _=False: self._upload())
        close.clicked.connect(self.reject)
        row.addWidget(close)
        row.addStretch()
        row.addWidget(self.remove_btn)
        row.addWidget(upload)
        v.addLayout(row)
        self.load()

    def load(self):
        run_async(self._svc.signature, self._show, self._failed)

    def _show(self, data: bytes | None):
        picture = QPixmap()
        has = bool(data) and picture.loadFromData(data)
        if has:
            self.picture.setPixmap(picture.scaled(400, 130, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.picture.setText("No signature uploaded yet.")
        self.remove_btn.setVisible(has)

    def _upload(self):
        path, _ = QFileDialog.getOpenFileName(self, "Picture of your signature", "", PICTURES)
        if path:
            run_async(lambda: self._svc.upload_signature(path), lambda _r: self.load(), self._failed)

    def _remove(self):
        run_async(self._svc.remove_signature, lambda _r: self.load(), self._failed)

    def _failed(self, exc):
        self.picture.setText(reason(exc))


class WaitingDialog(QDialog):
    """Agreements waiting for approval; chosen is the one to read."""

    chosen: dict | None = None

    def __init__(self, parent, rows: list):
        super().__init__(parent)
        self.setWindowTitle("Agreements waiting for approval")
        self.setStyleSheet(f"background-color: {Colors.BG};")
        self.resize(560, 360)
        v = QVBoxLayout(self)
        self.list = QListWidget()
        for a in rows:
            item = QListWidgetItem(f"{a['number']}  {a['building_name']}\n{a.get('party_name') or ''} · prepared by {a.get('prepared_by_name') or ''} · sent {(a.get('submitted_at') or '')[:10]}")
            item.setData(Qt.ItemDataRole.UserRole, a)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda _i: self._read())
        v.addWidget(self.list)
        row = QHBoxLayout()
        close, read = _button("Close"), _button("Read", primary=True)
        close.clicked.connect(self.reject)
        read.clicked.connect(lambda _=False: self._read())
        row.addWidget(close)
        row.addStretch()
        row.addWidget(read)
        v.addLayout(row)

    def _read(self):
        item = self.list.currentItem()
        if item:
            self.chosen = item.data(Qt.ItemDataRole.UserRole)
            self.accept()


class AgreementPanel(QWidget):
    def __init__(self, svc=None, changed=None, opener=None):
        super().__init__()
        self._svc = svc or ag.AgreementService()
        self._changed = changed or (lambda: None)
        self._open = opener or open_file
        self.building: dict | None = None
        self.agreement: dict | None = None
        v = QVBoxLayout(self)
        first, second = QHBoxLayout(), QHBoxLayout()
        self.buttons = {}
        for key, text, primary, slot in (
            ("start", "Write agreement", True, self._start),
            ("edit", "Rewrite", False, self._edit),
            ("submit", "Send for approval", True, lambda: self._act("submit")),
            ("approve", "Read and approve", True, lambda: self.read_and_approve(self.agreement)),
            ("pdf", "Open / print", False, self._pdf),
            ("upload", "Upload signed copy", True, self._upload_signed),
            ("signed", "Open signed copy", False, self._open_signed),
            ("reopen", "Reopen to change", False, lambda: self._act("reopen")),
            ("cancel", "Cancel agreement", False, self._cancel),
            ("delete", "Delete draft", False, self._delete),
        ):
            b = _button(text, primary)
            b.clicked.connect(lambda _=False, s=slot: s())
            self.buttons[key] = b
        mine = _button("My signature")
        mine.clicked.connect(lambda _=False: SignatureDialog(self, self._svc).exec())
        mine.setVisible(Session.can(ag.SIGNATURE))
        first.addStretch()
        for key in ("start", "edit", "submit", "approve", "pdf", "upload"):
            first.addWidget(self.buttons[key])
        second.addStretch()
        for key in ("signed", "reopen", "cancel", "delete"):
            second.addWidget(self.buttons[key])
        second.addWidget(mine)
        v.addLayout(first)
        v.addLayout(second)
        self.status = _note()
        self.status.setStyleSheet("font-weight: 600;")
        v.addWidget(self.status)
        self.preview = _wording(read_only=True)
        self.preview.setMinimumHeight(220)
        v.addWidget(self.preview, 1)
        self._buttons_for(None)

    # ------------------------------------------------------------------ showing
    def show_building(self, building: dict):
        if not self.building or self.building["id"] != building["id"]:
            self.show_agreement(None)
        self.building = building
        if building["client_kind"] != "private":
            self.show_agreement(None)
            self.status.setText(GOVERNMENT)
            return
        bid = building["id"]

        def done(rows):
            if self.building and self.building["id"] == bid:
                live = [a for a in rows if a["status"] != "cancelled"]
                self.show_agreement((live or rows or [None])[0])

        run_async(lambda: self._svc.for_building(bid), done, self._unavailable)

    def _unavailable(self, exc):
        self.show_agreement(None)
        self.status.setText(f"Agreements could not be read: {reason(exc)}")

    def show_agreement(self, a: dict | None):
        self.agreement = a
        self.status.setText(ag.status_text(a) if a else "No agreement written yet.")
        self.preview.setPlainText(f"{a['title']}\n\n{a['body']}" if a else "")
        self._buttons_for(a)

    def _buttons_for(self, a: dict | None):
        b = self.building
        private = bool(b) and b["client_kind"] == "private"
        write = private and Session.can(ds.WRITE, b["place_id"])
        approve = private and Session.can(ag.APPROVE)
        state = a["status"] if a else None
        show = {
            "start": write and state in (None, "cancelled"),
            "edit": (write and state == "draft") or (approve and state == "pending"),
            "submit": write and not approve and state == "draft",
            "approve": approve and state in ("draft", "pending"),
            "pdf": private and a is not None,
            "upload": write and state in ("approved", "signed"),
            "signed": private and bool(a and a["signed_files"]),
            "reopen": approve and state == "approved",
            "cancel": approve and state in ("pending", "approved", "signed"),
            "delete": write and state == "draft",
        }
        for key, button in self.buttons.items():
            button.setVisible(bool(show[key]))

    # ------------------------------------------------------------------ doing
    def _failed(self, exc):
        QMessageBox.warning(self, "Agreement", reason(exc))
        if self.building:
            self.show_building(self.building)  # show what the server really holds

    def _done(self, a: dict | None, text: str = "Saved"):
        toast(self, text)
        if a and self.building and a["building_id"] == self.building["id"]:
            self.show_agreement(a)
        elif self.building:
            self.show_building(self.building)
        self._changed()

    def _run(self, work, text: str = "Saved"):
        run_async(work, lambda a: self._done(a, text), self._failed)

    def _start(self):
        bid = self.building["id"]
        run_async(lambda: self._svc.start(bid), lambda a: (self._done(a, "Draft written: fill in the blanks"), self._edit()), self._failed)

    def _edit(self, a: dict | None = None):
        a = a or self.agreement
        d = EditDialog(self, a, lambda: self._svc.template(a["building_id"]))
        if d.exec():
            title, body = d.data()
            self._run(lambda: self._svc.rewrite(a, title, body))

    def _act(self, what: str, body: dict | None = None):
        aid = self.agreement["id"]
        self._run(lambda: self._svc.act(aid, what, body))

    def _ask_why(self, title: str) -> str:
        why, ok = QInputDialog.getText(self, title, "Why? (a few words)")
        if not ok:
            return ""
        if len(why.strip()) < 3:
            QMessageBox.warning(self, title, "Say why, in a few words.")
            return ""
        return why.strip()[:300]

    def read_and_approve(self, a: dict):
        """Fetch the latest wording and my signature, then ask."""
        run_async(lambda: (self._svc.get(a["id"]), self._svc.signature()), lambda got: self._ask_approval(*got), self._failed)

    def _ask_approval(self, a: dict, signature: bytes | None):
        d = ApproveDialog(self, a, signature)
        if not d.exec():
            return
        if d.choice == "approve":
            self._run(lambda: self._svc.act(a["id"], "approve", {"revision": a["revision"]}), "Approved and signed")
        elif d.choice == "edit":
            self._edit(a)
        elif d.choice == "send-back":
            why = self._ask_why("Send back")
            if why:
                self._run(lambda: self._svc.act(a["id"], "send-back", {"reason": why}), "Sent back")

    def _cancel(self):
        why = self._ask_why("Cancel agreement")
        if why:
            self._act("cancel", {"reason": why})

    def _delete(self):
        yes = QMessageBox.StandardButton.Yes
        if QMessageBox.question(self, "Delete draft", f"Delete draft {self.agreement['number']}?", yes | QMessageBox.StandardButton.No) == yes:
            aid = self.agreement["id"]
            run_async(lambda: self._svc.delete(aid), lambda _r: self._done(None, "Deleted"), self._failed)

    def _pdf(self):
        a = self.agreement
        run_async(lambda: self._svc.save_pdf(a), lambda path: self._open(str(path)), self._failed)

    def _upload_signed(self):
        path, _ = QFileDialog.getOpenFileName(self, "The copy both sides signed", "", SIGNED_FILES)
        if not path:
            return
        today = QDate.currentDate().toString("yyyy-MM-dd")
        d = FieldDialog(self, "Signed copy", [("signed_on", "Both signed on", "date")], {"signed_on": self.agreement.get("signed_on") or today})
        if d.exec():
            aid, day = self.agreement["id"], d.data()["signed_on"]
            self._run(lambda: self._svc.upload_signed(aid, path, day), "Signed copy kept")

    def _open_signed(self):
        a = self.agreement
        index = 0
        if len(a["signed_files"]) > 1:
            names = [f"File {i + 1}" for i in range(len(a["signed_files"]))]
            name, ok = QInputDialog.getItem(self, "Signed copy", "Open", names, 0, False)
            if not ok:
                return
            index = names.index(name)
        run_async(lambda: self._svc.save_signed(a, index), lambda path: self._open(str(path)), self._failed)
