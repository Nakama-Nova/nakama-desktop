"""The timber price list on the yard screen, and the counter filling the rate in."""

import pytest

from services.session import Session
from services.timber_service import TimberService
from ui.timber_line_dialog import TimberLineDialog
from ui.timber_prices import PriceListDialog
from ui.workers import wait_for_jobs

TEAK = {"id": "s1", "name": "Teak", "is_active": True}
GRADE = {"id": "g1", "name": "A", "is_active": True}
PRICE = {"id": "p1", "species_id": "s1", "species": "Teak", "grade_id": None, "grade": None,
         "form": "sawn", "unit": "cft", "rate": "3200.00"}


class FakeSvc:
    def __init__(self):
        self.rows, self.calls = [PRICE], []

    def prices(self):
        return self.rows

    def save_price(self, data):
        self.calls.append(("save", data))
        return PRICE

    def delete_price(self, price_id):
        self.calls.append(("delete", price_id))

    def save_price_pdf(self):
        self.calls.append(("pdf",))
        return "C:/tmp/prices.pdf"


def settle(qapp):
    wait_for_jobs()
    qapp.processEvents()


def open_list(qapp, monkeypatch, allowed):
    monkeypatch.setattr(Session, "_allowed", allowed)
    d = PriceListDialog(None, FakeSvc(), [TEAK], [GRADE])
    settle(qapp)
    return d


def test_the_list_shows_each_rate_and_saves_a_new_one(qapp, monkeypatch):
    d = open_list(qapp, monkeypatch, ["timber:master:write"])
    assert [d.table.item(0, c).text() for c in range(4)] == ["Teak", "Any grade", "Sawn", "Cubic foot (cft)"]
    assert "3,200" in d.table.item(0, 4).text()
    d.grade.setCurrentIndex(d.grade.findData("g1"))
    d.unit.setCurrentIndex(d.unit.findData("rft"))
    d.rate.setValue(150)
    d.add_btn.click()
    settle(qapp)
    assert ("save", {"species_id": "s1", "grade_id": "g1", "form": "sawn", "unit": "rft", "rate": "150.00"}) in d._svc.calls


def test_removing_and_printing(qapp, monkeypatch):
    d = open_list(qapp, monkeypatch, ["timber:master:write"])
    opened = []
    d._open = opened.append
    d.table.selectRow(0)
    d.remove_btn.click()
    d.print_btn.click()
    settle(qapp)
    assert ("delete", "p1") in d._svc.calls and opened == ["C:/tmp/prices.pdf"]


def test_without_the_right_the_list_can_only_be_read_and_printed(qapp, monkeypatch):
    d = open_list(qapp, monkeypatch, ["timber:lot:read"])
    assert d.add_btn.isHidden() and d.remove_btn.isHidden() and not d.print_btn.isHidden()


def test_a_zero_rate_is_not_sent(qapp, monkeypatch, dialogs):
    d = open_list(qapp, monkeypatch, ["timber:master:write"])
    d.add_btn.click()
    settle(qapp)
    assert not d._svc.calls and any("rate" in text.lower() for _k, _t, text in dialogs)


LOT = {"id": "l1", "label": "TL-1 Teak", "pieces": 10, "cft": "20.000", "cft_per_piece": "2.000",
       "form": "sawn", "length_ft": "10.00", "prices": {"cft": 3200.0, "piece": 6000.0}}


def test_the_bill_fills_the_rate_from_the_list(qapp):
    d = TimberLineDialog(None, [LOT, {**LOT, "id": "l2", "prices": {}}])
    assert d.rate.value() == 3200
    d.unit.setCurrentIndex(d.unit.findData("piece"))
    assert d.rate.value() == 6000
    d.unit.setCurrentIndex(d.unit.findData("rft"))  # no rate for running feet
    assert d.rate.value() == 0
    d.unit.setCurrentIndex(d.unit.findData("cft"))
    d.lot.setCurrentIndex(1)  # a lot with no rate must not keep the last one
    assert d.rate.value() == 0


def test_a_rate_the_cashier_typed_stays(qapp):
    d = TimberLineDialog(None, [LOT])
    d.rate.setValue(3000)
    d.pieces.setValue(3)
    assert d.rate.value() == 3000


def test_an_older_server_sends_no_prices(qapp):
    d = TimberLineDialog(None, [{k: v for k, v in LOT.items() if k != "prices"}])
    assert d.rate.value() == 0


def test_the_service_talks_to_the_price_routes(monkeypatch):
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append(("get", path))
            return []

        def _put(self, path, token, json=None, quiet=False):
            calls.append(("put", path))
            return {}

        def _delete_json(self, path, token, params=None):
            calls.append(("delete", path))

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    svc = TimberService(Api())
    svc.prices()
    svc.save_price({})
    svc.delete_price("p1")
    assert calls == [("get", "/timber/prices"), ("put", "/timber/prices"), ("delete", "/timber/prices/p1")]
