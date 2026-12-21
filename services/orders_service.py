"""
services/orders_service.py

Customer orders: list, details, move through the stages, take payments, edit. The rules
(allowed stage changes, no overpaying, no edits after delivery) live on the server.
"""

from datetime import date, timedelta

from services.api_client import APIClient
from services.session import Session

STATUSES = [
    ("New", "draft"),
    ("Confirmed", "confirmed"),
    ("In production", "in_production"),
    ("Ready", "ready"),
    ("Delivered", "delivered"),
    ("Cancelled", "cancelled"),
]
STATUS_WORDS = {value: label for label, value in STATUSES}
OPEN = ("draft", "confirmed", "in_production", "ready")
# an order can be billed from the moment it is confirmed with the customer
BILLABLE = ("confirmed", "in_production", "ready", "delivered")
# the one forward step from each stage: (next status, button label)
NEXT_STEP = {
    "draft": ("confirmed", "✅  Confirm order"),
    "confirmed": ("in_production", "🛠  Start work"),
    "in_production": ("ready", "📦  Mark ready"),
    "ready": ("delivered", "🚚  Mark delivered"),
}
SOURCE_WORDS = {"pos": "Shop", "web": "Website"}
TYPE_WORDS = {"standard": "Standard", "custom": "Custom"}


def amount_of(order: dict) -> float:
    """What the order is worth: the final amount once set, else the estimate."""
    final = float(order.get("final_amount") or 0)
    return final if final > 0 else float(order.get("estimated_amount") or 0)


def specs_words(order: dict) -> str:
    """A custom piece's details in one line. The count of photos has its own button."""
    specs = order.get("custom_specs") or {}
    return ", ".join(f"{k}: {v}" for k, v in specs.items() if k != "photos" and v not in (None, ""))


def photo_count(order: dict) -> int:
    """How many pictures the customer sent with a website request."""
    return int((order.get("custom_specs") or {}).get("photos") or 0)


def items_summary(order: dict) -> str:
    items = order.get("items") or []
    if not items:
        return ""
    first = items[0].get("item_name") or "Catalogue item"
    first = f"{items[0]['quantity']} × {first}" if items[0].get("quantity", 1) > 1 else first
    return first + (f"  +{len(items) - 1} more" if len(items) > 1 else "")


def due_soon(orders: list[dict], today: date | None = None, days: int = 7) -> list[dict]:
    """Orders not yet delivered that are late or promised within `days`, soonest first."""
    until = str((today or date.today()) + timedelta(days=days))
    rows = [o for o in orders if o["status"] in OPEN and o.get("expected_delivery") and str(o["expected_delivery"]) <= until]
    return sorted(rows, key=lambda o: str(o["expected_delivery"]))


def days_left(order: dict, today: date | None = None) -> int:
    """Days until the promised date; below zero is late."""
    return (date.fromisoformat(str(order["expected_delivery"])[:10]) - (today or date.today())).days


def due_words(left: int) -> str:
    if left < 0:
        return f"{-left} day{'s' if left < -1 else ''} late"
    return "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"


