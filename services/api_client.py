"""
services/api_client.py

Thin HTTP transport layer. Handles only network calls and token injection.
No business logic lives here — domain services call these methods.

Routes aligned with actual backend API endpoints:
  - /auth/login
  - /items (GET, POST)
  - /customers (GET, POST), /customers/{id} (PUT, DELETE), /customers/search
  - /sales (GET, POST), /sales/{id}, /sales/{id}/items
  - /invoices/{number}/pdf
  - /reports/sales, /reports/inventory
  - /dashboard/summary
  - /sync/push, /sync/pull
"""

import json
import os
import sys
import threading
import time
from typing import Any, Callable

import requests
from dotenv import load_dotenv
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError

from services.activity_service import device_headers

load_dotenv()

BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
LOGIN_TIMEOUT = 10  # seconds; a dead link must not leave "Signing in..." forever

# (connect, read) seconds. Without these a stalled server freezes the whole window
# for ever, because every call runs on the screen's own thread.
REQUEST_TIMEOUT = (5, 30)
UPLOAD_TIMEOUT = (5, 120)  # photos and models are bigger
ASSISTANT_TIMEOUT = (5, 90)  # one question can take several model calls on the server


# One shared session keeps connections open, so each call does not pay for a new
# TCP + TLS handshake to the server.
_http = requests.Session()
# After the server could not be reached, further calls fail at once for this many
# seconds instead of each click waiting out the connect timeout.
OFFLINE_PAUSE = 10
_down_until = 0.0


# Calls made from a background job (ui/workers.py) must not open dialogs from their own
# thread. While a thread is "in the background", errors that would be shown are queued here
# and handed back to the GUI thread with the job's result.
_local = threading.local()


def begin_background() -> None:
    _local.reports = []


def end_background() -> list:
    """Stop queueing; returns the errors that a foreground call would have shown."""
    reports, _local.reports = getattr(_local, "reports", None) or [], None
    return reports


def _could_not_connect(exc: requests.ConnectionError) -> bool:
    """True when no connection was made at all (not a slow reply or a dropped one)."""
    reason = exc.args[0].reason if exc.args and hasattr(exc.args[0], "reason") else None
    return isinstance(exc, requests.ConnectTimeout) or isinstance(
        reason, (NewConnectionError, ConnectTimeoutError)
    )


_renewing = threading.Lock()
RENEW_EARLY = 120  # seconds before the token runs out


def renew_session(used: str) -> bool:
    """Trade the refresh token for a new sign-in. `used` is the token the caller found
    wanting: if another thread has replaced it meanwhile, there is nothing to do.
    False: the server will not renew it (or there is nothing to renew with)."""
    from services.session import Session

    with _renewing:
        if Session.get_token() != used:
            return Session.get_token() is not None
        refresh = Session.get_refresh()
        if not refresh:
            return False
        response = _send("post", f"{BASE_URL}/auth/refresh", json={"refresh_token": refresh}, timeout=REQUEST_TIMEOUT)
        if response.status_code == 401:
            return False
        if response.status_code != 200:  # busy or starting up: keep what we have and try later
            raise requests.ConnectionError(f"Could not renew the sign-in ({response.status_code})")
        got = response.json()
        Session.set_refresh(got["refresh_token"])
        Session.set_token(got["access_token"])
        return True


def current_token() -> str | None:
    """The signed-in token, renewed first if it is about to run out."""
    from services.session import Session

    token = Session.get_token()
    if token and Session.get_refresh() and Session.expires_within(RENEW_EARLY):
        renew_session(token)
    return Session.get_token()


def _send(method: str, url: str, fast_fail: bool = True, **kwargs):
    """Every request goes through here. A signed-in call carries a fresh token, and one
    the server calls stale is renewed and sent once more."""
    from services.session import Session

    headers = kwargs.get("headers") or {}
    if not (headers.get("Authorization", "").startswith("Bearer ") and Session.get_refresh()):
        return _transmit(method, url, fast_fail, **kwargs)
    token = current_token()
    kwargs["headers"] = {**headers, "Authorization": f"Bearer {token}"}
    response = _transmit(method, url, fast_fail, **kwargs)
    # a refused call did nothing, so it is safe to repeat; an uploaded file cannot be re-read
    if response.status_code == 401 and "files" not in kwargs and renew_session(token):
        kwargs["headers"]["Authorization"] = f"Bearer {Session.get_token()}"
        response = _transmit(method, url, fast_fail, **kwargs)
    return response


