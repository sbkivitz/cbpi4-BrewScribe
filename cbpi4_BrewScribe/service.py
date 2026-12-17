"""Transport-independent API for a future CraftBeerPi adapter and local harness."""

from __future__ import annotations

import math
import logging
import json
import sqlite3
import threading
from dataclasses import asdict
from urllib.parse import parse_qs, urlsplit
from typing import Optional, Union

from .clocks import normalize_instant, validate_clock_context
from .assets import Asset, read_asset
from .brew_day_additions import HOP_UNITS, UNITS, WHIRLFLOC, addition_offers, saved_addition
from .host import vessel_list, reminder_status
from .recipes import recipe_identity, recipe_state
from .reminder_readings import (
    BREW_DAY_SOURCE, GRAVITY_CHOICES, NAMES, READING_REMINDERS, STAGE_NAMES, VOLUME_UNITS, entry_fields, gravity_choice, joined,
    level_receipt, log_recipe, most_used_volume_unit, newest_reading, preboil_gravity_check, reading_context, reading_data,
    reading_receipt, readings_receipt, refractometer_setup, reminder_answer, vessel_volumes, which_kettle,
)
from .store import (
    BrewDayStore, ConflictError, Entry, NotFoundError, NotOpenError, SPARGE_WATER, _identifier, _same_json,
)
from .summary import Download, SummaryError, SummaryManager
from .time_of_day import read_clock_format

logger = logging.getLogger(__name__)
_RECIPE_NOT_SUPPLIED = object()
# Why a reading from Brew Day can't be saved, in words Brew Day can show the brewer as they are.
NO_OPEN_LOG = "No BrewScribe log is open, so there's nowhere to save it. Start one on BrewScribe's page."
LOG_CHANGED = "BrewScribe's open log has changed, so this reading wasn't saved. Check BrewScribe's page, then try again."
ENTRY_ID_REUSED = "BrewScribe already has a different reading saved under this one's ID, so this one wasn't saved."
HOST_UNREADABLE = which_kettle("it can't read CraftBeerPi's kettles and recipe right now")
VESSEL_UNKNOWN = "This reading wasn't saved. Record it on BrewScribe's page."
# How far a Sparge water volume may be from the HLT's level before the sparge less its level after, for each unit of
# the level before: floating-point rounding, nothing more.
SPARGE_TOLERANCE = 1e-9


class APIError(ValueError):
    def __init__(self, status: int, message: str, reason: Optional[str] = None, *, saved=None):
        super().__init__(message)
        self.status = status
        # Which conflict it is, for a caller that acts on it rather than showing the sentence.
        self.reason = reason
        self.saved = saved

    def body(self) -> dict:
        return {"error": str(self), **({"reason": self.reason} if self.reason else {}),
                **({"saved": self.saved} if self.saved is not None else {})}


def _object(value, allowed, required=()):
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    if set(value) - set(allowed):
        raise ValueError("The request contains unsupported fields")
    if set(required) - set(value):
        raise ValueError("The request is missing required fields")
    return value


def _text(value, label, limit=128):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label} must be nonempty text of at most {limit} characters")
    return value


def _finite(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} is outside the supported numeric range") from error
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite")
    return number


def _normalized_recipe(value):
    """Validate an API snapshot by rebuilding it through the host normalizer."""
    _object(value, {"name", "steps", "reference_values", "reference_input", "source_xml", "source_xml_recipe"},
            {"name", "steps"})
    if not isinstance(value["name"], str) or len(value["name"]) > 256:
        raise ValueError("The recipe name is invalid")
    if not isinstance(value["steps"], list) or len(value["steps"]) > 1000:
        raise ValueError("The recipe must contain at most 1000 steps")

    def check_json(item, depth=0):
        if depth > 32:
            raise ValueError("The recipe snapshot is nested too deeply")
        if isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str):
                    raise ValueError("Recipe object keys must be strings")
                check_json(child, depth + 1)
        elif isinstance(item, list):
            for child in item:
                check_json(child, depth + 1)
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            _finite(item, "Recipe number")
        elif item is not None and not isinstance(item, (str, bool)):
            raise ValueError("The recipe snapshot must contain only JSON values")

    check_json(value)
    encoded = json.dumps(value, sort_keys=True, allow_nan=False)
    if len(encoded.encode("utf-8")) > 1024 * 1024:
        raise ValueError("The recipe snapshot must not exceed 1 MiB")
    for step in value["steps"]:
        _object(step, {"id", "name", "type", "status", "props"}, {"id", "name", "type", "status", "props"})
    basic = {"name": value["name"]}
    # The recipe's own BeerXML file goes back into the basic data as sent. The normalizer leaves out a path CraftBeerPi
    # doesn't write, or either field alone, and the snapshot then isn't the one sent.
    basic.update({key: value[key] for key in ("source_xml", "source_xml_recipe") if key in value})
    if "reference_input" in value:
        supplied = value["reference_input"]
        if not isinstance(supplied, dict):
            raise ValueError("Recipe reference input must be an object")
        basic["brewing_reference"] = (
            supplied["brewing_reference"] if set(supplied) == {"brewing_reference"} else supplied
        )
    normalized = recipe_state({"basic": basic, "steps": value["steps"]})
    if not _same_json(normalized, value):
        raise ValueError("Send the normalized recipe snapshot returned by the recipe API")
    return normalized


def _entry_reference(value, label):
    if not isinstance(value, str) or _identifier(value) != value:
        raise ValueError(f"{label} must be the entry's ID as BrewScribe wrote it")
    return value


def validate_manual_entry(value: dict) -> Entry:
    _object(
        value,
        {"entry_id", "kind", "occurred_at", "source_id", "data", "source_clock"},
        {"entry_id", "kind", "occurred_at", "source_id", "data"},
    )
    if "source_clock" in value:
        validate_clock_context(value["source_clock"])
    validate_manual_data(value["kind"], value["data"])
    return Entry(**value)


