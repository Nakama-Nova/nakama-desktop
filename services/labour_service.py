"""
services/labour_service.py

Coolies (backend /labour): the workers, the day's sheet, what is owed and paying it.
"""

from decimal import Decimal

from services.api_client import APIClient
from services.session import Session

READ = "labour:casual:read"
MARK = "labour:casual:mark"
WRITE = "labour:casual:write"
PAY = "labour:casual:pay"

CYCLES = [("Paid daily", "daily"), ("Paid weekly", "weekly")]
# what part of a day was worked; "0" takes the mark off
PORTIONS = [("—", "0"), ("Half day", "0.5"), ("Full day", "1"), ("Day and a half", "1.5"), ("Double", "2")]
METHODS = [("Cash", "cash"), ("UPI", "upi"), ("Bank", "bank")]


def d(v) -> Decimal:
    return Decimal(str(v or 0))


def day_amount(portion, rate, extra) -> Decimal:
    return (d(rate) * d(portion) + d(extra)).quantize(Decimal("0.01")) if d(portion) > 0 else Decimal("0.00")


class LabourService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def workers(self, include_off: bool = False) -> list:
        return self._api._get("/labour/workers", self._t(), params={"all": "true"} if include_off else None, quiet=True) or []

    def save_worker(self, data: dict, worker_id: str | None = None) -> dict:
        if worker_id:
            return self._api._put(f"/labour/workers/{worker_id}", self._t(), json=data)
        return self._api._post("/labour/workers", self._t(), json=data)

    def sheet(self, place_id: str, day: str) -> list:
        return self._api._get("/labour/sheet", self._t(), params={"place_id": place_id, "date": day}, quiet=True) or []

    def mark(self, data: dict):
        return self._api._put("/labour/days", self._t(), json=data)

    def dues(self) -> list:
        return self._api._get("/labour/dues", self._t(), quiet=True) or []

    def pay(self, data: dict) -> dict:
        return self._api._post("/labour/payments", self._t(), json=data)

    def payments(self) -> list:
        return self._api._get("/labour/payments", self._t(), quiet=True) or []

    def undo(self, payment_id: str, why: str) -> dict:
        return self._api._post(f"/labour/payments/{payment_id}/void", self._t(), json={"reason": why})
