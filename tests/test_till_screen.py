"""The till screen: opening a shift, the X-report, cash in and out, closing blind with a count,
the printable Z-report, past shifts for managers, and the reminder on the New Bill screen."""

from decimal import Decimal

import pytest
from PyQt6.QtWidgets import QDialog

from services.api_client import APIError, ForbiddenError
from services.places_service import PlacesService
from services.session import Session
from services.till_service import TillService, count_total
from ui import till_render
from ui import till_screen as ts
from ui.till_screen import CashDialog, CloseDialog, TillScreen, ZReportDialog, reason
from ui.workers import wait_for_jobs

SHOP = {"id": "p1", "name": "Shop", "has_till": True, "is_active": True, "kind": "shop"}
YARD = {"id": "p2", "name": "Yard", "has_till": False, "is_active": True, "kind": "plant"}
REPORT = {
    "sales_count": 3, "sales_total": "600.00", "discount_total": "0.00", "tax_total": "0.00",
    "by_method": [
        {"method": "cash", "received": "500.00", "refunded": "0.00", "net": "500.00", "count": 2},
        {"method": "upi", "received": "100.00", "refunded": "0.00", "net": "100.00", "count": 1},
    ],
    "cash_received": "500.00", "cash_refunded": "0.00", "pay_in": "50.00", "pay_out": "20.00",
    "opening_float": "500.00", "expected_cash": "1030.00", "cancelled_with_payments": "0.00",
}
OPEN = {
    "id": "s1", "plant_unit_id": "p1", "status": "open", "opened_by": "me", "opened_at": "2026-12-01T09:00:00+00:00",
    "opening_float": "500.00", "report": REPORT,
    "movements": [{"id": "m1", "kind": "pay_out", "amount": "20.00", "reason": "tea and sugar", "created_by": "me", "created_at": "2026-12-01T10:00:00+00:00"}],
}
CLOSED = {**OPEN, "status": "closed", "closed_by": "me", "closed_at": "2026-12-01T18:00:00+00:00", "counted_cash": "1020.00",
          "expected_cash": "1030.00", "variance": "-10.00", "close_note": "wrong change", "report": REPORT}


class FakeTill:
    def __init__(self, session=None, history=None):
        self.session, self.history_rows, self.calls = session, history or [], []

    def current(self, place_id):
        return self.session

    def open(self, place_id, opening_float):
        self.calls.append(("open", place_id, str(opening_float)))
        self.session = {**OPEN, "opening_float": str(opening_float), "movements": []}
        return self.session

    def cash(self, sid, kind, amount, why):
        self.calls.append(("cash", kind, str(amount), why))
        return self.session

    def close(self, sid, counted, breakdown, note):
        self.calls.append(("close", str(counted), breakdown, note))
        self.session = None
        return CLOSED

    def history(self, place_id=None, limit=30):
        return self.history_rows


