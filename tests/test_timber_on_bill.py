"""Timber on the counter bill: the sums, the Add timber dialog, the cart line, the request
sent to the server, no offline saving, and the receipt."""

from decimal import Decimal

import pytest

from services import timber_bill as tb
from services.sales_service import SalesService
from services.session import Session
from ui.bill_payments import ReturnDialog
from ui.receipt_render import receipt_from_sale
from ui.sales_screen import CartItem, SalesScreen
from ui.timber_line_dialog import TimberLineDialog

LOT = {"id": "l1", "label": "TL-000001  Teak 10 ft x 12 x 2 in  A", "length_ft": "10.00", "pieces": 30, "cft": "50.000", "cft_per_piece": "1.667"}
OLD = {"id": "l2", "label": "TL-000002  Old wood", "length_ft": "6.00", "pieces": 4, "cft": "9.000", "cft_per_piece": "2.250"}


@pytest.mark.parametrize(
    "unit,expected",
    [("cft", Decimal("10.002")), ("rft", Decimal("60.00")), ("piece", Decimal(6)), ("kg", None)],
)
def test_the_billed_quantity_follows_the_unit(unit, expected):
    assert tb.derived_qty(unit, 6, LOT) == expected


def test_gst_is_charged_on_the_wood_and_the_charge():
    assert tb.amounts(40, 30, 150, 12) == (Decimal("1350.00"), Decimal("162.00"))


def test_the_line_sent_to_the_server():
    line = tb.request_line("l1", 3, "rft", 40, 30, 150, "cutting", 12)
    assert line == {
        "timber_lot_id": "l1", "quantity": 3, "unit": "rft", "rate": "40.00", "timber_qty": "30.000",
        "gst_percent": "12.00", "charge": "150.00", "charge_note": "cutting",
    }
    assert "charge" not in tb.request_line("l1", 1, "piece", 5, 1, 0, "ignored", 18)


def test_the_dialog_fills_the_quantity_until_the_cashier_types_one(qapp):
    d = TimberLineDialog(None, [LOT, OLD])
    d.pieces.setValue(6)
    assert d.qty.value() == pytest.approx(10.002)
    d.unit.setCurrentIndex(1)  # running foot
    assert d.qty.value() == 60
    d.qty.setValue(55)  # a cut piece: what is billed is typed
    d.pieces.setValue(5)
    assert d.qty.value() == 55
    d.lot.setCurrentIndex(1)  # another lot starts over
    assert d.pieces.maximum() == 4 and d.qty.value() == 24  # 4 pieces x 6 ft


def test_kg_must_be_weighed_and_a_rate_is_needed(qapp):
    d = TimberLineDialog(None, [OLD])
    d.unit.setCurrentIndex(3)
    assert d.qty.value() == 0 and "weigh" in d._problem()
    d.qty.setValue(42.5)
    assert "rate" in d._problem()
    d.rate.setValue(35)
    assert d._problem() == ""
    line = d.line()
    assert line["base"] == 1487.5 and line["server"]["unit"] == "kg" and line["server"]["timber_qty"] == "42.500"


def timber_item(**over):
    t = {"server": tb.request_line("l1", 6, "cft", 1000, "10", 150, "cutting", 18), "unit": "cft", "base": 10150.0, "qty": 10.0, **over}
    return CartItem("timber-1", "Teak", 1000.0, 18.0, quantity=6, timber=t)


@pytest.fixture
def screen(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["sales:sale:create"])
    s = SalesScreen()
    s._cart.append(timber_item())
    s._cart.append(CartItem("i1", "Chair", 500.0, 18.0, quantity=2))
    s._refresh_table()
    return s


def test_a_timber_line_and_a_product_make_one_total(screen):
    assert screen._total == pytest.approx((10150 + 1000) * 1.18)
    assert screen.table.item(0, SalesScreen.COL_PRICE).text().endswith("/cft")
    assert "6 pc" in screen.table.cellWidget(0, SalesScreen.COL_QTY).text()


