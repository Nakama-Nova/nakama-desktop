"""
services/statutory_service.py

Statutory pay (backend /statutory): each person's salary structure and a month's PF, ESI and
professional tax. It only works the figures out; nothing is paid or posted from here.
"""

import calendar
from datetime import date
from pathlib import Path

from services.api_client import APIClient
from services.session import Session

READ = "statutory:payroll:read"
WRITE = "statutory:structure:write"
RATES = "statutory:rates:write"  # change the figures themselves (the owner)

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


# The usual figures offered for each rate; any other can be typed. The accountant confirms.
RATE_CHOICES = {
    "pf.employee_pct": ["12", "10"],
    "pf.employer_total_pct": ["12", "10"],
    "pf.eps_pct": ["8.33"],
    "pf.edli_pct": ["0.5"],
    "pf.admin_pct": ["0.5"],
    "pf.wage_ceiling": ["25000", "15000"],
    "esi.employee_pct": ["0.75"],
    "esi.employer_pct": ["3.25"],
    "esi.wage_ceiling": ["21000"],
}


GENDERS = [("Not set", None), ("Female", "female"), ("Male", "male"), ("Other", "other")]
MARITAL = [("Not set", None), ("Single", "single"), ("Married", "married"), ("Widowed", "widowed"), ("Divorced", "divorced")]
DETAILS = [
    ("date_of_birth", "Date of birth", "date?"), ("gender", "Gender", "choice", GENDERS),
    ("father_or_spouse", "Father's or spouse's name", "text"), ("marital_status", "Marital status", "choice", MARITAL),
    ("aadhaar_last4", "Aadhaar: last 4 digits only", "text"), ("pan", "PAN", "text"),
    ("uan", "PF number (UAN), if they have one", "text"), ("esi_number", "ESI number, if they have one", "text"),
    ("bank_account_number", "Bank account number", "text"), ("ifsc", "IFSC", "text"),
    ("nominee_name", "Nominee", "text"), ("nominee_relation", "Nominee's relation", "text"),
    ("nominee_date_of_birth", "Nominee's date of birth", "date?"),
]
PART_TIME_NOTE = (
    "Part-time: PF and ESI are left switched off for a new structure. Check this with your accountant: "
    "the PF and ESI laws can cover part-time and casual workers once the business has enough employees."
)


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

    def save_rates(self, from_date: str, rates: dict) -> list:
        """New figures from the 1st of a month: {"pf.wage_ceiling": "25000", ...}."""
        return self._api._put("/statutory/rates", self._t(), json={"from_date": from_date, "rates": rates})

    def pt_slabs(self, state: str) -> dict:
        return self._api._get("/statutory/pt-slabs", self._t(), params={"state": state}, quiet=True) or {}

    def save_pt_slabs(self, body: dict) -> dict:
        return self._api._put("/statutory/pt-slabs", self._t(), json=body)

    def details(self, user_id: str) -> dict:
        """The joining details PF, ESI and tax papers need, with what is still missing."""
        return self._api._get(f"/statutory/details/{user_id}", self._t(), quiet=True) or {}

    def save_details(self, user_id: str, data: dict) -> dict:
        return self._api._put(f"/statutory/details/{user_id}", self._t(), json=data)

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

    def month_files(self, month: str) -> dict:
        """What the month's ESI and PF upload files will hold, and who is left out."""
        return self._api._get("/statutory/files", self._t(), params={"month": month}, quiet=True)

    def save_file(self, kind: str, month: str, path: str) -> Path:
        """kind: "esi" (a CSV sheet) or "pf" (the ECR text file)."""
        body = self._api._get_file(f"/statutory/files/{kind}?month={month}", self._t())
        out = Path(path)
        out.write_bytes(body)
        return out

    def today(self) -> date:
        return date.today()
