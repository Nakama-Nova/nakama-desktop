"""The timber yard screen: the volume preview, the lot list with its filters and papers flag,
the receive form, issue / write off / count / move, and who gets which buttons."""

from decimal import Decimal

import pytest
from PyQt6.QtWidgets import QDialog, QPushButton

from services import timber_service as ts
from services.places_service import PlacesService
from services.session import Session
from services.timber_service import TimberService
from ui import timber_screen as screen_mod
from ui.timber_screen import LedgerDialog, MoveDialog, PiecesDialog, ReceiveDialog, SawDialog, TimberScreen
from ui.workers import wait_for_jobs


def settle(qapp):
    wait_for_jobs()
    qapp.processEvents()

YARD = {"id": "y1", "name": "Main yard", "is_active": True}
SHED = {"id": "y2", "name": "Shed", "is_active": True}
TEAK = {"id": "s1", "name": "Teak", "local_name": "Saguvani", "is_active": True}
GRADE = {"id": "g1", "name": "A", "sort_order": 1, "is_active": True}


def lot(code="TL-000001", **over):
    base = {
        "id": "l-" + code, "lot_code": code, "species_id": "s1", "grade_id": "g1", "form": "sawn", "length_ft": "10.00",
        "width_in": "12.00", "thickness_in": "2.00", "girth_in": None, "received_pieces": 30, "pieces": 30,
        "received_cft": "50.000", "cft": "50.000", "m3": "1.416", "place_id": "y1", "bay": "Stack 3",
        "seasoning": "green", "permit_no": "TP-118", "permit_expired": False, "status": "in_stock", "movements": [],
    }
    return {**base, **over}


class FakeSvc:
    def __init__(self, lots=None):
        self.lots_rows, self.calls = lots if lots is not None else [lot()], []

    def species(self):
        return [TEAK]

    def grades(self):
        return [GRADE]

    def lots(self, **kw):
        self.calls.append(("lots", kw))
        return self.lots_rows

    def summary(self):
        return [{"species": "Teak", "species_id": "s1", "place_id": "y1", "lots": 1, "pieces": 30, "cft": "50.000", "m3": "1.416"}]

    def lot(self, lot_id):
        return {**self.lots_rows[0], "movements": [{"kind": "receive", "pieces_delta": 30, "cft_delta": "50.000", "created_at": "2026-12-02T09:00:00Z", "note": "received"}]}

    def receive(self, data):
        self.calls.append(("receive", data))
        return lot("TL-000002")

    def issue(self, lot_id, pieces, note):
        self.calls.append(("issue", lot_id, pieces, note))
        return lot()

    def write_off(self, lot_id, pieces, note):
        self.calls.append(("write_off", lot_id, pieces, note))
        return lot()

    def adjust(self, lot_id, counted, note):
        self.calls.append(("adjust", lot_id, counted, note))
        return lot()

    def move(self, lot_id, place_id, bay, note=None):
        self.calls.append(("move", lot_id, place_id, bay))
        return lot()

    def seasoning(self, lot_id, state):
        self.calls.append(("seasoning", lot_id, state))
        return lot()

    def convert(self, lot_id, pieces, outputs, note=None):
        self.calls.append(("convert", lot_id, pieces, outputs, note))
        return {"lots": [lot("TL-000002")], "waste_cft": "0.000"}

    def save_stock_pdf(self, **kw):
        self.calls.append(("pdf-stock", kw))
        return "C:/tmp/timber-stock.pdf"

    def save_ledger_pdf(self, lot):
        self.calls.append(("pdf-ledger", lot["id"]))
        return "C:/tmp/TL-ledger.pdf"


@pytest.fixture
def make(qapp, monkeypatch):
    monkeypatch.setattr(PlacesService, "places", lambda self: [YARD, SHED])

    def build(allowed, lots=None):
        monkeypatch.setattr(Session, "_allowed", allowed)
        s = TimberScreen(FakeSvc(lots))
        s.refresh_data()
        return s

    return build


ALL = ["timber:lot:read", "timber:lot:receive", "timber:lot:move", "timber:lot:issue", "timber:master:write"]


def row_buttons(s, row=0):
    return [b.text() for b in s.table.cellWidget(row, screen_mod.C_ACTIONS).findChildren(QPushButton)]


def test_the_volume_rules_match_the_servers():
    assert ts.lot_cft(30, form="sawn", length_ft=10, width_in=12, thickness_in=2) == Decimal("50.000")
    assert ts.lot_cft(3, form="log", length_ft=10, girth_in=48) == Decimal("30.000")
    assert ts.lot_cft(1, form="sawn", length_ft=10) == 0  # a half-filled form is zero, not an error
    assert ts.to_m3("35.3147") == Decimal("1.000")


