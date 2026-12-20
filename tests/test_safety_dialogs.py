"""The accident register window: new entry, follow-up, print; who sees the buttons."""

import pytest
from PyQt6.QtWidgets import QDialog, QMessageBox

from services.session import Session
from ui.icons import IconButton
from ui.safety_dialogs import AccidentsDialog, FollowUpDialog, IncidentDialog

ROW = {"id": "i1", "number": "ACC-2026-27-0001", "occurred_on": "2026-12-18", "place_id": "p1", "person_name": "Ramu", "kind": "injury", "severity": "first_aid", "what_happened": "A plank slipped", "status": "open", "days_lost": 0, "injury": None, "treatment": None, "reported_to": None, "corrective_action": None}
PLACES = [{"id": "p1", "name": "Puttur godown"}]


class Svc:
    def __init__(self):
        self.calls = []

    def incidents(self):
        return [ROW]

    def record(self, data):
        self.calls.append(("record", data))

    def update(self, incident_id, data):
        self.calls.append(("update", incident_id, data))


class Sales:
    def __init__(self):
        self.opened = []

    def fetch_and_save_accident_register(self):
        return "register.pdf"

    def open_pdf(self, path):
        self.opened.append(path)


@pytest.fixture
def dialog(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    return AccidentsDialog(None, Svc(), Sales(), PLACES)


def test_the_register_lists_entries_and_prints(dialog):
    assert dialog.table.item(0, 0).text() == "ACC-2026-27-0001" and dialog.table.item(0, 2).text() == "Puttur godown"
    assert dialog.table.item(0, 6).text() == "Open"
    dialog.print_it()
    assert dialog._sales.opened == ["register.pdf"]


def test_a_new_entry_needs_a_story_and_is_sent(dialog, monkeypatch):
    d = IncidentDialog(None, PLACES)
    told = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: told.append(a[2]))
    d._check()
    assert d.result() == 0 and "what happened" in told[0].lower()
    d.what.setPlainText("A plank slipped")
    d.person.setText("Ramu")
    d.place.setCurrentIndex(d.place.findData("p1"))
    d.days.setValue(2)
    data = d.get_data()
    assert data["what_happened"] == "A plank slipped" and data["place_id"] == "p1" and data["days_lost"] == 2
    assert data["kind"] == "injury" and data["person_role"] == "staff" and data["building_id"] is None

    monkeypatch.setattr(IncidentDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(IncidentDialog, "get_data", lambda self: {"what_happened": "x"})
    dialog.new()
    assert dialog._svc.calls == [("record", {"what_happened": "x"})]


def test_a_follow_up_can_close_the_entry(dialog, monkeypatch):
    d = FollowUpDialog(None, ROW)
    d.action.setPlainText("Stack planks flat")
    d.status.setCurrentIndex(d.status.findData("closed"))
    data = d.get_data()
    assert data["status"] == "closed" and data["corrective_action"] == "Stack planks flat" and data["severity"] == "first_aid"

    monkeypatch.setattr(FollowUpDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    dialog.table.selectRow(0)
    dialog.follow_up()
    assert dialog._svc.calls[0][:2] == ("update", "i1")


def test_a_reader_cannot_add_or_follow_up(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["safety:incident:read"])
    d = AccidentsDialog(None, Svc(), Sales(), PLACES)
    texts = {b.text(): b.isHidden() for b in d.findChildren(IconButton)}
    assert texts["New entry…"] and texts["Follow up…"] and not texts["Print the register"]
