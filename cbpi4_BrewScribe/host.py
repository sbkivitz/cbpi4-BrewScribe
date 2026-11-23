"""Read-only CraftBeerPi configuration and native reminder status."""

import json
import math
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from .time_of_day import read_clock_format


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        raise ValueError("The read-only CraftBeerPi connection does not follow redirects")


def reminder_status(value):
    states = {"disabled", "waiting_for_mash_in", "pending", "shown", "acknowledged"}
    if (not isinstance(value, dict) or type(value.get("enabled")) is not bool
            or not isinstance(value.get("state"), str) or value["state"] not in states):
        raise ValueError("CraftBeerPi did not return a valid native mash pH reminder status")
    result = {"enabled": value["enabled"], "state": value["state"]}
    for key in ("run_id", "step_id"):
        if key in value:
            if not isinstance(value[key], str) or not value[key] or len(value[key]) > 128:
                raise ValueError("CraftBeerPi returned an invalid reminder identity")
            result[key] = value[key]
    for key in ("confirmed_at", "due_at", "remaining_seconds"):
        if key in value:
            number = value[key]
            if isinstance(number, bool) or not isinstance(number, (int, float)):
                raise ValueError("CraftBeerPi returned an invalid reminder time")
            try:
                finite = math.isfinite(number)
            except OverflowError as error:
                raise ValueError("CraftBeerPi reminder time is outside the supported range") from error
            if not finite or (key == "remaining_seconds" and number < 0):
                raise ValueError("CraftBeerPi returned an invalid reminder time")
            result[key] = number
    return result


def vessel_list(items):
    if not isinstance(items, list):
        raise ValueError("CraftBeerPi vessels must be a list")
    result, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Each CraftBeerPi vessel needs an ID and name")
        vessel = {}
        for field in ("id", "name"):
            value = item.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > 128:
                raise ValueError(f"CraftBeerPi vessel {field} must be nonempty text of at most 128 characters")
            vessel[field] = value
        if vessel["id"] in seen:
            raise ValueError("CraftBeerPi vessel IDs must be unique")
        seen.add(vessel["id"])
        result.append(vessel)
    return sorted(result, key=lambda item: (item["name"].casefold(), item["id"]))


class ReadOnlyCraftBeerPi:
    """Only GET requests to an explicitly selected local development host."""

    def __init__(self, url):
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username is not None or parsed.password is not None
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
        ):
            raise ValueError("--craftbeerpi-url must be a localhost HTTP(S) origin without credentials")
        self.url = url.rstrip("/")

    def get(self, path):
        with build_opener(_NoRedirect()).open(self.url + path, timeout=3) as response:
            if response.headers.get_content_type() != "application/json":
                raise ValueError("CraftBeerPi did not return JSON")
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("CraftBeerPi configuration exceeds 1 MiB")
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("CraftBeerPi did not return a configuration object")
            return value

    def vessels(self):
        value = self.get("/kettle/")
        if "data" not in value:
            raise ValueError("CraftBeerPi did not return its configured kettles")
        return value["data"]

    def recipe(self):
        return self.get("/step2/")

    def settings(self):
        config = self.get("/config/")
        setting = config.get("TEMP_UNIT")
        if not isinstance(setting, dict) or setting.get("value") not in {"C", "F"}:
            raise ValueError("CraftBeerPi's TEMP_UNIT setting is unavailable or invalid")
        clock = config.get("CLOCK_FORMAT")
        return {"temperature_unit": setting["value"].lower(),
                "clock_format": read_clock_format(clock.get("value") if isinstance(clock, dict) else None)}

    def reminder(self):
        value = reminder_status(self.get("/brewscribe/status/reminder"))
        return {key: value[key] for key in ("enabled", "state")}
