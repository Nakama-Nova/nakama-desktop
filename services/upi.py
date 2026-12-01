"""
services/upi.py

A UPI payment link for the counter's "Show UPI QR": any UPI app that scans it opens a payment
to the shop's own UPI ID for exactly the bill's amount. No payment provider is involved, so
nothing here knows whether the buyer paid: the cashier sees the success screen on the buyer's
phone (or the shop's bank app) and then creates the bill as paid by UPI.
"""

import re
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import quote

_VPA = re.compile(r"^[A-Za-z0-9._\-]{2,64}@[A-Za-z][A-Za-z0-9]{1,31}$")


def valid_vpa(text: str | None) -> bool:
    """name@bank: letters, digits, dot, dash, underscore, then @ and the bank's handle."""
    return bool(_VPA.match((text or "").strip()))


def upi_link(vpa: str, name: str, amount, note: str = "") -> str:
    """upi://pay?pa=...&pn=...&am=...&cu=INR&tn=... for this amount in rupees."""
    if not valid_vpa(vpa):
        raise ValueError("That is not a UPI ID (it looks like shopname@bank).")
    rupees = Decimal(str(amount or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rupees <= 0:
        raise ValueError("There is nothing to pay yet.")
    parts = [("pa", vpa.strip()), ("pn", (name or "").strip()[:60]), ("am", f"{rupees:f}"), ("cu", "INR")]
    if note.strip():
        parts.append(("tn", note.strip()[:40]))
    return "upi://pay?" + "&".join(f"{k}={quote(v, safe='@.')}" for k, v in parts if v)
