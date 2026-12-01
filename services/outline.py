"""
services/outline.py

A place's outline as the shop types it (one corner a line: "latitude, longitude") and as the
server stores it (a GeoJSON Polygon of [longitude, latitude] corners, the first repeated last).
The server does the real checking (no crossing, at least 25 m2, near the centre); this only
turns text into corners and says which line is unreadable, so the form can point at it.
"""

import re

MIN_CORNERS = 3


def parse_outline(text: str) -> list[list[float]]:
    """Corners as [longitude, latitude] pairs, closed. Empty text means no outline (returns []).
    Raises ValueError("Line 3: ...") for a line that is not "latitude, longitude"."""
    corners: list[list[float]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        parts = [p for p in re.split(r"[,\s;]+", line) if p]
        try:
            lat, lng = (float(p) for p in parts)
        except ValueError:
            raise ValueError(f"Line {number}: write latitude, longitude (for example 13.6288, 77.4900).") from None
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError(f"Line {number}: latitude is -90 to 90 and longitude -180 to 180.")
        corners.append([lng, lat])
    if not corners:
        return []
    if corners[0] == corners[-1]:
        corners.pop()  # typed closed: the loop is closed again below
    if len(corners) < MIN_CORNERS:
        raise ValueError(f"An outline needs at least {MIN_CORNERS} different corners; there are {len(corners)}.")
    return corners + [corners[0]]


def to_polygon(corners: list[list[float]]) -> dict:
    return {"type": "Polygon", "coordinates": [corners]}


def outline_text(boundary: dict | None) -> str:
    """The corners of a stored outline, one "latitude, longitude" a line, without the repeated last one."""
    ring = ((boundary or {}).get("coordinates") or [[]])[0]
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring = ring[:-1]
    return "\n".join(f"{lat:.6f}, {lng:.6f}" for lng, lat in ring)
