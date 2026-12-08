"""Production jobs on screen, the timber in each, and choosing a job when issuing wood."""

import pytest
from PyQt6.QtWidgets import QInputDialog

from services.session import Session
from ui.production_screen import NewJobDialog, ProductionScreen, WoodDialog
from ui.timber_screen import PiecesDialog
from ui.workers import wait_for_jobs

PENDING = {"id": "j1", "job_number": "JOB-1", "custom_desc": "Pooja mandir", "target_quantity": 1, "status": "pending", "expected_by": "2026-12-20"}
RUNNING = {"id": "j2", "job_number": "JOB-2", "custom_desc": None, "item_name": "Teak chair", "target_quantity": 4, "status": "in_progress", "expected_by": None}
DONE = {"id": "j3", "job_number": "JOB-3", "custom_desc": "Door", "target_quantity": 1, "status": "completed", "expected_by": None}
WOOD = {"lots": [{"lot_id": "l1", "lot_code": "TL-1", "species": "Teak", "pieces": 6, "cft": "10.000", "cost": "20000.00"}],
        "cft": "10.000", "cost": "20000.00", "without_cost": 0}


class FakeSvc:
    def __init__(self):
        self.calls = []

    def jobs(self):
        return [PENDING, RUNNING, DONE]

    def wood(self, job_id):
        return WOOD

    def give_back(self, lot_id, job_id, pieces):
        self.calls.append(("back", lot_id, job_id, pieces))


def settle(qapp):
    wait_for_jobs()
    qapp.processEvents()


@pytest.fixture(autouse=True)
def everything_allowed(monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])


def test_open_jobs_first_and_each_has_its_own_buttons(qapp):
    s = ProductionScreen(FakeSvc())
    s.refresh_data()
    assert [s.table.item(r, 0).text() for r in range(s.table.rowCount())] == ["JOB-1", "JOB-2"]
    assert s.table.item(0, 3).text() == "20-12-2026" and s.table.item(1, 1).text() == "Teak chair"

    def buttons(r):
        from PyQt6.QtWidgets import QPushButton

        return [b.text().strip() for b in s.table.cellWidget(r, 5).findChildren(QPushButton)]

    assert buttons(0) == ["Timber", "Start", "Cancel"] and buttons(1) == ["Timber", "Finish", "Cancel"]
    s.filter.setCurrentIndex(s.filter.findData("completed"))
    assert s.table.rowCount() == 1 and buttons(0) == ["Timber"]


def test_the_wood_in_a_job_and_giving_some_back(qapp, monkeypatch):
    svc = FakeSvc()
    d = WoodDialog(None, svc, PENDING)
    settle(qapp)
    assert d.table.item(0, 0).text() == "TL-1" and "20,000" in d.total.text()
    d.table.selectRow(0)
    monkeypatch.setattr(QInputDialog, "getInt", lambda *a, **k: (2, True))
    d.back_btn.click()
    settle(qapp)
    assert ("back", "l1", "j1", 2) in svc.calls


def test_a_new_job_is_a_listed_product_or_a_one_off(qapp):
    d = NewJobDialog(None, [{"id": "i1", "name": "Teak chair"}])
    d.what.setCurrentText("Teak chair")
    assert d.get_data() == {"item_id": "i1", "target_quantity": 1}
    d.what.setCurrentText("Carved arch")
    d.dated.setChecked(True)
    data = d.get_data()
    assert data["custom_desc"] == "Carved arch" and len(data["expected_by"]) == 10


def test_issuing_for_a_job_needs_no_note(qapp):
    lot = {"lot_code": "TL-1", "pieces": 6, "cft": "10"}
    d = PiecesDialog(None, "Issue", lot, jobs=[{"id": "j1", "job_number": "JOB-1", "what": "Mandir"}])
    assert d.job_id() is None
    d.job.setCurrentIndex(1)
    d._check()
    assert d.job_id() == "j1" and d.result() == d.DialogCode.Accepted
    plain = PiecesDialog(None, "Issue", lot, jobs=[])
    assert plain.job is None and plain.job_id() is None
