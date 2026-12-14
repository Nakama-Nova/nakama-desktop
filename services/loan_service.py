"""
services/loan_service.py

Money borrowed (backend /finance/loans): from relatives and friends, against gold, from a bank
or a financier; its interest, and paying it back. Whoever reads the ledger reads these; only
the owner records or undoes them. The server counts the interest.
"""

from decimal import Decimal

from services.api_client import APIClient
from services.i18n import tr
from services.session import Session

READ = "finance:ledger:read"
WRITE = "finance:ledger:write"

SOURCES = [("Relative", "relative"), ("Friend", "friend"), ("Gold loan", "gold"), ("Bank", "bank"), ("Financier", "finance"), ("Other", "other")]
INTEREST = [("No interest", "none"), ("Simple interest", "simple"), ("Compound interest", "compound")]
BASIS = [("Rupees per 100 a month", "per_100_month"), ("Percent a year", "percent_year")]
COMPOUND = [("Every month", 1), ("Every 3 months", 3), ("Every 6 months", 6), ("Every year", 12)]
METHODS = [("Cash", "cash"), ("UPI", "upi"), ("Bank", "bank"), ("Cheque", "cheque")]
AREAS = [
    ("Demolition", "demolition"), ("Timber", "timber"), ("Wood carving, arts and crafts", "carving"),
    ("Furniture and shop", "furniture"), ("Other", "other"),
]


def d(v) -> Decimal:
    return Decimal(str(v or 0))


def rate_words(loan: dict) -> str:
    """The rate the way people say it."""
    if loan.get("interest_type", "none") == "none":
        return tr("No interest")
    rate = f"{d(loan['rate']).normalize():f}"
    words = tr("₹{0} per 100 a month" if loan["rate_basis"] == "per_100_month" else "{0}% a year").format(rate)
    return tr("{0}, compound").format(words) if loan["interest_type"] == "compound" else words


def by_area(loans: list) -> list:
    """(area label, amount) used from these loans, in the order of AREAS; unused areas left out."""
    totals = {v: sum((d(x.get("used_by_area", {}).get(v)) for x in loans), Decimal(0)) for _l, v in AREAS}
    return [(label, totals[v]) for label, v in AREAS if totals[v]]


class LoanService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def loans(self, as_of: str | None = None, include_undone: bool = False) -> list:
        params = {}
        if as_of:
            params["as_of"] = as_of
        if include_undone:
            params["include_voided"] = "true"
        return self._api._get("/finance/loans", self._t(), params=params or None, quiet=True) or []

    def quote(self, body: dict) -> dict:
        return self._api._post("/finance/loans/quote", self._t(), json=body, quiet=True)

    def borrow(self, body: dict) -> dict:
        return self._api._post("/finance/loans", self._t(), json=body)

    def update(self, loan_id: str, body: dict) -> dict:
        return self._api._put(f"/finance/loans/{loan_id}", self._t(), json=body)

    def repay(self, loan_id: str, body: dict) -> dict:
        return self._api._post(f"/finance/loans/{loan_id}/repayments", self._t(), json=body)

    def undo_loan(self, loan_id: str, why: str) -> dict:
        return self._api._post(f"/finance/loans/{loan_id}/void", self._t(), json={"reason": why})

    def undo_repayment(self, repayment_id: str, why: str) -> dict:
        return self._api._post(f"/finance/loans/repayments/{repayment_id}/void", self._t(), json={"reason": why})

    def add_use(self, loan_id: str, body: dict) -> dict:
        return self._api._post(f"/finance/loans/{loan_id}/uses", self._t(), json=body)

    def undo_use(self, use_id: str, why: str) -> dict:
        return self._api._post(f"/finance/loans/uses/{use_id}/void", self._t(), json={"reason": why})
