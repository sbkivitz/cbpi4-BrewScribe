"""Serve real-browser IndexedDB regression checks without extra dependencies."""

import sys
import json
import queue
import base64
import select
import hashlib
import argparse
from uuid import uuid4
from pathlib import Path
from copy import deepcopy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cbpi4_BrewScribe.__main__ import Handler, DevelopmentServer
from cbpi4_BrewScribe.assets import Asset, read_asset
from cbpi4_BrewScribe.service import APIError
from cbpi4_BrewScribe.store import BrewDayStore
from cbpi4_BrewScribe.summary import SummaryManager
from cbpi4_BrewScribe.temperature_logs import TemperatureLogs


class BrowserCheckHandler(Handler):
    @staticmethod
    def dashboard(craftbeerpi_root=""):
        page = read_asset("/", craftbeerpi_root=craftbeerpi_root)
        content = page.content.replace(
            b"<title>BrewScribe</title>", b"<title>BrewScribe - isolated test data</title>"
        ).replace(
            b"<main>",
            b'<main><p id="test-fixture-banner" class="notice" role="note">'
            b"TEST DATA: isolated browser checks with fake vessels. "
            b"This is not your CraftBeerPi brew log.</p>",
        )
        return Asset(content, page.content_type)

    def alarm_socket(self):
        """A stand-in for CraftBeerPi's /ws, which Brew Day's alarms come from: it tells the page it's connected, then
        sends it whatever a check posts to /__tests__/alarms. The page sends nothing on it but its close."""
        key = self.headers.get("Sec-WebSocket-Key", "")
        if self.headers.get("Upgrade", "").lower() != "websocket" or not key:
            self._send(400, {"error": "Only a WebSocket connects here"})
            return
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        self.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                         b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        self.close_connection = True
        outbox = queue.Queue()
        outbox.put({"topic": "connection/success"})
        self.server.alarm_pages.add(outbox)
        try:
            while not select.select([self.connection], [], [], 0.1)[0]:
                while not outbox.empty():
                    data = json.dumps(outbox.get()).encode()
                    length = bytes([len(data)]) if len(data) < 126 else bytes([126]) + len(data).to_bytes(2, "big")
                    self.wfile.write(b"\x81" + length + data)
        except OSError:
            pass
        finally:
            self.server.alarm_pages.discard(outbox)

    def send_header(self, keyword, value):
        if self.path == "/__tests__/layout" and keyword == "Content-Security-Policy":
            # Only this isolated fixture permits same-origin responsive test frames.
            value = value.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
        super().send_header(keyword, value)

    def do_GET(self):
        if self.path == "/":
            self._send(200, self.dashboard())
        elif self.path == "/?brew-day":
            # The page as CraftBeerPi serves it beside Brew Day: its alarm line listens on this fixture's /ws.
            self._send(200, self.dashboard(craftbeerpi_root="/"))
        elif self.path == "/ws":
            self.alarm_socket()
        elif self.path == "/__tests__/":
            page = (
                '<!doctype html><meta charset="utf-8"><title>BrewScribe browser checks</title>'
                '<h1>BrewScribe browser storage checks</h1><p id="result">Running...</p>'
                '<script type="module" src="/__tests__/checks.js"></script>'
            )
            self._send(200, Asset(page.encode(), "text/html; charset=utf-8"))
        elif self.path == "/__tests__/layout":
            page = self.dashboard()
            content = page.content.replace(b'="./', b'="/')
            self._send(200, Asset(content, page.content_type))
        elif self.path in {"/__tests__/checks.js", "/__tests__/ui.js", "/__tests__/layout.js", "/__tests__/kettle.js", "/__tests__/recipe.js", "/__tests__/additions.js", "/__tests__/navigation.js", "/__tests__/stages.js", "/__tests__/hops.js", "/__tests__/finished-review.js", "/__tests__/reminder.js", "/__tests__/logger.js"}:
            name = {
                "/__tests__/checks.js": "browser_storage_checks.js",
                "/__tests__/ui.js": "browser_ui_checks.js",
                "/__tests__/layout.js": "browser_layout_checks.js",
                "/__tests__/kettle.js": "browser_kettle_checks.js",
                "/__tests__/recipe.js": "browser_recipe_checks.js",
                "/__tests__/additions.js": "browser_additions_checks.js",
                "/__tests__/navigation.js": "browser_navigation_checks.js",
                "/__tests__/stages.js": "browser_stage_helpers.js",
                "/__tests__/hops.js": "browser_hop_checks.js",
                "/__tests__/finished-review.js": "browser_finished_review_checks.js",
                "/__tests__/reminder.js": "browser_reminder_checks.js",
                "/__tests__/logger.js": "browser_logger_checks.js",
            }[self.path]
            content = Path(__file__).with_name(name).read_bytes()
            self._send(200, Asset(content, "text/javascript; charset=utf-8"))
        else:
            super().do_GET()

    def do_POST(self):
        if self.path == "/__tests__/alarms":
            # Made-up CraftBeerPi messages for every page listening on /ws. Answers how many pages are listening.
            try:
                self._check_origin(True)
                body = self._body()
                messages = body.get("messages") if isinstance(body, dict) else None
                if not isinstance(messages, list) or not all(isinstance(message, dict) for message in messages):
                    raise APIError(400, "Send made-up CraftBeerPi messages as a list of objects")
                pages = list(self.server.alarm_pages)
                for page in pages:
                    for message in messages:
                        page.put(message)
                self._send(200, {"pages": len(pages)})
            except APIError as error:
                self._send(error.status, {"error": str(error)})
            return
        if self.path == "/__tests__/recipe-file":
            # The BeerXML file CraftBeerPi would hold as its current recipe file, made up by the check.
            try:
                self._check_origin(True)
                body = self._body()
                xml = body.get("xml") if isinstance(body, dict) else None
                if not isinstance(xml, str) or len(xml) > 65536:
                    raise APIError(400, "Send a made-up BeerXML file as xml")
                self.server.recipe_file.write_text(xml, encoding="utf-8")
                self._send(200, {"written": True})
            except APIError as error:
                self._send(error.status, {"error": str(error)})
            return
        if self.path == "/__tests__/temperatures":
            try:
                self._check_origin(True)
                body = self._body()
                rows = body.get("rows") if isinstance(body, dict) else None
                path = getattr(self.server, "temperature_fixture", None)
                if path is None or not isinstance(rows, list) or len(rows) > 10 or any(
                    not isinstance(row, str) or "\n" in row or "\r" in row for row in rows
                ):
                    raise APIError(400, "Use only the configured private temperature fixture")
                with path.open("a", encoding="utf-8", newline="") as output:
                    output.write("".join(row + "\n" for row in rows))
                self._send(200, {"appended": len(rows)})
            except APIError as error:
                self._send(error.status, {"error": str(error)})
            return
        if self.path != "/__tests__/host":
            return super().do_POST()
        try:
            self._check_origin(True)
            body = self._body()
            if not isinstance(body, dict) or set(body) - {
                "vessels", "recipe", "temperature_unit", "clock_format", "reminder",
            }:
                raise APIError(400, "Only the isolated test vessel and recipe fixtures can be changed")
            self.server.fixture.update(body)
            self._send(200, {"updated": True})
        except APIError as error:
            self._send(error.status, {"error": str(error)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", type=Path, required=True, help="Private fixture database directory")
    parser.add_argument("--temperature-fixture", action="store_true")
    args = parser.parse_args()
    args.artifacts.mkdir(parents=True, exist_ok=True)
    fixture = {
        "vessels": [
            {"id": "test-bk", "name": "Boil Kettle"},
            {"id": "test-mash", "name": "Mash Tun"},
        ],
        "recipe": {"basic": {"name": ""}, "steps": []},
        "temperature_unit": "f",
        # CraftBeerPi's CLOCK_FORMAT as its config would hold it. There's no CraftBeerPi here, so there's none, and
        # BrewScribe writes 24-hour times until a check sets one.
        "clock_format": None,
        "reminder": {"enabled": True, "state": "waiting_for_mash_in"},
    }
    store = BrewDayStore(args.artifacts / f"test-{uuid4()}.sqlite3")
    # No recipe file until a check writes one (/__tests__/recipe-file)
    recipe_file = args.artifacts / "beer.xml"
    recipe_file.unlink(missing_ok=True)
    temperature_path = None
    summaries = SummaryManager(store, store.path.with_suffix(".archives"), recipe_file=recipe_file)
    if args.temperature_fixture:
        logs = args.artifacts / "synthetic-temperature-logs"
        logs.mkdir()
        temperature_path = logs / "sensor_BK.log"
        temperature_path.write_text("before start,140\n", encoding="utf-8")
        summaries = SummaryManager(store, args.artifacts / "archives",
            TemperatureLogs(logs, [{"sensor_id": "BK", "label": "Synthetic boil kettle", "unit": "f"}]),
            recipe_file=recipe_file)
    with DevelopmentServer(
        0, store, summaries=summaries,
        vessels=lambda: deepcopy(fixture["vessels"]),
        recipe=lambda: deepcopy(fixture["recipe"]),
        settings=lambda: {"temperature_unit": fixture["temperature_unit"], "clock_format": fixture["clock_format"]},
        reminder=lambda: deepcopy(fixture["reminder"]),
    ) as server:
        server.fixture = fixture
        server.temperature_fixture = temperature_path
        server.recipe_file = recipe_file
        server.alarm_pages = set()
        server.RequestHandlerClass = BrowserCheckHandler
        print(f"http://127.0.0.1:{server.server_port}/__tests__/", flush=True)
        print(f"UI checks: open http://127.0.0.1:{server.server_port}/ and import /__tests__/ui.js in the browser console.", flush=True)
        print("Responsive checks: import /__tests__/layout.js from the same root page.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
