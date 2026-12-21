"""
services/timber_service.py

The timber yard: species and grades, lots of logs and sawn timber, and what happens to them
(backend /timber). The volume rules are here too, so the receive form shows the cubic feet as
you type. They are a copy of the backend's (app/services/timber_service.py): the server works
out the figure that is kept, this one only previews it.
"""

from decimal import ROUND_HALF_UP, Decimal

from pathlib import Path

from services import saved_lists
from services.api_client import APIClient
from services.printouts import save_pdf
from services.session import Session

TIMBER_CACHE = Path("data") / "timber_lots_cache.json"

READ = "timber:lot:read"
RECEIVE = "timber:lot:receive"
MOVE = "timber:lot:move"
ISSUE = "timber:lot:issue"
MASTER = "timber:master:write"

CFT_PER_M3 = Decimal("35.3147")
SEASONING = [("Green", "green"), ("Air dried", "air_dried"), ("Kiln dried", "kiln_dried")]
SEASONING_LABEL = {v: k for k, v in SEASONING}
STATUS_LABEL = {"in_stock": "In stock", "used_up": "Used up", "written_off": "Written off"}


def _d(v) -> Decimal:
    return Decimal(str(v or 0))


def piece_cft(form: str, length_ft, width_in=None, thickness_in=None, girth_in=None) -> Decimal:
    """Cubic feet of ONE piece; 0 while a measure is still missing (the form is half filled)."""
    length = _d(length_ft)
    if length <= 0:
        return Decimal(0)
    if form == "sawn":
        return _d(width_in) * _d(thickness_in) * length / 144
    if form == "log":
        return (_d(girth_in) / 4) ** 2 * length / 144
    return Decimal(0)


def lot_cft(pieces: int, **measures) -> Decimal:
    return (piece_cft(**measures) * pieces).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def to_m3(cft) -> Decimal:
    return (_d(cft) / CFT_PER_M3).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def size_text(lot: dict) -> str:
    """'10 ft x 12 in x 2 in' for sawn timber, '10 ft, girth 48 in' for a log."""
    def n(v):
        return f"{_d(v).normalize():f}"

    if lot.get("form") == "log":
        return f"{n(lot['length_ft'])} ft, girth {n(lot['girth_in'])} in"
    return f"{n(lot['length_ft'])} ft x {n(lot['width_in'])} in x {n(lot['thickness_in'])} in"


