"""
services/saved_lists.py

The last list the server sent, kept on this computer so it can still be looked at with
no connection.
"""

import json
from datetime import datetime
from pathlib import Path

import requests


def save(path: Path, rows: list) -> None:
    try:
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(rows), encoding="utf-8")
    except OSError:
        pass  # the saved copy is a convenience; never break billing over it


def read(path: Path) -> list | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def forget(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def fetch_or_saved(path: Path, fetch) -> tuple:
    """(fetch(), None), or with no connection (the saved rows, when they were saved).
    With nothing saved the connection error carries on to the caller."""
    try:
        return fetch(), None
    except requests.RequestException:
        rows = read(path)
        if rows is None:
            raise
        return rows, datetime.fromtimestamp(path.stat().st_mtime)


def note(saved_at: datetime) -> str:
    return f"No connection. This is the list saved on {saved_at:%d %b, %I:%M %p}, so it may be out of date."
