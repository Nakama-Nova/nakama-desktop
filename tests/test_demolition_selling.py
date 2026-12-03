"""Selling what came out of a demolished building on the counter bill, and moving wood to the depot."""

import pytest

from services.session import Session
from ui import sales_screen
from ui.demolition_screen import DemolitionScreen, tidy
from ui.recovered_line_dialog import RecoveredLineDialog
from ui.sales_screen import SalesScreen
from tests.test_demolition_screen import S, Places, Svc, settle

DOOR = {"id": "r9", "label": "DM-0001  Burma teak door", "quantity": "4.000", "unit": "pc", "estimated_value": "40000", "state": "in_yard"}
IRON = {"id": "r8", "label": "DM-0001  Iron", "quantity": "900.000", "unit": "kg", "estimated_value": "30000", "state": "at_site"}


def test_the_dialog_sends_part_of_an_item_with_no_gst_unless_chosen(qapp):
    d = RecoveredLineDialog(None, [DOOR, IRON])
    assert d.qty.value() == 4 and "price" in d._problem()
    d.item.setCurrentIndex(1)
    d.qty.setValue(500)
    d.price.setValue(18000)
    d.basis.setCurrentIndex(d.basis.findData("weight"))
    assert "kg from the weighbridge" in d._problem()
    d.weight.setValue(512.5)
    d.slip.setText("WB-77")
    line = d.line()
    assert line["server"] == {
        "demo_item_id": "r8", "quantity": 1, "demo_qty": "500.000", "rate": "18000.00", "demo_gst": "0.00",
        "sale_basis": "weight", "weight_kg": "512.500", "weigh_slip": "WB-77",
    }
    assert line["name"] == "DM-0001  Iron: 500 kg, 512.5 kg (slip WB-77)" and line["base"] == 18000
    d.qty.setValue(5000)
    assert d.qty.value() == 900  # never more than there is


def test_it_goes_on_the_bill_once_and_into_the_request(qapp, monkeypatch, dialogs):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    screen = SalesScreen()
    assert not screen.recovered_btn.isHidden()
    offered = []

    def accept(self):
        offered.append(self.item.count())
        self.price.setValue(9000)
        return 1

    monkeypatch.setattr(RecoveredLineDialog, "exec", accept)
    screen._recovered_loaded([DOOR])
    assert screen.table.item(0, screen.COL_NAME).text() == "DM-0001  Burma teak door: 4 pc"
    assert screen.table.item(0, screen.COL_PRICE).text() == "₹9,000.00"
    assert screen.table.cellWidget(0, screen.COL_QTY).text() == "4 pc"
    sent = screen._bill_request("Ravi", "9000000000", "c1")["items"]
    assert sent == [{"demo_item_id": "r9", "quantity": 1, "demo_qty": "4.000", "rate": "9000.00", "demo_gst": "0.00"}]
    assert screen._save_offline("Ravi", "9000000000", "c1") is False  # needs the server
    screen._recovered_loaded([DOOR])
    assert offered == [1] and len(screen._cart) == 1 and dialogs[-1][0] == "information"


def test_only_those_who_record_demolition_see_the_button(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["sales:sale:create"])
    assert SalesScreen().recovered_btn.isHidden()


@pytest.mark.parametrize(
    "form,sizes,problem",
    [("sawn", {"width_in": "6.000"}, "width and thickness"), ("log", {}, "girth"), ("log", {"girth_in": "48.000"}, "")],
)
def test_the_depot_form_asks_for_the_sizes_its_shape_needs(form, sizes, problem):
    data = {"form": form, "pieces": "2.000", "length_ft": "8.000", "width_in": None, "thickness_in": None, "girth_in": None, **sizes}
    tidied, said = tidy("depot", data)
    assert problem in said and (said or (tidied["pieces"] == 2 and tidied["girth_in"] == "48.00"))


def test_only_unsold_wood_can_go_to_the_depot_and_a_moved_item_is_left_alone(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    beam = S["recovered"][0]
    rows = [
        beam,
        {**beam, "id": "r2", "kind": "iron", "wood": None},
        {**beam, "id": "r3", "state": "in_depot"},
    ]

    class Three(Svc):
        def statement(self, bid):
            return {**S, "recovered": rows}

    s = DemolitionScreen(Three(), Places())
    s.refresh_data()
    settle(qapp)
    assert s.found.cellWidget(0, 7).text() == "To timber depot"
    assert s.found.cellWidget(1, 7) is None and s.found.cellWidget(1, 6) is not None
    assert s.found.cellWidget(2, 6) is None and s.found.item(2, 4).text() == "In the timber depot"