def test_size_text_for_sawn_and_logs():
    assert ts.size_text(lot()) == "10 ft x 12 in x 2 in"
    assert ts.size_text(lot(form="log", girth_in="48.00", length_ft="9.50")) == "9.5 ft, girth 48 in"


def test_the_list_shows_each_lot_with_its_yard_papers_and_summary(make):
    s = make(ALL, [lot(), lot("TL-000002", permit_expired=True, permit_no="TP-9", seasoning="kiln_dried", place_id="y2", bay=None)])
    assert s.table.rowCount() == 2
    cells = [s.table.item(0, c).text() for c in range(10)]
    assert cells[0] == "TL-000001" and cells[1] == "Teak" and cells[3] == "10 ft x 12 in x 2 in"
    assert cells[4] == "30" and cells[5].startswith("50.000 cft") and cells[6] == "Main yard, Stack 3"
    assert s.table.item(1, 8).text() == "TP-9 (expired)" and s.table.item(1, 7).text() == "Kiln dried"
    assert "Teak 50.0 cft" in s.summary.text()


def test_filters_are_sent_to_the_server(make):
    s = make(ALL)
    s.f_yard.setCurrentIndex(s.f_yard.findData("y2"))
    s.f_code.setText("TL-0000")
    s.refresh_data()
    kw = s._svc.calls[-1][1]
    assert kw["place_id"] == "y2" and kw["q"] == "TL-0000" and kw["status"] == "in_stock"


def test_buttons_follow_what_each_yard_allows(make):
    s = make(ALL)
    assert [t for t in row_buttons(s)] == ["Ledger", "Move", "Dry", "Issue", "Waste", "Count", "Cost"]
    assert not s.receive_btn.isHidden() and not s.masters_btn.isHidden()
    s = make(["timber:lot:read"])  # an achari: can look
    assert row_buttons(s) == ["Ledger"] and s.receive_btn.isHidden() and s.masters_btn.isHidden()
    s = make(ALL, [lot(status="used_up")])
    assert row_buttons(s) == ["Ledger", "Cost"]  # only its bill can still be entered


def test_a_depot_manager_gets_buttons_only_for_their_own_yard(make, monkeypatch):
    s = make(["timber:lot:read"], [lot(), lot("TL-000002", place_id="y2")])
    monkeypatch.setattr(Session, "_by_plant_unit", {"y1": ["timber:lot:move", "timber:lot:issue"]})
    s._show(s._fetch())
    assert "Issue" in row_buttons(s, 0) and row_buttons(s, 1) == ["Ledger"]


def test_the_cost_of_a_lot_can_be_entered_later(make, monkeypatch, qapp):
    s = make(ALL)
    s._svc.set_cost = lambda lot_id, cost: s._svc.calls.append(("cost", lot_id, cost))
    for typed, sent in ((5000.0, "5000.00"), (0.0, None)):  # 0 takes the figure off
        monkeypatch.setattr(screen_mod.QInputDialog, "getDouble", lambda *a, v=typed: (v, True))
        s._cost(lot())
        settle(qapp)
        assert ("cost", "l-TL-000001", sent) in s._svc.calls


def test_the_receive_dialog_works_out_the_volume_as_you_type(qapp):
    d = ReceiveDialog(None, [TEAK], [GRADE], [YARD])
    assert d.volume.text() == "fill in the measurements"
    d.length.setValue(10)
    d.width.setValue(12)
    d.thick.setValue(2)
    d.pieces.setValue(30)
    assert d.volume.text().startswith("50.000 cft")
    d.form_kind.setCurrentIndex(d.form_kind.findData("log"))
    assert not d.width.isEnabled() and d.girth.isEnabled() and d.volume.text() == "fill in the measurements"
    d.girth.setValue(48)
    d.pieces.setValue(3)
    assert d.volume.text().startswith("30.000 cft")
    data = d.get_data()
    assert data["form"] == "log" and data["girth_in"] == "48.00" and "width_in" not in data and data["pieces"] == 3


def test_receiving_sends_the_lot_and_refuses_an_empty_form(make, monkeypatch, dialogs, qapp):
    s = make(ALL)

    def fill(self):
        self.length.setValue(10)
        self.width.setValue(12)
        self.thick.setValue(2)
        self.pieces.setValue(30)
        self.bay.setText("Stack 9")
        self.permit.setText("TP-77")
        self.cost.setValue(60000)
        self._check()
        return QDialog.DialogCode.Accepted if self.result() != QDialog.DialogCode.Rejected and self.volume.text().startswith("50") else QDialog.DialogCode.Rejected

    monkeypatch.setattr(ReceiveDialog, "exec", fill)
    s._receive()
    settle(qapp)
    sent = [c for c in s._svc.calls if c[0] == "receive"][0][1]
    assert sent["species_id"] == "s1" and sent["place_id"] == "y1" and sent["bay"] == "Stack 9"
    assert sent["permit_no"] == "TP-77" and sent["cost_total"] == "60000.00" and sent["length_ft"] == "10.00"
    empty = ReceiveDialog(None, [TEAK], [GRADE], [YARD])
    empty._check()
    assert any("measurements" in text for _k, _t, text in dialogs)