class TimberService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    # ----- masters
    def species(self) -> list:
        return self._api._get("/timber/species", self._t()) or []

    def grades(self) -> list:
        return self._api._get("/timber/grades", self._t()) or []

    def save_species(self, data: dict, species_id: str | None = None) -> dict:
        if species_id:
            return self._api._put(f"/timber/species/{species_id}", self._t(), json=data)
        return self._api._post("/timber/species", self._t(), json=data, quiet=True)

    def save_grade(self, data: dict, grade_id: str | None = None) -> dict:
        if grade_id:
            return self._api._put(f"/timber/grades/{grade_id}", self._t(), json=data)
        return self._api._post("/timber/grades", self._t(), json=data, quiet=True)

    # ----- price list
    def prices(self) -> list:
        return self._api._get("/timber/prices", self._t()) or []

    def save_price(self, data: dict) -> dict:
        return self._api._put("/timber/prices", self._t(), json=data)

    def delete_price(self, price_id: str):
        return self._api._delete_json(f"/timber/prices/{price_id}", self._t())

    def save_price_pdf(self) -> Path:
        return save_pdf(self._api, self._t(), "/timber/prices.pdf", "timber-price-list.pdf", "price list")

    # ----- forest register
    def licence(self, place_id: str) -> str | None:
        return (self._api._get(f"/timber/yards/{place_id}/licence", self._t()) or {}).get("licence_no")

    def save_licence(self, place_id: str, number: str):
        return self._api._put(f"/timber/yards/{place_id}/licence", self._t(), json={"licence_no": number or None})

    def save_register_pdf(self, place_id: str, start: str, end: str) -> Path:
        params = {"place_id": place_id, "start_date": start, "end_date": end}
        return save_pdf(self._api, self._t(), "/timber/register.pdf", f"timber-register-{start}-to-{end}.pdf", "register", params)

    # ----- lots
    def lots(self, status: str = "in_stock", place_id: str | None = None, species_id: str | None = None,
             seasoning: str | None = None, q: str | None = None) -> list:
        params = {"status": status, "limit": 200}
        for key, value in (("place_id", place_id), ("species_id", species_id), ("seasoning", seasoning), ("q", q)):
            if value:
                params[key] = value
        rows = self._api._get("/timber/lots", self._t(), params=params)
        if rows is not None:
            if status == "in_stock" and not any((place_id, species_id, seasoning, q)):
                saved_lists.save(TIMBER_CACHE, rows)
            return rows
        return saved_lists.read(TIMBER_CACHE) or []

    def save_stock_pdf(self, status: str = "in_stock", place_id: str | None = None, species_id: str | None = None,
                       seasoning: str | None = None, q: str | None = None) -> Path:
        """The stock list as on screen (same filters, every lot), to print."""
        params = {"status": status, "place_id": place_id, "species_id": species_id, "seasoning": seasoning, "q": q}
        return save_pdf(self._api, self._t(), "/timber/lots.pdf", "timber-stock.pdf", "stock list", params)

    def save_ledger_pdf(self, lot: dict) -> Path:
        """One lot's ledger, to print."""
        return save_pdf(self._api, self._t(), f"/timber/lots/{lot['id']}/ledger.pdf", f"{lot['lot_code']}-ledger.pdf", "ledger")

    def lot(self, lot_id: str) -> dict:
        return self._api._get(f"/timber/lots/{lot_id}", self._t())

    def summary(self) -> list:
        return self._api._get("/timber/summary", self._t()) or []

    def yield_summary(self) -> dict | None:
        try:
            return self._api._get("/timber/yield-summary", self._t(), quiet=True) or {}
        except Exception:
            return None

    def receive(self, data: dict) -> dict:
        return self._api._post("/timber/lots", self._t(), json=data, quiet=True)

    def set_cost(self, lot_id: str, cost_total: str | None) -> dict:
        return self._api._put(f"/timber/lots/{lot_id}/cost", self._t(), json={"cost_total": cost_total})

    def _act(self, lot_id: str, action: str, body: dict) -> dict:
        return self._api._post(f"/timber/lots/{lot_id}/{action}", self._t(), json=body, quiet=True)

    def move(self, lot_id: str, place_id: str, bay: str | None, note: str | None = None) -> dict:
        return self._act(lot_id, "move", {"place_id": place_id, "bay": bay or None, "note": note or None})

    def open_jobs(self) -> list:
        """Production jobs that can still take wood."""
        return self._api._get("/timber/open-jobs", self._t(), quiet=True) or []

    def issue(self, lot_id: str, pieces: int, note: str, job_id: str | None = None) -> dict:
        return self._act(lot_id, "issue", {"pieces": pieces, "note": note or None, "job_id": job_id})

    def write_off(self, lot_id: str, pieces: int, note: str) -> dict:
        return self._act(lot_id, "write-off", {"pieces": pieces, "note": note})

    def adjust(self, lot_id: str, counted_pieces: int, note: str) -> dict:
        return self._act(lot_id, "adjust", {"counted_pieces": counted_pieces, "note": note})

    def convert(self, lot_id: str, pieces: int, outputs: list, note: str | None = None) -> dict:
        """Saw logs into sawn lots, one for each size that came out."""
        return self._act(lot_id, "convert", {"pieces": pieces, "outputs": outputs, "note": note or None})

    def seasoning(self, lot_id: str, state: str) -> dict:
        return self._act(lot_id, "seasoning", {"state": state})
