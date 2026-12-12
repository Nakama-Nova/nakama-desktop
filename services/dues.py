"""
services/dues.py

Who owes the shop money: the unpaid bills of each buyer, how long the oldest has been open,
and the words of a polite reminder.
"""

from datetime import date, datetime
from urllib.parse import quote

from services.money import inr
from services.orders_service import amount_of, items_summary


def _day(sale: dict) -> date | None:
    text = str(sale.get("invoice_date") or sale.get("created_at") or "")[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def due_of(sale: dict) -> float:
    """What is still to pay on a bill. A server that tracks payments says it (balance_due); an
    older one only says paid / part paid / not paid, so a part-paid bill counts in full."""
    if (sale.get("order_status") or "") == "cancelled" or sale.get("payment_status") == "paid":
        return 0.0
    if sale.get("balance_due") is not None:
        return float(sale["balance_due"])
    return float(sale.get("total_amount") or 0)


def dues_by_customer(sales: list[dict], today: date | None = None) -> dict:
    """{customer_id: {"owed", "days" (since the oldest unpaid bill), "bills": [sale, ...] oldest first}}."""
    today = today or date.today()
    out: dict = {}
    for s in sales:
        owed = due_of(s)
        cid = s.get("customer_id")
        if owed <= 0 or not cid:
            continue
        row = out.setdefault(str(cid), {"owed": 0.0, "days": 0, "bills": []})
        row["owed"] = round(row["owed"] + owed, 2)
        row["bills"].append(s)
    for row in out.values():
        row["bills"].sort(key=lambda s: str(s.get("created_at") or ""))
        first = _day(row["bills"][0])
        row["days"] = (today - first).days if first else 0
    return out


def owing(customers: list[dict], dues: dict) -> list[dict]:
    """The buyers who owe money, the longest unpaid first."""
    rows = [c for c in customers if str(c.get("id")) in dues]
    return sorted(rows, key=lambda c: (-dues[str(c.get("id"))]["days"], -dues[str(c.get("id"))]["owed"]))


def reminder_for(customer: dict, owed: dict) -> str | None:
    """WhatsApp with this buyer's reminder typed in, or None without a usable number."""
    bills = [b.get("invoice_number") for b in owed["bills"] if b.get("invoice_number")]
    return whatsapp_link(customer.get("phone") or "", reminder_text(customer.get("name", ""), inr(owed["owed"]), bills))


def reminder_text(name: str, owed_text: str, bills: list[str], shop: str = "Vriksha Studios") -> str:
    listed = ", ".join(bills[:5]) + (" and more" if len(bills) > 5 else "")
    return (
        f"Namaste {name}, this is a gentle reminder from {shop}: {owed_text} is still pending"
        + (f" for bill {listed}" if bills else "")
        + ". Kindly pay when convenient. Thank you."
    )


def bill_message(receipt: dict) -> str:
    """The bill in a few lines, from the same figures the printed receipt uses."""
    name = (receipt.get("buyer") or {}).get("name")
    shop = (receipt.get("shop") or {}).get("name") or "Vriksha Studios"
    lines = [f"Namaste{' ' + name if name else ''}, thank you for shopping with {shop}.", ""]
    number = receipt.get("number")
    lines.append(f"Bill {number}, {receipt.get('date')}" if number else f"Your bill of {receipt.get('date')}")
    items = receipt.get("lines") or []
    lines += [f"{i['name']} x {i['qty']:g}: {inr(i['amount'])}" for i in items[:15]]
    if len(items) > 15:
        lines.append(f"and {len(items) - 15} more items")
    if receipt.get("discount"):
        lines.append(f"Discount: {inr(receipt['discount'])}")
    lines.append(f"Total: {inr(receipt['total'])}")
    if (receipt.get("balance") or 0) > 0:
        lines.append(f"Still to pay: {inr(receipt['balance'])}")
    return "\n".join(lines)


_ORDER_OPENINGS = {
    "draft": "here are the details of your order {n} with Vriksha Studios.",
    "confirmed": "your order {n} with Vriksha Studios is confirmed.",
    "in_production": "we have started work on your order {n} at Vriksha Studios.",
    "ready": "your order {n} is ready at Vriksha Studios.",
    "delivered": "thank you for your order {n} from Vriksha Studios.",
}


def order_message(order: dict) -> str:
    """Where the order stands and what is left to pay."""
    name = order.get("customer_name")
    opening = _ORDER_OPENINGS.get(order.get("status"), _ORDER_OPENINGS["draft"]).format(n=order.get("order_number"))
    lines = [f"Namaste{' ' + name if name else ''}, {opening}", ""]
    if items_summary(order):
        lines.append(items_summary(order))
    for label, value in (("Amount", amount_of(order)), ("Paid", order.get("advance_paid")), ("Still to pay", order.get("balance_due"))):
        if float(value or 0) > 0:
            lines.append(f"{label}: {inr(value)}")
    if order.get("expected_delivery") and order.get("status") not in ("ready", "delivered"):
        lines.append(f"Expected by: {order['expected_delivery']}")
    return "\n".join(lines)


def estimate_message(estimate: dict) -> str:
    """The price only: what it costs us and the profit are never sent."""
    name = estimate.get("party_name")
    total = inr(estimate.get("total"))
    price = f"We can pay you {total}" if estimate.get("direction") == "we_pay" else f"Price: {total}"
    if float(estimate.get("gst_amount") or 0) > 0:
        price += " (including GST)"
    lines = [
        f"Namaste{' ' + name if name else ''}, here is our estimate from Vriksha Studios.",
        "",
        f"{estimate.get('title')} ({estimate.get('number')})",
        price,
    ]
    if estimate.get("valid_days"):
        lines.append(f"Valid for {estimate['valid_days']} days.")
    return "\n".join(lines)


def chat_link(phone: str | None, text: str) -> str:
    """WhatsApp with the message typed in. With no usable number, WhatsApp asks whom to send it to."""
    return whatsapp_link(phone or "", text) or f"https://wa.me/?text={quote(text)}"


def bill_link(receipt: dict) -> str:
    return chat_link((receipt.get("buyer") or {}).get("phone"), bill_message(receipt))


def whatsapp_link(phone: str, text: str) -> str | None:
    """wa.me link that opens a chat with the message typed in; the person presses send themselves.
    Ten-digit Indian numbers get 91 in front."""
    digits = "".join(ch for ch in phone or "" if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    return f"https://wa.me/{digits}?text={quote(text)}" if len(digits) >= 11 else None
