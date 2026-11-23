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

from .clocks import validate_clock_context
from .assets import Asset, read_asset
from .host import vessel_list, reminder_status
from .recipes import recipe_definition, recipe_state
from .reminder_readings import (
    READINGS, READING_REMINDERS, log_recipe, reading_context, reading_data, reading_receipt, reminder_answer,
)
from .store import BrewDayStore, ConflictError, Entry, NotFoundError, NotOpenError, _identifier, _same_json
from .summary import Download, SummaryError, SummaryManager
from .time_of_day import read_clock_format

logger = logging.getLogger(__name__)
_RECIPE_NOT_SUPPLIED = object()
# The source of a reading saved from Brew Day's reminder pop-up. It shows only where every entry's source does: the
# download's events.csv and summary.json, and the raw Record details under an entry on BrewScribe's page.
BREW_DAY_SOURCE = "brew-day"
# Why a reading from Brew Day can't be saved, in words Brew Day can show the brewer as they are.
NO_OPEN_LOG = "No BrewScribe log is open, so there's nowhere to save it. Start one on BrewScribe's page."
LOG_CHANGED = "BrewScribe's open log has changed, so this reading wasn't saved. Check BrewScribe's page, then try again."
ENTRY_ID_REUSED = "BrewScribe already has a different reading saved under this one's ID, so this one wasn't saved."
HOST_UNREADABLE = ("BrewScribe can't read CraftBeerPi's kettles and recipe just now, so it can't tell which vessel to "
                   "save the reading against.")
VESSEL_UNKNOWN = "This reading wasn't saved: record it on BrewScribe's page."
# How far a Sparge water volume may be from the HLT's level before the sparge less its level after, for each unit of
# the level before: floating-point rounding, nothing more.
SPARGE_TOLERANCE = 1e-9


class APIError(ValueError):
    def __init__(self, status: int, message: str, reason: Optional[str] = None):
        super().__init__(message)
        self.status = status
        # Which conflict it is, for a caller that acts on it rather than showing the sentence.
        self.reason = reason

    def body(self) -> dict:
        return {"error": str(self), **({"reason": self.reason} if self.reason else {})}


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
    _object(value, {"name", "steps", "reference_values", "reference_input"}, {"name", "steps"})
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
             "level_before", "level_after"} | correction,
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
        } | correction, {"vessel", "name", "amount", "unit"})
        for field in ("vessel", "name", "unit"):
            _text(data[field], field)
        if _finite(data["amount"], "Addition amount") <= 0:
            raise ValueError("Addition amount must be positive")
        if "quantity_input" in data:
            _text(data["quantity_input"], "Original quantity", 128)
        if "addition_type" in data and data["addition_type"] not in ("hops", "water", "fining"):
            raise ValueError("Choose a supported addition type")
        if data.get("addition_type") == "hops" and data["unit"].casefold() not in ("oz", "g", "lb", "kg"):
            raise ValueError("Hop additions need a weight unit: oz, g, lb, or kg")
        if "recipe_hop_key" in data:
            _text(data["recipe_hop_key"], "Recipe hop slot", 256)
            if data.get("addition_type") != "hops" or "recipe_link_id" not in data:
                raise ValueError("A recipe hop slot requires hops and a confirmed recipe link")
        if "recipe_addition_key" in data:
            _text(data["recipe_addition_key"], "Recipe addition slot", 256)
            if data.get("addition_type") != "fining" or "recipe_link_id" not in data:
                raise ValueError("A recipe fining slot requires a fining and a confirmed recipe link")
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
    level before the sparge less the level after: the water that went into the mash tun, never what the HLT held."""
    if "level_before" not in data and "level_after" not in data:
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
    """A reading Brew Day sends from a reminder's pop-up, checked, with its IDs written as BrewScribe writes them."""
    if not isinstance(body, dict):
        raise ValueError("Send the reading as a JSON object")
    unknown = sorted(set(body) - {"entry_id", "day_id", "title", "kind", "value", "temperature", "temperature_unit"})
    if unknown:
        raise ValueError(f"BrewScribe doesn't take {', '.join(unknown)} with a reading")
    missing = [field for field in ("entry_id", "day_id", "title", "kind", "value") if field not in body]
    if missing:
        raise ValueError(f"The reading is missing {', '.join(missing)}")
    reading = {**body, "entry_id": _uuid(body["entry_id"], "entry_id"), "day_id": _uuid(body["day_id"], "day_id")}
    reminder = READING_REMINDERS.get(body["title"]) if isinstance(body["title"], str) else None
    if reminder is None:
        raise ValueError("BrewScribe takes no readings for that reminder")
    if body["kind"] not in reminder["readings"]:
        labels = " and ".join(READINGS[kind]["label"] for kind in reminder["readings"])
        raise ValueError(f"BrewScribe saves only {labels} for that reminder")
    accepted = READINGS[body["kind"]]
    if not accepted["min"] <= _finite(body["value"], accepted["label"]) <= accepted["max"]:
        raise ValueError(f"{accepted['label']} must be between {accepted['min']} and {accepted['max']}")
    _temperature({key: body[key] for key in ("temperature", "temperature_unit") if key in body})
    return reading


