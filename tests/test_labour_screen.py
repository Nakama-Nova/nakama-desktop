"""Daily labour: the day's sheet, saving only what changed, what is owed, paying and workers."""

from decimal import Decimal

import pytest
from PyQt6.QtWidgets import QInputDialog

from services import labour_service as ls
from services.session import Session
from ui.labour_screen import LabourScreen, WorkerDialog
from ui.workers import wait_for_jobs

RAMU = {"id": "w1", "name": "Ramu", "phone": None, "place_id": "p1", "day_rate": "600.00", "pay_cycle": "daily", "is_active": True}
SITA = {**RAMU, "id": "w2", "name": "Sita", "pay_cycle": "weekly", "day_rate": "500.00"}
PAID = {**RAMU, "id": "w3", "name": "Gopi"}
DUE = {"worker_id": "w1", "name": "Ramu", "pay_cycle": "daily", "place_id": "p1", "days": "2.00", "amount": "1200.00", "from_date": "2026-12-01", "upto": "2026-12-02", "due_now": True}
DONE = {"id": "x", "worker_id": "w3", "name": "Gopi", "place_id": "p1", "paid_on": "2026-12-01", "days": "1.00", "amount": "600.00", "method": "upi", "voided": False}


class Svc:
    def __init__(self):
        self.calls = []

    def workers(self, include_off=False):
        return [RAMU, SITA, PAID]

    def dues(self):
        return [DUE]

    def payments(self):
        return [DONE]

    def sheet(self, place, day):
        return [{"worker": RAMU, "day": None}, {"worker": SITA, "day": {"portion": "0.50", "rate": "500.00", "extra": "0.00", "note": None, "payment_id": None}},
                {"worker": PAID, "day": {"portion": "1.00", "rate": "600.00", "extra": "0.00", "note": None, "payment_id": "x"}}]

    def mark(self, body):
        self.calls.append(("mark", body))

    def pay(self, body):
        self.calls.append(("pay", body))
        return {"from_till": True}

    def undo(self, pid, why):
        self.calls.append(("undo", pid, why))

    def save_worker(self, data, worker_id=None):
        self.calls.append(("worker", worker_id, data))


class Demo:
    def buildings(self):
        return [{"id": "b1", "code": "DM-0001", "name": "Old office", "status": "working"}, {"id": "b2", "code": "DM-0002", "name": "Done", "status": "closed"}]


class Places:
    def places(self):
        return [{"id": "p1", "name": "Puttur godown", "is_active": True}]


def settle(qapp):
    for _ in range(3):
        wait_for_jobs()
        qapp.processEvents()


@pytest.fixture
def screen(qapp, monkeypatch):
    def build(allowed=("*",)):
        monkeypatch.setattr(Session, "_allowed", list(allowed))
        s = LabourScreen(Svc(), Places(), Demo())
        s.refresh_data()
        settle(qapp)
        return s

    return build


def test_the_sheet_shows_who_came_and_locks_paid_days(screen):
    s = screen()
    assert [line.portion.currentData() for line in s.lines] == ["0", "0.5", "1"]
    assert not s.lines[2].portion.isEnabled() and "(paid)" in s.sheet.item(2, 0).text()
    assert "2 came" in s.total.text() and "850" in s.total.text()


def test_only_changed_rows_are_saved(screen, qapp):
    s = screen()
    s._save_day()
    assert s._svc.calls == []
    s.lines[0].portion.setCurrentIndex(s.lines[0].portion.findData("1"))
    s.lines[0].extra.setValue(50)
    s._save_day()
    settle(qapp)
    [(_, body)] = [c for c in s._svc.calls if c[0] == "mark"]
    assert (body["worker_id"], body["portion"], body["rate"], body["extra"], body["place_id"]) == ("w1", "1", "600.00", "50.00", "p1")


def test_everyone_full_day_leaves_those_already_marked(screen):
    s = screen()
    s._all_full()
    assert [line.portion.currentData() for line in s.lines] == ["1", "0.5", "1"]


def test_paying_sends_the_amount_the_screen_showed(screen, qapp, monkeypatch, dialogs):
    s = screen()
    assert s.dues.item(0, 4).text() == "₹1,200.00" and s.dues.item(0, 6).text() == "Due now"
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a: ("UPI", True)))
    s.dues.cellWidget(0, 7).click()
    settle(qapp)
    body = next(c for c in s._svc.calls if c[0] == "pay")[1]
    assert (body["method"], body["expected"], body["upto"]) == ("upi", "1200.00", "2026-12-02")
    assert any("out of the open till" in text for _k, _t, text in dialogs)


def test_undo_needs_a_reason(screen, qapp, monkeypatch, dialogs):
    s = screen()
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a: ("x", True)))
    s.paid.cellWidget(0, 6).click()
    assert not [c for c in s._svc.calls if c[0] == "undo"]
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a: ("wrong man", True)))
    s.paid.cellWidget(0, 6).click()
    settle(qapp)
    assert ("undo", "x", "wrong man") in s._svc.calls


def test_someone_who_may_only_look_cannot_mark_or_pay(screen):
    s = screen(allowed=(ls.READ,))
    assert s.save_btn.isHidden() and s.add_btn.isHidden() and s.dues.cellWidget(0, 7) is None
    assert not s.lines[0].portion.isEnabled()


def test_a_worker_needs_a_name_a_place_and_a_rate(qapp):
    d = WorkerDialog(None, [{"id": "p1", "name": "Puttur"}])
    assert "name" in d.problem()
    d.name.setText("Ramu")
    assert "rate" in d.problem()
    d.rate.setValue(650)
    d.cycle.setCurrentIndex(1)
    assert d.problem() == "" and d.data()["day_rate"] == "650.00" and d.data()["pay_cycle"] == "weekly"


def test_the_amount_for_a_day():
    assert ls.day_amount("0.5", 600, 50) == Decimal("350.00") and ls.day_amount("0", 600, 50) == Decimal("0.00")


def test_marks_saved_with_a_building_chosen_count_on_it(screen, qapp):
    s = screen()
    assert [s.building.itemData(i) for i in range(s.building.count())] == [None, "b1"]  # closed ones are left out
    s.building.setCurrentIndex(1)
    s.lines[0].portion.setCurrentIndex(s.lines[0].portion.findData("1"))
    s._save_day()
    settle(qapp)
    assert next(c for c in s._svc.calls if c[0] == "mark")[1]["building_id"] == "b1"
    assert "building_id" not in s.lines[0].body("p1", "2026-12-02")


def test_the_month_register_is_asked_for_the_place_and_month_shown(qapp, monkeypatch):
    import ui.labour_screen as screen_module

    asked = []

    class Sales:
        def fetch_and_save_muster(self, place, month):
            asked.append((place, month))
            return "m.pdf"

        def open_pdf(self, path):
            asked.append(path)

    monkeypatch.setattr(screen_module, "SalesService", Sales)
    s = LabourScreen(svc=Svc(), places=Places(), demolition=Demo())
    s.refresh_data()
    wait_for_jobs()
    s.day.setDate(s.day.date().addMonths(0))
    s.register_btn.click()
    assert asked == [("p1", s.day.date().toString("yyyy-MM")), "m.pdf"]
