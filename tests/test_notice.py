"""The staff notice: asked until accepted, signing out instead, and quiet with an old server."""

import pytest
from PyQt6.QtWidgets import QDialog

from services.notice_service import NoticeService
from services.session import Session
from ui import main_window as mw
from ui.main_window import MainWindow
from ui.notice_dialog import NoticeDialog
from ui.workers import wait_for_jobs

NOTICE = {"version": "v1", "title": "Staff notice", "text": "What is recorded...", "accepted_at": None}


class Api:
    def __init__(self, answer):
        self.answer, self.posts = answer, []

    def _get(self, path, token, quiet=False):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def _post(self, path, token, json=None):
        self.posts.append((path, json))


@pytest.mark.parametrize("answer,asked", [(NOTICE, True), ({**NOTICE, "accepted_at": "x"}, False), (RuntimeError("old server"), False), (None, False)])
def test_it_is_asked_only_while_not_accepted(monkeypatch, answer, asked):
    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    assert (NoticeService(Api(answer)).pending() is not None) is asked


@pytest.mark.parametrize("choice,left", [(QDialog.DialogCode.Accepted, False), (QDialog.DialogCode.Rejected, True)])
def test_accepting_records_it_and_refusing_signs_out(qapp, monkeypatch, choice, left):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    w = MainWindow()
    w._sync_timer.stop()
    api, happened = Api(NOTICE), []
    w._notices = NoticeService(api)
    monkeypatch.setattr(mw.NoticeDialog, "exec", lambda self: choice)
    monkeypatch.setattr(w, "_handle_logout", lambda: happened.append("out"))
    monkeypatch.setattr(w, "show_tour", lambda *a: happened.append("tour"))
    w._after_notice(NOTICE)
    for _ in range(3):
        wait_for_jobs()
        qapp.processEvents()
    assert happened == (["out"] if left else ["tour"])
    assert api.posts == ([] if left else [("/notice/accept", {"version": "v1"})])


def test_enter_does_not_accept(qapp):
    d = NoticeDialog(None, NOTICE)
    assert not d.ok.autoDefault() and not d.leave.autoDefault() and d.text.isReadOnly()