def _transmit(method: str, url: str, fast_fail: bool = True, **kwargs):
    """Shared connection, and fail-fast while offline.

    fast_fail=False (sign-in, health check) always tries, so a restored connection is
    noticed at once.
    """
    global _down_until
    if "X-Device-Id" not in _http.headers:  # the activity log says which computer asked
        _http.headers.update(device_headers())
    if fast_fail and time.monotonic() < _down_until:
        raise requests.ConnectionError("The server could not be reached a moment ago")
    try:
        try:
            response = getattr(_http, method)(url, **kwargs)
        except requests.ConnectionError as exc:
            if method != "get" or _could_not_connect(exc):
                raise
            # A reading call whose link dropped mid-way (often a kept-alive connection the
            # server had closed) is safe to repeat once. Writes never are.
            response = getattr(_http, method)(url, **kwargs)
    except requests.ConnectionError as exc:
        if _could_not_connect(exc):
            _down_until = time.monotonic() + OFFLINE_PAUSE
        raise
    _down_until = 0.0
    return response


def insecure_remote(url: str) -> bool:
    """True for plain http:// to a server outside this PC and the shop's own network."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.scheme != "http":
        return False
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        return False
    parts = host.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        a, b = int(parts[0]), int(parts[1])
        if a == 10 or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31) or a == 127:
            return False
    return True


class APIError(Exception):
    """Raised when an API call fails."""

    def __init__(self, status_code: int, detail: str = ""):
        self.status_code = status_code
        self.detail = detail
        self.reported = False  # already shown to the user via the global hook
        super().__init__(f"{self._plain(detail) or 'API Error'} ({status_code})")

    @staticmethod
    def _plain(detail: str) -> str:
        """The server's own reason ("Supplier is on past purchases...") instead of raw JSON."""
        try:
            d = json.loads(detail)["detail"]
        except (ValueError, KeyError, TypeError):
            return str(detail)
        if isinstance(d, str):
            return d
        if isinstance(d, dict) and isinstance(d.get("message"), str):
            return d["message"]
        if isinstance(d, list) and d and isinstance(d[0], dict):
            loc = ".".join(str(x) for x in d[0].get("loc", [])[1:])
            return f"{loc}: {d[0].get('msg', 'invalid')}" if loc else d[0].get("msg", "invalid")
        return str(detail)


class ForbiddenError(APIError):
    """Raised when the user doesn't have permission for an action (403).
    `reason` is what the server said, e.g. "You cannot grant what you do not hold: ..."."""

    def __init__(self, status_code: int, detail: str = "", response_text: str = ""):
        super().__init__(status_code, detail)
        self.reason = self._plain(response_text) if response_text else ""


class SessionExpiredError(Exception):
    """Raised when the server no longer accepts our token (401).

    Deliberately not an APIError: the many `except APIError: return None` fallbacks
    would turn it into an empty screen plus a second, misleading "failed" dialog
    on top of the sign-in prompt. It travels up instead, and the global exception
    hook ignores it because the expiry hook has already told the user.
    """

    status_code = 401
    reported = True

    def __init__(self, detail: str = ""):
        super().__init__("Your sign-in has expired. Please sign in again.")
        self.detail = detail


# What to do when the token is rejected: the main window registers a function that
# says so once and returns to the sign-in screen. It runs once per sign-in, however
# many calls (screens, background sync, update check) hit the 401 together.
_expired_hook: Callable[[], None] | None = None
_expired_fired = False


def set_session_expired_hook(hook: Callable[[], None] | None) -> None:
    global _expired_hook, _expired_fired
    _expired_hook, _expired_fired = hook, False


def reset_session_expired() -> None:
    """Call after a successful sign-in so the next expiry is reported again."""
    global _expired_fired
    _expired_fired = False