class OrdersService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def orders(self, status=None, source=None, search=None, limit=1000) -> list:
        """The newest `limit` orders matching the filters, fetched a page at a time (the server
        returns at most 100 a call)."""
        params = {k: v for k, v in {"status": status, "source": source, "search": search or None}.items() if v}
        return self._api._get_all("/orders/", self._t(), params, max_rows=limit)

    def create(self, data: dict) -> dict:
        return self._api._post("/orders/", self._t(), json=data)

    def set_status(self, order_id: str, status: str, notes: str | None = None) -> dict:
        body = {"status": status}
        if notes:
            body["notes"] = notes
        return self._api._patch(f"/orders/{order_id}/status", self._t(), json=body)

    def photo(self, order_id: str, number: int) -> bytes:
        """One of the customer's pictures (1, 2 or 3)."""
        return self._api._get_file(f"/orders/{order_id}/photos/{number}", self._t())

    def progress_photos(self, order_id: str) -> list[dict]:
        """Workshop progress photos attached to an order."""
        return self._api._get(f"/orders/{order_id}/progress-photos", self._t())

    def progress_photo_image(self, order_id: str, photo_id: str) -> bytes:
        return self._api._get_file(f"/orders/{order_id}/progress-photos/{photo_id}/image", self._t())

    def add_progress_photo(
        self, order_id: str, file_path: str, stage: str, note: str | None = None
    ) -> dict:
        fields = {"stage": stage}
        if note and note.strip():
            fields["note"] = note.strip()
        return self._api._post_file(
            f"/orders/{order_id}/progress-photos",
            self._t(),
            file_path,
            fields=fields,
        )

    def delete_progress_photo(self, order_id: str, photo_id: str) -> None:
        self._api._delete(f"/orders/{order_id}/progress-photos/{photo_id}", self._t())

    def online_payments(self) -> dict:
        """The Razorpay setup (owner). Secrets are never sent back, only whether they are saved."""
        return self._api._get("/online-payments/settings", self._t())

    def save_online_payments(self, data: dict) -> dict:
        return self._api._put("/online-payments/settings", self._t(), json=data)

    def whatsapp_bot(self) -> dict:
        """The Meta WhatsApp Cloud API setup (owner). Secrets are never sent back."""
        return self._api._get("/whatsapp-bot/settings", self._t())

    def save_whatsapp_bot(self, data: dict) -> dict:
        return self._api._put("/whatsapp-bot/settings", self._t(), json=data)

    def sms_settings(self) -> dict:
        """The SMS setup (owner). The key is never sent back, only whether it is saved."""
        return self._api._get("/sms/settings", self._t())

    def save_sms_settings(self, data: dict) -> dict:
        return self._api._put("/sms/settings", self._t(), json=data)

    def send_test_sms(self, phone: str) -> dict:
        return self._api._post("/sms/test", self._t(), json={"phone": phone}, quiet=True)

    def add_payment(self, order_id: str, data: dict) -> dict:
        return self._api._post(f"/orders/{order_id}/payments", self._t(), json=data)

    def update_payment(self, order_id: str, payment_id: str, changes: dict) -> dict:
        """Correct a payment (owner): amount, method, reference, note or date. Only what is sent changes."""
        return self._api._patch(f"/orders/{order_id}/payments/{payment_id}", self._t(), json=changes)

    def void_payment(self, order_id: str, payment_id: str, reason: str) -> dict:
        """Take a wrong payment off the order (owner). It stays on record with the reason."""
        return self._api._post(f"/orders/{order_id}/payments/{payment_id}/void", self._t(), json={"reason": reason})

    def delete_order(self, order_id: str) -> bool:
        """Delete an order that never went anywhere (owner, manager). One with a bill, payments, jobs
        or letters is refused (409): cancel it instead."""
        return bool(self._api._delete_json(f"/orders/{order_id}", self._t()))

    def invoice(self, order_id: str, allow_negative_stock: bool = False) -> dict:
        """Make the bill for an order (or get the one it already has). Raises APIError with
        the server's reason, which the screen shows; nothing is popped up from here."""
        return self._api._post(
            f"/orders/{order_id}/invoice",
            self._t(),
            json={"allow_negative_stock": allow_negative_stock},
            quiet=True,
        )

    def update(self, order_id: str, data: dict) -> dict:
        return self._api._patch(f"/orders/{order_id}", self._t(), json=data)

    def save_care_certificate_pdf(self, order: dict):
        from services.printouts import save_pdf

        num = order.get("order_number") or order["id"]
        return save_pdf(
            self._api,
            self._t(),
            f"/orders/{order['id']}/care-certificate",
            f"{num}-care-certificate.pdf",
            "care certificate",
        )

