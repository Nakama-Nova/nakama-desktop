"""
services/assistant_service.py

The chat assistant (backend /assistant). The server does the thinking and decides what this
person's role may see; this side only sends the question and the earlier turns, and turns
failures into plain words for the chat window.
"""

import requests

from services.api_client import APIClient, APIError
from services.session import Session

MAX_TURNS = 12  # earlier messages sent back with a question (the server keeps no conversation)
SUGGESTIONS = 5

_FRIENDLY = {
    503: "The assistant is not switched on for this shop yet. Ask the owner to set it up.",
    429: "You are asking too fast. Wait a minute and try again.",
    502: "The assistant could not be reached just now. Try again in a moment.",
    404: "This shop's server is too old for the assistant. It needs its latest update first.",
    405: "This shop's server is too old for the assistant. It needs its latest update first.",
}


class AssistantError(Exception):
    """A problem to show in the chat, in words a shop person can act on."""


class AssistantService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def capabilities(self) -> dict | None:
        """What this person can ask, or None when the assistant is off, too old or unreachable."""
        info = self._api.get_assistant_capabilities(Session.get_token())
        if not isinstance(info, dict) or not info.get("enabled") or not info.get("can_ask"):
            return None
        return info

    def ask(self, message: str, history: list) -> dict:
        """{"reply", "tools_used"}. Raises AssistantError with the reason; an expired login still
        raises SessionExpiredError, which the main window already handles."""
        turns = [
            {"role": t["role"], "content": t["content"]}
            for t in history
            if t.get("role") in ("user", "assistant") and t.get("content")
        ][-MAX_TURNS:]
        try:
            out = self._api.ask_assistant(Session.get_token(), message, turns)
        except APIError as exc:
            raise AssistantError(_FRIENDLY.get(exc.status_code) or APIError._plain(exc.detail) or "The assistant failed.") from None
        except requests.RequestException:
            raise AssistantError("Could not reach the server. Check the connection and try again.") from None
        reply = (out or {}).get("reply") if isinstance(out, dict) else None
        if not reply:
            raise AssistantError("The assistant gave no answer. Try asking it another way.")
        return {"reply": str(reply), "tools_used": out.get("tools_used") or []}


def suggestions(info: dict, count: int = SUGGESTIONS) -> list[str]:
    """A spread of sample questions from what this role can ask (the server's own examples)."""
    # "Open that bill" only makes sense after an earlier answer, so it is no way to start a chat
    examples = [
        x["example"]
        for x in (info or {}).get("can_ask", [])
        if x.get("example") and " that" not in f" {x['example'].lower()}"
    ]
    if len(examples) <= count:
        return examples
    step = len(examples) / count
    return [examples[int(i * step)] for i in range(count)]
