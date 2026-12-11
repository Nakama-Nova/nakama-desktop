"""
services/estimate_service.py

Estimates for walk-in enquiries (backend /estimates): timber, furniture, carving and
demolition. The server does the adding up; owner and manager only, as costs show.
"""

from services.api_client import APIClient
from services.session import Session

READ = "sales:estimate:read"
WRITE = "sales:estimate:write"

KINDS = [("Furniture", "furniture"), ("Carving", "carving"), ("Timber", "timber"), ("Demolition", "demolition")]
SECTIONS = [
    ("Wood", "wood"), ("Labour", "labour"), ("Carving", "carving"), ("Hardware", "hardware"), ("Finish", "finish"),
    ("Transport", "transport"), ("Machine", "machine"), ("Permit", "permit"), ("Other", "other"),
]
RECOVERED = ("Recovered material", "recovered")  # demolition only: what it will sell for
CLIENTS = [("Private", "private"), ("Government", "government")]
STATUS_WORDS = {"open": "Open", "accepted": "Accepted", "rejected": "Rejected"}


class EstimateService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def estimates(self) -> list:
        return self._api._get_all("/estimates", self._t(), max_rows=500, quiet=True)

    def save(self, body: dict, estimate_id: str | None = None) -> dict:
        if estimate_id:
            return self._api._put(f"/estimates/{estimate_id}", self._t(), json=body)
        return self._api._post("/estimates", self._t(), json=body)

    def quotation(self, estimate_id: str) -> dict:
        return self._api._post(f"/estimates/{estimate_id}/quotation", self._t(), json={})

    def accept(self, estimate_id: str, body: dict) -> dict:
        return self._api._post(f"/estimates/{estimate_id}/accept", self._t(), json=body)

    def reject(self, estimate_id: str) -> dict:
        return self._api._post(f"/estimates/{estimate_id}/reject", self._t(), json={})

    def places(self) -> list:
        return self._api._get("/plant-units/", self._t(), quiet=True) or []
