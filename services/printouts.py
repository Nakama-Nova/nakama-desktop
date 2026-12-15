"""
services/printouts.py

The server makes every printout as a PDF; this saves one in a temporary folder so the screen
can open it (and the person print it).
"""

import tempfile
from pathlib import Path
from urllib.parse import urlencode


def save_pdf(api, token: str, path: str, filename: str, what: str, params: dict | None = None) -> Path:
    query = urlencode({k: v for k, v in (params or {}).items() if v})
    pdf = api.get_pdf(f"{path}?{query}" if query else path, token, what)
    folder = Path(tempfile.gettempdir()) / "vriksha-printouts"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / filename
    target.write_bytes(pdf)
    return target
