"""
services/production_service.py

Workshop production jobs (backend /production), and the yard timber that went into each.
"""

from services.api_client import APIClient
from services.session import Session

CREATE = "production:job:create"
RUN = "production:job:run"
CANCEL = "production:job:cancel"

STATUS_LABEL = {"pending": "Not started", "in_progress": "In progress", "completed": "Finished", "cancelled": "Cancelled"}
OPEN = ("pending", "in_progress")


def what(job: dict) -> str:
    return job.get("custom_desc") or job.get("item_name") or "-"


class ProductionService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def jobs(self) -> list:
        return self._api._get("/production/jobs", self._t(), params={"limit": 100}) or []

    def create(self, data: dict) -> dict:
        return self._api._post("/production/jobs", self._t(), json=data, quiet=True)

    def start(self, job_id: str) -> dict:
        return self._api._patch(f"/production/jobs/{job_id}/start", self._t())

    def complete(self, job_id: str, quantity: int) -> dict:
        return self._api._patch(f"/production/jobs/{job_id}/complete", self._t(), json={"produced_quantity": quantity})

    def cancel(self, job_id: str, reason: str) -> dict:
        return self._api._post(f"/production/jobs/{job_id}/cancel", self._t(), json={"reason": reason}, quiet=True)

    def designs(self, job_id: str) -> list:
        return self._api._get(f"/production/jobs/{job_id}/designs", self._t()) or []

    def design_image(self, job_id: str, design_id: str) -> bytes:
        return self._api._get_file(f"/production/jobs/{job_id}/designs/{design_id}/image", self._t())

    def wood(self, job_id: str) -> dict:
        return self._api._get(f"/production/jobs/{job_id}/timber", self._t())

    def give_back(self, lot_id: str, job_id: str, pieces: int) -> dict:
        return self._api._post(f"/timber/lots/{lot_id}/return-from-job", self._t(), json={"job_id": job_id, "pieces": pieces}, quiet=True)
