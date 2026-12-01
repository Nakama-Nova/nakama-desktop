"""Forms keep what was typed: a failed save leaves the dialog open, marks the field, and says why."""

import json
import time

from PyQt6.QtCore import QCoreApplication, QTimer
from PyQt6.QtWidgets import QDialog, QFormLayout, QLineEdit, QPushButton

from services.api_client import APIError
from ui.forms import explain, run_form


class Form(QDialog):
    def __init__(self):
        super().__init__()
        self.setStyleSheet("")
        form = QFormLayout(self)
        self.name_edit = QLineEdit()
        self.phone = QLineEdit()
        form.addRow("Name", self.name_edit)
        form.addRow("Phone", self.phone)
        self.save_btn = QPushButton("Save")
        self.save_btn.clicked.connect(self.accept)
        form.addRow(self.save_btn)

    def get_data(self):
        return {"name": self.name_edit.text(), "phone": self.phone.text()}


def pump(seconds, until):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return until()


def drive(dialog, steps):
    """Run the modal dialog while `steps` (a callable run from a timer) presses its buttons."""
    QTimer.singleShot(50, steps)


def test_a_missing_required_field_is_marked_and_the_dialog_stays_open(qapp):
    d = Form()
    d.phone.setText("98")

    def press():
        d.save_btn.click()
        assert d.isVisible() and d.name_edit.property("invalid") is True
        assert d.phone.text() == "98"
        d.name_edit.setText("Meena")  # editing clears the mark
        assert d.name_edit.property("invalid") is False
        d.reject()

    drive(d, press)
    assert run_form(d, lambda data: data, required=[(d.name_edit, "Name")]) is None


def test_a_refused_save_keeps_every_entry_and_marks_the_field_the_server_named(qapp):
    d = Form()
    d.name_edit.setText("Meena")
    d.phone.setText("12")
    detail = json.dumps({"detail": [{"loc": ["body", "phone"], "msg": "not a valid phone number"}]})
    seen = []

    def refuse(data):
        from services import api_client

        seen.append(data)
        api_client._local.reports.append(APIError(422, detail))  # what _fail queues on a worker
        return None

    def press():
        d.save_btn.click()
        assert pump(5, lambda: d.phone.property("invalid") is True)
        assert d.isVisible() and d.name_edit.text() == "Meena" and d.phone.text() == "12"
        assert d.save_btn.isEnabled() and d.save_btn.text() == "Save"
        d.reject()

    drive(d, press)
    assert run_form(d, refuse) is None and seen == [{"name": "Meena", "phone": "12"}]


def test_a_save_that_works_closes_the_dialog_and_returns_the_result(qapp):
    d = Form()
    d.name_edit.setText("Meena")
    drive(d, d.save_btn.click)
    assert run_form(d, lambda data: {"id": 7, **data}) == {"id": 7, "name": "Meena", "phone": ""}


def test_explain_reads_the_servers_reason_and_field():
    text, fields = explain([APIError(422, json.dumps({"detail": [{"loc": ["body", "tag"], "msg": "already used"}]}))])
    assert "already used" in text and fields == {"tag": "already used"}