@pytest.fixture
def screen(qapp, monkeypatch):
    monkeypatch.setattr(PlacesService, "places", lambda self: [SHOP, YARD])
    monkeypatch.setattr(Session, "get_user_id", classmethod(lambda cls: "me"))

    def make(allowed, session=None, history=None):
        monkeypatch.setattr(Session, "_allowed", allowed)
        monkeypatch.setattr(ts.ZReportDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
        s = TillScreen(FakeTill(session, history))
        s.refresh_data()
        return s

    return make


def wait(qapp):
    wait_for_jobs()
    qapp.processEvents()


def test_count_total_adds_notes_and_coins():
    assert count_total({"500": 2, "20": 3, "1": 4}) == Decimal("1064")


def test_only_counters_with_a_till_are_offered(screen):
    s = screen(["pos:till:open"])
    assert [s.place.itemText(i) for i in range(s.place.count())] == ["Shop"]
    assert s.stack.currentIndex() == 0 and "No till is open at Shop" in s.shut_label.text()


def test_a_person_with_no_till_right_gets_an_explanation(screen):
    s = screen([])
    assert s.place.count() == 0 and not s.open_btn.isEnabled() and "no counter" in s.shut_label.text()


def test_opening_a_shift_sends_the_counted_float(screen, qapp):
    s = screen(["pos:till:open"])
    s.float_box.setValue(500)
    s._open()
    wait(qapp)
    assert s._svc.calls == [("open", "p1", "500.00")]
    s.refresh_data()
    assert s.stack.currentIndex() == 1 and "open since" in s.live_label.text()


def test_the_live_view_shows_takings_and_the_drawer(screen):
    s = screen(["pos:till:open", "pos:till:manage", "pos:till:cash_move"], OPEN)
    assert s.stack.currentIndex() == 1
    assert s.methods.item(0, 0).text() == "Cash" and s.methods.item(0, 2).text() == "₹500.00"
    drawer = {s.drawer.item(r, 0).text(): s.drawer.item(r, 1).text() for r in range(s.drawer.rowCount())}
    assert drawer["Should hold"] == "₹1,030.00" and drawer["Opening float"] == "₹500.00"
    assert s.moves.item(0, 1).text() == "tea and sugar"
    assert not s.in_btn.isHidden() and not s.out_btn.isHidden()


def test_a_cashier_counts_blind_and_cannot_move_cash(screen):
    s = screen(["pos:till:open"], OPEN)
    drawer = [s.drawer.item(r, 0).text() for r in range(s.drawer.rowCount())]
    assert "Should hold" not in drawer
    assert s.in_btn.isHidden() and s.out_btn.isHidden()
    assert s.history_table.isHidden()  # past shifts are for managers


def test_another_cashiers_till_cannot_be_closed_by_a_cashier(screen):
    s = screen(["pos:till:open"], {**OPEN, "opened_by": "someone else"})
    assert not s.close_btn.isEnabled()
    s = screen(["pos:till:open", "pos:till:manage"], {**OPEN, "opened_by": "someone else"})
    assert s.close_btn.isEnabled()


def test_cash_in_and_out_go_to_the_server_with_the_reason(screen, qapp, monkeypatch):
    s = screen(["pos:till:open", "pos:till:cash_move"], OPEN)
    monkeypatch.setattr(CashDialog, "exec", lambda self: (self.amount.setValue(20), self.reason.setText("tea and sugar"), QDialog.DialogCode.Accepted)[-1])
    s._cash("pay_out")
    wait(qapp)
    assert s._svc.calls == [("cash", "pay_out", "20.00", "tea and sugar")]


def test_the_close_dialog_totals_the_count_and_sends_it_only_when_it_adds_up(qapp):
    d = CloseDialog(None, expected=None)
    d.counts["500"].setValue(2)
    d.counts["20"].setValue(1)
    total, breakdown, _note = d.get_data()
    assert total == Decimal("1020.00") and breakdown == {"500": 2, "20": 1}
    d.total.setValue(1000)  # typed over: no longer matches the notes
    total, breakdown, _note = d.get_data()
    assert total == Decimal("1000.00") and breakdown is None


def test_a_manager_sees_what_the_system_expects_a_cashier_does_not(qapp):
    labels = lambda d: " ".join(label.text() for label in d.findChildren(ts.QLabel))  # noqa: E731
    assert "expects ₹1,030.00" in labels(CloseDialog(None, expected="1030.00"))
    assert "expects" not in labels(CloseDialog(None, expected=None))


def test_closing_sends_the_count_then_shows_the_z_report(screen, qapp, monkeypatch):
    shown = []
    s = screen(["pos:till:open", "pos:till:manage"], OPEN)

    def close_exec(self):
        self.counts["500"].setValue(2)
        self.counts["20"].setValue(1)
        self.note.setText("wrong change")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(CloseDialog, "exec", close_exec)
    monkeypatch.setattr(ts.ZReportDialog, "exec", lambda self: shown.append(self._lines) or QDialog.DialogCode.Accepted)
    s._close()
    wait(qapp)
    assert s._svc.calls == [("close", "1020.00", {"500": 2, "20": 1}, "wrong change")]
    assert shown and any(row[1] == "Difference" for row in shown[0])


def test_a_refused_close_shows_the_servers_reason_and_keeps_the_till_open(screen, qapp, monkeypatch, dialogs):
    s = screen(["pos:till:open", "pos:till:manage"], OPEN)

    def refuse(*a, **k):
        raise APIError(422, '{"detail": "The drawer is short by 10.00. Say why in the note."}')

    s._svc.close = refuse
    monkeypatch.setattr(CloseDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    s._close()
    wait(qapp)
    assert any("short by 10.00" in text for _k, _t, text in dialogs)
    assert s._busy is False and s.close_btn.isEnabled()


@pytest.mark.parametrize(
    "exc,words",
    [(ForbiddenError(403, "x"), "not allowed"), (APIError(409, '{"detail": "A till is already open at Shop."}'), "already open"),
     (ConnectionError("x"), "x")],
)
def test_reasons_are_in_plain_words(exc, words):
    assert words in reason(exc)


def test_managers_see_past_shifts_and_can_open_a_z_report(screen, monkeypatch):
    opened = []
    s = screen(["pos:till:open", "pos:till:manage"], None, [CLOSED])
    assert not s.history_table.isHidden() and s.history_table.rowCount() == 1
    assert s.history_table.item(0, 5).text() == "-₹10.00"
    monkeypatch.setattr(ts.ZReportDialog, "exec", lambda self: opened.append(self._lines) or QDialog.DialogCode.Accepted)
    s._open_history(0, 0)
    assert opened


def test_the_z_report_lines_cover_the_day_and_hide_the_expected_total_from_a_blind_x_report():
    lines = till_render.report_lines(CLOSED, "Shop", {"me": "you"})
    rows = {left: right for kind, left, right in lines if right}
    assert rows["Sales total"] == "₹600.00" and rows["Counted"] == "₹1,020.00" and rows["Difference"] == "-₹10.00"
    assert rows["Should hold"] == "₹1,030.00"
    assert any(kind == "note" and "wrong change" in left for kind, left, _r in lines)
    blind = {left for _k, left, _r in till_render.report_lines(OPEN, "Shop", show_expected=False)}
    assert "Should hold" not in blind
    flagged = till_render.report_lines({**CLOSED, "report": {**REPORT, "cancelled_with_payments": "250.00"}}, "Shop")
    assert any("Cancelled bills had ₹250.00" in left for _k, left, _r in flagged)


def test_the_report_makes_a_pdf_and_the_dialog_prints_the_same_lines(qapp, tmp_path, monkeypatch):
    out = tmp_path / "z.pdf"
    till_render.save_pdf(str(out), till_render.report_lines(CLOSED, "Shop"))
    assert out.read_bytes().startswith(b"%PDF")
    opened = []
    monkeypatch.setattr(ts, "TILL_DIR", tmp_path)
    monkeypatch.setattr(ts.SalesService, "open_pdf", staticmethod(lambda p: opened.append(p)))
    d = ZReportDialog(None, CLOSED, "Shop", {"me": "you"})
    assert "Z-REPORT" in d.text.toPlainText() and "₹1,020.00" in d.text.toPlainText()
    d._pdf()
    assert len(opened) == 1 and opened[0].read_bytes().startswith(b"%PDF")


def test_the_service_talks_to_the_right_routes(monkeypatch):
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append(("get", path, params, quiet))
            return None

        def _post(self, path, token, json=None, quiet=False):
            calls.append(("post", path, json, quiet))
            return {}

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    svc = TillService(Api())
    svc.current("p1")
    svc.open("p1", Decimal("500"))
    svc.cash("s1", "pay_in", Decimal("50"), "top-up")
    svc.close("s1", Decimal("1020"), {"500": 2}, None)
    assert calls[0] == ("get", "/pos/sessions/current", {"plant_unit_id": "p1"}, True)
    assert calls[1] == ("post", "/pos/sessions", {"plant_unit_id": "p1", "opening_float": "500"}, True)
    assert calls[2][1] == "/pos/sessions/s1/cash" and calls[2][2]["kind"] == "pay_in"
    assert calls[3][2] == {"counted_cash": "1020", "count_breakdown": {"500": 2}, "note": None}


def test_new_bill_reminds_when_the_counter_has_no_open_till(qapp, monkeypatch):
    from ui.sales_screen import SalesScreen

    monkeypatch.setattr(Session, "_allowed", ["pos:till:open", "sales:sale:create"])
    shown = {}
    monkeypatch.setattr(TillService, "current", lambda self, pid: shown.get("shift"))
    w = SalesScreen()
    w._show_places([SHOP])
    wait(qapp)
    assert not w.till_hint.isHidden() and "No till is open at Shop" in w.till_hint.text()
    shown["shift"] = OPEN
    w._till_hint_refresh()
    wait(qapp)
    assert w.till_hint.isHidden()
    monkeypatch.setattr(Session, "_allowed", ["sales:sale:create"])  # cannot open a till: no nagging
    shown["shift"] = None
    w._till_hint_refresh()
    wait(qapp)
    assert w.till_hint.isHidden()


def test_the_printed_report_starts_with_the_logo(qapp):
    img = till_render.QImage(640, 640, till_render.QImage.Format.Format_RGB32)
    p = till_render.QPainter(img)
    height = till_render._paint(p, 8.0, [], False)
    p.end()
    assert height > 2 * till_render.MARGIN_MM + till_render.LOGO_MM