def test_the_bill_sends_the_timber_line_as_the_server_wants_it(screen):
    items = screen._bill_request("Ravi", "9000000000", "c1")["items"]
    assert items[0]["timber_lot_id"] == "l1" and items[0]["charge"] == "150.00"
    assert items[1] == {"item_id": "i1", "quantity": 2}


def test_timber_is_never_saved_offline(screen, dialogs):
    assert screen._save_offline("Ravi", "9000000000", "c1") is False
    assert any("offline" in text for _k, _t, text in dialogs)
    assert len(screen._cart) == 2


def test_the_picker_asks_for_the_place_sold_from(monkeypatch):
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append((path, params))
            return []

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    SalesService(Api()).timber_lots("p1")
    SalesService(Api()).timber_lots()
    assert calls == [("/sales/timber-lots", {"place_id": "p1"}), ("/sales/timber-lots", None)]


def test_the_receipt_shows_the_units_billed_not_the_pieces():
    r = receipt_from_sale(
        {"total_amount": "11977"},
        [{"item_name": "Teak", "quantity": 6, "price_at_sale": "1000", "timber_qty": "10.000", "timber_unit": "cft", "gst_percent": "18", "total_price": "11977"}],
    )
    assert r["lines"][0]["qty"] == 10 and r["lines"][0]["amount"] == 11977


def test_gst_is_picked_from_a_few_rates_or_typed(qapp):
    d = TimberLineDialog(None, [LOT])
    d.rate.setValue(100)
    assert d.line()["gst"] == 18  # the usual one comes first
    d.gst.setCurrentIndex(2)
    assert d.line()["gst"] == 0 and d.line()["server"]["gst_percent"] == "0.00"
    d.gst.setEditText("12.5")
    assert d.line()["gst"] == 12.5 and d._problem() == ""
    for bad in ("", "abc", "140"):
        d.gst.setEditText(bad)
        assert "GST" in d._problem()


SAWN = {**LOT, "form": "sawn", "width_in": "12.00", "thickness_in": "2.00", "girth_in": None}


def test_a_cut_piece_bills_what_is_taken_and_keeps_the_rest(qapp):
    d = TimberLineDialog(None, [SAWN])
    d.rate.setValue(100)
    assert d.line()["server"].get("offcut") is None
    d.offcut.on.setChecked(True)
    assert "length" in d._problem()
    d.offcut.length.setValue(4)
    assert d.qty.value() == pytest.approx(1.667 - 0.667)  # 4 ft of the 12 x 2 stays
    d.unit.setCurrentIndex(1)  # running foot
    assert d.qty.value() == 6
    line = d.line()
    assert line["server"]["offcut"] == {"length_ft": "4.00", "pieces": 1} and "cut to size" in line["name"]
    d.offcut.width.setValue(6)
    assert d.line()["server"]["offcut"]["width_in"] == "6.00"


def returned(**over):
    item = {"id": "s1", "item_name": "Teak", "quantity": 2, "total_price": "1180", "timber_lot_id": "l1", **over}
    d = ReturnDialog(None, {"invoice_number": "INV-1", "discount": "0"}, [item])
    d.spins[0].setValue(1)
    return d


def test_timber_can_come_back_whole_or_measured(qapp):
    d = returned()
    assert d._cut_problem() == "" and d.lines() == [{"sale_item_id": "s1", "quantity": 1}]
    d.cuts[0].on.setChecked(True)
    assert "length" in d._cut_problem()
    d.cuts[0].length.setValue(6)
    assert d.lines()[0]["offcut"] == {"length_ft": "6.00", "pieces": 1}
    d.restock.setChecked(False)  # damaged: nothing goes into stock, so no measures are sent
    assert "offcut" not in d.lines()[0]


def test_timber_that_was_cut_must_be_measured_to_go_back_into_stock(qapp):
    d = returned(timber_offcut_lot_id="l9")
    assert "measure" in d._cut_problem()
    d.restock.setChecked(False)
    assert d._cut_problem() == ""


def test_a_product_line_has_no_measures(qapp):
    d = returned(timber_lot_id=None)
    assert d.cuts == {}
