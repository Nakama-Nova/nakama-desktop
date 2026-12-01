"""
services/till_service.py

The counter's till: open a shift with the float you counted, take cash in and out, see the
X-report, close with the cash you counted and get the Z-report (backend /pos/sessions).
Calls are quiet: the till screen shows the server's own reason (a difference needs a note,
a till is already open) instead of the general error pop-up.
"""

from decimal import Decimal

from services.api_client import APIClient
from services.session import Session

OPEN_ACTION = "pos:till:open"
CASH_ACTION = "pos:till:cash_move"
MANAGE_ACTION = "pos:till:manage"

# Notes and coins a drawer holds, largest first (the close dialog counts these).
DENOMINATIONS = ["500", "200", "100", "50", "20", "10", "5", "2", "1"]


def count_total(counts: dict) -> Decimal:
    """What a count by denomination adds up to ({"500": 3} -> 1500)."""
    return sum((Decimal(k) * int(v) for k, v in counts.items()), Decimal("0"))


class TillService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def current(self, place_id: str) -> dict | None:
        """The open till at a place, or None."""
        return self._api._get(
            "/pos/sessions/current", self._t(), params={"plant_unit_id": place_id}, quiet=True
        )

    def open(self, place_id: str, opening_float) -> dict:
        body = {"plant_unit_id": place_id, "opening_float": str(opening_float)}
        return self._api._post("/pos/sessions", self._t(), json=body, quiet=True)

    def get(self, session_id: str) -> dict:
        return self._api._get(f"/pos/sessions/{session_id}", self._t(), quiet=True)

    def cash(self, session_id: str, kind: str, amount, reason: str) -> dict:
        body = {"kind": kind, "amount": str(amount), "reason": reason}
        return self._api._post(f"/pos/sessions/{session_id}/cash", self._t(), json=body, quiet=True)

    def close(self, session_id: str, counted, breakdown: dict | None, note: str | None) -> dict:
        body = {"counted_cash": str(counted), "count_breakdown": breakdown or None, "note": note or None}
        return self._api._post(f"/pos/sessions/{session_id}/close", self._t(), json=body, quiet=True)

    def history(self, place_id: str | None = None, limit: int = 30) -> list:
        params = {"limit": limit}
        if place_id:
            params["plant_unit_id"] = place_id
        return self._api._get("/pos/sessions", self._t(), params=params, quiet=True) or []