def test_issue_waste_count_and_move_call_the_server_with_the_note(make, monkeypatch, qapp):
    s = make(ALL)
    the_lot = s._lots[0]

    def take(self):
        self.pieces.setValue(5)
        self.note.setText("Order 118 doors")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(PiecesDialog, "exec", take)
    s._take(the_lot, "issue")
    settle(qapp)
    s._take(the_lot, "write-off")
    settle(qapp)
    s._count(the_lot)
    settle(qapp)
    assert ("issue", the_lot["id"], 5, "Order 118 doors") in s._svc.calls
    assert ("write_off", the_lot["id"], 5, "Order 118 doors") in s._svc.calls
    assert ("adjust", the_lot["id"], 5, "Order 118 doors") in s._svc.calls

    def go(self):
        self.yard.setCurrentIndex(self.yard.findData("y2"))
        self.bay.setText("Shed 1")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(MoveDialog, "exec", go)
    s._move(the_lot)
    settle(qapp)
    assert ("move", the_lot["id"], "y2", "Shed 1") in s._svc.calls


def test_a_note_is_required_before_pieces_leave(qapp, dialogs):
    d = PiecesDialog(None, "Issue", lot())
    d._check()
    assert d.result() != QDialog.DialogCode.Accepted and any("which job" in text for _k, _t, text in dialogs)
    assert d.pieces.maximum() == 30


def test_the_ledger_lists_what_happened(qapp):
    d = LedgerDialog(None, {**lot(), "movements": [
        {"kind": "receive", "pieces_delta": 30, "cft_delta": "50.000", "created_at": "2026-12-02T09:00:00Z", "note": "received"},
        {"kind": "move", "pieces_delta": 0, "cft_delta": "0", "to_place_id": "y2", "created_at": "2026-12-03T10:00:00Z", "note": None},
    ]}, {"y2": "Shed"})
    assert d.table.rowCount() == 2 and d.table.item(0, 2).text() == "+30" and d.table.item(1, 1).text() == "Move to Shed"


def test_a_server_refusal_is_shown_in_plain_words(make, monkeypatch, dialogs, qapp):
    from services.api_client import APIError

    s = make(ALL)

    def refuse(*a, **k):
        raise APIError(422, '{"detail": "TL-000001 has 30 piece(s) left"}')

    s._svc.issue = refuse
    monkeypatch.setattr(PiecesDialog, "exec", lambda self: (self.note.setText("job"), QDialog.DialogCode.Accepted)[1])
    s._take(s._lots[0], "issue")
    settle(qapp)
    assert any("30 piece(s) left" in text for _k, _t, text in dialogs) and s._busy is False


def test_the_service_talks_to_the_right_routes(monkeypatch):
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append(("get", path, params))
            return []

        def _post(self, path, token, json=None, quiet=False):
            calls.append(("post", path, json))
            return {}

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    svc = TimberService(Api())
    svc.lots(status="all", place_id="y1", q="TL-1")
    svc.issue("L1", 5, "doors")
    svc.write_off("L1", 1, "termite")
    svc.adjust("L1", 18, "count")
    svc.move("L1", "y2", "Shed 1")
    svc.seasoning("L1", "air_dried")
    assert calls[0] == ("get", "/timber/lots", {"status": "all", "limit": 200, "place_id": "y1", "q": "TL-1"})
    assert [c[1] for c in calls[1:]] == ["/timber/lots/L1/issue", "/timber/lots/L1/write-off", "/timber/lots/L1/adjust", "/timber/lots/L1/move", "/timber/lots/L1/seasoning"]
    assert calls[4][2] == {"place_id": "y2", "bay": "Shed 1", "note": None}


def test_print_the_stock_with_the_filters_on_screen_and_a_lot_ledger(make, qapp):
    s = make(ALL)
    opened = []
    s._open = opened.append
    s.f_status.setCurrentIndex(s.f_status.findData("all"))
    settle(qapp)
    s.print_btn.click()
    s._print_ledger(s._lots[0])
    settle(qapp)
    stock = [c for c in s._svc.calls if c[0] == "pdf-stock"][-1][1]
    assert stock["status"] == "all" and stock["place_id"] is None
    assert ("pdf-ledger", "l-TL-000001") in s._svc.calls
    assert sorted(opened) == ["C:/tmp/TL-ledger.pdf", "C:/tmp/timber-stock.pdf"]