def validate_manual_data(kind, data):
    """The rules for a reading, addition, note or withdrawal, however it reaches BrewScribe."""
    # A correction is a new entry naming the one it replaces; the log itself is never edited.
    correction = {"replaces"}
    if kind == "volume":
        _object(
            data,
            {"vessel", "vessel_id", "recipe_prompt_id", "recipe_link_id", "measurement_stage", "value", "unit", "temperature", "temperature_unit", "basis",
             "level_before", "level_after", "level_before_at"} | correction,
            {"vessel", "value", "unit"},
        )
        _text(data["vessel"], "Vessel")
        if _finite(data["value"], "Volume") < 0:
            raise ValueError("Volume can't be negative")
        if data["unit"] not in ("us_gal", "l"):
            raise ValueError("Volume unit must be us_gal or l")
        if "basis" in data and data["basis"] not in ("observed", "reference"):
            raise ValueError("Volume basis must be observed or reference")
        _temperature(data)
        _sparge_levels(data)
    elif kind == "gravity":
        _object(
            data,
            {
                "vessel", "vessel_id", "recipe_prompt_id", "recipe_link_id", "measurement_stage", "instrument", "value", "scale", "temperature",
                "temperature_unit", "calibration_temperature", "wort_correction_factor",
                "temperature_compensation", "atc_range_confirmed",
            } | correction,
            {"vessel", "instrument", "value", "scale"},
        )
        _text(data["vessel"], "Vessel")
        instrument, scale = data["instrument"], data["scale"]
        if instrument not in ("hydrometer", "refractometer"):
            raise ValueError("Instrument must be hydrometer or refractometer")
        reading = _finite(data["value"], "Gravity reading")
        if scale == "sg":
            if not 0.9 <= reading <= 1.5:
                raise ValueError("Enter SG as a decimal, for example 1.050")
        elif scale in ("brix", "plato"):
            if not 0 <= reading <= 100:
                raise ValueError("Brix and Plato must be between 0 and 100")
        else:
            raise ValueError("Use SG, Brix or Plato for a gravity reading")
        _temperature(data)
        if "calibration_temperature" in data:
            if "temperature_unit" not in data:
                raise ValueError("Calibration temperature needs its temperature unit")
            if _finite(data["calibration_temperature"], "Calibration temperature") < (-273.15 if data["temperature_unit"] == "c" else -459.67):
                raise ValueError("Calibration temperature cannot be below absolute zero")
        if "wort_correction_factor" in data:
            if instrument != "refractometer":
                raise ValueError("Wort correction factor applies only to a refractometer")
            if _finite(data["wort_correction_factor"], "Wort correction factor") <= 0:
                raise ValueError("Wort correction factor must be positive")
        if "temperature_compensation" in data:
            if instrument != "refractometer" or data["temperature_compensation"] not in ("unknown", "yes", "no"):
                raise ValueError("Confirm refractometer automatic temperature compensation")
        if "atc_range_confirmed" in data:
            if instrument != "refractometer" or not isinstance(data["atc_range_confirmed"], bool):
                raise ValueError("ATC range confirmation must be true or false for a refractometer")
    elif kind == "ph":
        _object(data, {"vessel", "vessel_id", "recipe_prompt_id", "recipe_link_id", "measurement_stage", "value", "temperature", "temperature_unit"} | correction, {"vessel", "value"})
        _text(data["vessel"], "Vessel")
        if not 0 <= _finite(data["value"], "pH") <= 14:
            raise ValueError("pH must be between 0 and 14")
        _temperature(data)
    elif kind == "note":
        _object(data, {"text", "recipe_prompt_id", "recipe_link_id", "measurement_stage"} | correction, {"text"})
        _text(data["text"], "Note", 4000)
    elif kind == "addition":
        _object(data, {
            "vessel", "vessel_id", "recipe_prompt_id", "recipe_link_id", "measurement_stage", "name", "amount", "unit",
            "addition_type", "alpha_acid_percent", "quantity_input", "recipe_hop_key", "recipe_addition_key",
            "recipe_addition_occurrence", "recipe_addition_name", "temperature", "temperature_unit",
        } | correction, {"vessel", "name", "amount", "unit"})
        for field in ("vessel", "name", "unit"):
            _text(data[field], field)
        if _finite(data["amount"], "Addition amount") <= 0:
            raise ValueError("Addition amount must be positive")
        if "quantity_input" in data:
            _text(data["quantity_input"], "Original quantity", 128)
        if "addition_type" in data and data["addition_type"] not in ("hops", "water", "fining", "yeast", "other"):
            raise ValueError("Choose a supported addition type")
        _temperature(data)
        if data.get("addition_type") == "hops" and data["unit"].casefold() not in ("oz", "g", "lb", "kg"):
            raise ValueError("Hop additions need a weight unit: oz, g, lb, or kg")
        if "recipe_hop_key" in data:
            _text(data["recipe_hop_key"], "Recipe hop slot", 256)
            if data.get("addition_type") != "hops" or "recipe_link_id" not in data:
                raise ValueError("A recipe hop slot requires hops and a confirmed recipe link")
        if "recipe_addition_key" in data:
            _text(data["recipe_addition_key"], "Recipe addition slot", 256)
            if data.get("addition_type") not in ("fining", "other") or "recipe_link_id" not in data:
                raise ValueError("A recipe addition slot requires a non-hop addition and a confirmed recipe link")
        if "recipe_addition_occurrence" in data:
            _text(data["recipe_addition_occurrence"], "Addition occurrence", 64)
            if not (data.get("recipe_hop_key") or data.get("recipe_addition_key")):
                raise ValueError("An addition occurrence requires a recipe slot")
        if "recipe_addition_name" in data:
            _text(data["recipe_addition_name"], "Planned addition name", 256)
            if "recipe_addition_occurrence" not in data:
                raise ValueError("A planned addition name requires an addition occurrence")
        if "alpha_acid_percent" in data:
            if data.get("addition_type") != "hops":
                raise ValueError("Alpha acid percentage is only supported for hop additions")
            if not 0 <= _finite(data["alpha_acid_percent"], "Alpha acid percentage") <= 100:
                raise ValueError("Alpha acid percentage must be between 0 and 100")
    elif kind == "withdrawal":
        # Undo, or Withdraw: takes back earlier entries without deleting them. They stay in the log and the report.
        _object(data, {"withdraws", "reason"}, {"withdraws"})
        targets = data["withdraws"]
        if not isinstance(targets, list) or not 1 <= len(targets) <= 100:
            raise ValueError("A withdrawal names between 1 and 100 entries")
        for target in targets:
            _entry_reference(target, "A withdrawn entry")
        if len(set(targets)) != len(targets):
            raise ValueError("A withdrawal names each entry once")
        if "reason" in data:
            _text(data["reason"], "Reason", 500)
    else:
        raise ValueError("This endpoint accepts volume, gravity, pH, addition, note and withdrawal entries")
    if "replaces" in data:
        _entry_reference(data["replaces"], "The replaced entry")
    if "vessel_id" in data:
        _text(data["vessel_id"], "Vessel ID")
    if "recipe_prompt_id" in data:
        _text(data["recipe_prompt_id"], "Recipe checkpoint ID")
    if "recipe_link_id" in data:
        _identifier(_text(data["recipe_link_id"], "Recipe link ID"))
    if "measurement_stage" in data:
        if data["measurement_stage"] not in (
            "strike_water", "mash", "mash_start", "mash_end", "sparge_water", "first_runnings", "last_runnings",
            "pre_boil", "boil", "post_boil", "transfer",
        ):
            raise ValueError("Choose a supported manual measurement stage")


def _sparge_levels(data):
    """A Sparge water volume worked out from the HLT's levels keeps both, in the reading's unit, and its value is the
    level before the sparge less the level after: the water that went into the mash tun, never what the HLT held. When
    the level before was kept for the level after, level_before_at is when it was given."""
    if "level_before" not in data and "level_after" not in data:
        if "level_before_at" in data:
            raise ValueError("When the HLT's level before the sparge was given goes only with both levels")
        return
    if "level_before" not in data or "level_after" not in data:
        raise ValueError("The HLT's levels before and after the sparge go together: send both, or neither")
    if data.get("measurement_stage") != "sparge_water":
        raise ValueError("The HLT's levels before and after the sparge belong only to a Sparge water reading")
    before = _finite(data["level_before"], "The HLT's level before the sparge")
    after = _finite(data["level_after"], "The HLT's level after the sparge")
    if before < 0 or after < 0:
        raise ValueError("The HLT's levels can't be negative")
    if after >= before:
        raise ValueError("The HLT's level after the sparge must be lower than its level before")
    # The page rounds the difference to the decimals typed, so only floating-point rounding may separate the two.
    if abs(float(data["value"]) - (before - after)) > SPARGE_TOLERANCE * max(1.0, before):
        raise ValueError("The sparge water must be the HLT's level before the sparge less its level after")
    if "level_before_at" in data:
        try:
            normalize_instant(data["level_before_at"])
        except (ValueError, TypeError):
            raise ValueError("When the HLT's level before the sparge was given must be a time with its time zone") from None


def _temperature(data):
    if ("temperature" in data) != ("temperature_unit" in data):
        # A calibration temperature may be known even when sample temperature is not.
        if "temperature" in data or "calibration_temperature" not in data:
            raise ValueError("A temperature reading needs both its value and unit")
    if "temperature_unit" in data and data["temperature_unit"] not in ("c", "f"):
        raise ValueError("Temperature unit must be c or f")
    if "temperature" in data:
        value = _finite(data["temperature"], "Temperature")
        if value < (-273.15 if data["temperature_unit"] == "c" else -459.67):
            raise ValueError("Temperature cannot be below absolute zero")


def _uuid(value, field):
    try:
        return _identifier(value)
    except ValueError:
        raise ValueError(f"{field} must be a UUID") from None


def _brew_day_reading(body) -> dict:
    """A reading Brew Day sends on its own from a reminder's pop-up, checked, with its IDs written as BrewScribe writes
    them. Only a pH is sent this way; other readings come in the body with readings."""
    if not isinstance(body, dict):
        raise ValueError("Send the reading as a JSON object")
    unknown = sorted(set(body) - {"entry_id", "day_id", "title", "kind", "value", "temperature", "temperature_unit"})
    if unknown:
        raise ValueError(f"BrewScribe doesn't take {', '.join(unknown)} with a reading")
    missing = [field for field in ("entry_id", "day_id", "title", "kind", "value") if field not in body]
    if missing:
        raise ValueError(f"The reading is missing {', '.join(missing)}")
    reading = {**body, "entry_id": _uuid(body["entry_id"], "entry_id"), "day_id": _uuid(body["day_id"], "day_id")}
    kinds = _reminder_kinds(body["title"])
    if body["kind"] not in kinds:
        raise ValueError(f"BrewScribe saves only {joined(NAMES[kind] for kind in kinds)} for that reminder")
    if body["kind"] != "ph":
        raise ValueError("Only a pH can be sent on its own. Send the other readings in readings.")
    _check_reading_values(reading)
    return reading


