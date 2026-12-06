"""
ui/till_render.py

The till's X-report (till still open) and Z-report (closed) as an 80 mm receipt. report_lines()
decides what is printed and is pure, so it is tested without a window; render() paints those
lines onto a PDF or a printer the same way receipts are.
"""

from datetime import datetime
from decimal import Decimal

from PyQt6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPageSize, QPainter, QPdfWriter

from services.money import inr
from ui.assets import load_image, logo_path

WIDTH_MM, MARGIN_MM, LINE_MM, TEXT_MM = 80.0, 4.0, 4.6, 3.1
LOGO_MM = 12.0  # the same height as on a bill
BLACK = QColor("#000000")


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


def when(iso: str | None) -> str:
    """A server time as local 'dd Mon yyyy, hh:mm'."""
    if not iso:
        return ""
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return (t.astimezone() if t.tzinfo else t).strftime("%d %b %Y, %H:%M")
    except ValueError:
        return str(iso)


def report_lines(session: dict, place_name: str, who: dict | None = None, show_expected: bool = True) -> list[tuple]:
    """(kind, left, right) rows. kinds: title, text, rule, head, row, bold, note, blank.
    who maps a user id to a name. show_expected=False leaves out what the drawer should hold
    (a cashier counts blind and the manager sees the difference afterwards)."""
    who = who or {}
    rep = session.get("report") or {}
    closed = session.get("status") == "closed"
    lines: list[tuple] = [("title", "Z-REPORT" if closed else "X-REPORT (till open)", ""), ("text", place_name, "")]
    opener = who.get(session.get("opened_by"), "")
    lines.append(("text", f"Opened {when(session.get('opened_at'))}" + (f" by {opener}" if opener else ""), ""))
    if closed:
        closer = who.get(session.get("closed_by"), "")
        lines.append(("text", f"Closed {when(session.get('closed_at'))}" + (f" by {closer}" if closer else ""), ""))
    lines += [
        ("rule", "", ""),
        ("row", "Bills", str(rep.get("sales_count", 0))),
        ("row", "Sales total", inr(rep.get("sales_total"))),
        ("row", "Discount given", inr(rep.get("discount_total"))),
        ("row", "GST in sales", inr(rep.get("tax_total"))),
        ("rule", "", ""),
        ("head", "Takings by method", ""),
    ]
    methods = rep.get("by_method") or []
    for m in methods:
        label = f"{str(m['method']).title()} ({m.get('count', 0)})"
        lines.append(("row", label, inr(m.get("net"))))
    if not methods:
        lines.append(("text", "No payments yet", ""))
    lines += [("rule", "", ""), ("head", "Cash drawer", ""), ("row", "Opening float", inr(rep.get("opening_float"))),
              ("row", "+ Cash received", inr(rep.get("cash_received"))),
              ("row", "- Cash refunded", inr(rep.get("cash_refunded"))),
              ("row", "+ Cash put in", inr(rep.get("pay_in"))),
              ("row", "- Cash taken out", inr(rep.get("pay_out")))]
    if show_expected or closed:
        lines.append(("bold", "Should hold", inr(session.get("expected_cash") if closed else rep.get("expected_cash"))))
    if closed:
        diff = _d(session.get("variance"))
        lines += [("bold", "Counted", inr(session.get("counted_cash"))),
                  ("bold", "Difference", ("+" if diff > 0 else "") + inr(diff))]
        if session.get("close_note"):
            lines.append(("note", f"Note: {session['close_note']}", ""))
    if _d(rep.get("cancelled_with_payments")) > 0:
        lines.append(("note", f"Cancelled bills had {inr(rep['cancelled_with_payments'])} taken. "
                              "If it was handed back, record it as cash taken out.", ""))
    for m in session.get("movements") or []:
        sign = "+" if m["kind"] == "pay_in" else "-"
        lines.append(("row", f"{sign} {m['reason']}"[:28], inr(m["amount"])))
    lines += [("blank", "", ""), ("blank", "", ""), ("text", "Cashier ____________", ""), ("blank", "", ""),
              ("text", "Manager ____________", "")]
    return lines


def _paint(p: QPainter, k: float, lines: list[tuple], draw: bool) -> float:
    """Draw the rows (or only measure them); returns the page height needed, in mm."""
    x, w = MARGIN_MM * k, (WIDTH_MM - 2 * MARGIN_MM) * k
    y = MARGIN_MM * k
    logo = load_image(logo_path())
    if not logo.isNull():
        h = LOGO_MM * k
        lw = h * logo.width() / logo.height()
        if draw:
            p.drawImage(QRectF(x + (w - lw) / 2, y, lw, h), logo)
        y += h + k
    for kind, left, right in lines:
        f = QFont("Consolas")
        f.setPixelSize(round(TEXT_MM * k * (1.25 if kind == "title" else 1)))
        f.setBold(kind in ("title", "bold", "head"))
        p.setFont(f)
        p.setPen(BLACK)
        h = LINE_MM * k * (2 if kind == "note" else 1)
        if draw:
            if kind == "rule":
                p.drawLine(int(x), int(y + h / 2), int(x + w), int(y + h / 2))
            elif kind == "title":
                p.drawText(QRectF(x, y, w, h), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), left)
            elif kind == "note":
                p.drawText(QRectF(x, y, w, h), int(Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap), left)
            else:
                p.drawText(QRectF(x, y, w, h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), left)
                if right:
                    p.drawText(QRectF(x, y, w, h), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), right)
        y += h
    return y / k + MARGIN_MM


def render(device, lines: list[tuple]) -> None:
    """Paint onto a QPdfWriter or QPrinter: an 80 mm roll as long as the report needs."""
    k = device.logicalDpiX() / 25.4
    probe = QImage(10, 10, QImage.Format.Format_RGB32)
    pp = QPainter(probe)
    height = max(40.0, _paint(pp, k, lines, False))
    pp.end()
    device.setPageSize(QPageSize(QSizeF(WIDTH_MM, height), QPageSize.Unit.Millimeter))
    device.setPageMargins(QMarginsF(0, 0, 0, 0))
    p = QPainter(device)
    try:
        _paint(p, k, lines, True)
    finally:
        p.end()


def save_pdf(path: str, lines: list[tuple]) -> None:
    writer = QPdfWriter(path)
    writer.setResolution(300)
    writer.setTitle("Till report")
    render(writer, lines)
