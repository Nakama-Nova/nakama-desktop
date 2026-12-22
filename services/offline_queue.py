"""
services/offline_queue.py

Local JSON-backed offline queue for Nakama Desktop (QR attendance scans and
pending actions when the backend is unreachable, e.g. 11 PM - 5 AM IST).
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

_DEFAULT_PATH = Path.home() / ".nakama-desktop" / "offline_queue.json"
_LOCK = threading.Lock()


class OfflineQueue:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path is not None else _DEFAULT_PATH

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def enqueue(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        entry = {
            "id": uuid4().hex,
            "kind": kind,
            "payload": payload,
            "queued_at": datetime.now(UTC).isoformat(),
            "attempts": 0,
            "last_error": None,
        }
        with _LOCK:
            items = self._load()
            items.append(entry)
            self._save(items)
        return entry

    def pending(self, kind: str | None = None) -> list[dict[str, Any]]:
        with _LOCK:
            items = self._load()
        if kind is None:
            return items
        return [item for item in items if item.get("kind") == kind]

    def count(self, kind: str | None = None) -> int:
        return len(self.pending(kind))

    def flush(
        self,
        handlers: dict[str, Callable[[dict[str, Any]], Any]],
        is_online: Callable[[], bool] | None = None,
    ) -> dict[str, int]:
        with _LOCK:
            items = self._load()
        if not items:
            return {"synced": 0, "failed": 0, "remaining": 0}
        if is_online is not None and not is_online():
            return {"synced": 0, "failed": 0, "remaining": len(items)}

        synced = 0
        failed = 0
        remaining: list[dict[str, Any]] = []
        for item in items:
            handler = handlers.get(item.get("kind", ""))
            if handler is None:
                remaining.append(item)
                continue
            try:
                handler(item["payload"])
                synced += 1
            except Exception as exc:  # noqa: BLE001
                failed += 1
                item["attempts"] = int(item.get("attempts", 0)) + 1
                item["last_error"] = str(exc)
                remaining.append(item)

        with _LOCK:
            self._save(remaining)
        return {"synced": synced, "failed": failed, "remaining": len(remaining)}
