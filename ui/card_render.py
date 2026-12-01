"""
ui/card_render.py

Paints a staff ID card (credit-card size, 85.6 x 54 mm): the Vriksha mark, the person's name
and role, and a QR with their card code. Uses the label printer path (ui/label_render), so a
card goes to a PDF, a card printer or an A4 sheet the same way a sticker does.
"""

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QImage, QPainter

from services.label_layouts import LabelFormat
from ui import label_render
from ui.assets import load_image, logo_path
from ui.label_render import BLACK, WHITE, _text

CARD = LabelFormat("id_card", "ID card 85.6 x 54 mm (card printer)", 85.6, 54, price=False)
CARD_SHEET = LabelFormat(
    "id_card_sheet", "A4 sheet, 10 cards (cut out)", 85.6, 54, 2, 5, 15.0, 13.5, 90.0, 54.0, price=False
)
CARD_FORMATS = [CARD, CARD_SHEET]
LEFT = Qt.AlignmentFlag.AlignLeft


def paint_card(p: QPainter, k: float, x: float, y: float, fmt: LabelFormat, person: dict, logo, brand=None) -> None:
    """One card with its top-left corner at (x, y) mm. person: name, role, code (the QR text)."""
    X, Y, W, H = x * k, y * k, fmt.w * k, fmt.h * k
    pad = 4 * k
    p.save()
    p.setClipRect(QRectF(X, Y, W, H))
    p.fillRect(QRectF(X, Y, W, H), WHITE)
    p.setPen(BLACK)
    p.drawRect(QRectF(X + 0.2 * k, Y + 0.2 * k, W - 0.4 * k, H - 0.4 * k))  # a cut line
    q = H - 2 * pad - 5 * k  # the QR on the right, with room for the card number under it
    qr = QRectF(X + W - pad - q, Y + pad, q, q)
    label_render.paint_qr(p, "", qr, logo, payload=person["code"])
    left_w = W - 3 * pad - q
    if brand is not None and not brand.isNull():
        bh = H * 0.2
        s = min(left_w / brand.width(), bh / brand.height())
        p.drawImage(QRectF(X + pad, Y + pad, brand.width() * s, brand.height() * s), brand)
    _text(p, QRectF(X + pad, Y + H * 0.38, left_w, H * 0.22), person.get("name") or "", H * 0.11, True, LEFT, lines=2)
    _text(p, QRectF(X + pad, Y + H * 0.62, left_w, H * 0.1), person.get("role") or "", H * 0.07, False, LEFT)
    _text(p, QRectF(X + pad, Y + H - pad - H * 0.07, W - 2 * pad, H * 0.07), "Staff ID  -  scan to mark attendance", H * 0.045, False, LEFT)
    p.restore()


def card_image(person: dict, dpi: int = 300) -> QImage:
    """One card as a picture: the preview, and what the tests scan."""
    k = dpi / 25.4
    img = QImage(round(CARD.w * k), round(CARD.h * k), QImage.Format.Format_RGB32)
    img.fill(WHITE)
    p = QPainter(img)
    paint_card(p, k, 0, 0, CARD, person, load_image(logo_path(short=True)), load_image(logo_path()))
    p.end()
    return img


def save_pdf(path: str, fmt: LabelFormat, people: list[dict], start: int = 0) -> None:
    label_render.save_pdf(path, fmt, people, start, paint=paint_card)


def render(device, fmt: LabelFormat, people: list[dict], start: int = 0) -> None:
    label_render.render(device, fmt, people, start, paint=paint_card)


__all__ = ["CARD", "CARD_SHEET", "CARD_FORMATS", "card_image", "paint_card", "render", "save_pdf"]
