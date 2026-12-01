"""Letterhead form, label text that fits, general purchases, and nothing left showing after sign-out."""

import json

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QImage, QPainter

from services import gst
from ui.label_render import MIN_TEXT_PX, _font, fit_text
from ui.letters_screen import LetterheadDialog
from ui.purchases_screen import NewPurchaseDialog


# ---------------------------------------------------------------- the letterhead
def test_the_letterhead_form_explains_each_field_and_previews_the_print(qapp):
    d = LetterheadDialog(None, {"name": "Vriksha Studios", "address": "12 Temple Road\nHindupur", "phone": "98", "footer_note": "Thank you"})
    assert d.fields["address"].text() == "12 Temple Road\nHindupur"  # a multi-line field keeps its lines
    assert "Vriksha Studios" in d.preview.text() and "Hindupur" in d.preview.text() and "Thank you" in d.preview.text()
    d.fields["gstin"].setText("27AAPFU0939F1ZV")
    assert "GSTIN: 27AAPFU0939F1ZV" in d.preview.text()
    d.fields["name"].setText("Asha & Sons")
    assert "Asha &amp; Sons" in d.preview.text()  # typed text can never break the preview


def test_the_letterhead_points_at_the_field_that_is_wrong(qapp):
    d = LetterheadDialog(None, {"name": "Vriksha"})
    assert d.problems() == []
    d.fields["email"].setText("not-an-email")
    d.fields["gstin"].setText("123")
    d.fields["name"].setText("")
    assert {w for w, _m in d.problems()} == {d.fields["email"], d.fields["gstin"], d.fields["name"]}
    d.fields["gstin"].setText("27aapfu0939f1zv")
    d.fields["name"].setText("Vriksha")
    d.fields["email"].setText("shop@example.com")
    assert d.problems() == [] and d.get_data()["gstin"] == gst.clean("27aapfu0939f1zv")


# ---------------------------------------------------------------- labels
def _painter():
    image = QImage(400, 200, QImage.Format.Format_RGB32)
    return image, QPainter(image)


def test_a_long_name_gets_smaller_type_not_a_cut_off_one(qapp):
    image, p = _painter()
    rect = QRectF(0, 0, 150, 60)
    name = "Carved Ganesha seated on a lotus in seasoned teak wood, hand finished"
    size, text = fit_text(p, rect, name, 40, True, wrap=True)
    assert MIN_TEXT_PX <= size < 40
    p.setFont(_font(size, True))
    box = p.fontMetrics().boundingRect(rect.toRect(), int(Qt.TextFlag.TextWordWrap), text)
    assert box.height() <= rect.height() + 1
    p.end()


def test_a_short_name_keeps_its_size_and_an_impossible_one_ends_with_an_ellipsis(qapp):
    image, p = _painter()
    assert fit_text(p, QRectF(0, 0, 300, 80), "Chair", 30, True, wrap=True) == (30, "Chair")
    size, text = fit_text(p, QRectF(0, 0, 40, 16), "An extremely long product name that cannot fit", 20, True, wrap=True)
    assert text.endswith("…") and size == MIN_TEXT_PX
    p.end()


# ---------------------------------------------------------------- general purchase
def test_a_general_purchase_is_typed_in_words_and_becomes_an_expense(qapp):
    d = NewPurchaseDialog(None, [{"id": "s1", "name": "Sri Tools"}], [{"id": "m1", "name": "Teak", "unit": "ft"}], [])
    assert d.mode.currentData() == "stock"
    d.mode.setCurrentIndex(d.mode.findData("general"))
    d.supplier.setCurrentIndex(d.supplier.findData("s1"))
    d.heading.setCurrentText("Tools")
    d.what_text.setText("12 mm chisel set")
    d.qty.setValue(2)
    d.price.setValue(500)
    d.gst.setCurrentIndex(d.gst.findData(18))
    d._add_line()
    data = d.get_data()
    assert data["general"] is True and data["expense"]["category"] == "Tools"
    assert data["expense"]["amount"] == 1180.0 and data["expense"]["payee"] == "Sri Tools"  # 2 x 500 + 18% GST
    assert "12 mm chisel set" in data["expense"]["notes"]


def test_a_stock_purchase_is_unchanged_and_switching_mode_clears_the_other_kinds_lines(qapp):
    d = NewPurchaseDialog(None, [], [{"id": "m1", "name": "Teak", "unit": "ft"}], [])
    d.qty.setValue(3)
    d.price.setValue(100)
    d._add_line()
    assert d.get_data()["items"][0]["raw_material_id"] == "m1" and "general" not in d.get_data()
    d.mode.setCurrentIndex(d.mode.findData("general"))
    assert d._lines == []


def test_the_screen_enters_a_general_purchase_as_an_expense(qapp, monkeypatch):
    from services.money_service import MoneyService
    from services.stock_service import StockService
    from ui.purchases_screen import PurchasesScreen

    sent = []
    monkeypatch.setattr(MoneyService, "add_expense", lambda self, data: sent.append(data) or {"id": "e1"})
    monkeypatch.setattr(StockService, "create_purchase", lambda self, data: sent.append("purchase") or {"id": "p1"})
    s = PurchasesScreen()
    assert s._save_purchase({"general": True, "expense": {"amount": 5}}) == "general" and sent == [{"amount": 5}]
    assert s._save_purchase({"items": []}) == "stock" and sent[-1] == "purchase"


# ---------------------------------------------------------------- after sign-out
def test_signing_out_closes_every_window_and_forgets_the_stock_list(qapp, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QWidget

    import services.inventory_service as inv
    from ui.main_window import MainWindow

    cache = tmp_path / "items_cache.json"
    cache.write_text(json.dumps([{"id": "1"}]))
    monkeypatch.setattr(inv, "ITEMS_CACHE", cache)
    w = MainWindow()
    w._sync_timer.stop()
    w._conn_timer.stop()
    viewer = QWidget()  # a window of its own, like a viewer or a preview
    viewer.show()
    monkeypatch.setattr(w, "_flush_outbox", lambda: None)
    w._handle_logout()
    assert not viewer.isVisible() and not cache.exists()
    w._login_window.close()