def _reminder_kinds(title) -> list:
    """The kinds of reading a reminder takes, by the title CraftBeerPi shows, in the order Brew Day asks for them."""
    reminder = READING_REMINDERS.get(title) if isinstance(title, str) else None
    if reminder is None:
        raise ValueError("BrewScribe takes no readings for that reminder")
    return [item["kind"] for item in reminder["readings"]]


# What each kind of reading from Brew Day sends: the fields it needs, and those it may add.
_READING_FIELDS = {
    "ph": ({"value"}, {"temperature", "temperature_unit"}),
    "gravity": ({"value", "instrument", "scale"}, {"temperature", "temperature_unit"}),
    "volume": ({"value", "unit"}, set()),
    "level": ({"value", "unit"}, set()),
    "sparge_water": ({"unit"}, {"value", "level_before", "level_after"}),
}


_INLINE_ADDITION_TYPE = {"strike_water": "water", "mash_start": "water", "transfer": "yeast"}


def _brew_day_readings(body) -> dict:
    """Readings (and optional inline water-treatment or yeast-pitch additions) Brew Day sends together from one
    reminder's pop-up, checked, with their IDs written as BrewScribe writes them."""
    if not isinstance(body, dict):
        raise ValueError("Send the readings as a JSON object")
    unknown = sorted(set(body) - {"day_id", "title", "readings", "additions"})
    if unknown:
        raise ValueError(f"BrewScribe doesn't take {', '.join(unknown)} with readings")
    missing = [field for field in ("day_id", "title", "readings") if field not in body]
    if missing:
        raise ValueError(f"The readings are missing {', '.join(missing)}")
    day_id = _uuid(body["day_id"], "day_id")
    kinds = _reminder_kinds(body["title"])
    stage = READING_REMINDERS[body["title"]]["stage"]
    raw_additions = body.get("additions")
    if raw_additions is not None:
        if stage not in _INLINE_ADDITION_TYPE:
            raise ValueError("BrewScribe doesn't take additions with readings for that reminder")
        if not isinstance(raw_additions, list) or len(raw_additions) > 20:
            raise ValueError("Send additions as a list of up to 20 items")
    if not isinstance(body["readings"], list) or (not body["readings"] and not raw_additions):
        raise ValueError("Send one or more readings in readings")
    seen_ids = set()
    readings = []
    for sent in body["readings"]:
        if not isinstance(sent, dict):
            raise ValueError("Send each reading as a JSON object")
        kind = sent.get("kind")
        if kind not in kinds:
            raise ValueError(f"BrewScribe saves only {joined(NAMES[item] for item in kinds)} for that reminder")
        if any(reading["kind"] == kind for reading in readings):
            raise ValueError(f"Send {NAMES[kind]} once")
        needed, optional = _READING_FIELDS[kind]
        unknown = sorted(set(sent) - needed - optional - {"entry_id", "kind"})
        if unknown:
            raise ValueError(f"BrewScribe doesn't take {', '.join(unknown)} with {NAMES[kind]}")
        missing = sorted((needed | {"entry_id"}) - set(sent))
        if missing:
            raise ValueError(f"The {NAMES[kind]} reading is missing {', '.join(missing)}")
        reading = {**sent, "entry_id": _uuid(sent["entry_id"], "entry_id")}
        if reading["entry_id"] in seen_ids:
            raise ValueError("Give each reading its own entry_id")
        seen_ids.add(reading["entry_id"])
        _check_reading_values(reading)
        readings.append(reading)
    additions = []
    expected_type = _INLINE_ADDITION_TYPE.get(stage)
    for sent in raw_additions or ():
        if not isinstance(sent, dict):
            raise ValueError("Send each addition as a JSON object")
        allowed = {"entry_id", "name", "amount", "unit", "addition_type"}
        if expected_type == "yeast":
            allowed |= {"temperature", "temperature_unit"}
        bad = sorted(set(sent) - allowed)
        if bad:
            raise ValueError(f"BrewScribe doesn't take {', '.join(bad)} with that addition")
        need = sorted(({"entry_id", "name", "amount", "unit"} - set(sent)))
        if need:
            raise ValueError(f"The addition is missing {', '.join(need)}")
        atype = sent.get("addition_type", expected_type)
        if atype != expected_type:
            raise ValueError(f"Send {expected_type} additions for that reminder")
        eid = _uuid(sent["entry_id"], "entry_id")
        if eid in seen_ids:
            raise ValueError("Give each entry its own entry_id")
        seen_ids.add(eid)
        item = {
            "entry_id": eid,
            "kind": "addition",
            "name": _text(sent["name"], "name"),
            "amount": _finite(sent["amount"], "Addition amount"),
            "unit": _text(sent["unit"], "unit"),
            "addition_type": atype,
        }
        if item["amount"] <= 0:
            raise ValueError("Addition amount must be positive")
        if "temperature" in sent or "temperature_unit" in sent:
            _temperature({k: sent[k] for k in ("temperature", "temperature_unit") if k in sent})
            if "temperature" in sent:
                item["temperature"] = sent["temperature"]
            if "temperature_unit" in sent:
                item["temperature_unit"] = sent["temperature_unit"]
        additions.append(item)
    return {"day_id": day_id, "title": body["title"], "readings": readings, "additions": additions}


def _check_reading_values(reading):
    """A reading's numbers, units and scale, checked as BrewScribe checks the same reading from its page, in sentences
    for the brewer."""
    kind = reading["kind"]
    if kind == "ph":
        if not 0 <= _finite(reading["value"], "pH") <= 14:
            raise ValueError("pH must be between 0 and 14")
    elif kind == "gravity":
        choice = next((item for item in GRAVITY_CHOICES if (item["instrument"], item["scale"]) ==
                       (reading["instrument"], reading["scale"])), None)
        if choice is None:
            raise ValueError("Choose SG, °Bx or °P.")
        if not choice["min"] <= _finite(reading["value"], choice["label"]) <= choice["max"]:
            raise ValueError(f"{choice['label']} must be between {choice['min']} and {choice['max']}")
    else:
        if reading["unit"] not in VOLUME_UNITS:
            raise ValueError("Send volumes in us_gal or l")
        if kind == "sparge_water":
            levels = [field for field in ("level_before", "level_after") if field in reading]
            if "value" in reading and levels:
                raise ValueError("Send the HLT's level after the sparge or the sparge volume, not both.")
            if "value" not in reading and "level_after" not in reading:
                raise ValueError("Give the HLT's level after the sparge too." if levels
                                 else "Send the HLT's level after the sparge, or the sparge volume.")
            for field in levels:
                if _finite(reading[field], "The HLT's level") < 0:
                    raise ValueError("The HLT's level can't be negative")
            if len(levels) == 2 and reading["level_after"] >= reading["level_before"]:
                raise ValueError("The HLT's level after the sparge should be lower than before it.")
        if "value" in reading:
            label, negative = _AMOUNTS[kind]
            if _finite(reading["value"], label) < 0:
                raise ValueError(negative)
    if kind in ("ph", "gravity"):
        _temperature({key: reading[key] for key in ("temperature", "temperature_unit") if key in reading})


# What a volume, a level and a sparge water are called when one isn't a number, and when one is negative.
_AMOUNTS = {
    "volume": ("Volume", "A volume can't be negative"),
    "level": ("The HLT's level", "The HLT's level can't be negative"),
    "sparge_water": ("Sparge water", "Sparge water can't be negative"),
}


def _not_open(open_day_id) -> APIError:
    """Why a reading from Brew Day wasn't saved when its brew log isn't the open one."""
    if open_day_id is None:
        return APIError(409, NO_OPEN_LOG, "no_open_log")
    return APIError(409, LOG_CHANGED, "log_changed")


# What Brew Day sent of each kind of reading, as a saved entry has it: present or absent alike, and equal. The temperature
# unit, a sparge water's level before and its typed volume are compared only when sent, as BrewScribe may add them.
_SENT = {"ph": ("value", "temperature"), "gravity": ("value", "instrument", "scale", "temperature"),
         "volume": ("value", "unit"), "sparge_water": ("unit", "level_after")}


