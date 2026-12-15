"""Two-step sign-in: the login window asks for the code; the setup dialog shows the QR."""

from services.api_client import APIError
from ui.login_window import LoginWindow
from ui.two_step_dialog import SetupDialog, qr_pixmap


def test_the_login_window_asks_for_the_code_and_tries_again(qapp, monkeypatch):
    tried = []

    class Auth:
        def login(self, username, password, otp=None):
            tried.append(otp)
            if otp != "123456":
                raise APIError(401, '{"detail": "Enter the code from your authenticator app"}')
            return None  # stop here: no main window needed

    w = LoginWindow()
    w._auth = Auth()
    answers = iter(["000000", "123456"])
    monkeypatch.setattr(w, "_ask_code", lambda message: next(answers))
    w.username.setText("asha")
    w.password.setText("secret-pass")
    w.handle_login()
    assert tried == [None, "000000", "123456"]


def test_setup_stays_open_until_the_code_is_right(qapp):
    class Svc:
        def two_step_enable(self, code):
            if code != "123456":
                raise APIError(400, '{"detail": "That code is wrong."}')
            return ["aaaaa-bbbbb"]

    d = SetupDialog(None, {"qr": ["101", "010", "101"], "secret": "ABC"}, Svc())
    d.code.setText("1")
    d.confirm()
    assert d.problem.text() == "That code is wrong." and d.recovery_codes is None
    d.code.setText("123456")
    d.confirm()
    assert d.recovery_codes == ["aaaaa-bbbbb"]
    assert qr_pixmap(["1"]).width() == 45
