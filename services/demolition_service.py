"""
services/demolition_service.py

Demolition contracts (backend /demolition): one old building is one contract. What was agreed
and paid, what was spent, what came out and where that leaves us.
"""

from decimal import Decimal
from pathlib import Path

from services.api_client import APIClient
from services.money import inr
from services.printouts import save_pdf
from services.session import Session

READ = "demolition:building:read"
WRITE = "demolition:building:write"
DELETE = "demolition:building:delete"
MONEY = "demolition:money:write"

CLIENTS = [("Government", "government"), ("Private", "private")]
DIRECTIONS = [("We pay for the building", "we_pay"), ("They pay us to clear it", "they_pay")]
STATUSES = [("Quoting", "quoting"), ("Won", "won"), ("Working", "working"), ("Cleared", "cleared"), ("Closed", "closed")]
PURPOSES = [("Contract price or fee", "price"), ("Deposit (EMD)", "deposit"), ("Deposit returned", "deposit_refund")]
METHODS = [("Cash", "cash"), ("UPI", "upi"), ("Bank", "bank"), ("Cheque", "cheque")]
COSTS = [("Lorry load", "load"), ("Machine", "machine"), ("Permit", "permit"), ("Fuel", "fuel"), ("Food", "food"), ("Other", "other")]
KINDS = [
    ("Simhadwaram", "simhadwaram"), ("Door", "door"), ("Window", "window"), ("Beam", "beam"), ("Log", "log"), ("Plank", "plank"),
    ("Carved work", "carved"), ("Iron scrap", "iron"), ("Wood scrap", "wood_scrap"), ("Brick or stone", "brick"), ("Other", "other"),
]
WOODS = [("Not wood / not known", None), ("Burma teak", "burma_teak"), ("Balharshah teak", "balharshah_teak"), ("Country teak", "country_teak"), ("Other wood", "other")]
UNITS = [("Pieces", "pc"), ("Cubic feet", "cft"), ("Kg", "kg"), ("Tonnes", "ton"), ("Loads", "load")]
STATES = [("At the site", "at_site"), ("In the yard", "in_yard"), ("Sold", "sold"), ("Used by us", "used"), ("Written off", "written_off")]
SHOWN_STATES = [*STATES, ("In the timber depot", "in_depot")]  # reached only by moving it there
UNSOLD = ("at_site", "in_yard")
WOODEN = ("log", "beam", "plank")


STAGES = [("Before", "before"), ("During the work", "during"), ("After clearing", "after"), ("Something that came out", "item"), ("A paper or slip", "paper")]

BASES = [("—", None), ("By weight (weighbridge)", "weight"), ("By the load", "load"), ("By the piece", "piece")]


def word(choices: list, value) -> str:
    return next((label for label, v in choices if v == value), value or "")


def d(v) -> Decimal:
    return Decimal(str(v or 0))


def sold_text(x: dict) -> str:
    """What an item fetched, with its bill and, for a weighbridge sale, the weight and slip."""
    if x.get("sold_amount") is None:
        return ""
    text = f"{inr(x['sold_amount'])} ({x['sale_reference']})"
    if x.get("weight_kg"):
        text += f", {number(x['weight_kg'])} kg" + (f" slip {x['weigh_slip']}" if x.get("weigh_slip") else "")
    return text


def number(v) -> str:
    return f"{d(v).normalize():f}"


def summary(s: dict) -> str:
    """The building's statement in a few lines: money, costs, what came out and the result."""
    m, spent = s["money"], s["spent"]
    we_pay = m["direction"] == "we_pay"
    verb = "we pay" if we_pay else "they pay us"
    money = f"Agreed ({verb}) {inr(m['agreed'])}, {'paid' if we_pay else 'received'} {inr(m['paid'])} in {m['payments']} payment(s), still due {inr(m['balance'])}."
    if d(m["deposit_held"]):
        money += f" Deposit to get back: {inr(m['deposit_held'])}."
    parts = [f"{word(COSTS, k).lower()} {inr(v)}" for k, v in sorted(spent["by_kind"].items())]
    if d(spent["labour"]):
        parts.insert(0, f"coolies {inr(spent['labour'])} ({number(spent['labour_days'])} days)")
    costs = f"Spent {inr(spent['total'])}" + (": " + ", ".join(parts) if parts else "") + "."
    got = ", ".join(
        f"{word(WOODS, g['wood']) + ' ' if g.get('wood') else ''}{word(KINDS, g['kind']).lower()} {number(g['quantity'])} {g['unit']}"
        for g in s["got"]
    )
    out = f"Got: {got or 'nothing listed yet'}."
    sold = f"Sold {inr(s['sold'])}" + (f" (+ tax {inr(s['sold_tax'])})" if d(s["sold_tax"]) else "") + f", still unsold about {inr(s['yard_estimate'])}."
    result = f"Result so far: {inr(s['cash_result'])} in money, {inr(s['result_with_yard'])} counting what is unsold (an estimate)."
    return "\n".join((money, costs, out, sold, result))


