"""
services/live_events.py

Listens to GET /events (server-sent events): the server names what changed ("orders",
"items", ...) so the app can reload at once. No records travel on it; the usual polling
carries on underneath, so a server without /events loses nothing but speed.
"""

import json
import logging
import threading
import time
from typing import Callable

import requests

from services import api_client
from services.activity_service import device_headers
from services.session import Session

logger = logging.getLogger(__name__)

# (connect, read): the server pings every 25 s, so a minute of silence is a dead link
TIMEOUT = (5, 60)
FIRST_RETRY = 2
LONGEST_RETRY = 60
HEALTHY_AFTER = 25  # a stream that lived this long was fine: start the backoff afresh
BUSY_RETRY = 60  # 429: this person already has all the streams the server allows
ABSENT_RETRY = 600  # an older server (404/405) or no permission: look again in case it was updated
NO_LOGIN_RETRY = 5


def open_stream(token: str):
    # its own connection, not api_client's shared session: this one is held open for hours
    return requests.get(
        f"{api_client.BASE_URL}/events",
        headers={
            **device_headers(),
            "Authorization": f"Bearer {token}",
            "Accept": "text/event-stream",
            "Accept-Encoding": "identity",  # compression would hold events back
        },
        stream=True,
        timeout=TIMEOUT,
    )


def read_topics(lines):
    """The topic list of every "ready" and "change" event in a stream of lines."""
    name, data = "", []
    for raw in lines:
        line = raw.decode("utf-8", "replace")
        if not line:  # a blank line ends one event
            if name in ("ready", "change"):
                try:
                    topics = [str(t) for t in json.loads("\n".join(data))["topics"]]
                except (ValueError, KeyError, TypeError):
                    topics = []
                if topics:
                    yield topics
            name, data = "", []
            continue
        field, _, value = line.partition(":")  # a comment (": ping") has an empty field
        if field == "event":
            name = value.strip()
        elif field == "data":
            data.append(value.strip())


class LiveEvents:
    """Reads the stream on a daemon thread; on_topics(list) is called on that thread."""

    def __init__(self, on_topics: Callable[[list], None], opener=open_stream):
        self._on_topics = on_topics
        self._open = opener
        self._stop = threading.Event()
        self._wait = self._stop.wait
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self.run, name="live-events", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Returns at once and nothing more is delivered. A thread waiting on a quiet stream closes
        it at the next line (a ping comes every 25 s); Windows cannot wake that read sooner. It is
        a daemon thread, so it never holds up closing the program."""
        self._stop.set()

    def _lines(self, response):
        for line in response.iter_lines(chunk_size=1):  # 1: an event must not wait for a buffer to fill
            if self._stop.is_set():
                return
            yield line

    def run(self) -> None:
        failures = 0
        while not self._stop.is_set():
            try:
                token = api_client.current_token()
            except requests.RequestException:
                token = Session.get_token()  # no server: the stream will fail and be retried
            if not token:
                self._wait(NO_LOGIN_RETRY)
                continue
            pause = None
            started = time.monotonic()
            try:
                response = self._open(token)
                try:
                    if self._stop.is_set():
                        return
                    status = response.status_code
                    if status == 200:
                        for topics in read_topics(self._lines(response)):
                            self._on_topics(topics)
                    elif status == 401:
                        if not api_client.renew_session(token):
                            if not self._stop.is_set():
                                api_client._session_expired(response)  # signs out, once
                            return
                    elif status == 429:
                        pause = BUSY_RETRY
                    elif status in (403, 404, 405):
                        pause = ABSENT_RETRY
                finally:
                    response.close()
                if status == 200 and time.monotonic() - started >= HEALTHY_AFTER:
                    failures = 0
            except Exception as exc:  # a dropped link; whatever it is, polling carries on
                logger.debug("Live changes: %s", exc)
                if time.monotonic() - started >= HEALTHY_AFTER:
                    failures = 0
            if self._stop.is_set():
                return
            if pause is None:
                pause = min(FIRST_RETRY * 2**failures, LONGEST_RETRY)
                failures = min(failures + 1, 10)
            self._wait(pause)
