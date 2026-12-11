"""Translate the linked recipe's addition slots into Brew Day recording offers."""

import hashlib
import json
import math
import re
from fractions import Fraction

from .beerxml import leading
from .reminder_readings import STAGE_NAMES, suggested_vessel
from .store import superseded_entries


HOP_UNITS = frozenset(("g", "oz", "kg", "lb"))
UNITS = {
    **dict.fromkeys(("g", "gram", "grams"), "g"),
    **dict.fromkeys(("oz", "ounce", "ounces"), "oz"),
    **dict.fromkeys(("kg", "kilogram", "kilograms"), "kg"),
    **dict.fromkeys(("lb", "lbs", "pound", "pounds"), "lb"),
    **dict.fromkeys(("ml", "milliliter", "milliliters", "millilitre", "millilitres"), "mL"),
    **dict.fromkeys(("l", "liter", "liters", "litre", "litres"), "L"),
    "tsp": "tsp", "tbsp": "tbsp", "mg": "mg", "fl oz": "fl oz", "gal": "gal",
    "tablet": "tablet", "tablets": "tablet", "item": "item", "items": "item", "each": "item", "ea": "item",
}
NUMBER = r"(?:\d+\s+)?\d+\s*/\s*\d+|\d+(?:[.,]\d+)?|\.\d+"
QUANTITY = re.compile(
    rf"^({NUMBER})\s*({'|'.join(map(re.escape, sorted(UNITS, key=len, reverse=True)))})\b\s*(.*)$",
    re.IGNORECASE,
)
WHIRLFLOC = re.compile(r"\bwhirl?floc\b", re.IGNORECASE)
WHIRLPOOL = re.compile(r"\bwhirlpool\b.*\bhops?\b", re.IGNORECASE)
SLOT = re.compile(r"Hop_([1-9]\d*)_text")
UNKNOWN_ITEMS = "BrewScribe can't separate these recipe additions. Record them on BrewScribe's page."


def _quantity(text):
    match = QUANTITY.fullmatch(text.strip())
    if match is None:
        return None, None, text.strip()
    raw, unit, name = match.groups()
    try:
        amount = float(sum(Fraction(piece) for piece in re.sub(r"\s*/\s*", "/", raw).replace(",", ".").split()))
    except (ValueError, OverflowError, ZeroDivisionError):
        amount = None
    return amount if amount and math.isfinite(amount) else None, UNITS[unit.casefold()], name


def _name(name):
    if WHIRLFLOC.search(name):
        return "whirlfloc"
    return " ".join(name.casefold().split())


def _planned(text, ingredient=None, kind="other"):
    amount, unit, name = _quantity(text)
    name = (ingredient and ingredient["name"]) or name or text
    if WHIRLFLOC.search(name):
        kind, name = "fining", "Whirlfloc"
        if unit is None and re.fullmatch(rf"({NUMBER})\s+whirl?floc(?:\s+tablets?)?", text, re.I):
            amount, unit, _ = _quantity(re.sub(r"\s+whirl?floc.*", " tablet", text, flags=re.I))
        if unit not in ("tablet", "item"):
            amount = None
        unit = "tablet"
    elif ingredient and (amount is None or unit is None):
        amount, unit, _ = _quantity(ingredient["amount_text"])
        if amount is None:
            if ingredient.get("kilograms") is not None:
                amount, unit = ingredient["kilograms"], "kg"
            elif ingredient.get("is_weight") and ingredient.get("amount") is not None:
                amount, unit = ingredient["amount"], "kg"
        count = re.fullmatch(rf"({NUMBER})\s+{re.escape(name)}", text, re.I)
        if count and unit == "item":
            amount, _, _ = _quantity(f"{count[1]} item")
    if kind == "hops" and unit not in HOP_UNITS:
        amount, unit = None, "g"
    alpha = ingredient.get("alpha") if ingredient and kind == "hops" else None
    return {"type": kind, "name": name.strip(), "amount": amount if amount and amount > 0 else None,
            "unit": unit, "alpha_acid_percent": alpha if alpha is not None and 0 <= alpha <= 100 else None}


