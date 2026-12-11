"""
services/staff_service.py

Staff accounts: list, add, edit (including role and daily wage), switch on/off,
email someone a code to set their own password, and change your own. Adding, editing
and emailing a code are owner-only on the server.
"""

from services.api_client import APIClient
from services.session import Session


class StaffService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def me(self) -> dict:
        return self._api._get("/auth/me", self._t())

    def users(self) -> list:
        return self._api._get("/auth/", self._t()) or []

    def options(self) -> dict:
        """Every HR choice list (pay types, ID proofs, weekdays, leave types, shifts, holidays) as
        the server holds it, so the screens hardcode none."""
        return self._api._get("/people/options", self._t(), quiet=True) or {}

    def id_card_pdf(self, user: dict):
        """The staff ID card (a two-page credit-card-size PDF), saved to a temporary folder."""
        import tempfile
        from pathlib import Path

        pdf = self._api.get_pdf(f"/people/users/{user['id']}/id-card.pdf", self._t(), "ID card")
        folder = Path(tempfile.gettempdir()) / "vriksha-letters"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"id-card-{user.get('staff_code') or user['id']}.pdf"
        path.write_bytes(pdf)
        return path

    def issue_card(self, user_id: str) -> str:
        """A fresh code for this person's attendance-scan card QR. The server keeps only its hash and
        shows the code once; the card in use stops working."""
        return (self._api._post(f"/people/users/{user_id}/card", self._t()) or {}).get("card", "")

    def credentials(self, user_id: str) -> list:
        """This person's card QR codes and RFID chips, live and cancelled (never the secrets)."""
        return self._api._get(f"/people/users/{user_id}/credentials", self._t(), quiet=True) or []

    def link_rfid(self, user_id: str, uid: str, label: str | None = None) -> dict:
        """Link the chip in a card to this person (the number as printed; a chip belongs to one person at a time)."""
        return self._api._post(f"/people/users/{user_id}/credentials/rfid", self._t(), json={"uid": uid, "label": label or None}, quiet=True)

    def revoke_credential(self, user_id: str, credential_id: str) -> bool:
        """Cancel one lost card or chip (kept on file as cancelled, so the scan log still points at it)."""
        return bool(self._api._delete(f"/people/users/{user_id}/credentials/{credential_id}", self._t()))

    def revoke_card(self, user_id: str) -> bool:
        """Cancel a lost card without issuing another."""
        return bool(self._api._delete(f"/people/users/{user_id}/card", self._t()))

    def create(self, data: dict) -> dict:
        return self._api._post("/auth/register", self._t(), json=data)

    def update(self, user_id: str, data: dict) -> dict:
        return self._api._patch(f"/auth/users/{user_id}", self._t(), json=data)

    def send_invite(self, user_id: str) -> dict:
        """Email this person a code to set their own password (nobody else types or sees it)."""
        return self._api._post(f"/auth/users/{user_id}/send-invite", self._t())

    # Two-step sign-in (a code from an authenticator app)
    def two_step_setup(self, password: str) -> dict:
        return self._api._post("/auth/me/two-step/setup", self._t(), json={"password": password}, quiet=True)

    def two_step_enable(self, code: str) -> list:
        return self._api._post("/auth/me/two-step/enable", self._t(), json={"code": code}, quiet=True)["recovery_codes"]

    def two_step_disable(self, password: str) -> dict:
        return self._api._post("/auth/me/two-step/disable", self._t(), json={"password": password}, quiet=True)

    def two_step_off_for(self, user_id: str) -> dict:
        return self._api._post(f"/auth/users/{user_id}/two-step/off", self._t())

    def change_my_password(self, current: str, new: str) -> dict:
        """The server ends every older sign-in when a password changes, and hands back a fresh
        one: keep it, or the next call would sign this user out."""
        result = self._api._post(
            "/auth/me/password",
            self._t(),
            json={"current_password": current, "new_password": new},
        )
        if result and result.get("access_token"):
            Session.set_refresh(result.get("refresh_token"))
            Session.set_token(result["access_token"])
        return result

    # Pay type and salary history (docs/HR_CONTRACT.md, H2)
    def wages(self, user_id: str) -> list:
        """The pay rates a person has had, newest first."""
        return self._api._get(f"/people/users/{user_id}/wages", self._t()) or []

    def add_wage(self, user_id: str, data: dict) -> dict:
        """A new rate from a date: {"pay_type", "amount", "effective_from", "note"?}."""
        return self._api._post(f"/people/users/{user_id}/wages", self._t(), json=data)
