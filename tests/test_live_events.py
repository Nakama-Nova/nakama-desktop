"""Live changes (GET /events): reading the stream, reconnecting, and what the window reloads."""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QDialog, QLineEdit

from services import api_client, live_events
from services.session import Session
from tests.conftest import settle
from ui.live import DEBOUNCE_MS, LiveRefresh
from ui.main_window import MainWindow


def sse(name, *topics):
    quoted = ", ".join(f'"{t}"' for t in topics)
    return [f"event: {name}".encode(), f'data: {{"topics": [{quoted}]}}'.encode(), b""]


class FakeResponse:
    def __init__(self, status=200, lines=(), then=None):
        self.status_code, self.lines, self.then, self.text = status, list(lines), then, ""
        self.closed = False

    def iter_lines(self, chunk_size=1):
        yield from self.lines
        if self.then:
            raise self.then

    def close(self):
        self.closed = True


def run_client(*answers, rounds=None):
    """Run the reader against these answers in turn; returns (topics heard, waits asked for)."""
    heard, waits, queue = [], [], list(answers)

    def opener(token):
        assert token == "test-token"
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = live_events.LiveEvents(heard.append, opener=opener)

    def wait(seconds):
        waits.append(seconds)
        if len(waits) >= (rounds or len(answers)):
            client._stop.set()

    client._wait = wait
    client.run()
    return heard, waits


# ----------------------------------------------------------------- reading the stream
def test_ready_and_change_give_their_topics_and_pings_give_nothing():
    lines = sse("ready", "items", "orders") + [b": ping", b""] + sse("change", "orders")
    lines += [b"event: change", b"data: not json", b""] + sse("other", "sales")
    answer = FakeResponse(lines=lines)
    heard, _ = run_client(answer)
    assert heard == [["items", "orders"], ["orders"]] and answer.closed


def test_a_server_that_cannot_be_reached_is_retried_more_and_more_slowly_up_to_a_minute():
    down = [requests.ConnectionError("down")] * 8
    _, waits = run_client(*down)
    assert waits == [2, 4, 8, 16, 32, 60, 60, 60]


def test_a_stream_that_ends_at_once_still_backs_off_but_a_long_one_starts_again_quickly(monkeypatch):
    short = [FakeResponse(lines=sse("ready", "orders")) for _ in range(3)]
    assert run_client(*short)[1] == [2, 4, 8]
    clock = iter(range(0, 10_000, 100))  # every look at the clock is 100 s later
    monkeypatch.setattr(live_events.time, "monotonic", lambda: next(clock))
    long = [FakeResponse(lines=sse("ready", "orders"), then=requests.ReadTimeout()) for _ in range(3)]
    assert run_client(*long)[1] == [2, 2, 2]


@pytest.mark.parametrize("status, wait", [(429, 60), (404, 600), (405, 600), (403, 600), (502, 2)])
def test_refusals_wait_as_long_as_they_should(status, wait):
    answer = FakeResponse(status)
    heard, waits = run_client(answer)
    assert heard == [] and waits == [wait] and answer.closed


def test_a_rejected_login_signs_out_once_and_stops_listening():
    signed_out = []
    api_client.set_session_expired_hook(lambda: signed_out.append(1))
    try:
        heard, waits = run_client(FakeResponse(401), rounds=99)
    finally:
        api_client.set_session_expired_hook(None)
    assert signed_out == [1] and waits == [] and heard == []


def test_nothing_is_asked_without_a_login(monkeypatch):
    monkeypatch.setattr(Session, "_token", None)
    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: None))
    _, waits = run_client(rounds=1)
    assert waits == [5]


class _Stream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    asked = []
    release = threading.Event()
    hung_up = threading.Event()

    def do_GET(self):
        _Stream.asked.append((self.path, self.headers["Authorization"]))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        body = b'event: ready\ndata: {"topics": ["orders"]}\n\n'
        self.wfile.write(f"{len(body):x}\r\n".encode() + body + b"\r\n")
        self.wfile.flush()
        try:
            while not _Stream.release.wait(0.2):  # an open stream, pinging
                ping = b": ping\n\n"
                self.wfile.write(f"{len(ping):x}\r\n".encode() + ping + b"\r\n")
                self.wfile.flush()
        except OSError:
            _Stream.hung_up.set()

    def log_message(self, *args):
        pass