def _minutes(value):
    minutes, extra = leading(str(value))
    return max(0, minutes) if minutes is not None and minutes > -1 and not extra else None


def _matching_ingredient(text, minutes, recipe):
    _, _, name = _quantity(text)
    all_items = [(item, "hops") for item in recipe.get("hops", ()) if item["use"] == "boil"]
    all_items.extend((item, "fining" if item["type"] == "fining" else "other")
                     for item in recipe.get("miscs", ()) if item["use"] in ("boil", "", "aroma"))
    matches = [(item, kind) for item, kind in all_items
               if _name(name) == _name(item["name"]) or (
                   _quantity(item["amount_text"])[1] == "item"
                   and re.fullmatch(rf"(?:{NUMBER})\s+{re.escape(item['name'])}", name, re.I))]
    timed = [(item, kind) for item, kind in matches if minutes is not None and _minutes(item["minutes"]) == minutes]
    candidates = timed or matches
    return candidates[0] if len(candidates) == 1 else (None, "other")


def _listed_hops(text, ingredients, *, whirlpool=False):
    """Check the complete instruction against structured ingredient names, not a split on 'and'."""
    text = text.strip()
    if whirlpool:
        match = re.search(r"\b(?:please|then) add (.+?)\.?$", text, re.I)
        text = match[1] if match else text
    if ingredients:
        names = [re.escape(item["name"]) for item in ingredients]
        portion = rf"(?:(?:{NUMBER})\s*(?:oz|g|lb|kg)\s+)?"
        if whirlpool:
            pattern = r"(?: and | now, then |, then |, |; )".join(
                rf"({portion}{name})(?: with \d+ minutes? left| at the end)?" for name in names)
        else:
            pattern = r" and ".join(rf"({portion}{name})" for name in names)
        match = re.fullmatch(pattern, text, re.I)
        if match:
            return [(_planned(match[index + 1], item, "hops"), item.get("minutes"))
                    for index, item in enumerate(ingredients)]
    if re.search(r"\s(?:and|then)\s|[;,]", text, re.I) or not text or text.casefold() == "whirlpool hops":
        return []
    if not whirlpool or re.fullmatch(rf"({NUMBER})\s*(?:oz|g|lb|kg)\s+.+", text, re.I):
        return [(_planned(text, kind="hops"), None)]
    return []


def _slots(step, recipe):
    props = step["props"]
    if step["type"] == "BoilStep":
        first = str(props.get("First_Wort_text") or "").strip()
        if first and str(props.get("First_Wort")).casefold() in ("yes", "true"):
            hops = [item for item in recipe.get("hops", ()) if item["use"] == "first wort"]
            yield from _hop_slots("First_Wort_text", "first-wort", "pre_boil", first, _listed_hops(first, hops))
        slots = sorted((int(match[1]), field) for field in props if (match := SLOT.fullmatch(field)))
        for number, field in slots:
            text = str(props[field] or "").strip()
            minutes = _minutes(props.get(field.removesuffix("_text")))
            if not text and minutes is None:
                continue
            ingredient, kind = _matching_ingredient(text, minutes, recipe)
            yield field, f"hop-{number}", "boil", text, _planned(text, ingredient, kind), minutes, None, None
    elif step["type"] == "NotificationStep" and WHIRLPOOL.search(step["name"]) and "cooldown" not in step["name"].lower():
        text = str(props.get("Notification") or "").strip()
        hops = sorted((item for item in recipe.get("hops", ()) if item["use"] == "aroma"),
                      key=lambda item: -(item["minutes"] or 0))
        yield from _hop_slots("Notification", "whirlpool-hops", "post_boil", text,
                              _listed_hops(text, hops, whirlpool=True))