def _session_expired(response) -> SessionExpiredError:
    global _expired_fired
    if _expired_hook is not None and not _expired_fired:
        _expired_fired = True
        _expired_hook()
    return SessionExpiredError(response.text)


class APIClient:
    """Low-level HTTP client for the Nakama backend."""

    def __init__(self, base_url: str = BASE_URL):
        self._base_url = base_url

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    @staticmethod
    def _fail(response, quiet: bool = False) -> APIError:
        """Build the APIError and, unless it's a 404 (a normal "not found") or a
        background call, surface it through the global exception hook so the user
        sees why a screen is empty instead of failing silently."""
        if response.status_code == 401:
            return _session_expired(response)
        err = APIError(response.status_code, response.text)
        if not quiet and response.status_code != 404:
            queue = getattr(_local, "reports", None)
            if queue is not None:  # on a background thread: show it on the GUI thread later
                queue.append(err)
            else:
                sys.excepthook(type(err), err, None)
                err.reported = True
        return err

    def _get(
        self, path: str, token: str, params: dict | None = None, quiet: bool = False
    ) -> Any:
        response = _send(
            "get",
            f"{self._base_url}{path}",
            headers=self._headers(token),
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
        if response.status_code == 403:
            raise ForbiddenError(
                403, "Access Denied: You don't have permission for this action.", response.text
            )
        if response.status_code != 200:
            raise self._fail(response, quiet)
        return response.json()

    def _get_all(
        self,
        path: str,
        token: str,
        params: dict | None = None,
        page: int = 100,
        max_rows: int = 2000,
        quiet: bool = False,
    ) -> list:
        """Every row of a list, page by page. The server returns at most `page` rows a call (50 when
        no limit is asked for), so one plain call quietly drops the rest: bills past the 50th,
        buyers past the 50th. Stops at max_rows so a huge history cannot make a screen crawl."""
        rows: list = []
        while len(rows) < max_rows:
            batch = self._get(path, token, params={**(params or {}), "limit": page, "offset": len(rows)}, quiet=quiet)
            rows.extend(batch)
            if len(batch) < page:
                break
        return rows

    def _post(
        self,
        path: str,
        token: str,
        json: dict | None = None,
        data: dict | None = None,
        params: dict | None = None,
        quiet: bool = False,
    ) -> Any:
        response = _send(
            "post",
            f"{self._base_url}{path}",
            headers=self._headers(token),
            json=json,
            data=data,
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
        if response.status_code == 403:
            raise ForbiddenError(
                403, "Access Denied: You don't have permission for this action.", response.text
            )
        if response.status_code not in (200, 201, 204):
            raise self._fail(response, quiet)
        return response.json() if response.status_code != 204 else {}

    def _put(self, path: str, token: str, json: dict) -> Any:
        response = _send(
            "put",
            f"{self._base_url}{path}",
            headers=self._headers(token),
            json=json,
            timeout=REQUEST_TIMEOUT,
        )
        if response.status_code == 403:
            raise ForbiddenError(
                403, "Access Denied: You don't have permission for this action.", response.text
            )
        if response.status_code not in (200, 201):
            raise self._fail(response)
        return response.json()

    def _delete(self, path: str, token: str) -> bool:
        response = _send(
            "delete",
            f"{self._base_url}{path}",
            headers=self._headers(token),
            timeout=REQUEST_TIMEOUT,
        )
        if response.status_code == 403:
            raise ForbiddenError(
                403, "Access Denied: You don't have permission for this action.", response.text
            )
        if response.status_code in (401, 409):  # expired, or "in use": tell the user why
            raise self._fail(response)
        return response.status_code in (200, 204)

    def _delete_json(self, path: str, token: str, params: dict | None = None) -> Any:
        """DELETE that says why it failed (a 400, 404, 409 or 422 raises with the server's reason)
        and returns what the server sent back: the cancelled record, or True when it sent nothing."""
        response = _send(
            "delete",
            f"{self._base_url}{path}",
            headers=self._headers(token),
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
        if response.status_code == 403:
            raise ForbiddenError(
                403, "Access Denied: You don't have permission for this action.", response.text
            )
        if response.status_code not in (200, 204):
            raise self._fail(response)
        return response.json() if response.status_code == 200 else True

    def _patch(self, path: str, token: str, json: dict | None = None) -> Any:
        response = _send(
            "patch",
            f"{self._base_url}{path}",
            headers=self._headers(token),
            json=json,
            timeout=REQUEST_TIMEOUT,
        )
        if response.status_code == 403:
            raise ForbiddenError(
                403, "Access Denied: You don't have permission for this action.", response.text
            )
        if response.status_code != 200:
            raise self._fail(response)
        return response.json()

    def put_file(self, path: str, token: str, file_path: str) -> None:
        """Replace a single file the server keeps for me (my signature)."""
        self._upload(path, token, file_path, method="put")

    def _upload(
        self, path: str, token: str, file_path: str, alt: str = "", fields: dict | None = None, method: str = "post"
    ) -> Any:
        """Send one file as multipart (product photos and models)."""
        ext = os.path.splitext(file_path)[1].lower()
        content_type = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".glb": "model/gltf-binary",
            ".pdf": "application/pdf",
        }.get(ext, "application/octet-stream")  # the server checks the type
        with open(file_path, "rb") as f:
            response = _send(
                method,
                f"{self._base_url}{path}",
                headers=self._headers(token),
                files={"file": (os.path.basename(file_path), f, content_type)},
                data={**({"alt": alt} if alt else {}), **(fields or {})} or None,
                timeout=UPLOAD_TIMEOUT,
            )
        if response.status_code == 403:
            raise ForbiddenError(
                403, "Access Denied: You don't have permission for this action.", response.text
            )
        if response.status_code == 204:
            return None
        if response.status_code not in (200, 201):
            raise self._fail(response)
        return response.json()

    def _get_file(self, path: str, token: str) -> bytes:
        """A file's bytes. Unlike _get_bytes, a failure is raised with the server's reason."""
        response = _send(
            "get",
            f"{self._base_url}{path}",
            headers=self._headers(token),
            timeout=UPLOAD_TIMEOUT,
        )
        if response.status_code == 403:
            raise ForbiddenError(
                403, "Access Denied: You don't have permission for this action.", response.text
            )
        if response.status_code != 200:
            raise self._fail(response, quiet=True)
        return response.content

    def get_pdf(self, path: str, token: str, what: str = "document") -> bytes:
        """A PDF from the server, or a RuntimeError in plain words: an old server that has no such
        route says so (instead of a vague "could not be fetched"), any other refusal gives its reason."""
        try:
            return self._get_file(path, token)
        except ForbiddenError:
            raise
        except APIError as exc:
            reason = APIError._plain(exc.detail)
            if exc.status_code in (404, 405) and reason in ("Not Found", "Method Not Allowed"):
                raise RuntimeError(
                    f"This server cannot make a {what} yet. The server needs its latest update first."
                ) from None
            raise RuntimeError(f"The {what} could not be made: {reason}") from None

    def _get_bytes(self, path: str, token: str) -> bytes | None:
        response = _send(
            "get",
            f"{self._base_url}{path}",
            headers=self._headers(token),
            timeout=UPLOAD_TIMEOUT,
        )
        if response.status_code == 403:
            raise ForbiddenError(
                403, "Access Denied: You don't have permission for this action.", response.text
            )
        if response.status_code == 401:
            raise self._fail(response)
        return response.content if response.status_code == 200 else None

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------
    def login(self, username: str, password: str, otp: str | None = None) -> dict | None:
        """The login response, or None for a wrong username/password.

        With two-step sign-in on, a right password without a right `otp` (the code from the
        authenticator app) raises APIError 401 with the server's words.

        Raises requests.RequestException when the server can't be reached and
        APIError when it answers with anything else (it is down or broken).
        """
        response = _send(
            "post",
            f"{self._base_url}/auth/login",
            fast_fail=False,
            data={"username": username, "password": password, **({"otp": otp} if otp else {})},
            timeout=LOGIN_TIMEOUT,
        )
        if response.status_code == 200:
            return response.json()
        if response.status_code == 401 and "authenticator app" not in str(response.text):
            return None
        raise APIError(response.status_code, response.text)

    def logout(self, refresh_token: str) -> None:
        """Tell the server this computer's sign-in is over."""
        _send("post", f"{self._base_url}/auth/logout", json={"refresh_token": refresh_token}, timeout=LOGIN_TIMEOUT)

    def get_my_permissions(self, token: str) -> dict | None:
        """GET /iam/me: {"role", "allowed", "by_plant_unit"}; None from a server too old to have it."""
        try:
            return self._get("/iam/me", token, quiet=True)
        except APIError as err:
            if err.status_code == 404:
                return None
            raise

    def _anonymous_post(self, path: str, body: dict) -> dict:
        """A call made before anyone is signed in (forgot password). Failures are raised as
        APIError for the dialog to show next to the form, not through the global pop-up."""
        response = _send(
            "post", f"{self._base_url}{path}", fast_fail=False, json=body, timeout=LOGIN_TIMEOUT
        )
        if response.status_code != 200:
            raise APIError(response.status_code, response.text)
        return response.json()

    def forgot_password(self, email: str) -> dict:
        """Ask the server to email a code. It answers the same for any address."""
        return self._anonymous_post("/auth/password/forgot", {"email": email})

    def set_password_with_code(self, email: str, code: str, new_password: str) -> dict:
        """Choose a new password with the emailed code (an invite or a reset)."""
        return self._anonymous_post(
            "/auth/password/set", {"email": email, "code": code, "new_password": new_password}
        )

    # ------------------------------------------------------------------
    # Items  (ItemResponse fields: id, sku, name, selling_price,
    #         purchase_price, gst_percent, current_stock, min_stock, ...)
    # ------------------------------------------------------------------
    def get_items(self, token: str) -> list | None:
        """Every item: the API returns at most 100 per call, so read page by page."""
        items: list = []
        try:
            while True:
                page = self._get(
                    "/items/", token, params={"limit": 100, "offset": len(items)}
                )
                items.extend(page)
                if len(page) < 100:
                    return items
        except ForbiddenError:
            raise
        except APIError:
            return None

    # ------------------------------------------------------------------
    # 3D Lab  (furniture parts; the viewer/editor are web pages on the backend)
    # ------------------------------------------------------------------
    def get_held_stock(self, token: str) -> dict:
        """Units set aside for confirmed orders, {item_id: units}. Items with no hold are left out."""
        return self._get("/items/held", token, quiet=True) or {}

    def get_lab_items(self, token: str) -> list | None:
        try:
            return self._get("/lab/items", token)
        except ForbiddenError:
            raise
        except APIError:
            return None

    def create_lab_link(self, token: str, item_id: str, mode: str = "view") -> dict | None:
        """POST /lab/links -> {url, path, expires_in}: a 10-minute link that opens the Lab."""
        try:
            return self._post("/lab/links", token, json={"item_id": item_id, "mode": mode})
        except ForbiddenError:
            raise
        except APIError:
            return None

    # ------------------------------------------------------------------
    # Customers  (CustomerResponse fields: id, name, phone, email,
    #             address, pincode, gstin, customer_type, created_at)
    # ------------------------------------------------------------------
    def get_customers(self, token: str) -> list | None:
        try:
            return self._get_all("/customers", token, max_rows=5000)
        except ForbiddenError:
            raise
        except APIError:
            return None

    def create_customer(
        self, token: str, name: str, phone: str = None, address: str = None, gstin: str = None
    ) -> dict | None:
        body = {"name": name, "phone": phone, "address": address}
        if gstin:
            body["gstin"] = gstin
        try:
            return self._post("/customers", token, json=body)
        except ForbiddenError:
            raise
        except APIError:
            return None

    def search_customer_by_phone(self, token: str, phone: str) -> dict | None:
        try:
            return self._get("/customers/search", token, params={"phone": phone})
        except APIError:
            return None

    def get_customer_by_phone(self, token: str, phone: str) -> dict | None:
        customers = self.get_customers(token)
        if not customers:
            return None
        return next((c for c in customers if c.get("phone") == phone), None)

    def update_customer(
        self,
        token: str,
        customer_id: str,
        name: str,
        phone: str = None,
        address: str = None,
        gstin: str = None,
    ) -> dict | None:
        body = {"name": name, "phone": phone, "address": address}
        if gstin:  # only when given: an update that leaves it out must not wipe the one on file
            body["gstin"] = gstin
        try:
            return self._put(f"/customers/{customer_id}", token, json=body)
        except APIError:
            return None

    def delete_customer(self, token: str, customer_id: str) -> bool:
        return self._delete(f"/customers/{customer_id}", token)

    # ------------------------------------------------------------------
    # Sales  (SaleResponse fields: id, invoice_number, customer_id,
    #         total_amount, created_at, items: [SaleItemResponse])
    # ------------------------------------------------------------------
    def create_sale(
        self,
        token: str,
        items: list,
        customer_id: str | None = None,
        client_id: str | None = None,
        location_id: str | None = None,
        discount: float = 0,
        payment_method: str | None = None,
        payment_status: str | None = None,
        payments: list | None = None,
        place_of_supply: str | None = None,
        counter_payment_id: str | None = None,
    ) -> dict | None:
        """
        POST /sales
        counter_payment_id: a Razorpay payment taken at the counter; the server records it.
        payments: [{"amount", "method"}, ...] for a bill paid in more than one way.
        discount: rupees off the bill total (items + GST). payment_method / payment_status:
        how it was paid (paid, partial, pending); left out, the server records "pending".
        items: [{"item_id": "<uuid>", "quantity": int}, ...]
        payment_method / payment_status: how the buyer paid ("cash", "upi", ...; "paid") or
        "pending" for a bill not paid yet. Left out, the server records the bill as not paid.
        client_id: idempotency key; the server returns the existing sale when it
        has already recorded this id.
        location_id: the place the bill is sold from (left out: the one shop, if there is one).
        """
        payload: dict[str, Any] = {"items": items}
        if location_id is not None:
            payload["location_id"] = location_id
        if customer_id is not None:
            payload["customer_id"] = customer_id
        if client_id is not None:
            payload["client_id"] = client_id
        if discount:
            payload["discount"] = discount
        if payments:
            payload["payments"] = payments
        if place_of_supply:
            payload["place_of_supply"] = place_of_supply
        if payment_method is not None:
            payload["payment_method"] = payment_method
        if payment_status is not None:
            payload["payment_status"] = payment_status
        if counter_payment_id:
            payload["counter_payment_id"] = counter_payment_id
        try:
            return self._post("/sales", token, json=payload)
        except ForbiddenError:
            raise
        except APIError:
            return None

    def get_sales(
        self, token: str, customer_id: str = None, date: str = None
    ) -> list | None:
        params: dict[str, Any] = {}
        if customer_id:
            params["customer_id"] = customer_id
        if date:
            params["date"] = date
        try:
            return self._get_all("/sales", token, params, max_rows=1000)  # newest first
        except APIError:
            return None

    def get_sale_details(self, token: str, sale_id: str) -> dict | None:
        try:
            return self._get(f"/sales/{sale_id}", token)
        except APIError:
            return None

    def get_sale_items(self, token: str, sale_id: str) -> list | None:
        try:
            return self._get(f"/sales/{sale_id}/items", token)
        except APIError:
            return None

    # ------------------------------------------------------------------
    # Invoices
    # ------------------------------------------------------------------
    def get_invoice_pdf(self, token: str, invoice_number: str) -> bytes | None:
        return self._get_bytes(f"/invoices/{invoice_number}/pdf", token)

    # ------------------------------------------------------------------
    # Reports  (actual backend routes)
    #   GET /reports/sales          -> SalesReportResponse
    #   GET /reports/inventory      -> List[InventoryReportResponse]
    #   GET /dashboard/summary      -> {today_sales_count, today_revenue, low_stock_count, ...}
    # ------------------------------------------------------------------
    def get_sales_report(
        self, token: str, start_date: str = None, end_date: str = None
    ) -> dict | None:
        """GET /reports/sales — SalesReportResponse"""
        params: dict[str, str] = {}
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        try:
            return self._get("/reports/sales", token, params=params or None)
        except APIError:
            return None

    def get_inventory_report(self, token: str) -> list | None:
        """GET /reports/inventory — List[InventoryReportResponse]"""
        try:
            return self._get("/reports/inventory", token)
        except APIError:
            return None

    def get_dashboard_summary(self, token: str) -> dict | None:
        """GET /dashboard/summary"""
        try:
            return self._get("/dashboard/summary", token)
        except APIError:
            return None

    # ------------------------------------------------------------------
    # AI assistant  (GET /assistant/capabilities, POST /assistant/chat)
    # ------------------------------------------------------------------
    def get_assistant_capabilities(self, token: str) -> dict | None:
        """{"enabled", "role", "can_ask": [{name, description, example}]}; None from a server too old
        to have the assistant, or one that cannot be reached right now."""
        try:
            return self._get("/assistant/capabilities", token, quiet=True)
        except ForbiddenError:
            return None
        except APIError:
            return None

    def ask_assistant(self, token: str, message: str, history: list) -> dict:
        """POST /assistant/chat -> {"reply", "tools_used"}. A model call can take a while, so it waits
        longer than other calls. Failures raise APIError with the server's reason (no pop-up: the chat
        window shows it in the conversation); an expired login raises SessionExpiredError."""
        response = _send(
            "post",
            f"{self._base_url}/assistant/chat",
            headers=self._headers(token),
            json={"message": message, "history": history},
            timeout=ASSISTANT_TIMEOUT,
        )
        if response.status_code == 200:
            return response.json()
        if response.status_code == 401:
            raise _session_expired(response)
        raise APIError(response.status_code, response.text)

    # ------------------------------------------------------------------
    # Attendance / Workforce
    # ------------------------------------------------------------------
    def get_users(self, token: str) -> list | None:
        """GET /auth/ — list all users (admin only)"""
        try:
            return self._get("/auth/", token)
        except APIError:
            return None

    def check_in(self, token: str, user_id: str) -> dict | None:
        """POST /attendance/check-in"""
        try:
            return self._post("/attendance/check-in", token, params={"user_id": user_id})
        except ForbiddenError:
            raise
        except APIError:
            return None

    def check_out(self, token: str, attendance_id: str) -> dict | None:
        """POST /attendance/check-out"""
        try:
            return self._post(
                "/attendance/check-out", token, params={"attendance_id": attendance_id}
            )
        except ForbiddenError:
            raise
        except APIError:
            return None

    def get_my_attendance(self, token: str) -> list | None:
        """GET /attendance/my"""
        try:
            return self._get_all("/attendance/my", token, max_rows=1000)
        except APIError:
            return None

    def get_all_attendance(
        self,
        token: str,
        user_id: str = None,
        start_date: str = None,
        end_date: str = None,
    ) -> list | None:
        """GET /attendance/all"""
        params: dict[str, Any] = {}
        if user_id:
            params["user_id"] = user_id
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        try:
            return self._get_all("/attendance/all", token, params, max_rows=1000)
        except APIError:
            return None

    # ------------------------------------------------------------------
    # Sync endpoints
    # ------------------------------------------------------------------
    def push_sync(self, token: str, operations: list[dict]) -> dict | None:
        """POST /sync/push — upload outbox operations."""
        try:
            return self._post(
                "/sync/push", token, json={"operations": operations}, quiet=True
            )
        except APIError:
            return None

    def pull_sync(self, token: str, last_sync: str) -> dict | None:
        """GET /sync/pull — download incremental updates."""
        try:
            return self._get(
                "/sync/pull", token, params={"last_sync": last_sync}, quiet=True
            )
        except APIError:
            return None

    def health_check(self) -> bool:
        """Check if the backend is reachable."""
        try:
            response = _send(
                "get", f"{self._base_url}/health", fast_fail=False, timeout=3
            )
            return response.status_code == 200
        except requests.RequestException:  # refused, DNS, timeout...
            return False
