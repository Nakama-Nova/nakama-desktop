"""The sign-in is renewed quietly; only a refused renewal signs the person out."""

import base64
import json
import time

import requests

import services.api_client as api
from services.session import Session


def token(seconds_left: int, tag: str = "a") -> str:
    claims = {"sub": "u1", "exp": int(time.time()) + seconds_left, "t": tag}
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"h.{body}.s"


class Reply:
    def __init__(self, status, data=None):
        self.status_code, self._data, self.text = status, data or {}, ""

    def json(self):
        return self._data


class Server:
    """Accepts only the newest token; hands out a new one for the right refresh token."""

    def __init__(self, monkeypatch, refresh_ok=True):
        self.refresh_ok, self.renewals, self.seen = refresh_ok, 0, []
        self.good = token(3600, "new")
        monkeypatch.setattr(api, "_transmit", self.transmit)

    def transmit(self, method, url, fast_fail=True, **kwargs):
        if url.endswith("/auth/refresh"):
            self.renewals += 1
            if not self.refresh_ok:
                return Reply(401)
            return Reply(200, {"access_token": self.good, "refresh_token": "r2"})
        sent = kwargs["headers"]["Authorization"].removeprefix("Bearer ")
        self.seen.append(sent)
        return Reply(200 if sent == self.good else 401)


def signed_in(monkeypatch, access):
    monkeypatch.setattr(Session, "_token", access)
    monkeypatch.setattr(Session, "_refresh", "r1")


def call(access):
    return api._send("get", "http://x/items", headers={"Authorization": f"Bearer {access}"})


def test_a_token_about_to_run_out_is_renewed_before_the_call(monkeypatch):
    old = token(30)
    signed_in(monkeypatch, old)
    server = Server(monkeypatch)
    assert call(old).status_code == 200
    assert server.seen == [server.good] and Session.get_refresh() == "r2"


def test_a_refused_token_is_renewed_and_the_call_repeated(monkeypatch):
    old = token(3000)  # looks fine here; the server says otherwise (a wrong clock)
    signed_in(monkeypatch, old)
    server = Server(monkeypatch)
    assert call(old).status_code == 200
    assert server.seen == [old, server.good] and server.renewals == 1
    assert call(old).status_code == 200  # a screen still holding the old one
    assert server.renewals == 1


def test_a_refused_renewal_leaves_the_401_to_sign_the_person_out(monkeypatch):
    old = token(3000)
    signed_in(monkeypatch, old)
    Server(monkeypatch, refresh_ok=False)
    assert call(old).status_code == 401


def test_an_expired_sign_in_comes_back_at_startup(monkeypatch):
    import services.session as sess

    kept = {"auth_token": token(-10), "refresh_token": "r1", "auth_role": "owner"}

    class Ring:
        def get_password(self, _service, key):
            return kept.get(key)

        def set_password(self, _service, key, value):
            kept[key] = value

        def delete_password(self, _service, key):
            kept.pop(key, None)

    monkeypatch.setattr(sess, "_keyring", lambda: Ring())
    monkeypatch.setattr(Session, "_token", None)
    monkeypatch.setattr(Session, "_refresh", None)
    monkeypatch.setattr(Session, "refresh_permissions", classmethod(lambda cls, api=None: None))
    server = Server(monkeypatch)
    assert Session.restore() and Session.get_token() == server.good
    assert kept["refresh_token"] == "r2"


def test_no_server_does_not_sign_anyone_out(monkeypatch):
    old = token(-10)
    signed_in(monkeypatch, old)

    def down(*_a, **_k):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(api, "_transmit", down)
    try:
        call(old)
    except requests.ConnectionError:
        pass
    assert Session.get_token() == old and Session.get_refresh() == "r1"