def test_the_ledger_window_has_a_print_button_only_when_it_can_print(qapp):
    printed = []
    with_print = LedgerDialog(None, lot(), {}, printed.append)
    with_print.print_btn.click()
    assert printed and printed[0]["lot_code"] == "TL-000001"
    assert not hasattr(LedgerDialog(None, lot(), {}), "print_btn")


def test_the_stock_and_ledger_pdfs_come_from_their_routes(monkeypatch, tmp_path):
    asked = []

    class Api:
        def get_pdf(self, path, token, what="document"):
            asked.append(path)
            return b"%PDF-1.4 x"

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    svc = TimberService(Api())
    svc.save_stock_pdf(status="all", species_id="s1", q="TL")
    svc.save_ledger_pdf({"id": "l9", "lot_code": "TL-9"})
    assert asked == ["/timber/lots.pdf?status=all&species_id=s1&q=TL", "/timber/lots/l9/ledger.pdf"]


# ------------------------------------------------------------------ sawing logs
def logs(**over):
    # 3 logs, 10 ft, girth 48 in: 10 cft each by the quarter-girth rule
    return lot(**{"form": "log", "girth_in": "48.00", "width_in": None, "thickness_in": None,
                  "pieces": 3, "received_pieces": 3, "cft": "30.000", "received_cft": "30.000", **over})


def size(d, row, pieces, length, width, thick):
    for box, value in zip(d.rows[row], (pieces, length, width, thick)):
        box.setValue(value)


def test_only_logs_can_be_sawn(make):
    assert "Saw" in row_buttons(make(ALL, [logs()]))
    assert "Saw" not in row_buttons(make(ALL))  # sawn timber
    assert "Saw" not in row_buttons(make(["timber:lot:read"], [logs()]))


def test_the_saw_dialog_shows_the_waste_as_you_type(qapp):
    d = SawDialog(None, logs())
    d.pieces.setValue(2)
    size(d, 0, 6, 10, 12, 2)  # 10 cft
    assert d.result_label.text() == "Sawn 10.000 cft of 20.000 cft: waste 10.000 cft (50% yield)"
    d.add_btn.click()
    size(d, 1, 3, 10, 6, 2)  # 2.5 cft
    assert d.result_label.text().startswith("Sawn 12.500 cft of 20.000 cft")
    d.note.setText("band saw")
    assert d.get_data() == (2, [
        {"pieces": 6, "length_ft": "10.00", "width_in": "12.00", "thickness_in": "2.00"},
        {"pieces": 3, "length_ft": "10.00", "width_in": "6.00", "thickness_in": "2.00"},
    ], "band saw")


def test_the_saw_dialog_refuses_nothing_half_a_size_and_too_much_wood(qapp, dialogs):
    d = SawDialog(None, logs())
    d._check()
    d.add_btn.click()
    size(d, 0, 6, 10, 12, 2)
    size(d, 1, 1, 10, 0, 0)  # half filled
    d._check()
    size(d, 1, 0, 0, 0, 0)
    size(d, 0, 40, 10, 12, 2)  # 66.7 cft out of one 10 cft log
    d._check()
    said = " | ".join(text for _k, _t, text in dialogs)
    assert d.result() != QDialog.DialogCode.Accepted
    assert "at least one size" in said and "every measure" in said and "more wood" in said


def test_sawing_sends_the_sizes_and_says_what_was_made(make, monkeypatch, qapp):
    s = make(ALL, [logs()])
    said = []
    monkeypatch.setattr(screen_mod, "toast", lambda _w, text: said.append(text))

    def fill(self):
        size(self, 0, 6, 10, 12, 2)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SawDialog, "exec", fill)
    s._saw(s._lots[0])
    settle(qapp)
    assert ("convert", "l-TL-000001", 1, [{"pieces": 6, "length_ft": "10.00", "width_in": "12.00", "thickness_in": "2.00"}], None) in s._svc.calls
    assert said == ["Sawn into TL-000002; waste 0.000 cft"]


def test_the_service_saws_through_the_convert_route(monkeypatch):
    calls = []

    class Api:
        def _post(self, path, token, json=None, quiet=False):
            calls.append((path, json))
            return {}

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    TimberService(Api()).convert("L1", 2, [{"pieces": 1}])
    assert calls == [("/timber/lots/L1/convert", {"pieces": 2, "outputs": [{"pieces": 1}], "note": None})]
