"""Loans: money borrowed, its interest, paying it back and undoing a wrong entry."""

import pytest
from PyQt6.QtCore import QDate

from services import loan_service as ls
from services.session import Session
from ui import loans_screen
from ui.loans_screen import LoanDetailDialog, LoanDialog, LoansScreen, RepayDialog
from ui.workers import wait_for_jobs

REPAID = {"id": "r1", "paid_on": "2026-11-01", "principal": "20000.00", "interest": "6000.00", "method": "upi", "note": None}
LOAN = {
    "id": "l1", "lender_name": "Lakshmi", "source": "relative", "taken_on": "2026-08-01", "amount": "100000.00", "method": "cash",
    "interest_type": "simple", "rate": "2.000", "rate_basis": "per_100_month", "compound_every": 12, "months": 10,
    "gold_grams": None, "reference": None, "note": "for the building", "repaid": "20000.00", "interest_paid": "6000.00",
    "owed": "80000.00", "interest_due": "1600.00", "total_due": "81600.00", "due_on": "2027-06-01",
    "interest_for_term": "20000.00", "total_for_term": "120000.00", "repayments": [REPAID],
}
GOLD = {
    **LOAN, "id": "l2", "lender_name": "Town bank", "source": "gold", "interest_type": "compound", "rate": "9.000",
    "rate_basis": "percent_year", "gold_grams": "48.250", "reference": "P-1182", "repaid": "0.00", "interest_paid": "0.00",
    "owed": "50000.00", "amount": "50000.00", "interest_due": "-100.00", "total_due": "49900.00", "due_on": None,
    "months": None, "repayments": [],
}


class Svc:
    def __init__(self):
        self.calls = []

    def loans(self, as_of=None, include_undone=False):
        self.calls.append(("loans", as_of, include_undone))
        return [LOAN, GOLD]

    def quote(self, body):
        self.calls.append(("quote", body))
        return {"due_on": "2027-10-05", "interest_a_month": "2000.00", "interest": "20000.00", "total": "120000.00"}

    def borrow(self, body):
        self.calls.append(("borrow", body))

    def repay(self, loan_id, body):
        self.calls.append(("repay", loan_id, body))

    def undo_loan(self, loan_id, why):
        self.calls.append(("undo", loan_id, why))

    def undo_repayment(self, row_id, why):
        self.calls.append(("undo_repayment", row_id, why))


def settle(qapp):
    for _ in range(3):
        wait_for_jobs()
        qapp.processEvents()


@pytest.fixture
def screen(qapp, monkeypatch):
    def build(allowed=("*",)):
        monkeypatch.setattr(Session, "_allowed", list(allowed))
        s = LoansScreen(Svc())
        s.refresh_data()
        settle(qapp)
        return s

    return build


def row(table, r):
    return [table.item(r, c).text() if table.item(r, c) else "" for c in range(table.columnCount())]


def test_rates_read_the_way_people_say_them():
    assert ls.rate_words(LOAN) == "₹2 per 100 a month"
    assert ls.rate_words(GOLD) == "9% a year, compound"
    assert ls.rate_words({"interest_type": "none"}) == "No interest"


def test_the_list_shows_what_is_owed_and_the_totals(screen):
    s = screen()
    first = row(s.table, 0)
    assert first[:3] == ["Lakshmi", "Relative", "01 Aug 2026"]
    assert "80,000" in first[4] and "1,600" in first[5] and "81,600" in first[6]
    assert first[7] == "01 Jun 2027"
    assert "paid ahead" in row(s.table, 1)[5]
    assert "1,30,000" in s.totals.text() and "1,31,500" in s.totals.text()


def test_a_reader_sees_loans_but_cannot_change_them(screen):
    s = screen(allowed=("finance:ledger:read",))
    assert s.add_btn.isHidden() and s.table.cellWidget(0, 8) is None


def test_a_new_loan_is_sent_with_its_terms(qapp):
    d = LoanDialog(None, Svc())
    assert d.problem() == "Enter who the money is from."
    d.lender.setText("Ravi")
    d.amount.setValue(100000)
    d.interest.setCurrentIndex(d.interest.findData("simple"))
    assert d.problem() == "Enter the rate."
    d.rate.setValue(2)
    d.months.setValue(10)
    settle(qapp)
    body = d.data()
    assert (body["lender_name"], body["amount"], body["interest_type"], body["rate"], body["rate_basis"], body["months"]) == (
        "Ravi", "100000.00", "simple", "2.000", "per_100_month", 10,
    )
    assert body["gold_grams"] is None
    assert "1,20,000" in d.cost.text()


