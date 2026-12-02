"""Entering statutory figures: usual rates or typed ones, and a state's professional tax table."""

import pytest
from PyQt6.QtCore import QDate

from services import statutory_service as ss
from services.session import Session
from services.statutory_service import StatutoryService
from ui.pt_slabs_dialog import SCHEDULES, PtSlabsDialog, parse_slabs
from ui.statutory_screen import RatesDialog
from ui.workers import wait_for_jobs

RATES = [{"key": "pf.employee_pct", "value": "12.0000"}, {"key": "pf.wage_ceiling", "value": "15000.0000"}]
TAMIL = {
    "state": "Tamil Nadu", "from_date": "2000-01-01", "period_months": 6, "collect_months": [8, 1],
    "slabs": [
        {"min_amount": "0.00", "max_amount": "21000.00", "amount": "0.00", "feb_amount": None},
        {"min_amount": "21000.01", "max_amount": None, "amount": "180.00", "feb_amount": None},
    ],
}


class Svc:
    def __init__(self):
        self.calls = []

    def save_rates(self, since, rates):
        self.calls.append(("rates", since, rates))

    def pt_slabs(self, state):
        return TAMIL if state == "Tamil Nadu" else {"state": state, "slabs": []}

    def save_pt_slabs(self, body):
        self.calls.append(("slabs", body))


def settle(qapp):
    wait_for_jobs()
    qapp.processEvents()


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])


def test_the_usual_figures_are_offered_and_only_changes_are_saved(qapp, owner, dialogs):
    d = RatesDialog(None, RATES, Svc())
    box = d.boxes["pf.wage_ceiling"]
    assert [box.itemText(i) for i in range(box.count())] == ["25000", "15000"] and box.currentText() == "15000"
    assert d.changes() == ({}, "")
    box.setCurrentIndex(0)  # a usual figure, picked
    d.boxes["pf.employee_pct"].setEditText("11.5")  # or typed
    d.from_month.setDate(QDate(2027, 4, 1))
    d._save()
    settle(qapp)
    assert d._svc.calls == [("rates", "2027-04-01", {"pf.employee_pct": "11.5", "pf.wage_ceiling": "25000"})]


@pytest.mark.parametrize("typed,words", [("abc", "number"), ("120", "range"), ("-1", "range"), ("NaN", "range")])
def test_a_figure_that_is_not_one_is_refused(qapp, owner, typed, words):
    d = RatesDialog(None, RATES, Svc())
    d.boxes["pf.employee_pct"].setEditText(typed)
    assert words in d.changes()[1]


def test_without_the_right_the_figures_are_only_shown(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["statutory:payroll:read"])
    d = RatesDialog(None, RATES, Svc())
    assert d.boxes == {} and d.table.item(1, 1).text() == "15000" and not hasattr(d, "save_btn")


def test_typed_rows_become_slabs():
    slabs, problem = parse_slabs([["0", "15,000", "0", ""], ["", "", "", ""], ["15000.01", "", "₹200", "300"]])
    assert problem == "" and slabs[0]["max_amount"] == "15000" and slabs[1] == {"min_amount": "15000.01", "max_amount": None, "amount": "200", "feb_amount": "300"}
    for rows, words in (([["x", "", "1", ""]], "numbers"), ([["0", "", "", ""]], "needed"), ([["0", "", "-5", ""]], "negative"), ([], "at least one")):
        assert words in parse_slabs(rows)[1]


def test_the_saved_table_is_shown_edited_and_sent_back(qapp, owner):
    svc = Svc()
    d = PtSlabsDialog(None, svc, ["Tamil Nadu", "Karnataka"])
    settle(qapp)
    assert d.table.rowCount() == 2 and d.table.item(1, 2).text() == "180"
    assert SCHEDULES[d.schedule.currentIndex()][2] == [8, 1] and not d.months.isEnabled()
    d.table.item(1, 2).setText("200")
    d.from_month.setDate(QDate(2027, 4, 1))
    d._save()
    settle(qapp)
    kind, body = svc.calls[0]
    assert (kind, body["state"], body["from_date"], body["period_months"], body["collect_months"]) == ("slabs", "Tamil Nadu", "2027-04-01", 6, [8, 1])
    assert body["slabs"][1]["amount"] == "200"


def test_a_new_state_can_be_typed_with_its_own_months(qapp, owner):
    d = PtSlabsDialog(None, Svc(), ["Tamil Nadu"])
    settle(qapp)
    d.state.setEditText("Kerala")
    d.load()
    settle(qapp)
    assert d.table.rowCount() == 1 and "No table saved" in d.note.text()
    d.table.item(0, 2).setText("0")
    d.schedule.setCurrentIndex(3)
    assert d.months.isEnabled()
    d.first.setValue(7)
    d.second.setValue(2)
    body, problem = d.body()
    assert problem == "" and body["state"] == "Kerala" and body["collect_months"] == [7, 2]


def test_the_service_uses_the_entry_routes(monkeypatch):
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append(("get", path, params))

        def _put(self, path, token, json=None):
            calls.append(("put", path, json))

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    svc = StatutoryService(Api())
    svc.save_rates("2027-04-01", {"pf.wage_ceiling": "25000"})
    svc.pt_slabs("Tamil Nadu")
    svc.save_pt_slabs({"state": "x"})
    assert calls == [
        ("put", "/statutory/rates", {"from_date": "2027-04-01", "rates": {"pf.wage_ceiling": "25000"}}),
        ("get", "/statutory/pt-slabs", {"state": "Tamil Nadu"}),
        ("put", "/statutory/pt-slabs", {"state": "x"}),
    ]
    assert set(ss.RATE_CHOICES) == set(ss.RATE_LABELS)
