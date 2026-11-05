"""Read-only CraftBeerPi configuration and native reminder status."""

import json
import math
from http.cookies import CookieError, SimpleCookie
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

SESSION_COOKIE = "AIOHTTP_SESSION"


class HostSignInRequired(ValueError):
    def __init__(self, sign_in_url):
        super().__init__("Sign in to CraftBeerPi in this browser, then retry. Use the same hostname for CraftBeerPi and BrewScribe.")
        self.sign_in_url = sign_in_url


def session_cookie(header):
    if not isinstance(header, str) or not header or len(header) > 16384:
        return None
    if "\r" in header or "\n" in header:
        return None
    if sum(part.strip().split("=", 1)[0] == SESSION_COOKIE for part in header.split(";")) != 1:
        return None
    cookies = SimpleCookie()
    try:
        cookies.load(header)
    except CookieError:
        return None
    cookie = cookies.get(SESSION_COOKIE)
    return cookie.OutputString(attrs=[]) if cookie and cookie.value else None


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

    def get(self, path, *, cookie=None, on_session_cookie=None):
        request = Request(self.url + path, headers={"Cookie": cookie} if cookie else {})
        with build_opener(_NoRedirect()).open(request, timeout=3) as response:
            if response.headers.get_content_type() != "application/json":
                raise ValueError("CraftBeerPi did not return JSON")
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("CraftBeerPi configuration exceeds 1 MiB")
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("CraftBeerPi did not return a configuration object")
            if on_session_cookie is not None:
                for header in response.headers.get_all("Set-Cookie", []):
                    selected = session_cookie(header)
                    if selected:
                        on_session_cookie(selected + "; Path=/; HttpOnly; SameSite=Lax" +
                                          ("; Secure" if urlsplit(self.url).scheme == "https" else ""))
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

    def reminder(self, cookie_header=None, *, on_session_cookie=None):
        cookie = session_cookie(cookie_header)
        if not cookie:
            raise HostSignInRequired(self.url + "/")
        try:
            return self.get("/brewscribe/api/reminder", cookie=cookie,
                            on_session_cookie=on_session_cookie)
        except HTTPError as error:
            if error.code not in {401, 403}:
                raise
            raise HostSignInRequired(self.url + "/") from error
