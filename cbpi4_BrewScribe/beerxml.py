"""Read a recipe's planned values from a BeerXML file, trusting none of its size, structure or numbers.

BeerXML stores volumes in litres, weights in kilograms and temperatures in °C. BeerSmith also writes DISPLAY_*
fields in the brewer's own units ("23.00 gal", "134.6 F"); those are used where the sheet quotes the file.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ElementTree
from typing import Iterable, Optional

MAX_BYTES = 2 * 1024 * 1024
LITRES = {
    "l": 1.0, "liter": 1.0, "liters": 1.0, "litre": 1.0, "litres": 1.0, "ml": .001,
    "gal": 3.785411784, "gals": 3.785411784, "gallon": 3.785411784, "gallons": 3.785411784,
    "qt": .946352946, "qts": .946352946, "quart": .946352946, "quarts": .946352946,
    "pt": .473176473, "pint": .473176473, "pints": .473176473, "cup": .2365882365, "cups": .2365882365,
}
KILOGRAMS = {
    "kg": 1.0, "g": .001, "mg": .000001, "lb": .45359237, "lbs": .45359237, "oz": .028349523125,
}
_LEADING_NUMBER = re.compile(r"\s*([-+]?\d+(?:[.,]\d+)?)\s*(.*?)\s*$", re.S)
_PLACEHOLDER_STYLES = {"", "style"}


def _number(text) -> Optional[float]:
    if not isinstance(text, str):
        return None
    text = text.strip()
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def leading(text) -> tuple[Optional[float], str]:
    """The number a display field starts with, and the words after it: "23.00 gal" gives (23.0, "gal")."""
    match = _LEADING_NUMBER.match(text) if isinstance(text, str) else None
    if match is None:
        return None, ""
    return _number(match.group(1)), match.group(2)


def _text(node, tag) -> str:
    child = None if node is None else node.find(tag)
    return child.text.strip() if child is not None and isinstance(child.text, str) else ""


def _litres(value, unit) -> Optional[float]:
    factor = LITRES.get(unit.strip().lower().rstrip(".")) if isinstance(unit, str) else None
    return None if value is None or factor is None else value * factor


def _temperature(text) -> Optional[tuple[float, str]]:
    value, unit = leading(text)
    unit = unit.replace("°", "").strip().lower()
    if value is None or unit not in {"f", "c"}:
        return None
    return value, unit


def recipe_elements(data) -> list:
    """Every RECIPE in the file, or none when the file is too big, isn't BeerXML or can't be read."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_BYTES:
        return []
    # A recipe file never needs a document type or entities; refusing them keeps expansion attacks out.
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        return []
    try:
        root = ElementTree.fromstring(bytes(data))
    except Exception:  # A broken or hostile file is simply not a recipe; every parser failure means the same.
        return []
    return [root] if root.tag == "RECIPE" else list(root.iter("RECIPE"))


def recipe_names(data) -> list[str]:
    return [name for name in (_text(recipe, "NAME") for recipe in recipe_elements(data)) if name]


def read_recipe(data, names: Iterable[str]) -> Optional[dict]:
    """The planned values of the recipe whose NAME is one of names, or None when no recipe in the file matches."""
    wanted = {name.strip() for name in names if isinstance(name, str) and name.strip()}
    for recipe in recipe_elements(data):
        if _text(recipe, "NAME") in wanted:
            return _facts(recipe)
    return None


def _volume(recipe, tag, display_tag) -> Optional[float]:
    litres = _number(_text(recipe, tag))
    if litres is None or litres < 0:
        litres = _litres(*leading(_text(recipe, display_tag)))
    return litres if litres is not None and litres >= 0 else None


def _within(value, low, high) -> Optional[float]:
    return value if value is not None and low <= value <= high else None


def _fermentable(item) -> dict:
    """One fermentable. POTENTIAL is the specific gravity a pound gives in a gallon (1.037), YIELD the percent of
    sucrose's; either may be missing or odd, and then it's None."""
    kilograms = _number(_text(item, "AMOUNT"))
    return {
        "name": _text(item, "NAME"),
        "type": _text(item, "TYPE").lower(),
        "kilograms": kilograms if kilograms is not None and kilograms >= 0 else None,
        "amount_text": _text(item, "DISPLAY_AMOUNT"),
        "colour_text": _text(item, "DISPLAY_COLOR"),
        "colour_lovibond": _number(_text(item, "COLOR")),
        "potential": _within(_number(_text(item, "POTENTIAL")), 1.0, 1.2),
        "yield_percent": _within(_number(_text(item, "YIELD")), 0.0, 100.0),
        "after_boil": _text(item, "ADD_AFTER_BOIL").upper() == "TRUE",
    }