def _hop_slots(field, kind, stage, text, items):
    if not items:
        yield f"{field}#1", kind, stage, text, _planned("", kind="hops"), None, None, UNKNOWN_ITEMS
        return
    stand = max((minutes for _, minutes in items if minutes is not None), default=None) if stage == "post_boil" else None
    for index, (planned, minutes) in enumerate(items, 1):
        yield f"{field}#{index}", kind, stage, text, planned, minutes if stand is not None else None, stand, None


def _run_boundaries(recipe, entries, linked_at):
    """Observed resets separate repeated runs without treating a pause or resume as a new run."""
    first = recipe["steps"][0]["id"] if recipe["steps"] else None
    boundaries = {step["id"]: linked_at for step in recipe["steps"]}
    for entry in entries:
        if entry.sequence <= linked_at or entry.kind != "step":
            continue
        data = entry.data
        step = data.get("step", {})
        if data.get("event") == "step_state_observed" and step.get("status") == "I" and step.get("id") in boundaries:
            if step["id"] == first:
                boundaries = dict.fromkeys(boundaries, entry.sequence)
            else:
                boundaries[step["id"]] = entry.sequence
    return boundaries


def addition_offers(log, link, recipe, ingredients, vessels, entries):
    boundaries = _run_boundaries(recipe, entries, link["sequence"])
    gone = superseded_entries(entries)
    standing = {entry.data["recipe_addition_occurrence"][:32]: entry for entry in entries
                if entry.kind == "addition" and entry.entry_id not in gone and entry.data.get("recipe_addition_occurrence")}
    legacy = {}
    for entry in entries:
        if (entry.kind == "addition" and entry.entry_id not in gone and
                entry.data.get("recipe_link_id") == link["entry_id"] and not entry.data.get("recipe_addition_occurrence")):
            key = entry.data.get("recipe_hop_key") or entry.data.get("recipe_addition_key")
            if key:
                legacy[key, _name(entry.data["name"])] = entry
    offers = []
    for step in recipe["steps"]:
        for field, kind, stage, instruction, planned, due, stand, problem in _slots(step, ingredients or {}):
            vessel, vessel_problem = suggested_vessel(vessels, recipe, stage, follow_step=step)
            if not planned["unit"]:
                problem = problem or "BrewScribe doesn't know this addition's unit. Record it on BrewScribe's page."
            key, boundary = f"{step['id']}:{field}", boundaries[step["id"]]
            # Keep recorded doses attached to their run and slot even when the proposed quantity changes.
            identity = _digest([log.day_id, link["entry_id"], boundary, key, _name(planned["name"])])
            occurrence = identity + _digest([instruction, planned, due, stand, vessel])
            saved = standing.get(identity)
            if saved is None:
                keys = [key, key.removesuffix("#1")] if field.endswith("#1") else [key]
                saved = next((legacy[k, _name(planned["name"])] for k in keys if (k, _name(planned["name"])) in legacy
                              and legacy[k, _name(planned["name"])].sequence > boundary), None)
            offers.append({"addition_key": key, "occurrence_id": occurrence, "step_id": step["id"],
                           "notification_kind": kind, "stage": stage, "stage_name": STAGE_NAMES[stage],
                           "vessel": vessel, "problem": problem or vessel_problem, "page": f"/brewscribe/#stage={stage}",
                           "instruction": instruction, "planned": {**planned, "stand_minutes": stand},
                           "due_minutes": due, "saved": saved_addition(saved) if saved else None})
    return offers


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("ascii")).hexdigest()[:32]


def saved_addition(entry):
    data = entry.data
    return {"entry_id": entry.entry_id, "name": data["name"], "amount": data["amount"], "unit": data["unit"],
            **({"alpha_acid_percent": data["alpha_acid_percent"]} if "alpha_acid_percent" in data else {}),
            "occurred_at": entry.occurred_at, "text": f"{data['amount']:g} {data['unit']} {data['name']}"}
