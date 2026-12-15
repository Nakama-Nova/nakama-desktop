"""
services/tasks_service.py

The staff task board. A team is a person and everyone who reports to them, so the filters and
the manager view come from the reporting chart (GET /team/tree), not from a separate setup.
Cards with kind "job" mirror production jobs and are changed in Production, never here.
"""

from services.api_client import APIClient
from services.session import Session

BASE = "/tasks"
WORK = "tasks:task:work"
COLUMNS = ["todo", "in_progress", "blocked", "review", "done"]


class TasksService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def board(self, person: str | None = None, team: str | None = None, done_days: int | None = None) -> dict:
        params = {k: v for k, v in (("person", person), ("team", team), ("done_days", done_days)) if v}
        return self._api._get(f"{BASE}/board", self._t(), params=params or None)

    def summary(self) -> list:
        return self._api._get(f"{BASE}/summary", self._t()) or []

    def tree(self) -> list:
        return self._api._get("/team/tree", self._t()) or []

    def task(self, task_id: str) -> dict:
        return self._api._get(f"{BASE}/{task_id}", self._t())

    def create(self, data: dict) -> dict:
        return self._api._post(BASE, self._t(), json=data)

    def change(self, task_id: str, changes: dict) -> dict:
        """Only what changes."""
        return self._api._patch(f"{BASE}/{task_id}", self._t(), json=changes)

    def comment(self, task_id: str, note: str) -> dict:
        return self._api._post(f"{BASE}/{task_id}/comments", self._t(), json={"note": note})


def flatten(nodes: list) -> list[dict]:
    """The reporting chart as a flat list, each person with their depth (0 = top)."""
    out: list[dict] = []

    def walk(items, depth):
        for n in items:
            out.append({**{k: v for k, v in n.items() if k != "reports"}, "depth": depth})
            walk(n.get("reports") or [], depth + 1)

    walk(nodes, 0)
    return out
