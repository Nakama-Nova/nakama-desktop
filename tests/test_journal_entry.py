"""Typing an entry into the books: opening balances, a correction, a reversal. Owner only."""

from services.finance_service import FinanceService
from services.session import Session
from ui import finance_screen
from ui.finance_screen import EntryDialog, FinanceScreen
from ui.journal_dialog import JournalDialog

ACCOUNTS = [
    {"code": "1000", "name": "Cash", "is_active": True},
    {"code": "3000", "name": "Owner's capital", "is_active": True},
    {"code": "9999", "name": "Old", "is_active": False},
]
TYPED = {
    "id": "m1", "entry_date": "2026-04-01", "memo": "Opening cash", "kind": "manual", "total": "50000.00",
    "lines": [{"account": "1000", "debit": "50000.00", "credit": "0"}, {"account": "3000", "debit": "0", "credit": "50000.00", "note": "start"}],
}


def fill(d, a=50000, b=50000):
    d.memo.setText("Opening cash")
    for row, code, debit, credit in ((d._rows[0], "1000", a, 0), (d._rows[1], "3000", 0, b)):
        row.account.setCurrentIndex(row.account.findData(code))
        row.debit.setValue(debit)
        row.credit.setValue(credit)


def test_a_balanced_entry_is_sent_with_its_lines(qapp):
    d = JournalDialog(None, ACCOUNTS)
    assert d.problem() == "Say what this entry is, in a few words."
    fill(d)
    assert d.problem() == "" and "Balanced" in d.sums.text()
    body = d.data()
    assert body["memo"] == "Opening cash" and "reason" not in body
    assert [(x["account"], x["debit"], x["credit"]) for x in body["lines"]] == [("1000", "50000.00", None), ("3000", None, "50000.00")]


def test_an_unequal_or_half_filled_entry_is_refused(qapp):
    d = JournalDialog(None, ACCOUNTS)
    fill(d, 50000, 40000)
    assert d.problem() == "Debits and credits must be equal."
    d._rows[1].account.setCurrentIndex(0)
    assert d.problem() == "Choose an account on every line."
    d._rows[1].account.setCurrentIndex(d._rows[1].account.findData("3000"))
    d._rows[1].debit.setValue(1)
    assert d.problem() == "Each line is either a debit or a credit: fill in one of them."


def test_switched_off_accounts_are_not_offered(qapp):
    d = JournalDialog(None, ACCOUNTS)
    assert [d._rows[0].account.itemData(i) for i in range(d._rows[0].account.count())] == ["", "1000", "3000"]


def test_correcting_starts_from_the_entry_and_asks_why(qapp):
    d = JournalDialog(None, ACCOUNTS, TYPED)
    assert d.memo.text() == "Opening cash" and len(d._rows) == 2 and d._rows[1].note.text() == "start"
    assert d.problem() == "Say why it is being corrected."
    d.reason.setText("amount was wrong")
    assert d.problem() == "" and d.data()["reason"] == "amount was wrong"


def test_only_a_typed_in_entry_can_be_corrected_or_reversed(qapp):
    def names(entry, can):
        d = EntryDialog(None, entry, can)
        return [b.text() for b in d.findChildren(finance_screen.IconButton)]
    assert names(TYPED, True) == ["Correct", "Reverse", "Close"]
    assert names(TYPED, False) == ["Close"]
    assert names({**TYPED, "kind": "posting"}, True) == ["Close"]
    assert names({**TYPED, "reversed_by": "x"}, True) == ["Close"]


def test_the_owner_sees_new_entry_and_others_do_not(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["finance:ledger:read"])
    assert not hasattr(FinanceScreen(), "new_btn")
    monkeypatch.setattr(Session, "_allowed", ["*"])
    assert hasattr(FinanceScreen(), "new_btn")


def test_saving_calls_the_server(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    calls = []
    for name in ("post_journal", "edit_entry", "reverse_entry"):
        monkeypatch.setattr(FinanceService, name, lambda self, *a, _n=name: calls.append((_n, a)))
    s = FinanceScreen()
    s._accounts = ACCOUNTS
    monkeypatch.setattr(finance_screen, "run_async", lambda work, done, fail: (work(), None)[1])
    monkeypatch.setattr(finance_screen, "JournalDialog", lambda parent, accounts, entry=None: type("D", (), {"exec": lambda self: True, "data": lambda self: {"memo": "x"}})())
    s._new_entry()
    s._edit_entry(TYPED)
    s._write(lambda: s._svc.reverse_entry("m1", "typed twice"))
    assert calls == [("post_journal", ({"memo": "x"},)), ("edit_entry", ("m1", {"memo": "x"})), ("reverse_entry", ("m1", "typed twice"))]
