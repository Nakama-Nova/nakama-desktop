"""
services/sales_service.py

Sales domain service — sale creation, invoice handling, history.
IDs are UUIDs (strings), not integers.
"""

import os
import uuid
import webbrowser
from pathlib import Path

import requests

from database.outbox_repository import OutboxRepository
from services.api_client import APIClient, APIError
from services.session import Session


class BillPdfError(Exception):
    """A bill's PDF could not be fetched, saved or opened. The message says why, in plain words."""


class SalesService:
    """Sale + invoice operations."""

    # In the user's own folder (always writable), not relative to wherever the program was started
    INVOICE_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "VrikshaStudios" / "invoices"

    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _token(self) -> str:
        return Session.get_token()

    # ------------------------------------------------------------------
    # Sale creation
    # ------------------------------------------------------------------
    def create_sale(
        self,
        items: list[dict],
        customer_id: str | None = None,
        client_id: str | None = None,
        location_id: str | None = None,
        discount: float = 0,
        payment_method: str | None = None,
        payment_status: str | None = None,
        payments: list | None = None,
        place_of_supply: str | None = None,
        counter_payment_id: str | None = None,
    ) -> dict | None:
        """POST /sales and return the SaleResponse dict. discount is rupees off the bill total;
        payments is [{"amount", "method"}, ...] when the bill is paid in more than one way."""
        paid = {}  # only what was chosen: left out, the server records the bill as not paid
        if payment_method is not None:
            paid["payment_method"] = payment_method
        if payment_status is not None:
            paid["payment_status"] = payment_status
        if discount:
            paid["discount"] = discount
        if payments:
            paid["payments"] = payments
        if place_of_supply:
            paid["place_of_supply"] = place_of_supply
        if counter_payment_id:
            paid["counter_payment_id"] = counter_payment_id
        if location_id is None:  # the common case: one shop, which the server fills in
            return self._api.create_sale(self._token(), items, customer_id, client_id, **paid)
        return self._api.create_sale(self._token(), items, customer_id, client_id, location_id, **paid)

    def timber_lots(self, place_id: str | None = None, q: str | None = None) -> list:
        """The timber in stock at a place, for the bill's Add timber picker."""
        params = {k: v for k, v in (("place_id", place_id), ("q", q)) if v}
        return self._api._get("/sales/timber-lots", self._token(), params=params or None, quiet=True) or []

    def cancel_sale(self, sale_id: str, reason: str) -> dict:
        """Delete a bill (owner): its stock comes back, it stays in the history as cancelled."""
        return self._api._delete_json(f"/sales/{sale_id}", self._token(), {"reason": reason})

    def edit_sale(self, sale_id: str, changes: dict) -> dict:
        """Correct a bill's payment (owner, manager): {"payment_status": ..., "payment_method": ...}."""
        return self._api._patch(f"/sales/{sale_id}", self._token(), json=changes)

    # ------------------------------------------------------------------
    # Payments and returns on a bill (see docs/BILLING_B3_B4_CONTRACT.md)
    # ------------------------------------------------------------------
    def add_payment(self, sale_id: str, data: dict) -> dict:
        """Money received against a bill: {"amount", "method", "reference"?, "note"?}. Returns the bill."""
        return self._api._post(f"/sales/{sale_id}/payments", self._token(), json=data)

    def void_payment(self, sale_id: str, payment_id: str, reason: str) -> dict:
        """Take a wrong payment off the bill (it stays on record with the reason). Returns the bill."""
        return self._api._post(f"/sales/{sale_id}/payments/{payment_id}/void", self._token(), json={"reason": reason})

    def tax_state(self) -> dict:
        """The shop's GST state, to show IGST before a bill is saved."""
        return self._api._get("/sales/tax-state", self._token(), quiet=True)

    def eway(self, sale_id: str) -> dict:
        """Whether a bill's timber needs an e-way bill, and the figures for one."""
        return self._api._get(f"/sales/{sale_id}/eway", self._token())

    def save_eway(self, sale_id: str, data: dict) -> dict:
        return self._api._put(f"/sales/{sale_id}/eway", self._token(), json=data)

    def eway_file(self, sale_id: str) -> dict:
        """The file to upload on the government site; an error says what is still missing."""
        return self._api._get(f"/sales/{sale_id}/eway/file", self._token())

    def returns(self, sale_id: str) -> list:
        return self._api._get(f"/sales/{sale_id}/returns", self._token()) or []

    def create_return(self, sale_id: str, items: list[dict], reason: str, refund_method: str, restock: bool = True) -> dict:
        """Take goods back: items [{"sale_item_id", "quantity"}]. Returns the credit note."""
        body = {"items": items, "reason": reason, "refund_method": refund_method, "restock": restock}
        return self._api._post(f"/sales/{sale_id}/returns", self._token(), json=body)

    # Razorpay at the counter -------------------------------------------------
    def razorpay_on(self) -> bool:
        got = self._api._get("/online-payments/available", self._token(), quiet=True)
        return bool(got and got.get("enabled"))

    def counter_start(self, amount: float) -> dict:
        return self._api._post("/online-payments/counter", self._token(), json={"amount": f"{amount:.2f}"})

    def counter_status(self, payment_id: str) -> dict:
        return self._api._get(f"/online-payments/counter/{payment_id}", self._token(), quiet=True)

    def counter_cancel(self, payment_id: str) -> dict:
        return self._api._post(f"/online-payments/counter/{payment_id}/cancel", self._token(), json={}, quiet=True)

    def is_online(self) -> bool:
        return self._api.health_check()

    def queue_offline_sale(
        self,
        lines: list[dict],
        customer_name: str,
        customer_phone: str,
        client_id: str | None = None,
        location_id: str | None = None,
        payment_method: str | None = "cash",
        payment_status: str | None = None,
    ) -> str:
        """
        Save a counter sale in the local outbox; the background sync pushes it
        when the backend is reachable. The server assigns the official,
        consecutive bill number then.

        lines: [{"item_id": str, "quantity": int, "price": float}, ...]
        client_id: the id already sent with an online attempt of this same bill,
        if there was one. It becomes the outbox id, which the server uses to
        spot a bill it already recorded.
        Returns a short reference to show the user while the sale is queued.
        """
        sale_id = str(uuid.uuid4())
        payload = {
            "id": sale_id,
            "customer_name": customer_name,
            "customer_phone": customer_phone,
            "items": [
                {
                    "product_id": ln["item_id"],
                    "quantity": ln["quantity"],
                    "price": ln["price"],
                }
                for ln in lines
            ],
            # The server recalculates from its own prices; this is informational.
            "total_amount": sum(ln["price"] * ln["quantity"] for ln in lines),
            "payment_method": payment_method,
        }
        if payment_status is not None:
            # The server's sync does not read this yet: an offline bill arrives as not paid until
            # it is corrected in Bill History. Sent anyway so it takes effect once the server reads it.
            payload["payment_status"] = payment_status
        if location_id is not None:
            payload["location_id"] = location_id
        OutboxRepository().add_entry(
            "sale", "create", payload, entry_id=client_id, user_id=Session.get_user_id()
        )
        return sale_id[:8].upper()

    # ------------------------------------------------------------------
    # Invoice PDF
    # ------------------------------------------------------------------
    def fetch_and_save_pdf(self, invoice_number: str) -> Path:
        """Download a bill's PDF, keep a copy on this PC and return its path.
        Raises BillPdfError, with the reason, when it cannot."""
        return self._download_pdf(f"/invoices/{invoice_number}/pdf", invoice_number)

    def fetch_and_save_credit_note(self, number: str) -> Path:
        """The same for a credit note (its number has slashes: CN/26-27/0001)."""
        return self._download_pdf(f"/returns/{number}/pdf", number.replace("/", "-"))

    # ----- delivery challans (goods going out without a bill)
    def challans(self, search: str = "") -> list:
        return self._api._get("/challans", self._token(), params={"search": search or None}) or []

    def issue_challan(self, data: dict) -> dict:
        return self._api._post("/challans", self._token(), json=data)

    def cancel_challan(self, challan_id: str, why: str) -> dict:
        return self._api._post(f"/challans/{challan_id}/cancel", self._token(), json={"reason": why})

    def return_challan_goods(self, challan_id: str, line: int, quantity: str, note: str | None = None) -> dict:
        return self._api._post(f"/challans/{challan_id}/returns", self._token(), json={"line": line, "quantity": quantity, "note": note})

    def fetch_and_save_challan(self, challan: dict) -> Path:
        return self._download_pdf(f"/challans/{challan['id']}/pdf", challan["number"])

    def fetch_and_save_muster(self, place_id: str, month: str) -> Path:
        return self._download_pdf(f"/labour/register.pdf?place_id={place_id}&month={month}", f"muster-{month}-{place_id[:8]}")
    def fetch_and_save_count_sheet(self, place_id: str) -> Path:
        return self._download_pdf(f"/stock/count-sheet.pdf?location_id={place_id}", f"stock-count-{place_id[:8]}")
    def fetch_and_save_muster(self, place_id: str, month: str) -> Path:
        return self._download_pdf(f"/labour/register.pdf?place_id={place_id}&month={month}", f"muster-{month}-{place_id[:8]}")
    def fetch_and_save_accident_register(self) -> Path:
        return self._download_pdf("/safety/register.pdf", "accident-register")

    def fetch_and_save_staff_muster(self, month: str) -> Path:
        return self._download_pdf(f"/attendance/register.pdf?month={month}", f"staff-muster-{month}")

    def _download_pdf(self, path: str, name: str) -> Path:
        try:
            pdf = self._api._get_file(path, self._token())
        except APIError as exc:
            raise BillPdfError(f"The server could not make the PDF: {exc}") from exc
        except requests.RequestException as exc:
            raise BillPdfError("The server could not be reached, so the PDF could not be downloaded.") from exc
        if not pdf.startswith(b"%PDF"):
            raise BillPdfError("The server sent something that is not a PDF.")
        try:
            self.INVOICE_DIR.mkdir(parents=True, exist_ok=True)
            filepath = self.INVOICE_DIR / f"{name}.pdf"
            filepath.write_bytes(pdf)
        except OSError as exc:
            raise BillPdfError(f"The PDF could not be saved in {self.INVOICE_DIR}: {exc.strerror or exc}") from exc
        return filepath

    @staticmethod
    def open_pdf(filepath: Path) -> None:
        """Open a local PDF with the PC's PDF program, or the browser if none is set up.
        Raises BillPdfError when neither works."""
        try:
            os.startfile(str(filepath))  # noqa: S606 - the bill we just saved
            return
        except (AttributeError, OSError):
            pass  # not Windows, or no program is registered for .pdf
        if not webbrowser.open(Path(filepath).resolve().as_uri()):
            raise BillPdfError(f"No program on this PC could open the PDF. It is saved at {filepath}")

    # ------------------------------------------------------------------
    # Sales history
    # ------------------------------------------------------------------
    def get_sales(self, customer_id: str = None, date: str = None) -> list:
        return self._api.get_sales(self._token(), customer_id, date) or []

    def get_sale_items(self, sale_id: str) -> list:
        return self._api.get_sale_items(self._token(), sale_id) or []

    def get_sale_details(self, sale_id: str) -> dict | None:
        return self._api.get_sale_details(self._token(), sale_id)
