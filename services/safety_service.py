"""
services/safety_service.py

The accident register: record an injury, near miss or damage, add what was done after,
close it and print the register. Lines are never deleted. The server decides who may.
"""

from services.api_client import APIClient
from services.session import Session

READ, WRITE = "safety:incident:read", "safety:incident:write"
KINDS = [("Injury", "injury"), ("Near miss (nobody hurt)", "near_miss"), ("Damage to property", "property_damage"), ("Other", "other")]
SEVERITIES = [("No harm", "none"), ("First aid on site", "first_aid"), ("Medical care", "medical"), ("Taken to hospital", "hospital"), ("Fatal", "fatal")]
ROLES = ["Staff", "Casual labour", "Visitor", "Other"]


class SafetyService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def incidents(self, status: str | None = None) -> list:
        return self._api._get("/safety/incidents", self._t(), params={"status": status}) or []

    def record(self, data: dict) -> dict:
        return self._api._post("/safety/incidents", self._t(), json=data)

    def update(self, incident_id: str, data: dict) -> dict:
        return self._api._patch(f"/safety/incidents/{incident_id}", self._t(), json=data)
