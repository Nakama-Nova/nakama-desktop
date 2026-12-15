import pytest
from PyQt6.QtWidgets import QApplication

from services.demolition_service import MONEY, DemolitionService
from services.session import Session
from ui.demolition_partners import PartnerPanel, owes, partner_data, terms
from ui.workers import wait_for_jobs

BUILDING = {"id": "b1", "place_id": "p1"}
VIEW = {
    "building_id": "b1", "basis": "percent", "our_invested": "0.00", "our_money_missing": False, "result": "-100000.00", "result_with_yard": "-20000.00", "our_percent": "60.00",
    "our_share": "-60000.00", "our_share_with_yard": "-12000.00",
    "partners": [{"id": "x", "name": "Ravi", "kind": "percent", "share_percent": "40.00", "put_in": "50000.00", "taken_out": "0.00",
                  "share": "-40000.00", "share_with_yard": "-8000.00", "balance": "10000.00"}],
    "money": [{"id": "m", "partner_id": "x", "paid_on": "2026-12-01", "amount": "50000.00", "direction": "in", "method": "cash", "note": None}],
}


class Svc:
    def partners(self, bid):
        return VIEW


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def shown(qapp, monkeypatch, allowed):
    monkeypatch.setattr(Session, "_allowed", allowed)
    panel = PartnerPanel(Svc())
    panel.show_building(BUILDING)
    for _ in range(4):
        wait_for_jobs()
        qapp.processEvents()
    return panel


def test_shares_and_who_owes_whom_are_shown(qapp, monkeypatch):
    panel = shown(qapp, monkeypatch, ["*"])
    assert "loss ₹60,000" in panel.summary.text()
    assert panel.partners.item(0, 5).text().startswith("We owe ₹10,000")
    assert panel.partners.cellWidget(0, 6) and panel.money.cellWidget(0, 6)
    assert owes("-5").startswith("Owes us") and owes("0") == "Settled"


def test_looking_only_gives_no_buttons(qapp, monkeypatch):
    panel = shown(qapp, monkeypatch, [])
    assert not panel.partners.cellWidget(0, 6) and not panel.add_btn.isVisibleTo(panel)


def test_the_service_uses_the_partner_routes(monkeypatch):
    seen = []

    class Api:
        def __getattr__(self, name):
            return lambda path, token, **kw: seen.append((name, path)) or {}

    s = DemolitionService(Api())
    s.partners("b1")
    s.save_partner("b1", {})
    s.save_partner("b1", {}, "x")
    s.partner_money("x", {})
    s.remove_partner("x")
    s.our_money("b1", {})
    assert seen == [
        ("_get", "/demolition/buildings/b1/partners"),
        ("_post", "/demolition/buildings/b1/partners"),
        ("_put", "/demolition/partners/x"),
        ("_post", "/demolition/partners/x/money"),
        ("_delete_json", "/demolition/partners/x"),
        ("_post", "/demolition/buildings/b1/our-money"),
    ]
    assert MONEY == "demolition:money:write"


def test_only_a_fixed_percentage_needs_a_percentage():
    assert partner_data({"kind": "debt", "share_percent": "40"})[0]["share_percent"] is None
    assert partner_data({"kind": "percent", "share_percent": None})[1]
    assert partner_data({"kind": "percent", "share_percent": "40"})[0]["share_percent"] == "40.00"
    assert terms({"kind": "debt", "share_percent": "0"}) == "Debt"
    assert terms({"kind": "invested", "share_percent": "25.00"}) == "25% by money"
