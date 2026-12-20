"""The Estimates screen: what it sends when an estimate is saved and accepted."""

from PyQt6.QtWidgets import QApplication

from services.session import Session
from ui import estimates_screen as scr

app = QApplication.instance() or QApplication([])

ROW = {
    "id": "e1", "number": "EST-2026-0001", "kind": "furniture", "title": "Teak table", "party_name": "Ravi",
    "party_phone": "9812345670", "status": "open", "total": "11800.00", "expected_profit": "2000.00",
    "direction": None, "profit_percent": "25", "gst_percent": "18", "quoted_amount": None, "valid_days": 15,
    "lines": [{"section": "wood", "description": "Teak", "quantity": "10", "unit": "cft", "rate": "800", "piece": "Table"}],
}


def test_an_estimate_is_sent_back_as_it_was_typed():
    dialog = scr.EstimateDialog(None, ROW)
    assert dialog.problem() == ""
    sent = dialog.data()
    assert sent["lines"] == [
        {"piece": "Table", "section": "wood", "description": "Teak", "quantity": "10.000", "unit": "cft", "rate": "800.00"}
    ]
    assert sent["profit_percent"] == "25.00" and sent["quoted_amount"] is None


def test_a_blank_estimate_is_not_saved_and_demolition_offers_recovered_material():
    dialog = scr.EstimateDialog(None)
    assert dialog.problem()
    section = dialog.lines.cellWidget(0, 0)
    assert section.findData("recovered") < 0
    dialog.kind.setCurrentIndex(dialog.kind.findData("demolition"))
    assert section.findData("recovered") >= 0


def test_accepting_asks_only_what_that_kind_needs():
    assert set(scr.AcceptDialog(None, ROW, []).data()) == {"expected_delivery"}
    demolition = scr.AcceptDialog(None, {**ROW, "kind": "demolition"}, [{"id": "p1", "name": "Yard"}])
    assert demolition.data() == {"place_id": "p1", "client_kind": "private"}
    assert scr.AcceptDialog(None, {**ROW, "kind": "timber"}, []).data() == {}


def test_open_estimates_have_buttons(monkeypatch):
    monkeypatch.setattr(Session, "can", staticmethod(lambda *_: True))
    screen = scr.EstimatesScreen(svc=object(), letters=object())
    screen._show([ROW, {**ROW, "status": "accepted", "direction": "we_pay"}])
    assert screen.table.item(1, 3).text().startswith("We pay")
    assert screen.table.cellWidget(0, 6).layout().count() == 7  # six buttons (including Convert to Order) and the stretch
    assert screen.table.cellWidget(1, 6).layout().count() == 1


def test_timber_is_added_from_the_price_list():
    price = {"species": "Teak", "form": "sawn", "grade": "First", "unit": "cft", "rate": "3200.00", "species_id": "s1", "grade_id": "g1"}
    dialog = scr.EstimateDialog(None, prices=[price])
    dialog.price_pick.setCurrentIndex(1)
    dialog.price_pick.activated.emit(1)
    assert dialog.lines.rowCount() == 1 and dialog.price_pick.currentIndex() == 0  # the blank line made way
    assert dialog.data()["lines"] == [
        {"species_id": "s1", "grade_id": "g1", "form": "sawn", "section": "wood", "description": "Teak, sawn, First", "quantity": "1.000", "unit": "cft", "rate": "3200.00"}
    ]
    assert scr.EstimateDialog(None).price_pick.isHidden()  # no price list, no picker