def _same_reading(entry, reading, day_id, stage) -> bool:
    """Whether a saved entry is this reading or inline addition from Brew Day, sent again."""
    if reading["kind"] == "addition":
        if (entry.day_id != day_id or entry.kind != "addition" or entry.source_id != BREW_DAY_SOURCE
                or entry.data.get("measurement_stage") != stage):
            return False
        data = entry.data
        return all(_same_json(data.get(k), reading.get(k))
                   for k in ("name", "amount", "unit", "addition_type", "temperature", "temperature_unit"))
    kind = "volume" if reading["kind"] == SPARGE_WATER else reading["kind"]
    if (entry.day_id != day_id or entry.kind != kind or entry.source_id != BREW_DAY_SOURCE
            or entry.data.get("measurement_stage") != stage):
        return False
    data, compared = entry.data, _SENT[reading["kind"]]
    if any((key in data) != (key in reading) or key in reading and not _same_json(data[key], reading[key])
           for key in compared):
        return False
    return all(_same_json(data.get(key), reading[key]) for key in ("temperature_unit", "level_before", "value")
               if key in reading and key not in compared)


def _same_level(level, reading) -> bool:
    """Whether the level BrewScribe kept is this level from Brew Day, sent again."""
    return (level.get("source_id") == BREW_DAY_SOURCE and _same_json(level["value"], reading["value"])
            and level["unit"] == reading["unit"])


def _addition_slot(kind):
    return "recipe_hop_key" if kind == "hops" else "recipe_addition_key"