def test_over_real_http_an_event_arrives_at_once_and_stop_closes_the_stream_at_the_next_ping(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Stream)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(api_client, "BASE_URL", f"http://127.0.0.1:{server.server_port}")
    got = threading.Event()
    client = live_events.LiveEvents(lambda topics: got.set())
    try:
        client.start()
        assert got.wait(5), "the first event must not wait for the stream to end"
        client.stop()
        client._thread.join(5)
        assert not client._thread.is_alive()
        assert _Stream.hung_up.wait(5), "the server must see the connection close"
        assert _Stream.asked == [("/events", "Bearer test-token")]
    finally:
        _Stream.release.set()
        server.shutdown()
        server.server_close()


# ------------------------------------------------------------------------ the window
@pytest.fixture
def window(qapp, monkeypatch):
    calls = {"screen": 0, "sync": 0, "bell": 0}
    monkeypatch.setattr(MainWindow, "_sync_async", lambda self: None)  # the one queued at start-up
    w = MainWindow()
    w._sync_timer.stop()
    settle()
    monkeypatch.setattr(w, "_sync_async", lambda: calls.__setitem__("sync", calls["sync"] + 1))
    monkeypatch.setattr(w, "_refresh_current", lambda: calls.__setitem__("screen", calls["screen"] + 1))
    monkeypatch.setattr(w.notifier, "poll", lambda: calls.__setitem__("bell", calls["bell"] + 1))
    w.show()
    w._switch_page(15, refresh=False)  # Orders
    calls.update(screen=0, sync=0, bell=0)
    w.calls = calls
    yield w
    w.close()


def pump(ms=DEBOUNCE_MS + 300):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def test_a_burst_of_changes_reloads_the_open_screen_notifications_and_sync_once(window):
    for _ in range(5):
        window.live.heard(["orders"])
    pump()
    assert window.calls == {"screen": 1, "sync": 1, "bell": 1}


def test_a_change_elsewhere_leaves_the_open_screen_alone(window):
    window.live.heard(["raw_materials"])
    pump()
    assert window.calls == {"screen": 0, "sync": 1, "bell": 1}


def test_the_reader_thread_can_hand_topics_to_the_window(window):
    t = threading.Thread(target=window.live.heard, args=(["orders"],))
    t.start()
    t.join()
    pump()
    assert window.calls["screen"] == 1


def test_a_screen_being_typed_in_is_reloaded_only_after_the_user_leaves_the_box(window):
    box = window.orders_view.findChildren(QLineEdit)[0]
    window.activateWindow()
    box.setFocus()
    box.setText("ORD-12")
    window.live.heard(["orders"])
    pump()
    assert window.calls == {"screen": 0, "sync": 1, "bell": 1}
    box.clearFocus()
    window.live.retry()
    assert window.calls["screen"] == 1


def test_an_open_form_holds_the_reload_back(window):
    form = QDialog(window)
    form.setModal(True)
    form.show()
    window.live.heard(["orders"])
    pump()
    assert window.calls["screen"] == 0
    form.close()
    window.live.retry()
    assert window.calls["screen"] == 1


def test_signing_out_and_closing_stop_the_listener(window, monkeypatch):
    stopped = []
    monkeypatch.setattr(window.live, "stop", lambda: stopped.append(1))
    window.close()
    assert stopped


def test_after_stop_nothing_more_is_reloaded(window):
    window.live.heard(["orders"])
    window.live.stop()
    pump()
    assert window.calls == {"screen": 0, "sync": 0, "bell": 0}


def test_the_listener_is_off_in_tests_and_on_in_the_app(window):
    assert window.live._client is None
    assert LiveRefresh.AUTOSTART is False  # switched off by conftest


def test_a_change_that_arrives_while_notifications_are_being_fetched_is_fetched_after(qapp, monkeypatch, tmp_path):
    from services import notifications_service as ns

    monkeypatch.setattr(ns, "state_path", lambda: tmp_path / "n.json")
    gate, asked = threading.Event(), []

    class Slow:
        def fetch(self, since):
            asked.append(since)
            gate.wait(5)
            return {"server_time": "2026-12-04T10:00:00+00:00", "items": []}

    w = MainWindow()
    w._sync_timer.stop()
    settle()
    w.notifier._service = Slow()
    w.notifier.poll()
    w.notifier.poll()  # the change arrives mid-fetch
    gate.set()
    deadline = time.monotonic() + 5
    while len(asked) < 2 and time.monotonic() < deadline:
        pump(20)
    pump(100)
    assert len(asked) == 2
    w.notifier._thread.wait(5000)
    w.close()
