"""Buttons follow the role, older activity lines load a page at a time, long lists are read whole."""

from services.api_client import APIClient
from services.registers_service import RegistersService
from services.session import Session
from ui import activity_screen
from ui.activity_screen import ActivityScreen
from ui.icons import IconButton
from ui import payroll_screen
from ui.purchases_screen import PurchasesScreen


def _signed_in(monkeypatch, *allowed):
    monkeypatch.setattr(Session, "can", classmethod(lambda cls, a, p=None: a in allowed))


def _buttons(widget):
    return len(widget.findChildren(IconButton))


def test_confirm_and_cancel_are_offered_only_to_those_who_may(qapp, monkeypatch):
    screen = PurchasesScreen()
    pending = {"id": "p1", "status": "pending"}
    _signed_in(monkeypatch, "purchases:purchase:read")
    assert _buttons(screen._actions(pending)) == 1  # view only
    _signed_in(monkeypatch, "purchases:purchase:confirm", "purchases:purchase:cancel")
    assert _buttons(screen._actions(pending)) == 3
    assert _buttons(screen._actions({"id": "p2", "status": "cancelled"})) == 1


class FakeLog:
    def __init__(self):
        self.asked = []

    def lines(self, day, user_id=None, q=None, limit=500, offset=0):
        self.asked.append(offset)
        line = {"at": "2026-12-01T10:00:00Z", "action": "x", "status": 200, "method": "POST", "path": "/x"}
        return [line] * (limit if offset == 0 else 3)


class Nobody:
    def users(self):
        return []

    def places(self):
        return []


def test_older_activity_lines_are_added_below(qapp, monkeypatch):
    monkeypatch.setattr(activity_screen, "LIMIT", 5)
    monkeypatch.setattr(activity_screen, "load_async", lambda _s, work, done: done(work()))
    log = FakeLog()
    screen = ActivityScreen(log, Nobody(), Nobody())
    screen.refresh_data()
    assert screen.table.rowCount() == 5 and not screen.older_btn.isHidden()
    screen._older()
    assert screen.table.rowCount() == 8 and screen.older_btn.isHidden()
    assert log.asked == [0, 5]


def test_machines_are_read_past_the_first_page(monkeypatch):
    api = APIClient()
    rows = [{"id": i} for i in range(450)]
    monkeypatch.setattr(
        api, "_get", lambda path, token, params=None, quiet=False: rows[params["offset"] :][: params["limit"]]
    )
    assert len(RegistersService(api).machines()) == 450


class FakeMoney:
    def __init__(self):
        self.voided = []

    def advances(self, user_id):
        return [{"id": "a1", "given_on": "2026-12-01", "amount": "500.00", "notes": None}]

    def void_advance(self, advance_id, why):
        self.voided.append((advance_id, why))


def test_only_the_owner_is_offered_the_pay_voids(qapp, monkeypatch):
    _signed_in(monkeypatch, "payroll:payment:create")
    screen = payroll_screen.PayrollScreen()
    assert not hasattr(screen, "void_btn") and not hasattr(screen, "advances_btn")
    _signed_in(monkeypatch, "payroll:payment:create", "payroll:payment:void", "payroll:advance:void")
    screen = payroll_screen.PayrollScreen()
    assert screen.void_btn and screen.advances_btn


def test_a_wrong_advance_is_voided_with_a_reason(qapp, monkeypatch):
    monkeypatch.setattr(payroll_screen, "ask_why", lambda *_: "typed twice")
    monkeypatch.setattr(payroll_screen, "run_async", lambda work, done, failed: done(work()))
    svc = FakeMoney()
    d = payroll_screen.AdvancesDialog(None, svc, {"user_id": "u1", "full_name": "Ravi"})
    d.table.setCurrentCell(0, 0)
    d._void()
    assert svc.voided == [("a1", "typed twice")] and d.changed
