"""IGST at the counter: where the goods go, what the totals, receipt and bill details show."""

import pytest

from services.sales_service import SalesService
from services.session import Session
from ui.receipt_render import receipt_from_sale
from ui.sales_history_screen import bill_text
from ui.sales_screen import CartItem, SalesScreen

ITEM = {"item_name": "Chair", "quantity": 1, "price_at_sale": "1000", "gst_percent": "18", "total_price": "1180",
        "cgst_amount": "0", "sgst_amount": "0", "igst_amount": "180"}
SALE = {"invoice_number": "NTD-1", "sub_total": "1000", "tax_total": "180", "total_amount": "1180", "discount": "0"}


@pytest.fixture
def screen(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["sales:sale:create"])
    s = SalesScreen()
    s._cart.append(CartItem("i1", "Chair", 1000.0, 18.0, quantity=1))
    s._refresh_table()
    return s


def tax_shown(s):
    return (not s.cgst_lbl.isHidden(), not s.sgst_lbl.isHidden(), not s.igst_lbl.isHidden())


def test_without_a_shop_gstin_the_counter_is_as_before(screen):
    screen._show_tax_state({"shop_state": None})
    assert screen.state_box.isHidden() and tax_shown(screen) == (True, True, False)
    assert screen._bill_request("A", "9", "c")["extra"].get("place_of_supply") is None


def test_choosing_another_state_shows_igst_and_sends_it(screen):
    screen._show_tax_state({"shop_state": "29"})
    assert not screen.state_box.isHidden() and "Karnataka" in screen.state_pick.itemText(0)
    screen.state_pick.setCurrentIndex(screen.state_pick.findData("33"))
    assert tax_shown(screen) == (False, False, True) and "180" in screen.igst_lbl.text()
    assert screen._bill_request("A", "9", "c")["extra"]["place_of_supply"] == "33"
    screen._clear_cart()
    assert screen.state_pick.currentData() is None


def test_a_gstin_from_another_state_shows_igst_without_choosing(screen):
    screen._show_tax_state({"shop_state": "29"})
    screen.gstin_input.setText("33ABCDE1234F1Z5")
    assert tax_shown(screen) == (False, False, True)
    # the server reads the GSTIN itself: nothing is forced on it
    assert "place_of_supply" not in screen._bill_request("A", "9", "c")["extra"]
    screen.gstin_input.clear()
    assert tax_shown(screen) == (True, True, False)


def test_a_known_buyers_gstin_counts_only_while_their_phone_is_there(screen):
    screen._show_tax_state({"shop_state": "29"})
    screen.phone_input.setText("9000000001")
    screen._lookup_done("9000000001", {"name": "Ravi", "gstin": "33ABCDE1234F1Z5"})
    assert tax_shown(screen) == (False, False, True) and screen.gstin_input.text() == ""
    screen.phone_input.setText("9000000002")
    assert tax_shown(screen) == (True, True, False)


def test_receipt_and_bill_details_say_igst():
    r = receipt_from_sale(SALE, [ITEM])
    assert (r["cgst"], r["sgst"], r["igst"]) == (0, 0, 180)
    text = bill_text(SALE, [ITEM])
    assert "IGST" in text and "CGST" not in text


def test_the_service_sends_the_state(monkeypatch):
    sent = {}

    class Api:
        def create_sale(self, token, items, customer_id, client_id, *a, **kw):
            sent.update(kw)
            return {}

        def _get(self, path, token, params=None, quiet=False):
            sent["path"] = path
            return {}

    svc = SalesService()
    svc._api = Api()
    monkeypatch.setattr(SalesService, "_token", lambda self: "t")
    svc.create_sale([], place_of_supply="33")
    svc.tax_state()
    assert sent == {"place_of_supply": "33", "path": "/sales/tax-state"}
