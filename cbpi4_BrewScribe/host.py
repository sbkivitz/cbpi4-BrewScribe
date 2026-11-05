"""Read-only CraftBeerPi configuration for the adapter and local demo."""

import json
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        raise ValueError("The read-only CraftBeerPi connection does not follow redirects")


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
        setting = self.get("/config/").get("TEMP_UNIT")
        if not isinstance(setting, dict) or setting.get("value") not in {"C", "F"}:
            raise ValueError("CraftBeerPi's TEMP_UNIT setting is unavailable or invalid")
        return {"temperature_unit": setting["value"].lower()}
