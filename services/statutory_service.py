"""
services/statutory_service.py

Statutory pay (backend /statutory): each person's salary structure and a month's PF, ESI and
professional tax. It only works the figures out; nothing is paid or posted from here.
"""

import calendar
from datetime import date

from services.api_client import APIClient
from services.session import Session

READ = "statutory:payroll:read"
WRITE = "statutory:structure:write"

# The states the shop works in or will (a place carries one). The professional tax states come
# from the server; these are what the place form offers and what is used if the list cannot be read.
STATES = ["Andhra Pradesh", "Tamil Nadu", "Karnataka"]
PT_STATES = [("None (no professional tax)", None)] + [(s, s) for s in STATES]

RATE_LABELS = {
    "pf.employee_pct": "PF, employee share (% of PF wage)",
    "pf.employer_total_pct": "PF, employer share (% of PF wage)",
    "pf.eps_pct": "PF pension share (% of the capped wage)",
    "pf.edli_pct": "EDLI (% of the capped wage)",
    "pf.admin_pct": "PF administration (% of PF wage)",
    "pf.wage_ceiling": "PF wage ceiling (monthly)",
    "esi.employee_pct": "ESI, employee share (% of gross)",
    "esi.employer_pct": "ESI, employer share (% of gross)",
    "esi.wage_ceiling": "ESI applies up to a monthly gross of",
}


def month_text(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def days_in(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


class StatutoryService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def rates(self) -> list:
        return self._api._get("/statutory/rates", self._t()) or []

    def pt_states(self) -> list:
        """[{state, half_yearly}] for the states that have professional tax slabs."""
        return self._api._get("/statutory/pt-states", self._t(), quiet=True) or []

    def history(self, user_id: str) -> list:
        """Every structure this person has had, newest first."""
        return self._api._get(f"/statutory/structure/{user_id}", self._t(), quiet=True) or []

    def save_structure(self, user_id: str, data: dict) -> dict:
        return self._api._put(f"/statutory/structure/{user_id}", self._t(), json=data)

    def preview(self, user_id: str, month: str, paid_days=None) -> dict:
        params = {"user_id": user_id, "month": month}
        if paid_days is not None:
            params["paid_days"] = str(paid_days)
        return self._api._get("/statutory/preview", self._t(), params=params, quiet=True)

    def today(self) -> date:
        return date.today()
