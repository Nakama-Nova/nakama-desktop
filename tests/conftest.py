"""
Desktop tests run the real Qt widgets headless (offscreen) with the backend
unreachable, in a temp working directory, with the OS keyring disabled, so they
never touch real data, saved logins or a running server.

Qt objects and Python's garbage collector: tests leave windows behind in reference cycles.
Left to run on its own, the collector deletes them whenever Python happens to allocate,
which can be inside a paint or event handler, or on a background job's thread, and Linux CI
then dies with a segmentation fault in an unrelated test. So automatic collection is off,
and it runs between tests, on the GUI thread, with no job running.
"""

import gc
import os
import pathlib
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
# Nothing listens on port 9 (discard); `isolated` refuses it without opening a socket.
# Set before the app imports api_client, which reads it at import time.
os.environ["API_BASE_URL"] = "http://127.0.0.1:9"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
import requests  # noqa: E402
from urllib3.exceptions import MaxRetryError, NewConnectionError  # noqa: E402

gc.disable()  # see above; finish_background_jobs collects instead


class _Offline(requests.adapters.BaseAdapter):
    """The answer for "no server", given at once. A real refused connection is instant on Linux but takes
    2 seconds or more on Windows, so start-up work outlasted the tests' waits there."""

    def send(self, request, **kwargs):
        reason = NewConnectionError(None, "refused: tests run without a server")
        raise requests.ConnectionError(MaxRetryError(None, request.url, reason), request=request)

    def close(self):
        pass


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """data/ (outbox, item cache) lands in tmp_path; no keyring; logged-in owner."""
    monkeypatch.chdir(tmp_path)
    import services.session as sess
    from services.enums import UserRole

    monkeypatch.setattr(sess, "_keyring", lambda: None)
    monkeypatch.setattr(sess.Session, "_token", "test-token")
    monkeypatch.setattr(sess.Session, "_role", UserRole.OWNER)
    import services.api_client as api

    monkeypatch.setattr(api, "_down_until", 0.0)  # no "server is down" carried between tests
    monkeypatch.setattr(api._http, "adapters", api._http.adapters.copy())
    api._http.mount(os.environ["API_BASE_URL"], _Offline())
    from ui.live import LiveRefresh
    from ui.notifier import Notifier

    monkeypatch.setattr(Notifier, "AUTOSTART", False)  # tests never poll a server in the background
    monkeypatch.setattr(LiveRefresh, "AUTOSTART", False)  # nor listen to one
    yield


def settle():
    """Let the screens' background loads finish and deliver their rows to the window."""
    import time

    from PyQt6.QtCore import QCoreApplication

    from ui import workers

    workers.wait_for_jobs()
    for _ in range(100):
        QCoreApplication.processEvents()
        if workers._pending == 0:
            break
        time.sleep(0.01)


@pytest.fixture(autouse=True)
def finish_background_jobs():
    """Screens load in the background: let every job end before the next test (and before the
    Qt application is destroyed), so none answers into a window that is gone. Then, at this safe
    point, delete the windows the test left behind."""
    yield
    from ui.workers import wait_for_jobs

    wait_for_jobs()
    gc.collect()


_app = None  # held for the whole run, so pytest dropping the fixture does not destroy it


@pytest.fixture(scope="session")
def qapp():
    """One QApplication for the whole process. Without the transfer, pytest drops its last
    reference while releasing the final test's fixtures, which ran ~QApplication there, with
    every window the earlier tests left behind still around: a segmentation fault on Linux CI."""
    global _app
    from PyQt6 import sip
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    sip.transferto(app, None)  # C++ owns it now, so Python never deletes it
    _app = app
    return app


def pytest_sessionfinish(session, exitstatus):
    session.config.exit_status = int(exitstatus)


@pytest.hookimpl(trylast=True)
def pytest_unconfigure(config):
    """The results are in: leave without tearing Qt down. PyQt would otherwise destroy the
    application at interpreter exit, the same teardown that segfaulted at the end of the run.
    Not on Windows: there this early exit itself raises an access violation inside Qt's DLLs,
    and the normal exit is clean."""
    status = getattr(config, "exit_status", None)
    if sys.platform == "win32" or status is None or "PyQt6.QtWidgets" not in sys.modules:
        return
    from PyQt6.QtWidgets import QApplication

    if QApplication.instance() is not None:
        from ui.workers import wait_for_jobs

        wait_for_jobs()  # a job still running would answer into nothing
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(status)


@pytest.fixture
def dialogs(monkeypatch):
    """Record QMessageBox pop-ups instead of blocking on them."""
    from PyQt6.QtWidgets import QMessageBox

    seen = []

    def make(kind):
        def show(parent, title, text, *a, **k):
            seen.append((kind, title, text))
            return QMessageBox.StandardButton.Yes

        return staticmethod(show)

    for kind in ("information", "warning", "critical", "question"):
        monkeypatch.setattr(QMessageBox, kind, make(kind))
    return seen


def create_bill(screen, seconds: float = 10.0) -> str:
    """Press Create bill and wait for it to finish (it runs on a worker thread); returns how it ended."""
    import time

    from PyQt6.QtCore import QCoreApplication

    ended = []
    screen.bill_finished.connect(ended.append)
    screen._generate_invoice()
    deadline = time.monotonic() + seconds
    while screen._bill_in_flight and time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    screen.bill_finished.disconnect(ended.append)
    return ended[-1] if ended else "not-started"  # validation stops (missing phone, ...) never start a bill