def _equipment(recipe) -> dict:
    """The equipment profile's losses and boil-off, in litres. EVAP_RATE is a percent of the boil size per hour."""
    equipment = recipe.find("EQUIPMENT")
    if equipment is None:
        return {"boil_litres": None, "evaporation_percent": None, "trub_chiller_loss_litres": None,
                "top_up_water_litres": None}
    return {
        "boil_litres": _volume(equipment, "BOIL_SIZE", "DISPLAY_BOIL_SIZE"),
        "evaporation_percent": _within(_number(_text(equipment, "EVAP_RATE")), 0.0, 100.0),
        "trub_chiller_loss_litres": _volume(equipment, "TRUB_CHILLER_LOSS", "DISPLAY_TRUB_CHILLER_LOSS"),
        "top_up_water_litres": _volume(equipment, "TOP_UP_WATER", "DISPLAY_TOP_UP_WATER"),
    }


def _step(step) -> dict:
    infuse_text = _text(step, "DISPLAY_INFUSE_AMT")
    infuse_litres = _litres(*leading(infuse_text))
    if infuse_litres is None:
        infuse_litres = _number(_text(step, "INFUSE_AMOUNT"))
        infuse_text = ""
    step_temp = _number(_text(step, "STEP_TEMP"))
    return {
        "name": _text(step, "NAME"),
        "step_temp_c": step_temp,
        "display_step_temp": _temperature(_text(step, "DISPLAY_STEP_TEMP")),
        "infuse_temp": _temperature(_text(step, "INFUSE_TEMP")),
        "infuse_litres": infuse_litres if infuse_litres is not None and infuse_litres > 0 else None,
        "infuse_text": infuse_text if infuse_litres is not None and infuse_litres > 0 else "",
    }


def _facts(recipe) -> dict:
    mash = recipe.find("MASH")
    steps = [] if mash is None or mash.find("MASH_STEPS") is None else [
        _step(step) for step in mash.find("MASH_STEPS").findall("MASH_STEP")
    ]
    sparge = next((step for step in steps if "sparge" in step["name"].lower() and step["infuse_litres"]), None)
    style = _text(recipe.find("STYLE"), "NAME")
    display_units = " ".join(
        unit for unit in (
            leading(_text(recipe, "DISPLAY_BATCH_SIZE"))[1], leading(_text(recipe, "DISPLAY_BOIL_SIZE"))[1],
        ) if unit
    ).lower()
    fermentables = [
        _fermentable(item)
        for item in ([] if recipe.find("FERMENTABLES") is None else recipe.find("FERMENTABLES").findall("FERMENTABLE"))
    ]
    hops = []
    for item in [] if recipe.find("HOPS") is None else recipe.find("HOPS").findall("HOP"):
        hops.append({
            "name": _text(item, "NAME"),
            "alpha": _number(_text(item, "ALPHA")),
            "kilograms": _number(_text(item, "AMOUNT")),
            "amount_text": _text(item, "DISPLAY_AMOUNT"),
            "use": _text(item, "USE").lower(),
            "minutes": _number(_text(item, "TIME")),
            "form": _text(item, "FORM").lower(),
        })
    miscs = []
    for item in [] if recipe.find("MISCS") is None else recipe.find("MISCS").findall("MISC"):
        miscs.append({
            "name": _text(item, "NAME"),
            "type": _text(item, "TYPE").lower(),
            "use": _text(item, "USE").lower(),
            "minutes": _number(_text(item, "TIME")),
            "amount": _number(_text(item, "AMOUNT")),
            "is_weight": _text(item, "AMOUNT_IS_WEIGHT").upper() == "TRUE",
            "amount_text": _text(item, "DISPLAY_AMOUNT"),
        })
    return {
        "name": _text(recipe, "NAME"),
        "type": _text(recipe, "TYPE"),
        "date": _text(recipe, "DATE"),
        "style": "" if style.lower() in _PLACEHOLDER_STYLES else style,
        "equipment": _text(recipe.find("EQUIPMENT"), "NAME"),
        "us_units": any(word in display_units.split() for word in ("gal", "gals", "gallon", "gallons", "qt")),
        "boil_litres": _volume(recipe, "BOIL_SIZE", "DISPLAY_BOIL_SIZE"),
        "batch_litres": _volume(recipe, "BATCH_SIZE", "DISPLAY_BATCH_SIZE"),
        "boil_minutes": _number(_text(recipe, "BOIL_TIME")),
        "efficiency": _number(_text(recipe, "EFFICIENCY")),
        "og": leading(_text(recipe, "EST_OG"))[0],
        "fg": leading(_text(recipe, "EST_FG"))[0],
        "abv_text": _text(recipe, "EST_ABV"),
        "colour_text": _text(recipe, "EST_COLOR"),
        "ibu": leading(_text(recipe, "IBU"))[0],
        "ibu_method": _text(recipe, "IBU_METHOD"),
        "mash_ph": _number(_text(mash, "PH")),
        "sparge_temp_c": _number(_text(mash, "SPARGE_TEMP")),
        "mash_steps": steps,
        "sparge_step": sparge,
        "fermentables": fermentables,
        "hops": hops,
        "miscs": miscs,
        "equipment_profile": _equipment(recipe),
    }
