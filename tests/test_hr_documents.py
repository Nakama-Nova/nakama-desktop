"""Staff letters (offer, payslip, experience) and the ID card, as the server now offers them."""

from services.letters_service import KIND_SHORT, KINDS, LettersService
from services.staff_service import StaffService


class FakeApi:
    def __init__(self):
        self.calls = []

    def _post(self, path, token, json=None, **k):
        self.calls.append(("post", path, json))
        return {"id": "L1", "number": "OFL-1"}

    def _get(self, path, token, **k):
        self.calls.append(("get", path))
        return {"pay_types": []}

    def _get_bytes(self, path, token):
        self.calls.append(("bytes", path))
        return b"%PDF-1.4"


def test_the_staff_letters_are_listed_and_posted_to_their_own_routes():
    kinds = {v for _l, v in KINDS}
    assert {"offer_letter", "payslip", "experience_letter"} <= kinds and "payslip" in KIND_SHORT
    api = FakeApi()
    svc = LettersService(api)
    svc.issue("offer_letter", {"user_id": "u1"})
    svc.issue("experience_letter", {"user_id": "u1"})
    svc.issue("payslip", {"payment_id": "p1"})
    assert [c[1] for c in api.calls] == ["/letters/offer-letter", "/letters/experience-letter", "/letters/payslip"]


def test_the_id_card_is_fetched_from_the_people_route_and_saved(tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    api = FakeApi()
    path = StaffService(api).id_card_pdf({"id": "u9", "staff_code": "VS-0009"})
    assert api.calls == [("bytes", "/people/users/u9/id-card.pdf")]
    assert path.name == "id-card-VS-0009.pdf" and path.read_bytes().startswith(b"%PDF")


def test_hr_options_come_from_the_server():
    api = FakeApi()
    assert StaffService(api).options() == {"pay_types": []} and api.calls == [("get", "/people/options")]


def test_the_servers_payslip_pdf_is_fetched_by_payment_and_saved(tmp_path, monkeypatch):
    import tempfile

    from services.money_service import MoneyService

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    api = FakeApi()
    path = MoneyService(api).payslip_pdf("pay7")
    assert api.calls == [("bytes", "/payroll/payments/pay7/payslip.pdf")] and path.read_bytes().startswith(b"%PDF")
