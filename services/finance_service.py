"""
services/finance_service.py

The finance ledger, read-only: profit and loss, balance sheet, trial balance, the chart of
accounts, an account's ledger, the journal entries and whether the ledger agrees with the
profit report. Owner, manager and the accountant (the CA) read; the balance sheet is for the
owner and the accountant. The owner also types in an entry (opening balances, money put in or
taken out, a correction), edits one they typed, or reverses one. Records from sales, loans and
so on post by themselves and are corrected at their own screen.

Every call is `quiet`: a screen shows its own message instead of a general error pop-up.
"""

from datetime import date

from services.api_client import APIClient
from services.session import Session


def _iso(d) -> str | None:
    return d.isoformat() if isinstance(d, date) else (d or None)


class FinanceService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _get(self, path: str, **params):
        params = {k: v for k, v in params.items() if v not in (None, "")}
        return self._api._get(path, Session.get_token(), params=params or None, quiet=True)

    def accounts(self) -> list:
        return self._get("/finance/accounts") or []

    def trial_balance(self, as_of=None) -> dict:
        return self._get("/finance/trial-balance", as_of=_iso(as_of)) or {}

    def profit_and_loss(self, date_from=None, date_to=None) -> dict:
        return self._get("/finance/profit-and-loss", **{"from": _iso(date_from), "to": _iso(date_to)}) or {}

    def balance_sheet(self, as_of=None) -> dict:
        return self._get("/finance/balance-sheet", as_of=_iso(as_of)) or {}

    def ledger(self, code: str, date_from=None, date_to=None) -> dict:
        return self._get(f"/finance/ledger/{code}", **{"from": _iso(date_from), "to": _iso(date_to)}) or {}

    def history(self) -> list:
        return self._get("/finance/history", limit=200) or []

    def entries(self, date_from=None, date_to=None, kind=None, limit: int = 50, offset: int = 0) -> list:
        return (
            self._get(
                "/finance/entries",
                **{"from": _iso(date_from), "to": _iso(date_to)},
                kind=kind,
                limit=limit,
                offset=offset,
            )
            or []
        )

    def reconciliation(self, date_from=None, date_to=None) -> dict:
        return self._get("/finance/reconciliation", **{"from": _iso(date_from), "to": _iso(date_to)}) or {}

    def closing(self) -> dict:
        return self._get("/finance/closing") or {}

    # ---- the owner types in the books; each call raises on a refusal so the dialog can say why
    def post_journal(self, body: dict) -> dict:
        return self._api._post("/finance/journal", Session.get_token(), json=body)

    def edit_entry(self, entry_id: str, body: dict) -> dict:
        return self._api._put(f"/finance/entries/{entry_id}", Session.get_token(), json=body)

    def reverse_entry(self, entry_id: str, reason: str) -> dict:
        return self._api._post(f"/finance/entries/{entry_id}/reverse", Session.get_token(), json={"reason": reason})

    def export_trial_balance_csv(self, as_of=None) -> bytes:
        params = {"as_of": _iso(as_of)} if _iso(as_of) else None
        return self._api._get_file("/finance/export/trial-balance", Session.get_token(), params=params)

    def export_ledger_csv(self, code: str, date_from=None, date_to=None) -> bytes:
        params = {k: v for k, v in {"from": _iso(date_from), "to": _iso(date_to)}.items() if v}
        return self._api._get_file(f"/finance/export/ledger/{code}", Session.get_token(), params=params or None)