def _not_open(open_day_id) -> APIError:
    """Why a reading from Brew Day wasn't saved when its brew log isn't the open one."""
    if open_day_id is None:
        return APIError(409, NO_OPEN_LOG, "no_open_log")
    return APIError(409, LOG_CHANGED, "log_changed")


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
        """An open brew's plan from its recipe file: its planned OG, top-up water and mash pH, which the page keeps with
        the brew so they show offline too, and Brew Day's pH box takes its target from. A recipe file that can't be
        read only costs the plan, never the brew's entries."""
        try:
            return self.summaries.recipe_plan(day_id)
        except Exception:  # Every failure here means the same to the page: no plan.
            logger.exception("Could not read the recipe file's plan for an open brew")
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
                if not _same_json(recipe_definition(actual), recipe_definition(body["recipe"])):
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
        for reminder in READING_REMINDERS.values():
            stage = reminder["stage"]
            contexts[stage] = (
                reading_context(stage, *host, link, snapshot["recipe_prompts"]) if host
                else {"recipe_link_id": None, "recipe_prompt_id": None, "vessel": None,
                      "vessel_problem": HOST_UNREADABLE, "recipe": log_recipe(link, None)}
            )
        return contexts

    def _brew_day_readings(self, raw_recipe):
        """What Brew Day can save from its reminders now, and what BrewScribe would save each reading as."""
        unit = self._temperature_unit()
        day = self.store.open_day()
        if day is None:
            return 200, {"log": None, "why_not": NO_OPEN_LOG, "temperature_unit": unit,
                         "reminders": [reminder_answer(title, unit) for title in READING_REMINDERS]}
        snapshot = self.store.snapshot(day.day_id)
        contexts = self._reading_contexts(snapshot, raw_recipe)
        plan = self._recipe_plan(day.day_id)
        return 200, {
            "log": {"day_id": snapshot["day"].day_id, "name": snapshot["day"].name}, "why_not": None,
            "temperature_unit": unit,
            "reminders": [reminder_answer(title, unit, contexts[reminder["stage"]], snapshot["entries"], plan)
                          for title, reminder in READING_REMINDERS.items()],
        }

    def _save_brew_day_reading(self, body, raw_recipe):
        """A reading from Brew Day's reminder pop-up, saved in the open log as BrewScribe's page would save it after
        RECORD on the same reminder, and through the same checks as the page's own entries."""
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
        data = reading_data(stage, reading, context)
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
        fields = ("value", "temperature", "temperature_unit")
        if (
            entry.day_id != reading["day_id"] or entry.kind != reading["kind"] or entry.source_id != BREW_DAY_SOURCE
            or entry.data.get("measurement_stage") != READING_REMINDERS[reading["title"]]["stage"]
            or not _same_json({key: entry.data[key] for key in fields if key in entry.data},
                              {key: reading[key] for key in fields if key in reading})
        ):
            raise APIError(409, ENTRY_ID_REUSED, "entry_id_reused")
        return 200, reading_receipt(entry)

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
                day = self.summaries.start_day(**body)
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