def _addition_batch(body, single):
    context = {"day_id", "recipe_link_id"}
    fields = {"entry_id", "addition_key", "occurrence_id", "actual"}
    keys = context | (fields if single else {"additions"})
    _object(body, keys, keys)
    rows = [{key: body[key] for key in fields}] if single else body["additions"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 50:
        raise ValueError("Send between one and 50 additions.")
    result = []
    for row in rows:
        _object(row, fields, fields)
        actual = row["actual"]
        required = {"type", "name", "amount", "unit"}
        _object(actual, required | {"alpha_acid_percent"}, required)
        kind = actual["type"]
        if kind not in ("hops", "fining", "other"):
            raise ValueError("Choose hops, fining or another boil addition.")
        name = _text(actual["name"], "Addition name").strip()
        amount = _finite(actual["amount"], "Addition amount")
        if amount <= 0:
            raise ValueError("Addition amount must be positive.")
        unit = UNITS.get(_text(actual["unit"], "Addition unit").strip().casefold())
        if unit is None or kind == "hops" and unit not in HOP_UNITS:
            raise ValueError("Choose a supported unit for this addition.")
        alpha = {}
        if "alpha_acid_percent" in actual:
            percent = _finite(actual["alpha_acid_percent"], "Alpha acid percentage")
            if kind != "hops" or not 0 <= percent <= 100:
                raise ValueError("Alpha acid must be between 0 and 100 percent and is only for hops.")
            alpha["alpha_acid_percent"] = percent
        result.append({
            "entry_id": _uuid(row["entry_id"], "entry_id"),
            "addition_key": _text(row["addition_key"], "Addition slot", 256),
            "occurrence_id": _text(row["occurrence_id"], "Addition occurrence", 64),
            "actual": {"type": kind, "name": name, "amount": amount, "unit": unit, **alpha},
        })
    if any(len({row[key] for row in result}) != len(result) for key in ("entry_id", "addition_key", "occurrence_id")):
        raise ValueError("Send each addition and entry ID only once.")
    return _uuid(body["day_id"], "day_id"), _uuid(body["recipe_link_id"], "recipe_link_id"), result


def _same_addition(entry, row, day_id, link_id):
    actual, data = row["actual"], entry.data
    return (entry.day_id == day_id and entry.kind == "addition" and entry.source_id == BREW_DAY_SOURCE
            and data.get("recipe_link_id") == link_id and data.get("recipe_addition_occurrence") == row["occurrence_id"]
            and data.get(_addition_slot(actual["type"])) == row["addition_key"]
            and data.get("addition_type") == actual["type"]
            and all(_same_json(data.get(key), actual.get(key)) for key in ("name", "amount", "unit", "alpha_acid_percent")))


def _addition_receipt(entries, single):
    first = entries[0]
    stage, vessel = first.data["measurement_stage"], first.data["vessel"]
    step = (first.data.get("recipe_hop_key") or first.data["recipe_addition_key"]).rsplit(":", 1)[0]
    if any(entry.data["measurement_stage"] != stage or entry.data["vessel_id"] != first.data["vessel_id"]
           or (entry.data.get("recipe_hop_key") or entry.data["recipe_addition_key"]).rsplit(":", 1)[0] != step
           for entry in entries):
        raise ValueError("Send additions from one step and vessel at a time.")
    saved = [{**saved_addition(entry),
              "addition_key": entry.data[_addition_slot(entry.data["addition_type"])],
              "occurrence_id": entry.data["recipe_addition_occurrence"]} for entry in entries]
    result = {"day_id": first.day_id, "stage": stage, "vessel": vessel,
              "text": f"{joined(item['text'] for item in saved)} recorded in BrewScribe ({STAGE_NAMES[stage]}, {vessel})"}
    if single:
        fields = ("entry_id", "addition_key", "occurrence_id")
        return {**result, **{key: saved[0][key] for key in fields},
                "saved": {key: value for key, value in saved[0].items() if key not in (*fields, "text")}}
    return {**result, "saved": saved}


class BrewDayService:
    def __init__(self, store: BrewDayStore, summaries=None, vessels=None, recipe=None, settings=None, reminder=None):
        self.store = store
        self.vessels = vessels
        self.recipe = recipe
        self.settings = settings
        self.reminder = reminder
        self.recipe_error = None
        self._recipe_lock = threading.Lock()
        self.summaries = summaries if summaries is not None else SummaryManager(
            store, store.path.with_suffix(".archives")
        )

    def observe_recipe(self, raw=None, *, native_observation=None):
        with self._recipe_lock:
            return self._observe_recipe(raw, native_observation)

    def _recipe_plan(self, day_id):
        """An open brew's plan from its recipe file: its planned OG, top-up water, volumes and yeasts, which the page
        keeps with the brew so they show offline too, and Brew Day's OG and volume boxes take their targets from. A
        recipe file that can't be read only costs the plan, never the brew's entries."""
        try:
            return self.summaries.recipe_plan(day_id)
        except Exception:  # Every failure here means the same to the page: no plan.
            logger.exception("Could not read the recipe file's plan for an open brew")
            return None

    def _current_recipe(self, raw_recipe):
        """CraftBeerPi's brew steps as a brew starts, as recipe_state gives them, for the copy of its recipe file the
        brew keeps; None when there are none to read or they can't be read. The copy then waits until the brew's log
        first sees the steps."""
        try:
            if raw_recipe is _RECIPE_NOT_SUPPLIED:
                if self.recipe is None:
                    return None
                raw_recipe = self.recipe()
            return None if raw_recipe is None else recipe_state(raw_recipe)
        except (OSError, ValueError, TypeError):
            logger.warning("Could not read CraftBeerPi's brew steps as a brew started; its recipe file is kept once "
                           "BrewScribe sees them")
            return None

    def _observe_recipe(self, raw, native_observation=None):
        if self.recipe is None:
            raise APIError(503, "No CraftBeerPi recipe connection. Start a log manually; recipe activity is not being recorded.")
        try:
            if native_observation is not None:
                _object(native_observation, {"event", "brewing_at"}, {"event", "brewing_at"})
                _text(native_observation["event"], "Native event", 64)
                _finite(native_observation["brewing_at"], "Native brewing time")
            snapshot = recipe_state(self.recipe() if raw is None else raw)
            day_id = (self.store.observe_recipe(snapshot) if native_observation is None
                      else self.store.observe_recipe(snapshot, native_observation=native_observation))
        except (OSError, ValueError, TypeError, sqlite3.Error) as error:
            message = "Could not read or record CraftBeerPi recipe activity; changes during this gap may be unavailable."
            if self.recipe_error != message:
                logger.exception(message)
            self.recipe_error = message
            raise APIError(503, message) from error
        if self.recipe_error is not None:
            logger.info("CraftBeerPi recipe observation resumed")
        self.recipe_error = None
        if day_id is not None:
            self.summaries.observe_recipe(day_id, snapshot)
        return {"recipe": snapshot, "recording_day_id": day_id}

    def recipe_link_retry(self, day_id, body):
        """Check intent before the bridge needs to read any host-owned objects."""
        _object(body, {"entry_id", "recipe"}, {"entry_id", "recipe"})
        entry_id = _identifier(_text(body["entry_id"], "Recipe link entry ID"))
        recipe = None if body["recipe"] is None else _normalized_recipe(body["recipe"])
        result = self.store.recipe_link_retry(day_id, entry_id, recipe)
        return None if result is None else {
            "day": asdict(result["day"]), "recipe_link": result["recipe_link"],
        }

    def _confirm_recipe_link(self, day_id, body, raw_recipe):
        with self._recipe_lock:
            previous = self.recipe_link_retry(day_id, body)
            if previous is not None:
                return previous
            actual = None
            if body["recipe"] is not None:
                if raw_recipe is _RECIPE_NOT_SUPPLIED and self.recipe is None:
                    raise APIError(503, "CraftBeerPi recipe is unavailable; retry confirmation when connected.")
                try:
                    actual = _normalized_recipe(recipe_state(
                        self.recipe() if raw_recipe is _RECIPE_NOT_SUPPLIED else raw_recipe
                    ))
                except (OSError, ValueError, TypeError) as error:
                    raise APIError(503, "Could not read the current CraftBeerPi recipe; no recipe link was saved.") from error
                if not actual["name"].strip() and not actual["steps"]:
                    raise APIError(409, "CraftBeerPi has no current recipe to confirm.")
                # A setting changed since the page read the recipe (a strike temperature, say) is the same recipe:
                # the link keeps the recipe as CraftBeerPi has it now.
                if recipe_identity(actual) != recipe_identity(body["recipe"]):
                    raise APIError(409, "The CraftBeerPi recipe changed; review its current recipe before confirming.")
            result = self.store.confirm_recipe_link(day_id, body["entry_id"], actual)
            return {"day": asdict(result["day"]), "recipe_link": result["recipe_link"]}

    def _history(self) -> dict:
        """Past brews as JSON: each brew's name and start come with its figures."""
        result = self.summaries.history()
        brews = []
        for brew in result["brews"]:
            day = brew["day"]
            brews.append({
                "day_id": day.day_id, "name": day.name, "started_at": day.started_at,
                **{key: value for key, value in brew.items() if key != "day"},
            })
        return {**result, "brews": brews}

    def _check_recipe_prompts(self, day_id, data):
        """Each entry's recipe reminder, if it names one, must be one of this brew log's."""
        prompt_ids = {prompt["prompt_id"] for prompt in self.store.recipe_prompts(day_id)}
        if any(item.get("recipe_prompt_id") is not None and item["recipe_prompt_id"] not in prompt_ids for item in data):
            raise ValueError("The recipe checkpoint does not belong to this brew log")

    def _temperature_unit(self):
        """CraftBeerPi's Celsius or Fahrenheit setting, which BrewScribe's page uses for sample temperatures, or None
        when it can't be read."""
        if self.settings is None:
            return None
        try:
            supplied = self.settings()
        except (OSError, ValueError, TypeError):
            logger.exception("Could not read CraftBeerPi's temperature setting for Brew Day")
            return None
        unit = supplied.get("temperature_unit") if isinstance(supplied, dict) else None
        return unit if unit in ("c", "f") else None

    def _clock_format(self):
        """CraftBeerPi's clock setting, which the report's times of day follow: "12-hour" or "24-hour", and 24-hour
        when it can't be read."""
        if self.settings is None:
            return read_clock_format(None)
        try:
            supplied = self.settings()
        except (OSError, ValueError, TypeError):
            logger.exception("Could not read CraftBeerPi's clock setting for a report")
            return read_clock_format(None)
        return read_clock_format(supplied.get("clock_format") if isinstance(supplied, dict) else None)

    def _reading_contexts(self, snapshot, raw_recipe) -> dict:
        """What BrewScribe's page would save a reading in each reminder's stage with, by stage, from CraftBeerPi's
        kettles and current recipe and the open log's recipe link and reminders."""
        host = None
        if self.vessels is not None and (raw_recipe is not _RECIPE_NOT_SUPPLIED or self.recipe is not None):
            try:
                host = (vessel_list(self.vessels()),
                        recipe_state(self.recipe() if raw_recipe is _RECIPE_NOT_SUPPLIED else raw_recipe))
            except (OSError, ValueError, TypeError):
                logger.exception("Could not read CraftBeerPi's kettles or recipe for a reading from Brew Day")
        link = snapshot["recipe_link"]
        contexts = {}
        for stage in dict.fromkeys(reminder["stage"] for reminder in READING_REMINDERS.values()):
            contexts[stage] = (
                reading_context(stage, *host, link, snapshot["recipe_prompts"], snapshot["entries"]) if host
                else {"recipe_link_id": None, "recipe_prompt_id": None, "vessel": None,
                      "vessel_problem": HOST_UNREADABLE, "recipe": log_recipe(link, None, snapshot["entries"])}
            )
        return contexts

    def _other_brews(self, day_id):
        """Every other brew log's entries, the newest brew first by its recorded start, read one brew at a time."""
        days = sorted((day for day in self.store.list_days(1000) if day.day_id != day_id),
                      key=lambda day: day.started_at, reverse=True)
        for day in days:
            yield self.store.entries(day.day_id)

    def _addition_context(self, snapshot, raw_recipe):
        link = snapshot["recipe_link"]
        current = self._current_recipe(raw_recipe)
        if current is None or self.vessels is None:
            raise APIError(503, "BrewScribe can't read the current CraftBeerPi recipe and kettles.")
        if not link or not link["recipe"] or recipe_identity(link["recipe"]) != recipe_identity(current):
            return None, [], "BrewScribe can't match this recipe to the open log. Check the recipe link on BrewScribe's page."
        try:
            vessels = vessel_list(self.vessels())
        except (OSError, ValueError, TypeError) as error:
            logger.exception("Could not read CraftBeerPi's kettles for Brew Day additions")
            raise APIError(503, "BrewScribe can't read CraftBeerPi's kettles.") from error
        day = snapshot["day"]
        return link, addition_offers(day, link, current, self.summaries.addition_recipe(day.day_id, current),
                                     vessels, snapshot["entries"]), None

    def _brew_day_additions(self, raw_recipe):
        day = self.store.open_day()
        if day is None:
            return 200, {"log": None, "why_not": NO_OPEN_LOG, "recipe_link_id": None, "additions": []}
        link, offers, problem = self._addition_context(self.store.snapshot(day.day_id), raw_recipe)
        return 200, {"log": {"day_id": day.day_id, "name": day.name}, "why_not": problem,
                     "recipe_link_id": link["entry_id"] if link else None, "additions": offers}

    def _save_brew_day_additions(self, body, raw_recipe):
        single = isinstance(body, dict) and "additions" not in body
        day_id, link_id, rows = _addition_batch(body, single)
        previous = [self.store.entry(row["entry_id"]) for row in rows]
        if any(entry and not _same_addition(entry, row, day_id, link_id) for row, entry in zip(rows, previous)):
            raise APIError(409, "That entry ID already belongs to a different record. Nothing was saved.", "entry_id_reused")
        if all(previous):
            return 200, _addition_receipt(previous, single)
        day = self.store.open_day()
        if day is None or day.day_id != day_id:
            raise _not_open(day.day_id if day else None)
        snapshot = self.store.snapshot(day_id)
        matching = {entry.entry_id: entry for entry in snapshot["entries"]}
        previous = [entry or matching.get(row["entry_id"]) for row, entry in zip(rows, previous)]
        if any(entry and not _same_addition(entry, row, day_id, link_id) for row, entry in zip(rows, previous)):
            raise APIError(409, "That entry ID already belongs to a different record. Nothing was saved.", "entry_id_reused")
        if all(previous):
            return 200, _addition_receipt(previous, single)
        link, offers, problem = self._addition_context(snapshot, raw_recipe)
        if not link or link["entry_id"] != link_id:
            raise APIError(409, problem or "The recipe link changed. Open RECORD again.", "recipe_changed")
        by_occurrence = {(offer["addition_key"], offer["occurrence_id"]): offer for offer in offers}
        chosen = [by_occurrence.get((row["addition_key"], row["occurrence_id"])) for row in rows]
        if any(offer is None for offer in chosen):
            raise APIError(409, "These recipe additions changed. Open RECORD again.", "occurrence_changed")
        if len({(offer["step_id"], offer["stage"]) for offer in chosen}) != 1:
            raise ValueError("Send additions from one step and stage at a time.")
        items = []
        if any(previous):
            raise APIError(409, "Part of this batch was already saved. Reopen RECORD for the remaining additions.",
                           "addition_recorded")
        for row, offer in zip(rows, chosen):
            if offer["saved"]:
                raise APIError(409, "That addition is already recorded in BrewScribe.", "addition_recorded",
                               saved=offer["saved"])
            if offer["problem"]:
                raise APIError(409, offer["problem"], "vessel_unknown" if not offer["vessel"] else "occurrence_changed")
            actual, vessel = row["actual"], offer["vessel"]
            if actual["type"] != offer["planned"]["type"]:
                raise ValueError("The addition type must match the recipe slot.")
            if WHIRLFLOC.search(offer["planned"]["name"]) and actual["unit"] != "tablet":
                raise ValueError("Record Whirlfloc in tablets, not by weight.")
            data = {
                "vessel": vessel["name"], "vessel_id": vessel["id"], "measurement_stage": offer["stage"],
                "recipe_link_id": link_id, _addition_slot(actual["type"]): row["addition_key"],
                "recipe_addition_occurrence": row["occurrence_id"],
                "addition_type": actual["type"], **{key: value for key, value in actual.items() if key != "type"},
            }
            if offer["planned"]["name"]:
                data["recipe_addition_name"] = offer["planned"]["name"][:256]
            validate_manual_data("addition", data)
            items.append((row["entry_id"], "addition", data))
        try:
            entries, new = self.store.append_readings_on_receipt(
                day_id, BREW_DAY_SOURCE, items, lambda entry, index: _same_addition(entry, rows[index], day_id, link_id),
                expected_sequence=snapshot["last_sequence"],
            )
        except NotOpenError as error:
            raise _not_open(error.open_day_id) from error
        except ConflictError as error:
            retry = [self.store.entry(row["entry_id"]) for row in rows]
            if any(entry and not _same_addition(entry, row, day_id, link_id) for row, entry in zip(rows, retry)):
                raise APIError(409, "That entry ID already belongs to a different record. Nothing was saved.",
                               "entry_id_reused") from error
            if all(retry):
                return 200, _addition_receipt(retry, single)
            fresh_snapshot = self.store.snapshot(day_id)
            _, fresh_offers, _ = self._addition_context(fresh_snapshot, raw_recipe)
            occurrences = {row["occurrence_id"] for row in rows}
            saved = next((offer["saved"] for offer in fresh_offers
                          if offer["occurrence_id"] in occurrences and offer["saved"]), None)
            if saved:
                raise APIError(409, "That addition is already recorded in BrewScribe.", "addition_recorded",
                               saved=saved) from error
            raise APIError(409, "The brew log changed while saving. Open RECORD again.", "occurrence_changed") from error
        return (201 if new else 200), _addition_receipt(entries, single)

    def _brew_day_plan(self, day_id):
        try:
            return self.summaries.brew_day_plan(day_id)
        except Exception:
            logger.exception("Could not read the recipe file's Brew Day plan for an open brew")
            return self._recipe_plan(day_id)

    def _brew_day_facts(self, day_id, entries) -> dict:
        """What every reminder's readings share in the answer to Brew Day: the temperature unit; the volume unit, as the
        report takes it, from the open log's volume readings, else the newest brew's with any, else CraftBeerPi's
        temperature unit; the open brew's plan from its recipe file; the gravity choice to start in, from the newest
        gravity reading in this log or the newest brew with one; the brewer's refractometer setup; and the level kept
        before the sparge."""
        temperature_unit = self._temperature_unit()
        volume_unit = most_used_volume_unit(entries) or next(
            (unit for unit in map(most_used_volume_unit, self._other_brews(day_id)) if unit),
            {"f": "us_gal", "c": "l"}.get(temperature_unit))
        newest = newest_reading(entries, "gravity") or next(
            (entry for entry in (newest_reading(others, "gravity") for others in self._other_brews(day_id)) if entry),
            None)
        return {
            "temperature_unit": temperature_unit, "volume_unit": volume_unit,
            "plan": self._brew_day_plan(day_id) if day_id else None, "chosen": gravity_choice(newest),
            "refractometer": refractometer_setup(self.store.newest_refractometer_reading()),
            "kept": self.store.kept_level(day_id) if day_id else None,
        }

    def _brew_day_readings(self, raw_recipe):
        """What Brew Day can save from its reminders now, what BrewScribe would save each reading as, and the newest
        volume read in each vessel, which Brew Day shows in place of CraftBeerPi's worked-out level."""
        day = self.store.open_day()
        snapshot = self.store.snapshot(day.day_id) if day is not None else None
        entries = snapshot["entries"] if snapshot is not None else []
        facts = self._brew_day_facts(day.day_id if day is not None else None, entries)
        units = {"temperature_unit": facts["temperature_unit"], "volume_unit": facts["volume_unit"],
                 "volume_label": VOLUME_UNITS[facts["volume_unit"]]["label"] if facts["volume_unit"] else None}
        if day is None:
            return 200, {"log": None, "why_not": NO_OPEN_LOG, **units,
                         "reminders": [reminder_answer(title, facts) for title in READING_REMINDERS],
                         "vessel_volumes": []}
        contexts = self._reading_contexts(snapshot, raw_recipe)
        return 200, {
            "log": {"day_id": snapshot["day"].day_id, "name": snapshot["day"].name}, "why_not": None, **units,
            "reminders": [reminder_answer(title, facts, contexts[reminder["stage"]], entries)
                          for title, reminder in READING_REMINDERS.items()],
            "vessel_volumes": vessel_volumes(entries, facts["kept"], facts["volume_unit"]),
        }

    def _save_brew_day_reading(self, body, raw_recipe):
        """A reading from Brew Day's reminder pop-up, saved in the open log as BrewScribe's page would save it after
        RECORD on the same reminder, and through the same checks as the page's own entries. A body with readings holds
        several from one reminder; one without is a pH sent on its own."""
        if isinstance(body, dict) and "readings" in body:
            return self._save_brew_day_readings(body, raw_recipe)
        reading = _brew_day_reading(body)
        previous = self.store.entry(reading["entry_id"])
        if previous is not None:
            return self._brew_day_reading_again(previous, reading)
        day = self.store.open_day()
        if day is None or day.day_id != reading["day_id"]:
            raise _not_open(None if day is None else day.day_id)
        stage = READING_REMINDERS[reading["title"]]["stage"]
        context = self._reading_contexts(self.store.snapshot(day.day_id), raw_recipe)[stage]
        if context["vessel"] is None:
            raise APIError(409, f"{context['vessel_problem']} {VESSEL_UNKNOWN}", "vessel_unknown")
        data = reading_data(stage, entry_fields(reading), context)
        validate_manual_data(reading["kind"], data)
        self._check_recipe_prompts(day.day_id, [data])
        try:
            entry, new = self.store.append_on_receipt(
                day.day_id, reading["entry_id"], reading["kind"], BREW_DAY_SOURCE, data,
            )
        except NotOpenError as error:
            raise _not_open(error.open_day_id) from error
        return (201, reading_receipt(entry)) if new else self._brew_day_reading_again(entry, reading)

    @staticmethod
    def _brew_day_reading_again(entry, reading):
        """A reading sent again with an entry ID already saved: the same answer if it's the same reading, else 409."""
        if not _same_reading(entry, reading, reading["day_id"], READING_REMINDERS[reading["title"]]["stage"]):
            raise APIError(409, ENTRY_ID_REUSED, "entry_id_reused")
        return 200, reading_receipt(entry)

    def _save_brew_day_readings(self, body, raw_recipe):
        """Readings (and optional inline additions) from one reminder in Brew Day's pop-up, saved in the open log
        together, all or none. Each entry ID is saved once: entries already saved are answered as saved."""
        request = _brew_day_readings(body)
        day_id = request["day_id"]
        all_rows = request["readings"] + request["additions"]
        stage = READING_REMINDERS[request["title"]]["stage"]
        kinds = [row["kind"] for row in all_rows]
        if kinds == ["level"]:
            return self._keep_brew_day_level(day_id, all_rows[0], raw_recipe)
        previous = [self.store.entry(row["entry_id"]) for row in all_rows]
        if any(entry is not None and not _same_reading(entry, row, day_id, stage)
               for entry, row in zip(previous, all_rows)):
            raise APIError(409, ENTRY_ID_REUSED, "entry_id_reused")
        if all(entry is not None for entry in previous):
            gcheck = None
            if stage == "pre_boil":
                all_entries = self.store.entries(day_id)
                facts = self._brew_day_facts(day_id, all_entries)
                gcheck = preboil_gravity_check(all_entries, facts.get("plan"), facts.get("volume_unit"))
            return 200, readings_receipt(previous, kinds, gravity_check=gcheck)
        day = self.store.open_day()
        if day is None or day.day_id != day_id:
            raise _not_open(None if day is None else day.day_id)
        context = self._reading_contexts(self.store.snapshot(day_id), raw_recipe)[stage]
        if context["vessel"] is None:
            raise APIError(409, f"{context['vessel_problem']} {VESSEL_UNKNOWN}", "vessel_unknown")
        kept = self.store.kept_level(day_id)
        refractometer = refractometer_setup(self.store.newest_refractometer_reading())
        temperature_unit = self._temperature_unit()
        items = []
        for row, entry in zip(all_rows, previous):
            kind = "volume" if row["kind"] == SPARGE_WATER else row["kind"]
            if entry is not None:
                items.append((row["entry_id"], kind, entry.data))
                continue
            if row["kind"] == "addition":
                fields = {k: row[k] for k in ("name", "amount", "unit", "addition_type")}
                if "temperature" in row:
                    fields["temperature"] = row["temperature"]
                    fields["temperature_unit"] = row.get("temperature_unit") or temperature_unit
                data = reading_data(stage, fields, context)
                validate_manual_data("addition", data)
                items.append((row["entry_id"], "addition", data))
                continue
            if row["kind"] == SPARGE_WATER and "level_after" in row and "level_before" not in row:
                # The level after alone takes the level BrewScribe is keeping, when it's in the same unit.
                if kept is None or kept["unit"] != row["unit"]:
                    raise ValueError("Give the HLT's level before the sparge too.")
                if row["level_after"] >= kept["value"]:
                    raise ValueError("The HLT's level after the sparge should be lower than before it.")
            data = reading_data(stage, entry_fields(row, refractometer, temperature_unit, kept), context)
            validate_manual_data(kind, data)
            items.append((row["entry_id"], kind, data))
        self._check_recipe_prompts(day_id, [data for _, _, data in items])
        try:
            entries, new = self.store.append_readings_on_receipt(
                day_id, BREW_DAY_SOURCE, items,
                lambda entry, index: _same_reading(entry, all_rows[index], day_id, stage),
            )
        except NotOpenError as error:
            raise _not_open(error.open_day_id) from error
        except ConflictError as error:
            raise APIError(409, ENTRY_ID_REUSED, "entry_id_reused") from error
        gcheck = None
        if stage == "pre_boil":
            all_entries = self.store.entries(day_id)
            facts = self._brew_day_facts(day_id, all_entries)
            gcheck = preboil_gravity_check(all_entries, facts.get("plan"), facts.get("volume_unit"))
        return (201 if new else 200), readings_receipt(entries, kinds, gravity_check=gcheck)

    def _keep_brew_day_level(self, day_id, reading, raw_recipe):
        """The HLT's level before the sparge from Brew Day, kept for the open log until the level after, in the HLT the
        page would choose. It's never an entry. The same level sent again gets the same answer, even once it's gone."""
        given = self.store.kept_level(day_id, ended=True)
        if given is not None and given["entry_id"] == reading["entry_id"]:
            if not _same_level(given, reading):
                raise APIError(409, ENTRY_ID_REUSED, "entry_id_reused")
            return 200, level_receipt(day_id, given)
        day = self.store.open_day()
        if day is None or day.day_id != day_id:
            raise _not_open(None if day is None else day.day_id)
        context = self._reading_contexts(self.store.snapshot(day_id), raw_recipe)[SPARGE_WATER]
        if context["vessel"] is None:
            raise APIError(409, f"{context['vessel_problem']} {VESSEL_UNKNOWN}", "vessel_unknown")
        level = {"entry_id": reading["entry_id"], "value": reading["value"], "unit": reading["unit"],
                 "vessel": context["vessel"]["name"], "vessel_id": context["vessel"]["id"],
                 "source_id": BREW_DAY_SOURCE}
        try:
            kept, new = self.store.keep_level(day_id, level)
        except NotOpenError as error:
            raise _not_open(error.open_day_id) from error
        except ConflictError as error:
            raise APIError(409, ENTRY_ID_REUSED, "entry_id_reused") from error
        if not new and not _same_level(kept, reading):
            raise APIError(409, ENTRY_ID_REUSED, "entry_id_reused")
        return (201 if new else 200), level_receipt(day_id, kept)

    def _keep_page_level(self, day_id, body):
        """The HLT's level before the sparge from BrewScribe's page, kept for the open log as one from Brew Day is, in
        the vessel the page chose."""
        _object(body, {"entry_id", "value", "unit", "vessel", "vessel_id", "source_id"},
                {"entry_id", "value", "unit", "vessel", "vessel_id", "source_id"})
        level = {"entry_id": _uuid(body["entry_id"], "entry_id"), "value": body["value"], "unit": body["unit"],
                 "vessel": _text(body["vessel"], "Vessel"), "vessel_id": _text(body["vessel_id"], "Vessel ID"),
                 "source_id": _text(body["source_id"], "Source ID")}
        if _finite(level["value"], "The HLT's level") < 0:
            raise ValueError("The HLT's level can't be negative")
        if level["unit"] not in VOLUME_UNITS:
            raise ValueError("Volume unit must be us_gal or l")
        try:
            kept, new = self.store.keep_level(day_id, level)
        except NotOpenError as error:
            raise APIError(409, "Only the open brew log keeps the HLT's level before the sparge.") from error
        if not new and any(not _same_json(kept.get(key), level[key]) for key in ("value", "unit", "vessel_id", "source_id")):
            raise APIError(409, "An entry ID was reused with different content")
        return 200, {"kept_level": kept}

    def handle(
        self, method: str, target: str, body=None, *,
        recipe_snapshot=_RECIPE_NOT_SUPPLIED,
    ) -> tuple[int, Union[dict, Download, Asset]]:
        try:
            return self._dispatch(method, target, body, recipe_snapshot)
        except APIError:
            raise
        except ConflictError as error:
            raise APIError(409, str(error)) from error
        except NotFoundError as error:
            raise APIError(404, str(error)) from error
        except (SummaryError, OSError) as error:
            logger.exception("BrewScribe could not access its summary storage")
            raise APIError(
                503, "Summary storage is unavailable. Brew-day changes may already be saved; retry with the same brew-day ID."
            ) from error
        except (ValueError, TypeError) as error:
            raise APIError(400, str(error)) from error

    def _dispatch(self, method: str, target: str, body, recipe_snapshot) -> tuple[int, Union[dict, Download, Asset]]:
        url = urlsplit(target)
        if method == "GET":
            asset = read_asset(url.path)
            if asset is not None:
                return 200, asset
        parts = url.path.strip("/").split("/")
        query = parse_qs(url.query, keep_blank_values=True)
        if parts == ["api", "health"] and method == "GET":
            return 200, {"status": "ok", "development_harness": True}
        if parts == ["api", "temperature-status"]:
            if method != "GET":
                raise APIError(405, "Method not allowed")
            if set(query) - {"day_id"} or "day_id" in query and len(query["day_id"]) != 1:
                raise ValueError("Temperature status accepts one optional day_id")
            day_id = _identifier(query["day_id"][0]) if "day_id" in query else None
            return 200, self.summaries.temperature_status(day_id)
        if parts == ["api", "settings"]:
            if method != "GET":
                raise APIError(405, "Method not allowed")
            if query:
                raise ValueError("The CraftBeerPi settings route does not accept query parameters")
            if self.settings is None:
                raise APIError(503, "CraftBeerPi temperature settings are unavailable; connect to CraftBeerPi.")
            try:
                supplied = self.settings()
                if not isinstance(supplied, dict) or supplied.get("temperature_unit") not in {"c", "f"}:
                    raise ValueError("CraftBeerPi must supply its Celsius or Fahrenheit setting")
                return 200, {"temperature_unit": supplied["temperature_unit"],
                             "clock_format": read_clock_format(supplied.get("clock_format"))}
            except (OSError, ValueError, TypeError) as error:
                logger.exception("Could not read CraftBeerPi's temperature setting")
                raise APIError(503, "Could not read CraftBeerPi's temperature setting; no unit was guessed.") from error
        if parts == ["api", "reminder"]:
            if method != "GET":
                raise APIError(405, "Method not allowed")
            if query:
                raise ValueError("The native reminder status route does not accept query parameters")
            if self.reminder is None:
                raise APIError(503, "Native mash pH reminders require BrewScribe running inside a supported CraftBeerPi host.")
            try:
                return 200, reminder_status(self.reminder())
            except APIError:
                raise
            except (OSError, ValueError, TypeError) as error:
                logger.exception("Could not read CraftBeerPi's native mash pH reminder status")
                raise APIError(503, "Could not verify the native mash pH reminder. Check CraftBeerPi; do not assume an alarm is set.") from error
        if parts == ["api", "vessels"]:
            if method != "GET":
                raise APIError(405, "Method not allowed")
            if self.vessels is None:
                raise APIError(503, "No CraftBeerPi connection. Use the plugin in CraftBeerPi, or start the local demo with --craftbeerpi-url.")
            try:
                return 200, {"vessels": vessel_list(self.vessels())}
            except (OSError, ValueError, TypeError) as error:
                logger.exception("Could not read CraftBeerPi's configured vessels")
                raise APIError(503, "Could not read CraftBeerPi's configured vessels; check the CraftBeerPi connection.") from error
        if parts == ["api", "recipe"]:
            if method != "GET":
                raise APIError(405, "Method not allowed")
            return 200, self.observe_recipe()
        if parts == ["api", "history"]:
            if method != "GET":
                raise APIError(405, "Method not allowed")
            if query:
                raise ValueError("Past brews does not accept query parameters")
            return 200, self._history()
        if parts == ["api", "clock"] and method == "GET":
            return 200, {
                **self.store.observe_clock(),
                "observations": self.store.clock_observations(),
            }
        if parts == ["api", "brew-day", "readings"]:
            if query:
                raise ValueError("Brew Day's readings route does not accept query parameters")
            if method == "GET":
                return self._brew_day_readings(recipe_snapshot)
            if method == "POST":
                return self._save_brew_day_reading(body, recipe_snapshot)
            raise APIError(405, "Method not allowed")
        if parts == ["api", "brew-day", "additions"]:
            if query:
                raise ValueError("Brew Day's additions route does not accept query parameters")
            if method == "GET":
                return self._brew_day_additions(recipe_snapshot)
            if method == "POST":
                return self._save_brew_day_additions(body, recipe_snapshot)
            raise APIError(405, "Method not allowed")
        if parts == ["api", "days"]:
            if method == "GET":
                return 200, {"days": [asdict(day) for day in self.store.list_days()]}
            if method == "POST":
                _object(
                    body,
                    {"day_id", "started_at", "name", "origin", "recipe", "targets", "equipment"},
                    {"day_id", "started_at"},
                )
                _text(body["day_id"], "Brew-day ID")
                _text(body["started_at"], "Start timestamp")
                if body.get("origin", "manual") != "manual":
                    raise ValueError("Only the server adapter can start a recipe- or HLT-triggered day")
                day = self.summaries.start_day(**body, current_recipe=self._current_recipe(recipe_snapshot))
                return 200, {"day": asdict(day)}
            raise APIError(405, "Method not allowed")
        if (
            len(parts) == 5 and parts[:2] == ["api", "days"]
            and parts[3] == "summary" and parts[4] in {"download", "view", "temperatures.csv"}
        ):
            if method != "GET":
                raise APIError(405, "Method not allowed")
            if set(query) - {"time_zone"} or len(query.get("time_zone", ["UTC"])) != 1:
                raise ValueError("Only one display time_zone is supported")
            zone = query.get("time_zone", ["UTC"])[0]
            if not isinstance(zone, str) or not zone or len(zone) > 128:
                raise ValueError("Choose a valid display time zone")
            if parts[4] == "temperatures.csv":
                return 200, self.summaries.temperature_csv(parts[2], time_zone=zone)
            operation = self.summaries.view if parts[4] == "view" else self.summaries.download
            return 200, operation(parts[2], time_zone=zone, clock_format=self._clock_format())
        if len(parts) not in (3, 4) or parts[:2] != ["api", "days"]:
            raise APIError(404, "Unknown API route")
        day_id = parts[2]
        if len(parts) == 3:
            if method != "GET":
                raise APIError(405, "Method not allowed")
            if set(query) - {"after_sequence"} or len(query.get("after_sequence", ["0"])) != 1:
                raise ValueError("Only one after_sequence cursor is supported")
            cursor = int(query.get("after_sequence", ["0"])[0])
            snapshot = self.store.snapshot(day_id, cursor)
            return 200, {
                "day": asdict(snapshot["day"]),
                "entries": [asdict(entry) for entry in snapshot["entries"]],
                "last_sequence": snapshot["last_sequence"],
                "clock_revision": snapshot["clock_revision"],
                "recipe_prompts": snapshot["recipe_prompts"],
                "recipe_link": snapshot["recipe_link"],
                "recipe_plan": None if snapshot["day"].status == "finished" else self._recipe_plan(day_id),
                # The HLT's level before the sparge, kept for the level after: never an entry, so it's beside them.
                "kept_level": self.store.kept_level(day_id),
            }
        action = parts[3]
        if action == "recipe-link":
            if method != "POST":
                raise APIError(405, "Method not allowed")
            return 200, self._confirm_recipe_link(day_id, body, recipe_snapshot)
        if action == "prompts":
            if method == "GET":
                return 200, {"prompts": self.store.recipe_prompts(day_id)}
            if method == "POST":
                _object(body, {"prompt_id"}, {"prompt_id"})
                prompt = self.store.dismiss_recipe_prompt(day_id, body["prompt_id"])
                return 200, {"day": asdict(self.store.get_day(day_id)), "prompt": prompt}
            raise APIError(405, "Method not allowed")
        if action == "summary":
            if method != "GET":
                raise APIError(405, "Method not allowed")
            return 200, {"summary": self.summaries.prepare(day_id)}
        if action == "history":
            if method != "POST":
                raise APIError(405, "Method not allowed")
            # Leave a finished brew out of the BeerSmith figures, or count it again: a new entry, never an edit.
            _object(body, {"entry_id", "action", "reason"}, {"entry_id", "action"})
            entry_id = _text(body["entry_id"], "Entry ID")
            if body.get("reason") is not None and not isinstance(body["reason"], str):
                raise ValueError("The reason must be text")
            entry = self.store.append_history(day_id, entry_id, body["action"], body.get("reason"))
            return 200, {"entry": asdict(entry), "history": self._history()}
        if action == "kept-level":
            if method != "POST":
                raise APIError(405, "Method not allowed")
            return self._keep_page_level(day_id, body)
        if action not in {"entries", "finish", "resume"}:
            raise APIError(404, "Unknown API route")
        if method != "POST":
            raise APIError(405, "Method not allowed")
        if action == "entries":
            _object(body, {"entries"}, {"entries"})
            if not isinstance(body["entries"], list) or not 1 <= len(body["entries"]) <= 200:
                raise ValueError("A sync request must contain from 1 to 200 entries")
            entries = [validate_manual_entry(entry) for entry in body["entries"]]
            self._check_recipe_prompts(day_id, [entry.data for entry in entries])
            return 200, {
                "entries": [
                    asdict(entry) for entry in self.store.append(day_id, entries)
                ]
            }
        if action == "finish":
            _object(body, {"reason"})
            reason = body.get("reason", "manual")
            if reason not in ("manual", "recipe_complete", "inactivity_confirmed"):
                raise ValueError("The browser cannot report a clean Pi shutdown")
            day = self.summaries.finish_day(day_id, reason)
            return 200, {
                "day": asdict(day), "summary": self.summaries.prepare(day_id),
            }
        _object(body, set())
        return 200, {"day": asdict(self.store.resume_day(day_id))}