class DemolitionService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def buildings(self) -> list:
        return self._api._get("/demolition/buildings", self._t(), quiet=True) or []

    def statement(self, building_id: str) -> dict:
        return self._api._get(f"/demolition/buildings/{building_id}/statement", self._t(), quiet=True)

    def save_statement_pdf(self, building: dict) -> Path:
        """The statement as a PDF in a temporary folder, ready to open and print."""
        return save_pdf(self._api, self._t(), f"/demolition/buildings/{building['id']}/statement.pdf",
                        f"{building['code']}-statement.pdf", "statement")

    def save_buildings_pdf(self) -> Path:
        """Every building on one list, to print."""
        return save_pdf(self._api, self._t(), "/demolition/buildings.pdf", "demolition-buildings.pdf", "list of buildings")

    def save_unsold_pdf(self) -> Path:
        """The recovered items not yet sold, to print."""
        return save_pdf(self._api, self._t(), "/demolition/for-sale.pdf", "demolition-unsold.pdf", "list of unsold items")

    def save_building(self, data: dict, building_id: str | None = None) -> dict:
        if building_id:
            return self._api._put(f"/demolition/buildings/{building_id}", self._t(), json=data)
        return self._api._post("/demolition/buildings", self._t(), json=data)

    def delete_building(self, building_id: str) -> bool:
        return bool(self._api._delete_json(f"/demolition/buildings/{building_id}", self._t()))

    def add(self, building_id: str, what: str, data: dict) -> dict:
        """what: "dues", "payments", "costs" or "recovered"."""
        return self._api._post(f"/demolition/buildings/{building_id}/{what}", self._t(), json=data)

    def for_sale(self) -> list:
        """Unsold recovered items, for the counter bill."""
        return self._api._get("/demolition/for-sale", self._t(), quiet=True) or []

    def to_timber(self, item_id: str, data: dict) -> dict:
        """Receive recovered wood into the timber depot; answers with the lot made."""
        return self._api._post(f"/demolition/recovered/{item_id}/to-timber", self._t(), json=data)

    def edit_recovered(self, item_id: str, data: dict) -> dict:
        return self._api._put(f"/demolition/recovered/{item_id}", self._t(), json=data)

    def upload_photo(self, building_id: str, path: str, stage: str, caption: str | None) -> dict:
        fields = {"stage": stage, **({"caption": caption} if caption else {})}
        return self._api._upload(f"/demolition/buildings/{building_id}/photos", self._t(), path, fields=fields)

    def photo_bytes(self, photo_id: str) -> bytes:
        return self._api._get_file(f"/demolition/photos/{photo_id}/image", self._t())

    def delete_photo(self, photo_id: str) -> None:
        self._api._delete(f"/demolition/photos/{photo_id}", self._t())

    def set_photo_place(self, photo_id: str, text: str) -> dict:
        """The place typed or pasted from the stamp on the picture."""
        return self._api._put(f"/demolition/photos/{photo_id}/place", self._t(), json={"text": text})

    def partners(self, building_id: str) -> dict:
        """Shares, money in and out and who owes whom."""
        view = self._api._get(f"/demolition/buildings/{building_id}/partners", self._t())
        return {**view, "building_id": building_id} if view else view

    def save_partner(self, building_id: str, data: dict, partner_id: str | None = None) -> dict:
        if partner_id:
            return self._api._put(f"/demolition/partners/{partner_id}", self._t(), json=data)
        return self._api._post(f"/demolition/buildings/{building_id}/partners", self._t(), json=data)

    def partner_money(self, partner_id: str, data: dict) -> dict:
        return self._api._post(f"/demolition/partners/{partner_id}/money", self._t(), json=data)

    def our_money(self, building_id: str, data: dict) -> dict:
        """What we put into the building ourselves."""
        return self._api._post(f"/demolition/buildings/{building_id}/our-money", self._t(), json=data)

    def remove_partner(self, partner_id: str) -> bool:
        return bool(self._api._delete_json(f"/demolition/partners/{partner_id}", self._t()))

    def undo(self, what: str, row_id: str, why: str) -> dict:
        """what: "payments", "costs" or "partner-money"."""
        return self._api._post(f"/demolition/{what}/{row_id}/void", self._t(), json={"reason": why})