def test_without_interest_no_rate_is_sent_and_gold_keeps_the_pledge(qapp):
    d = LoanDialog(None, Svc())
    d.lender.setText("Town bank")
    d.amount.setValue(5000)
    assert (d.data()["rate"], d.data()["months"]) == ("0", None)
    assert d.gold_grams.isHidden()
    d.source.setCurrentIndex(d.source.findData("gold"))
    assert not d.gold_grams.isHidden()
    d.gold_grams.setValue(48.25)
    d.reference.setText("P-1182")
    assert (d.data()["gold_grams"], d.data()["reference"]) == ("48.250", "P-1182")


def test_paying_back_starts_with_the_interest_due(qapp):
    d = RepayDialog(None, Svc(), LOAN)
    settle(qapp)
    assert d.interest.value() == 1600.0 and d.principal.value() == 0
    d.principal.setValue(90000)
    assert d.problem() == "Only ₹80,000.00 of the principal is still owed."
    d.principal.setValue(10000)
    body = d.data()
    assert (body["principal"], body["interest"], body["method"]) == ("10000.00", "1600.00", "cash")


def test_a_payment_date_cannot_be_before_the_loan(qapp):
    d = RepayDialog(None, Svc(), LOAN)
    assert d.day.minimumDate() == QDate(2026, 8, 1) and d.day.maximumDate() == QDate.currentDate()


def test_the_details_list_payments_and_undo_asks_why(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    svc, asked = Svc(), []
    d = LoanDetailDialog(None, svc, LOAN, lambda: asked.append("again"))
    assert row(d.table, 0)[0] == "01 Nov 2026" and "for the building" in d.about.text()
    assert not d.undo_loan_btn.isEnabled()  # payments first
    monkeypatch.setattr(loans_screen, "ask_why", lambda *_a: "typed wrong")
    d._undo_repayment(REPAID)
    settle(qapp)
    assert ("undo_repayment", "r1", "typed wrong") in svc.calls and asked == ["again"]


def test_editing_starts_from_the_loan_and_sends_all_of_it(qapp):
    d = LoanDialog(None, Svc(), GOLD)
    settle(qapp)
    body = d.data()
    for key in ("lender_name", "source", "taken_on", "method", "interest_type", "rate_basis", "compound_every", "months", "note", "reference"):
        assert body[key] == GOLD[key], key
    assert (body["amount"], body["rate"], body["gold_grams"]) == ("50000.00", "9.000", "48.250")
    assert d.problem() == "" and d.windowTitle() == "Correct the loan"


def test_each_loan_has_edit_even_when_nothing_is_due(screen, monkeypatch):
    from ui.icons import IconButton

    s = screen()
    cell = s.table.cellWidget(0, 8)
    assert [b.text() for b in cell.findChildren(IconButton)] == ["Edit", "Pay back", "Delete"]
    done = {**LOAN, "owed": "0.00", "total_due": "0.00"}
    s._show([done])
    cell = s.table.cellWidget(0, 8)
    assert [b.text() for b in cell.findChildren(IconButton)] == ["Edit", "Delete"]


def test_saving_an_edit_calls_the_server(screen, qapp, monkeypatch):
    s = screen()
    s._svc.update = lambda loan_id, body: s._svc.calls.append(("update", loan_id, body["lender_name"]))
    monkeypatch.setattr(LoanDialog, "exec", lambda self: True)
    s._edit(LOAN)
    settle(qapp)
    assert ("update", "l1", "Lakshmi") in s._svc.calls


def test_delete_asks_why_and_refuses_a_loan_with_payments(screen, qapp, monkeypatch):
    s = screen()
    told = []
    monkeypatch.setattr(loans_screen.QMessageBox, "information", lambda *a: told.append(a[2]))
    monkeypatch.setattr(loans_screen, "ask_why", lambda *_a: "entered twice")
    s._delete(LOAN)  # has a payment
    assert "undo them first" in told[0] and not any(c[0] == "undo" for c in s._svc.calls)
    s._delete(GOLD)
    settle(qapp)
    assert ("undo", "l2", "entered twice") in s._svc.calls
    s._svc.calls.clear()
    monkeypatch.setattr(loans_screen, "ask_why", lambda *_a: "")  # changed their mind
    s._delete(GOLD)
    settle(qapp)
    assert not any(c[0] == "undo" for c in s._svc.calls)
