"""Demolition agreements: who sees which buttons, rewriting, reading and approving, my signature."""

import pytest
from PyQt6.QtWidgets import QInputDialog

from services import agreement_service as ag
from services.session import Session
from ui import demolition_agreement as da
from ui.workers import wait_for_jobs

B = {"id": "b1", "code": "DM-0002", "name": "Mini palace", "client_kind": "private", "place_id": "p1"}


def agreement(**over):
    return {
        "id": "a1", "building_id": "b1", "building_code": "DM-0002", "building_name": "Mini palace", "party_name": "G Murali Krishna",
        "number": "AGR-DM-0002-1", "status": "draft", "title": "Agreement", "body": "The wording of the agreement, long enough.", "revision": 3,
        "prepared_by_name": "Ravi", "updated_at": "2026-12-05T10:00:00", "submitted_at": None, "approved_by_name": None, "approved_at": None,
        "return_note": None, "cancel_reason": None, "signed_on": None, "signed_files": [], **over,
    }


class Svc:
    def __init__(self, rows=()):
        self.rows, self.calls, self.mine = list(rows), [], b"png"

    def for_building(self, bid):
        return self.rows

    def get(self, aid):
        return self.rows[0]

    def signature(self):
        return self.mine

    def rewrite(self, a, title, body):
        self.calls.append(("rewrite", title, body))
        return {**a, "title": title, "body": body, "revision": a["revision"] + 1}

    def act(self, aid, what, body=None):
        self.calls.append((what, body))
        return {**self.rows[0], "status": "approved"}

    def save_pdf(self, a):
        return "x.pdf"


def settle(qapp):
    for _ in range(4):
        wait_for_jobs()
        qapp.processEvents()


@pytest.fixture
def panel(qapp, monkeypatch):
    def build(rows=(), allowed=("*",), building=B):
        monkeypatch.setattr(Session, "_allowed", list(allowed))
        opened = []
        p = da.AgreementPanel(Svc(rows), opener=opened.append)
        p.opened = opened
        p.show_building(building)
        settle(qapp)
        return p

    return build


def shown(p):
    return {key for key, button in p.buttons.items() if not button.isHidden()}


WRITER = ("demolition:building:read", "demolition:building:write")


def test_government_work_gets_no_agreement(panel):
    p = panel(building={**B, "client_kind": "government"})
    assert shown(p) == set() and "department's own agreement" in p.status.text()


def test_a_drafter_sends_it_and_only_the_owner_approves(panel):
    assert shown(panel(allowed=WRITER)) == {"start"}
    assert shown(panel([agreement()], WRITER)) == {"edit", "submit", "pdf", "delete"}
    assert shown(panel([agreement(status="pending")], WRITER)) == {"pdf"}
    assert shown(panel([agreement(status="pending")])) == {"edit", "approve", "pdf", "cancel"}
    assert shown(panel([agreement(status="approved")])) == {"pdf", "upload", "reopen", "cancel"}
    assert "start" in shown(panel([agreement(status="cancelled", cancel_reason="no deal")]))


def test_the_wording_is_rewritten(panel, qapp, monkeypatch):
    p = panel([agreement()])
    monkeypatch.setattr(da.EditDialog, "exec", lambda self: (self.body.setPlainText("Entirely new wording for this deal."), 1)[1])
    p._edit()
    settle(qapp)
    assert p._svc.calls == [("rewrite", "Agreement", "Entirely new wording for this deal.")]
    assert "Entirely new wording" in p.preview.toPlainText()


def test_approval_needs_the_tick_and_a_signature_and_sends_the_revision_read(panel, qapp, monkeypatch):
    unsigned = da.ApproveDialog(None, agreement(status="pending"), None)
    unsigned.read.setChecked(True)
    assert not unsigned.approve_btn.isEnabled() and "not uploaded" in unsigned.signature.text()
    ready = da.ApproveDialog(None, agreement(status="pending"), b"png")
    assert not ready.approve_btn.isEnabled()
    ready.read.setChecked(True)
    assert ready.approve_btn.isEnabled()

    p = panel([agreement(status="pending")])
    monkeypatch.setattr(da.ApproveDialog, "exec", lambda self: (setattr(self, "choice", "approve"), 1)[1])
    p.read_and_approve(p.agreement)
    settle(qapp)
    assert p._svc.calls == [("approve", {"revision": 3})] and p.agreement["status"] == "approved"


def test_sending_back_says_why(panel, qapp, monkeypatch):
    p = panel([agreement(status="pending")])
    monkeypatch.setattr(da.ApproveDialog, "exec", lambda self: (setattr(self, "choice", "send-back"), 1)[1])
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a: ("add the deadline", True)))
    p.read_and_approve(p.agreement)
    settle(qapp)
    assert p._svc.calls == [("send-back", {"reason": "add the deadline"})]


def test_the_pdf_opens_and_the_signature_window_says_when_there_is_none(panel, qapp):
    p = panel([agreement(status="approved")])
    p._pdf()
    settle(qapp)
    assert p.opened == ["x.pdf"]
    svc = Svc()
    svc.mine = None
    d = da.SignatureDialog(None, svc)
    settle(qapp)
    assert "No signature" in d.picture.text() and d.remove_btn.isHidden()


def test_the_signature_and_signed_copy_are_sent_as_files(monkeypatch):
    calls = []

    class Api:
        def put_file(self, path, token, file_path):
            calls.append(("put", path))

        def _upload(self, path, token, file_path, fields=None):
            calls.append(("post", path, fields))

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    s = ag.AgreementService(Api())
    s.upload_signature("s.png"), s.upload_signed("a1", "x.pdf", "2026-12-05")
    assert calls == [("put", "/demolition/my-signature"), ("post", "/demolition/agreements/a1/signed-copy", {"signed_on": "2026-12-05"})]
