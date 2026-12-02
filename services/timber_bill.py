"""Timber on a bill: the units it is sold by, the volume a line works out to, and its money.
The server does the same sums when the bill is saved; this is what the counter shows first."""

from decimal import ROUND_HALF_UP, Decimal

UNITS = [
    ("Cubic foot (cft)", "cft"),
    ("Running foot (rft)", "rft"),
    ("Piece", "piece"),
    ("Kg (weigh it)", "kg"),
]
SHORT = {"cft": "cft", "rft": "rft", "piece": "pc", "kg": "kg"}

# The usual GST rates for wood (chapter 44); any other rate can be typed. The accountant confirms.
GST_CHOICES = [
    ("18", "sawn timber and logs"),
    ("5", "chips, sawdust, wood waste"),
    ("0", "firewood"),
]


def gst_value(text: str) -> float | None:
    """The rate typed or picked ("18", "18 % - sawn timber", "12.5%"), or None when it is not one."""
    head = (text or "").split("%")[0].strip()
    try:
        v = float(head)
    except ValueError:
        return None
    return v if 0 <= v <= 100 else None


def d(v) -> Decimal:
    return Decimal(str(v or 0))


def q2(v) -> Decimal:
    return d(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def derived_qty(unit: str, pieces: int, lot: dict) -> Decimal | None:
    """The units these pieces come to, or None when it has to be weighed (kg)."""
    if unit == "cft":
        return (d(lot.get("cft_per_piece")) * pieces).quantize(Decimal("0.001"))
    if unit == "rft":
        return d(lot.get("length_ft")) * pieces
    if unit == "piece":
        return Decimal(pieces)
    return None


def billed_after_offcut(unit: str, pieces: int, lot: dict, offcut: dict | None) -> Decimal | None:
    """The units billed when part is cut off and kept: for cubic feet and running feet the
    offcut comes off; pieces and weight are for the cashier to settle."""
    qty = derived_qty(unit, pieces, lot)
    if qty is None or not offcut:
        return qty
    n, length = offcut["pieces"], d(offcut["length_ft"])
    if unit == "rft":
        return max(qty - length * n, Decimal(0))
    if unit == "cft":
        if lot.get("form") == "log":
            girth = d(offcut.get("girth_in") or lot.get("girth_in"))
            one = (girth / 4) ** 2 * length / 144
        else:
            width = d(offcut.get("width_in") or lot.get("width_in"))
            thick = d(offcut.get("thickness_in") or lot.get("thickness_in"))
            one = width * thick * length / 144
        return max(qty - (one * n).quantize(Decimal("0.001")), Decimal(0))
    return qty


def amounts(rate, qty, charge, gst_pct) -> tuple[Decimal, Decimal]:
    """(taxable amount, GST) for a line: rate x units, plus the charge, then GST on all of it."""
    base = q2(d(rate) * d(qty)) + q2(charge)
    return base, q2(base * d(gst_pct) / 100)


def request_line(lot_id: str, pieces: int, unit: str, rate, qty, charge, note, gst_pct, offcut=None) -> dict:
    """The line as POST /sales takes it."""
    line = {
        "timber_lot_id": lot_id,
        "quantity": pieces,
        "unit": unit,
        "rate": str(q2(rate)),
        "timber_qty": str(d(qty).quantize(Decimal("0.001"))),
        "gst_percent": str(q2(gst_pct)),
    }
    if d(charge):
        line["charge"] = str(q2(charge))
        if note:
            line["charge_note"] = note
    if offcut:
        line["offcut"] = offcut
    return line
