"""
services/agreement_service.py

Agreements with private parties for a demolition (backend /demolition/agreements) and each
person's own signature picture. A manager drafts; the owner reads, approves and signs.
"""

import tempfile
from pathlib import Path

from services.api_client import APIClient, APIError
from services.session import Session

APPROVE = "demolition:agreement:approve"
SIGNATURE = "people:signature:write"

STATUS_WORDS = {
    "draft": "Draft",
    "pending": "Waiting for the owner's approval",
    "approved": "Approved and signed by the owner. Print it for the other party",
    "signed": "Signed by both sides",
    "cancelled": "Cancelled",
}
EXTENSIONS = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def status_text(a: dict) -> str:
    text = f"{a['number']}  ·  {STATUS_WORDS.get(a['status'], a['status'])}"
    if a.get("return_note"):
        text += f"\nSent back: {a['return_note']}"
    if a.get("approved_by_name"):
        text += f"\nApproved by {a['approved_by_name']} on {(a.get('approved_at') or '')[:10]}"
    if a.get("signed_on"):
        text += f"\nBoth signed on {a['signed_on']}, {len(a['signed_files'])} file(s) of the signed copy"
    if a.get("cancel_reason"):
        text += f"\nCancelled: {a['cancel_reason']}"
    return text


class AgreementService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def _list(self, params: dict) -> list:
        return self._api._get("/demolition/agreements", self._t(), params=params, quiet=True) or []

    def for_building(self, building_id: str) -> list:
        return self._list({"building_id": building_id})

    def waiting(self) -> list:
        return self._list({"status": "pending"})

    def get(self, agreement_id: str) -> dict:
        return self._api._get(f"/demolition/agreements/{agreement_id}", self._t(), quiet=True)

    def start(self, building_id: str) -> dict:
        return self._api._post(f"/demolition/buildings/{building_id}/agreements", self._t(), json={})

    def template(self, building_id: str) -> dict:
        return self._api._get(f"/demolition/buildings/{building_id}/agreement-template", self._t(), quiet=True)

    def rewrite(self, a: dict, title: str, body: str) -> dict:
        return self._api._put(
            f"/demolition/agreements/{a['id']}", self._t(),
            json={"title": title, "body": body, "revision": a["revision"]},
        )

    def act(self, agreement_id: str, what: str, body: dict | None = None) -> dict:
        """what: "submit", "approve", "send-back", "reopen" or "cancel"."""
        return self._api._post(f"/demolition/agreements/{agreement_id}/{what}", self._t(), json=body or {})

    def delete(self, agreement_id: str) -> None:
        self._api._delete_json(f"/demolition/agreements/{agreement_id}", self._t())

    def upload_signed(self, agreement_id: str, path: str, signed_on: str) -> dict:
        return self._api._upload(
            f"/demolition/agreements/{agreement_id}/signed-copy", self._t(), path, fields={"signed_on": signed_on}
        )

    @staticmethod
    def _keep(name: str, data: bytes) -> Path:
        folder = Path(tempfile.gettempdir()) / "vriksha-agreements"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(data)
        return path

    def save_pdf(self, a: dict) -> Path:
        pdf = self._api.get_pdf(f"/demolition/agreements/{a['id']}/pdf", self._t(), "agreement")
        return self._keep(f"{a['number']}.pdf", pdf)

    def save_signed(self, a: dict, index: int) -> Path:
        data = self._api._get_file(f"/demolition/agreements/{a['id']}/signed-copy/{index}", self._t())
        ext = EXTENSIONS.get(a["signed_files"][index], "bin")
        return self._keep(f"{a['number']}-signed-{index + 1}.{ext}", data)

    # ------------------------------------------------------------ own signature
    def signature(self) -> bytes | None:
        """The signature picture, or None when none is uploaded yet."""
        try:
            return self._api._get_file("/demolition/my-signature", self._t())
        except APIError as exc:
            if exc.status_code == 404 and "signature" in str(exc).lower():
                return None
            raise

    def upload_signature(self, path: str) -> None:
        self._api.put_file("/demolition/my-signature", self._t(), path)

    def remove_signature(self) -> None:
        self._api._delete_json("/demolition/my-signature", self._t())
