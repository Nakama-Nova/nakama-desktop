"""
services/letters_service.py

Official letters (quotation, order confirmation with advance receipt, purchase receipt,
completion certificate): issue, list, void and fetch the PDF. The server numbers each
letter once and decides who may issue and see which kind; the roles here only decide
which buttons to show.
"""

import tempfile
from pathlib import Path

from services.api_client import APIClient
from services.session import Session

CUSTOMER_KINDS = [
    ("Quotation", "quotation"),
    ("Order confirmation and advance receipt", "order_confirmation"),
    ("Purchase receipt (bought piece)", "purchase_receipt"),
    ("Purchase order (to a supplier)", "purchase_order"),
    ("Certificate of completion", "completion_certificate"),
]
STAFF_KINDS = [
    ("Offer letter (staff)", "offer_letter"),
    ("Payslip (staff)", "payslip"),
    ("Experience and relieving letter (staff)", "experience_letter"),
    ("Appointment letter (staff)", "appointment_letter"),
    ("Salary certificate (staff)", "salary_certificate"),
    ("Salary revision letter (staff)", "salary_revision"),
    ("Warning letter (staff)", "warning_letter"),
    ("ESI and PF joining details (staff)", "registration_details"),
    ("Resignation acceptance letter (staff)", "resignation_acceptance"),
    ("Exit checklist (staff)", "exit_checklist"),
    ("Full and final settlement (staff)", "final_settlement"),
]
KINDS = CUSTOMER_KINDS + STAFF_KINDS
CUSTOMER_KIND_SET = {value for _label, value in CUSTOMER_KINDS}
STAFF_KIND_SET = {value for _label, value in STAFF_KINDS}
KIND_WORDS = {value: label for label, value in KINDS}
KIND_SHORT = {
    "quotation": "Quotation",
    "order_confirmation": "Order confirmation",
    "purchase_receipt": "Purchase receipt",
    "purchase_order": "Purchase order",
    "completion_certificate": "Certificate",
    "offer_letter": "Offer letter",
    "payslip": "Payslip",
    "experience_letter": "Experience letter",
    "appointment_letter": "Appointment",
    "salary_certificate": "Salary certificate",
    "salary_revision": "Salary revision",
    "warning_letter": "Warning",
    "registration_details": "ESI and PF details",
    "resignation_acceptance": "Resignation accepted",
    "exit_checklist": "Exit checklist",
    "final_settlement": "Final settlement",
}
LETTERHEAD_FIELDS = [
    ("name", "Name"),
    ("tagline", "Tagline"),
    ("address", "Address"),
    ("phone", "Phone"),
    ("email", "Email"),
    ("gstin", "GSTIN (leave empty until registered)"),
    ("signatory_name", "Signed by"),
    ("signatory_title", "Title"),
    ("footer_note", "Footer line"),
]


def may_issue(kind: str) -> bool:
    return Session.can(f"letters:{kind}:issue")


class LettersService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def letters(self, kind=None, status=None, search=None, limit=200) -> list:
        params = {"kind": kind, "status": status, "search": search or None, "limit": limit}
        return self._api._get("/letters", self._t(), params=params) or []

    def issue(self, kind: str, data: dict) -> dict:
        return self._api._post(f"/letters/{kind.replace('_', '-')}", self._t(), json=data)

    def delete(self, letter_id: str) -> bool:
        """Remove a void letter for good (owner). An issued letter must be voided first, with a reason."""
        return bool(self._api._delete_json(f"/letters/{letter_id}", self._t()))

    def void(self, letter_id: str, reason: str) -> dict:
        return self._api._post(f"/letters/{letter_id}/void", self._t(), json={"reason": reason})

    def profile(self) -> dict:
        return self._api._get("/letters/profile", self._t()) or {}

    def save_profile(self, data: dict) -> dict:
        return self._api._put("/letters/profile", self._t(), json=data)

    def save_pdf(self, letter: dict, folder: Path | None = None) -> Path:
        """Fetch the letter's PDF into a folder (a temporary one by default) and return its path."""
        pdf = self._api.get_pdf(f"/letters/{letter['id']}/pdf", self._t(), "letter")
        folder = folder or Path(tempfile.gettempdir()) / "vriksha-letters"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{letter['number']}.pdf"
        path.write_bytes(pdf)
        return path
