"""Read a recipe's planned values from a BeerXML file, trusting none of its size, structure or numbers.

BeerXML stores volumes in litres, weights in kilograms and temperatures in °C. BeerSmith also writes DISPLAY_*
fields in the brewer's own units ("23.00 gal", "134.6 F"); those are used where the sheet quotes the file.

A file is read even when its characters aren't in the encoding it declares, and its recipe is found by name the way
CraftBeerPi compares recipe names, ignoring accents, letter case and spacing (recipe_key). A file that says it's
ISO-8859-1 or Latin-1 is read as Windows-1252 first, as browsers and CraftBeerPi read it.

Besides the plan, the report shows the recipe's style, yeasts, water profiles, equipment profile and the values
BeerSmith saves once a brew of the recipe is measured. It also reads the brewer and assistant brewer, the recipe's
notes and tasting, BeerSmith's fermentation stages, ageing and carbonation, and its calories. FORCED_CARBONATION isn't
read: BeerSmith writes it TRUE for bottled beer. Nor is the mash's PH: BeerXML calls it the pH of the sparge, and
BeerSmith writes there the pH of the recipe's mash profile (5.4 in its stock profiles), not the mash pH the brewer aims
for, which no BeerXML export carries.
"""

from __future__ import annotations

import codecs
import math
import re
import unicodedata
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
    """Every RECIPE in the file, or none when the file is too big, has a document type or entity declaration, or isn't
    XML however it's read (_texts)."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_BYTES:
        return []
    data = bytes(data)
    # A recipe file never needs a document type or entities; refusing them keeps expansion attacks out. The bytes are
    # checked, and so is the text of each way they're read, since an encoding such as UTF-16 hides the words from a
    # check of the bytes.
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        return []
    for text in _texts(data):
        if "<!DOCTYPE" in text or "<!ENTITY" in text:
            return []
        try:
            root = ElementTree.fromstring(text)
        except Exception:  # A broken or hostile file is simply not a recipe; every parser failure means the same.
            continue
        return [root] if root.tag == "RECIPE" else list(root.iter("RECIPE"))
    return []


# Byte order marks, longest first, and the encodings they mark.
_BOMS = ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"), (codecs.BOM_UTF8, "utf-8-sig"),
         (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))
_DECLARED = re.compile(rb"""<\?xml\s[^>]*?\bencoding\s*=\s*["']([A-Za-z][A-Za-z0-9._-]*)["']""")
# Declared encodings read as Windows-1252, by Python's codec name, which ISO-8859-1 (Latin-1) has under any of its
# aliases. BeerSmith on Windows declares ISO-8859-1 but writes an apostrophe as Windows-1252's byte 0x92, which
# ISO-8859-1 reads as an invisible control character; browsers, and CraftBeerPi, read that label as Windows-1252 and
# get ’. US-ASCII isn't here: a strict ASCII read fails on any byte above 0x7F, so UTF-8 text under that declaration
# is read as UTF-8, next, and Windows-1252 text after that.
_WINDOWS_1252_LABELS = {"iso8859-1"}


def _declared_encoding(data: bytes) -> str:
    """The encoding a file says it's in: by its byte order mark, by the way UTF-16 starts its XML declaration without
    one, else by the declaration's encoding; UTF-8 when it says nothing."""
    for mark, encoding in _BOMS:
        if data.startswith(mark):
            return encoding
    if data.startswith(b"<\x00?\x00"):
        return "utf-16-le"
    if data.startswith(b"\x00<\x00?"):
        return "utf-16-be"
    declared = _DECLARED.match(data)
    return declared.group(1).decode("ascii") if declared else "utf-8"


def _texts(data: bytes):
    """The file's text, each way it can be read, in the order tried: as the file says it's written (as Windows-1252
    when it says ISO-8859-1 or Latin-1), then UTF-8, then Windows-1252, then Latin-1, which reads any bytes.
    A program that saved a name with an accent in Windows-1252 may still have declared UTF-8. A way that can't read
    the bytes is skipped, as is one already tried: Windows-1252 can't read the five bytes it has no character for, so a
    file with one of them goes on to UTF-8 and then Latin-1. The parser takes the text as it is, whatever encoding its
    declaration names."""
    tried = set()
    for position, encoding in enumerate((_declared_encoding(data), "utf-8-sig", "cp1252", "latin-1")):
        try:
            name = codecs.lookup(encoding).name
        except LookupError:
            continue
        if position == 0 and name in _WINDOWS_1252_LABELS:
            name = "cp1252"
        # UTF-8 is read with a byte order mark allowed. A one-byte encoding would read the mark as text, so it reads
        # what follows the mark.
        name = "utf-8-sig" if name == "utf-8" else name
        if name in tried:
            continue
        tried.add(name)
        body = data
        if name in ("cp1252", "iso8859-1") and data.startswith(codecs.BOM_UTF8):
            body = data[len(codecs.BOM_UTF8):]
        try:
            text = body.decode(name)
        except (LookupError, ValueError):  # Not an encoding for text, or one these bytes aren't in.
            continue
        yield text


def recipe_names(data) -> list[str]:
    return [name for name in (_text(recipe, "NAME") for recipe in recipe_elements(data)) if name]


def recipe_key(name: str) -> str:
    """A recipe name in the form CraftBeerPi compares names in: its accents and other combining marks dropped, letters
    casefolded, and each run of spaces one space, trimmed. "  KÖLSCH " and "Kolsch" are the same recipe."""
    decomposed = unicodedata.normalize("NFKD", name)
    bare = "".join(character for character in decomposed if not unicodedata.combining(character))
    return " ".join(bare.casefold().split())


def find_recipe(data, names: Iterable[str]) -> Optional[ElementTree.Element]:
    """The file's RECIPE for names, CraftBeerPi's names for the brew's recipe, or None when no recipe in the file is
    theirs. A NAME the same as one of names comes first, then one that's the same by recipe_key, each in the file's
    order: exact first matters only when the file has two names that differ by accents, letter case or spaces alone."""
    wanted = {name.strip() for name in names if isinstance(name, str) and name.strip()}
    recipes = recipe_elements(data) if wanted else []
    for recipe in recipes:
        if _text(recipe, "NAME") in wanted:
            return recipe
    keys = {recipe_key(name) for name in wanted} - {""}
    for recipe in recipes:
        if recipe_key(_text(recipe, "NAME")) in keys:
            return recipe
    return None


def read_recipe(data, names: Iterable[str]) -> Optional[dict]:
    """The planned values of the file's recipe for names (find_recipe), or None when no recipe in the file is
    theirs."""
    recipe = find_recipe(data, names)
    return None if recipe is None else _facts(recipe)


def _volume(recipe, tag, display_tag) -> Optional[float]:
    litres = _number(_text(recipe, tag))
    if litres is None or litres < 0:
        litres = _litres(*leading(_text(recipe, display_tag)))
    return litres if litres is not None and litres >= 0 else None


def _within(value, low, high) -> Optional[float]:
    return value if value is not None and low <= value <= high else None


def _ph(value) -> Optional[float]:
    """A pH the file gives, above 0 and at most 14; anything else is None."""
    return value if value is not None and 0 < value <= 14 else None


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
    """The equipment profile's numbers, in litres: the losses and boil-off brew history uses, and the tun, lauter dead
    space and cooling shrinkage the report lists. EVAP_RATE is a percent of the boil size per hour. present says
    whether the file has a profile at all, since one may give none of its numbers."""
    equipment = recipe.find("EQUIPMENT")
    if equipment is None:
        return {"present": False, "boil_litres": None, "evaporation_percent": None, "trub_chiller_loss_litres": None,
                "top_up_water_litres": None, "tun_litres": None, "lauter_deadspace_litres": None,
                "cooling_loss_percent": None}
    return {
        "present": True,
        "boil_litres": _volume(equipment, "BOIL_SIZE", "DISPLAY_BOIL_SIZE"),
        "evaporation_percent": _within(_number(_text(equipment, "EVAP_RATE")), 0.0, 100.0),
        "trub_chiller_loss_litres": _volume(equipment, "TRUB_CHILLER_LOSS", "DISPLAY_TRUB_CHILLER_LOSS"),
        "top_up_water_litres": _volume(equipment, "TOP_UP_WATER", "DISPLAY_TOP_UP_WATER"),
        "tun_litres": _volume(equipment, "TUN_VOLUME", "DISPLAY_TUN_VOLUME"),
        "lauter_deadspace_litres": _volume(equipment, "LAUTER_DEADSPACE", "DISPLAY_LAUTER_DEADSPACE"),
        "cooling_loss_percent": _within(_first(equipment, "COOLING_LOSS_PCT"), 0.0, 100.0),
    }


def _first(node, tag) -> Optional[float]:
    """The first number in a value. BeerSmith writes some with their unit inside ("4.7 %", "1.022 SG")."""
    return leading(_text(node, tag))[0]


# The style's ranges, in BeerSmith's order: (key, BeerXML tag stem).
STYLE_RANGES = (("og", "OG"), ("fg", "FG"), ("colour", "COLOR"), ("ibu", "IBU"), ("abv", "ABV"), ("carbonation", "CARB"))


def _style(recipe) -> Optional[dict]:
    """The recipe's style, or None when it names none: no STYLE, an empty NAME, or BeerSmith's placeholder "Style",
    whatever ranges that placeholder carries. A range is kept only when both ends are numbers, its top is above 0 and
    its bottom isn't above its top."""
    style = recipe.find("STYLE")
    name = _text(style, "NAME")
    if name.lower() in _PLACEHOLDER_STYLES:
        return None
    ranges = {}
    for key, stem in STYLE_RANGES:
        low, high = _first(style, f"{stem}_MIN"), _first(style, f"{stem}_MAX")
        if low is not None and high is not None and high > 0 and low <= high:
            ranges[key] = (low, high)
    return {"name": name, "code": f'{_text(style, "CATEGORY_NUMBER")}{_text(style, "STYLE_LETTER")}'.strip(),
            "guide": _text(style, "STYLE_GUIDE"), "ranges": ranges}


def _yeast(item) -> dict:
    """One yeast. Its fermentation temperatures are °C; one that isn't a plausible fermentation temperature is
    None. add_to_secondary is true only when ADD_TO_SECONDARY says TRUE, in any letter case."""
    return {
        "name": _text(item, "NAME"),
        "laboratory": _text(item, "LABORATORY"),
        "product_id": _text(item, "PRODUCT_ID"),
        "form": _text(item, "FORM"),
        "amount_text": _text(item, "DISPLAY_AMOUNT"),
        "attenuation": _within(_first(item, "ATTENUATION"), 0.0, 100.0),
        "min_c": _within(_first(item, "MIN_TEMPERATURE"), -10.0, 60.0),
        "max_c": _within(_first(item, "MAX_TEMPERATURE"), -10.0, 60.0),
        "add_to_secondary": _text(item, "ADD_TO_SECONDARY").upper() == "TRUE",
    }


# A water profile's ions, in BeerSmith's order: (key, BeerXML tag).
WATER_IONS = (("calcium", "CALCIUM"), ("magnesium", "MAGNESIUM"), ("sodium", "SODIUM"), ("sulfate", "SULFATE"),
              ("chloride", "CHLORIDE"), ("bicarbonate", "BICARBONATE"))


def _water(item) -> dict:
    """One water profile: its amount in litres, its ions in ppm (a 0 is kept: distilled water has none) and its
    pH."""
    ions = {key: value for key, tag in WATER_IONS
            if (value := _within(_first(item, tag), 0.0, 100000.0)) is not None}
    litres = _first(item, "AMOUNT")
    ph = _first(item, "PH")
    return {
        "name": _text(item, "NAME"),
        "litres": litres if litres is not None and litres > 0 else None,
        "ions": ions,
        "ph": _ph(ph),
    }


def _measured(recipe) -> dict:
    """The values BeerSmith saves in the recipe once a brew of it is measured: OG, FG, ABV and ACTUAL_EFFICIENCY, the
    actual brewhouse efficiency. Each that's missing, 0 or less, or out of reach is None; so is an OG of 1.000 or
    less."""
    og, fg = _first(recipe, "OG"), _first(recipe, "FG")
    abv, efficiency = _first(recipe, "ABV"), _first(recipe, "ACTUAL_EFFICIENCY")
    return {
        "og": og if og is not None and 1.0 < og <= 1.2 else None,
        "fg": fg if fg is not None and 0 < fg <= 1.2 else None,
        "abv": abv if abv is not None and 0 < abv <= 100 else None,
        "efficiency": efficiency if efficiency is not None and 0 < efficiency <= 100 else None,
    }


def _words(node, tag) -> str:
    """A name or a sentence from the file, on one line: runs of spaces and line breaks become single spaces."""
    return " ".join(_text(node, tag).split())


def _free_text(node, tag) -> str:
    """Notes as they were typed: line breaks kept (Windows and old Mac ones too), spaces at line ends dropped, two or
    more blank lines as one, and blank lines at the start and end gone."""
    child = None if node is None else node.find(tag)
    if child is None or not isinstance(child.text, str):
        return ""
    lines = [line.rstrip() for line in child.text.replace("\r\n", "\n").replace("\r", "\n").strip().split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


# BeerSmith's fermentation stages, in order: (name, BeerXML tag stem).
FERMENTATION_STAGES = (("Primary", "PRIMARY"), ("Secondary", "SECONDARY"), ("Tertiary", "TERTIARY"))


def _fermentation(recipe) -> dict:
    """BeerSmith's fermentation stages and ageing. FERMENTATION_STAGES (1 to 3) says how many stages the plan uses:
    BeerSmith keeps an unused tertiary's days and temperature in a two-stage plan. Without a usable count, each stage
    that has days, in order. Days run 0.1 to 730 and temperatures -10 to 60 °C, as for the yeast; anything else counts
    as missing."""
    def days(tag):
        return _within(_first(recipe, tag), 0.1, 730.0)

    def celsius(tag):
        return _within(_first(recipe, tag), -10.0, 60.0)

    count = _number(_text(recipe, "FERMENTATION_STAGES"))
    stages = []
    if count is not None and count == int(count) and 1 <= count <= 3:
        for name, tag in FERMENTATION_STAGES[:int(count)]:
            stages.append({"name": name, "days": days(f"{tag}_AGE"), "celsius": celsius(f"{tag}_TEMP")})
    else:
        for name, tag in FERMENTATION_STAGES:
            found = days(f"{tag}_AGE")
            if found is None:
                break
            stages.append({"name": name, "days": found, "celsius": celsius(f"{tag}_TEMP")})
    ageing = days("AGE")
    return {"stages": stages,
            "ageing": None if ageing is None else {"days": ageing, "celsius": celsius("AGE_TEMP")}}


def _carbonation(recipe) -> Optional[dict]:
    """BeerSmith's carbonation plan: its own sentence (CARBONATION_USED, "Bottle with 15.51 oz Corn Sugar" or "Keg with
    13.72 PSI"), the volumes of CO2 and the beer's temperature. Without the sentence, PRIMING_SUGAR_NAME stands in:
    BeerSmith names kegging with CO2 "Forced Carbonation". None when the file plans no carbonation."""
    used = _words(recipe, "CARBONATION_USED")
    if used == "-":
        used = ""
    sugar = _words(recipe, "PRIMING_SUGAR_NAME")
    if not used and sugar:
        used = "Forced carbonation" if sugar.lower() == "forced carbonation" else f"Primed with {sugar}"
    volumes = _within(_first(recipe, "CARBONATION"), 0.1, 10.0)
    if not used and volumes is None:
        return None
    return {"used": used, "volumes": volumes, "celsius": _within(_first(recipe, "CARBONATION_TEMP"), -10.0, 60.0)}


def _calories(recipe) -> Optional[tuple[float, str]]:
    """CALORIES as BeerSmith writes it, "168.2 kcal/12oz": the number and its unit. None when it's missing or 0."""
    value, unit = leading(_text(recipe, "CALORIES"))
    if value is None or value <= 0:
        return None
    return value, " ".join(unit.split())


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
        "style": _style(recipe),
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
        "sparge_temp_c": _number(_text(mash, "SPARGE_TEMP")),
        "mash_steps": steps,
        "sparge_step": sparge,
        "fermentables": fermentables,
        "hops": hops,
        "miscs": miscs,
        "equipment_profile": _equipment(recipe),
        "yeasts": [_yeast(item) for item in recipe.findall("YEASTS/YEAST")],
        "waters": [_water(item) for item in recipe.findall("WATERS/WATER")],
        "measured": _measured(recipe),
        "brewer": _words(recipe, "BREWER"),
        "assistant": _words(recipe, "ASST_BREWER"),
        "notes": _free_text(recipe, "NOTES"),
        "taste_notes": _free_text(recipe, "TASTE_NOTES"),
        # 0 to 50: the BJCP scale BeerXML uses
        "taste_rating": _within(_first(recipe, "TASTE_RATING"), 0.1, 50.0),
        "fermentation": _fermentation(recipe),
        "carbonation": _carbonation(recipe),
        "calories": _calories(recipe),
    }
