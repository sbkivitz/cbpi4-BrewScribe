"""Transport-independent API for a future CraftBeerPi adapter and local harness."""

from __future__ import annotations

import math
import logging
import sqlite3
import threading
from dataclasses import asdict
from urllib.parse import parse_qs, urlsplit
from typing import Union

from .clocks import validate_clock_context
from .assets import Asset, read_asset
from .host import vessel_list
from .recipes import recipe_state
from .store import BrewDayStore, ConflictError, Entry, NotFoundError
from .summary import Download, SummaryError, SummaryManager

logger = logging.getLogger(__name__)


class APIError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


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


def validate_manual_entry(value: dict) -> Entry:
    _object(
        value,
        {"entry_id", "kind", "occurred_at", "source_id", "data", "source_clock"},
        {"entry_id", "kind", "occurred_at", "source_id", "data"},
    )
    if "source_clock" in value:
        validate_clock_context(value["source_clock"])
    kind, data = value["kind"], value["data"]
    if kind == "volume":
        _object(
            data,
            {"vessel", "vessel_id", "recipe_prompt_id", "measurement_stage", "value", "unit", "temperature", "temperature_unit", "basis"},
            {"vessel", "value", "unit"},
        )
        _text(data["vessel"], "Vessel")
        if _finite(data["value"], "Volume") < 0:
            raise ValueError("Volume must be nonnegative")
        if data["unit"] not in ("us_gal", "l"):
            raise ValueError("Volume unit must be us_gal or l")
        if "basis" in data and data["basis"] not in ("observed", "reference"):
            raise ValueError("Volume basis must be observed or reference")
        _temperature(data)
    elif kind == "gravity":
        _object(
            data,
            {
                "vessel", "vessel_id", "recipe_prompt_id", "measurement_stage", "instrument", "value", "scale", "temperature",
                "temperature_unit", "calibration_temperature", "wort_correction_factor",
                "temperature_compensation", "atc_range_confirmed",
            },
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
        elif scale == "brix" and instrument == "refractometer":
            if not 0 <= reading <= 100:
                raise ValueError("Brix must be between 0 and 100")
        else:
            raise ValueError("Use SG for a hydrometer, or SG/Brix for a refractometer")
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
        _object(data, {"vessel", "vessel_id", "recipe_prompt_id", "measurement_stage", "value", "temperature", "temperature_unit"}, {"vessel", "value"})
        _text(data["vessel"], "Vessel")
        if not 0 <= _finite(data["value"], "pH") <= 14:
            raise ValueError("pH must be between 0 and 14")
        _temperature(data)
    elif kind == "note":
        _object(data, {"text", "recipe_prompt_id", "measurement_stage"}, {"text"})
        _text(data["text"], "Note", 4000)
    elif kind == "addition":
        _object(data, {
            "vessel", "vessel_id", "recipe_prompt_id", "measurement_stage", "name", "amount", "unit",
            "addition_type", "alpha_acid_percent", "quantity_input",
        }, {"vessel", "name", "amount", "unit"})
        for field in ("vessel", "name", "unit"):
            _text(data[field], field)
        if _finite(data["amount"], "Addition amount") <= 0:
            raise ValueError("Addition amount must be positive")
        if "quantity_input" in data:
            _text(data["quantity_input"], "Original quantity", 128)
        if "addition_type" in data and data["addition_type"] not in ("hops", "water"):
            raise ValueError("Choose a supported addition type")
        if data.get("addition_type") == "hops" and data["unit"].casefold() not in ("oz", "g", "lb", "kg"):
            raise ValueError("Hop additions need a weight unit: oz, g, lb, or kg")
        if "alpha_acid_percent" in data:
            if data.get("addition_type") != "hops":
                raise ValueError("Alpha acid percentage is only supported for hop additions")
            if not 0 <= _finite(data["alpha_acid_percent"], "Alpha acid percentage") <= 100:
                raise ValueError("Alpha acid percentage must be between 0 and 100")
    else:
        raise ValueError("This endpoint accepts volume, gravity, pH, addition, and note entries")
    if "vessel_id" in data:
        _text(data["vessel_id"], "Vessel ID")
    if "recipe_prompt_id" in data:
        _text(data["recipe_prompt_id"], "Recipe checkpoint ID")
    if "measurement_stage" in data:
        if data["measurement_stage"] not in (
            "strike_water", "mash", "mash_start", "mash_end", "first_runnings", "last_runnings",
            "pre_boil", "boil", "post_boil", "transfer",
        ):
            raise ValueError("Choose a supported manual measurement stage")
    return Entry(**value)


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


class BrewDayService:
    def __init__(self, store: BrewDayStore, summaries=None, vessels=None, recipe=None):
        self.store = store
        self.vessels = vessels
        self.recipe = recipe
        self.recipe_error = None
        self._recipe_lock = threading.Lock()
        self.summaries = summaries if summaries is not None else SummaryManager(
            store, store.path.with_suffix(".archives")
        )

    def observe_recipe(self, raw=None):
        with self._recipe_lock:
            return self._observe_recipe(raw)

    def _observe_recipe(self, raw):
        if self.recipe is None:
            raise APIError(503, "No CraftBeerPi recipe connection. Start a log manually; recipe activity is not being recorded.")
        try:
            snapshot = recipe_state(self.recipe() if raw is None else raw)
            day_id = self.store.observe_recipe(snapshot)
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

    def handle(self, method: str, target: str, body=None) -> tuple[int, Union[dict, Download, Asset]]:
        try:
            return self._dispatch(method, target, body)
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

    def _dispatch(self, method: str, target: str, body) -> tuple[int, Union[dict, Download, Asset]]:
        url = urlsplit(target)
        if method == "GET":
            asset = read_asset(url.path)
            if asset is not None:
                return 200, asset
        parts = url.path.strip("/").split("/")
        query = parse_qs(url.query, keep_blank_values=True)
        if parts == ["api", "health"] and method == "GET":
            return 200, {"status": "ok", "development_harness": True}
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
        if parts == ["api", "clock"] and method == "GET":
            return 200, {
                **self.store.observe_clock(),
                "observations": self.store.clock_observations(),
            }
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
        if len(parts) == 5 and parts[:2] == ["api", "days"] and parts[3:] == ["summary", "download"]:
            if method != "GET":
                raise APIError(405, "Method not allowed")
            if set(query) - {"time_zone"} or len(query.get("time_zone", ["UTC"])) != 1:
                raise ValueError("Only one display time_zone is supported")
            zone = query.get("time_zone", ["UTC"])[0]
            if not isinstance(zone, str) or not zone or len(zone) > 128:
                raise ValueError("Choose a valid display time zone")
            return 200, self.summaries.download(parts[2], time_zone=zone)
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
            }
        action = parts[3]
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
        if action not in {"entries", "finish", "resume"}:
            raise APIError(404, "Unknown API route")
        if method != "POST":
            raise APIError(405, "Method not allowed")
        if action == "entries":
            _object(body, {"entries"}, {"entries"})
            if not isinstance(body["entries"], list) or not 1 <= len(body["entries"]) <= 200:
                raise ValueError("A sync request must contain from 1 to 200 entries")
            entries = [validate_manual_entry(entry) for entry in body["entries"]]
            prompt_ids = {prompt["prompt_id"] for prompt in self.store.recipe_prompts(day_id)}
            if any(entry.data.get("recipe_prompt_id") is not None and entry.data["recipe_prompt_id"] not in prompt_ids for entry in entries):
                raise ValueError("The recipe checkpoint does not belong to this brew log")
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
