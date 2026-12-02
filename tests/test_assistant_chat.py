"""The chat box: the service that talks to /assistant, the window, and how the main window shows it."""

import time

import pytest
import requests
from PyQt6.QtCore import QCoreApplication

from services import api_client
from services.api_client import APIClient, APIError, SessionExpiredError
from services.assistant_service import AssistantError, AssistantService, suggestions
from ui import assistant_dialog
from ui.assistant_dialog import AssistantDialog, markdown_html
from ui.main_window import MainWindow
from ui.workers import wait_for_jobs

INFO = {
    "enabled": True,
    "role": "manager",
    "can_ask": [
        {"name": "dashboard_today", "description": "x", "example": "How are sales today?"},
        {"name": "sale_detail", "description": "x", "example": "Open that bill"},
        {"name": "orders", "description": "x", "example": "Which orders are ready for delivery?"},
        {"name": "items", "description": "x", "example": "Which items are low on stock?"},
        {"name": "my_pay", "description": "x", "example": "How much wage am I owed?"},
        {"name": "attendance_all", "description": "x", "example": "Who was absent yesterday?"},
        {"name": "purchases", "description": "x", "example": "What did we buy this week?"},
    ],
}


def settle(qapp, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        wait_for_jobs()
        qapp.processEvents()
        from ui import workers

        if workers._pending == 0:
            break
        time.sleep(0.01)
    qapp.processEvents()


class FakeApi:
    def __init__(self, caps=None, reply=None, error=None):
        self.caps, self.reply, self.error, self.asked = caps, reply, error, []

    def get_assistant_capabilities(self, token):
        return self.caps

    def ask_assistant(self, token, message, history):
        self.asked.append((token, message, history))
        if self.error:
            raise self.error
        return self.reply if self.reply is not None else {"reply": "ok", "tools_used": []}


class FakeService:
    """What the window needs from AssistantService."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def ask(self, message, history):
        self.asked.append((message, [dict(h) for h in history]))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return {"reply": a, "tools_used": []}


# ------------------------------------------------------------------ the API client
def test_the_client_posts_the_question_with_the_login_and_a_long_wait(monkeypatch):
    seen = {}

    class R:
        status_code = 200

        def json(self):
            return {"reply": "Rs 1,000", "tools_used": []}

    def fake_send(method, url, **kw):
        seen.update(method=method, url=url, **kw)
        return R()

    monkeypatch.setattr(api_client, "_send", fake_send)
    out = APIClient("http://x").ask_assistant("tok", "sales?", [{"role": "user", "content": "hi"}])
    assert out["reply"] == "Rs 1,000"
    assert seen["method"] == "post" and seen["url"] == "http://x/assistant/chat"
    assert seen["headers"] == {"Authorization": "Bearer tok"}
    assert seen["json"] == {"message": "sales?", "history": [{"role": "user", "content": "hi"}]}
    assert seen["timeout"][1] >= 60  # a question can take several model calls


@pytest.mark.parametrize("code", [429, 502, 503])
def test_the_client_raises_the_servers_reason_without_a_popup(monkeypatch, code):
    class R:
        status_code = code
        text = '{"detail": "nope"}'

    monkeypatch.setattr(api_client, "_send", lambda *a, **k: R())
    with pytest.raises(APIError) as e:
        APIClient("http://x").ask_assistant("tok", "q", [])
    assert e.value.status_code == code and not e.value.reported


def test_an_expired_login_is_not_an_assistant_problem(monkeypatch):
    class R:
        status_code = 401
        text = "expired"

    monkeypatch.setattr(api_client, "_send", lambda *a, **k: R())
    with pytest.raises(SessionExpiredError):
        APIClient("http://x").ask_assistant("tok", "q", [])


def test_capabilities_are_none_from_an_old_server(monkeypatch):
    monkeypatch.setattr(APIClient, "_get", lambda *a, **k: (_ for _ in ()).throw(APIError(404, "Not Found")))
    assert APIClient("http://x").get_assistant_capabilities("tok") is None


# ------------------------------------------------------------------ the service
def test_the_chat_is_offered_only_when_on_and_there_is_something_to_ask():
    assert AssistantService(FakeApi(caps=INFO)).capabilities() == INFO
    assert AssistantService(FakeApi(caps={**INFO, "enabled": False})).capabilities() is None
    assert AssistantService(FakeApi(caps={**INFO, "can_ask": []})).capabilities() is None
    assert AssistantService(FakeApi(caps=None)).capabilities() is None


def test_suggestions_skip_questions_that_need_an_earlier_answer():
    got = suggestions(INFO, count=10)
    assert "Open that bill" not in got and "How are sales today?" in got
    assert len(suggestions(INFO, count=3)) == 3
    assert suggestions({}) == []


def test_only_the_last_twelve_plain_turns_go_with_a_question():
    api = FakeApi()
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}", "error": False} for i in range(30)]
    history.append({"role": "system", "content": "sneaky"})
    history.append({"role": "user", "content": ""})
    AssistantService(api).ask("now?", history)
    token, message, sent = api.asked[0]
    assert message == "now?" and len(sent) == 12
    assert [t["content"] for t in sent][-1] == "m29"
    assert all(set(t) == {"role", "content"} for t in sent)  # the client's own flags stay home


@pytest.mark.parametrize(
    "status, words",
    [(503, "not switched on"), (429, "too fast"), (502, "could not be reached"), (404, "too old")],
)
def test_server_refusals_become_plain_words(status, words):
    with pytest.raises(AssistantError, match=words):
        AssistantService(FakeApi(error=APIError(status, "{}"))).ask("q", [])


def test_a_dead_connection_and_an_empty_answer_are_explained():
    with pytest.raises(AssistantError, match="Could not reach the server"):
        AssistantService(FakeApi(error=requests.ConnectionError("down"))).ask("q", [])
    with pytest.raises(AssistantError, match="no answer"):
        AssistantService(FakeApi(reply={"reply": "", "tools_used": []})).ask("q", [])


# ------------------------------------------------------------------ the window
def test_the_window_starts_with_a_welcome_and_sample_questions(qapp):
    d = AssistantDialog(None, FakeService(), suggestions=["How are sales today?", "Who was absent yesterday?", "What is low on stock?", "Any new orders?", "A fifth one"])
    assert "cannot change anything" in d.transcript_text()
    assert [b.text() for b in d.suggestion_buttons] == ["How are sales today?", "Who was absent yesterday?", "What is low on stock?", "Any new orders?"]
    assert not d.chips.isHidden()


def test_asking_shows_the_question_then_the_answer(qapp):
    svc = FakeService("Sales today: **3 bills**, Rs 12,500.")
    d = AssistantDialog(None, svc, suggestions=["How are sales today?"])
    d.input.setText("How are sales today?")
    d._send_typed()
    assert d._busy and not d.input.isEnabled() and not d.send_btn.isEnabled()
    assert "Looking that up" in d.transcript_text()
    settle(qapp)
    text = d.transcript_text()
    assert "How are sales today?" in text and "3 bills" in text and "**" not in text  # markdown became bold
    assert d.input.isEnabled() and d.input.text() == "" and d.chips.isHidden()


def test_the_earlier_turns_travel_with_the_next_question(qapp):
    svc = FakeService("first answer", "second answer")
    d = AssistantDialog(None, svc)
    d.send("one")
    settle(qapp)
    d.send("two")
    settle(qapp)
    assert svc.asked[0] == ("one", [])
    assert svc.asked[1][0] == "two"
    assert [(t["role"], t["content"]) for t in svc.asked[1][1]] == [("user", "one"), ("assistant", "first answer")]


def test_a_problem_shows_in_the_chat_and_is_not_sent_back_later(qapp):
    svc = FakeService(AssistantError("The assistant is not switched on for this shop yet."), "fine")
    d = AssistantDialog(None, svc)
    d.send("hello")
    settle(qapp)
    assert "not switched on" in d.transcript_text()
    assert d.input.isEnabled()
    d.send("again")
    settle(qapp)
    sent = svc.asked[1][1]
    assert all("not switched on" not in t["content"] for t in sent)  # the error line is not part of the conversation


def test_an_unexpected_failure_is_a_calm_line_not_a_crash(qapp):
    d = AssistantDialog(None, FakeService(ValueError("boom with details")))
    d.send("q")
    settle(qapp)
    assert "Something went wrong" in d.transcript_text() and "boom" not in d.transcript_text()
    assert d.input.isEnabled()


def test_an_expired_login_just_frees_the_box(qapp):
    d = AssistantDialog(None, FakeService(SessionExpiredError("x")))
    d.send("q")
    settle(qapp)
    assert d.input.isEnabled() and "Something went wrong" not in d.transcript_text()


def test_empty_and_double_sends_are_ignored(qapp):
    svc = FakeService("a")
    d = AssistantDialog(None, svc)
    assert d.send("   ") is False
    assert d.send("real") is True
    assert d.send("again while waiting") is False
    settle(qapp)
    assert [m for m, _ in svc.asked] == ["real"]


def test_new_chat_forgets_everything_and_drops_a_late_answer(qapp):
    svc = FakeService("late answer", "fresh answer")
    d = AssistantDialog(None, svc, suggestions=["Q?"])
    d.send("old question")
    d.clear()  # while the answer is still out
    settle(qapp)
    assert "late answer" not in d.transcript_text() and "old question" not in d.transcript_text()
    assert d.input.isEnabled() and not d.chips.isHidden()
    d.send("new question")
    settle(qapp)
    assert svc.asked[1][1] == []  # the new chat starts with no history
    assert "fresh answer" in d.transcript_text()


def test_what_the_user_types_cannot_inject_html(qapp):
    d = AssistantDialog(None, FakeService("ok"))
    d.send("<b>bold</b><img src='http://evil/x.png'>")
    settle(qapp)
    assert "<b>bold</b>" in d.transcript_text()  # shown as typed, not interpreted


def test_replies_cannot_open_links(qapp):
    d = AssistantDialog(None, FakeService("see [here](http://evil.example)"))
    assert d.transcript.openLinks() is False and d.transcript.openExternalLinks() is False


def test_markdown_lists_and_tables_render():
    html = markdown_html("- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |")
    assert "<li" in html and "<table" in html


# ------------------------------------------------------------------ the main window
def window(qapp):
    w = MainWindow()
    w._sync_timer.stop()
    w._conn_timer.stop()
    w._assistant_timer.stop()  # the tests ask for the capabilities themselves
    return w


def test_the_ask_button_is_hidden_until_the_server_says_yes(qapp, monkeypatch):
    monkeypatch.setattr(AssistantService, "capabilities", lambda self: None)
    w = window(qapp)
    assert w.ask_btn.isHidden()
    w._load_assistant()
    settle(qapp)
    assert w.ask_btn.isHidden() and w._assistant_info is None
    w._open_assistant()  # nothing to open
    assert w._assistant_dialog is None
    w.close()


def test_the_ask_button_appears_and_opens_one_window_that_keeps_the_chat(qapp, monkeypatch):
    monkeypatch.setattr(AssistantService, "capabilities", lambda self: INFO)
    w = window(qapp)
    w._load_assistant()
    settle(qapp)
    assert not w.ask_btn.isHidden()
    w.ask_btn.click()
    first = w._assistant_dialog
    assert isinstance(first, AssistantDialog) and first.isVisible()
    assert len(first.suggestion_buttons) == 4 and "Open that bill" not in first.transcript_text()
    first.hide()
    w.ask_btn.click()
    assert w._assistant_dialog is first  # reopened, not rebuilt: the conversation is still there
    w.close()


def test_ctrl_j_is_the_shortcut(qapp):
    w = window(qapp)
    assert "Ctrl+J" in [s.key().toString() for s in w._shortcuts]
    w.close()


def test_a_check_that_failed_is_retried_once_the_server_is_back(qapp, monkeypatch):
    calls = []

    def caps(self):
        calls.append(1)
        return None if len(calls) == 1 else INFO

    monkeypatch.setattr(AssistantService, "capabilities", caps)
    w = window(qapp)
    w._load_assistant()
    settle(qapp)
    assert w.ask_btn.isHidden() and len(calls) == 1
    w._refresh_connection()  # too soon: no second try
    settle(qapp)
    assert len(calls) == 1
    w._assistant_tried_at -= w.ASSISTANT_RETRY_SECONDS + 1
    monkeypatch.setattr(api_client, "_down_until", time.monotonic() + 60)  # still down: no try while offline
    w._refresh_connection()
    settle(qapp)
    assert len(calls) == 1
    monkeypatch.setattr(api_client, "_down_until", 0.0)  # back online
    w._refresh_connection()
    settle(qapp)
    assert len(calls) == 2 and not w.ask_btn.isHidden()
    w._refresh_connection()
    settle(qapp)
    assert len(calls) == 2  # known now: no more asking
    w.close()


def test_signing_out_closes_the_chat_window(qapp, monkeypatch):
    monkeypatch.setattr(AssistantService, "capabilities", lambda self: INFO)
    w = window(qapp)
    w._load_assistant()
    settle(qapp)
    w._open_assistant()
    d = w._assistant_dialog
    assert d.isVisible()
    w._close_open_dialogs()
    assert not d.isVisible()
    w.close()
