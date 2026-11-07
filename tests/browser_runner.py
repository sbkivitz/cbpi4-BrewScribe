"""Serve real-browser IndexedDB regression checks without extra dependencies."""

import sys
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
    def dashboard():
        page = read_asset("/")
        content = page.content.replace(
            b"<title>BrewScribe</title>", b"<title>BrewScribe - isolated test data</title>"
        ).replace(
            b"<main>",
            b'<main><p id="test-fixture-banner" class="notice" role="note">'
            b"TEST DATA: isolated browser checks with fake vessels. "
            b"This is not your CraftBeerPi brew log.</p>",
        )
        return Asset(content, page.content_type)

    def send_header(self, keyword, value):
        if self.path == "/__tests__/layout" and keyword == "Content-Security-Policy":
            # Only this isolated fixture permits same-origin responsive test frames.
            value = value.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
        super().send_header(keyword, value)

    def do_GET(self):
        if self.path == "/":
            self._send(200, self.dashboard())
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
            if not isinstance(body, dict) or set(body) - {"vessels", "recipe", "temperature_unit", "reminder"}:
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
        "reminder": {"enabled": True, "state": "waiting_for_mash_in"},
    }
    store = BrewDayStore(args.artifacts / f"test-{uuid4()}.sqlite3")
    temperature_path = None
    summaries = None
    if args.temperature_fixture:
        logs = args.artifacts / "synthetic-temperature-logs"
        logs.mkdir()
        temperature_path = logs / "sensor_BK.log"
        temperature_path.write_text("before start,140\n", encoding="utf-8")
        summaries = SummaryManager(store, args.artifacts / "archives",
            TemperatureLogs(logs, [{"sensor_id": "BK", "label": "Synthetic boil kettle", "unit": "f"}]))
    with DevelopmentServer(
        0, store, summaries=summaries,
        vessels=lambda: deepcopy(fixture["vessels"]),
        recipe=lambda: deepcopy(fixture["recipe"]),
        settings=lambda: {"temperature_unit": fixture["temperature_unit"]},
        reminder=lambda: deepcopy(fixture["reminder"]),
    ) as server:
        server.fixture = fixture
        server.temperature_fixture = temperature_path
        server.RequestHandlerClass = BrowserCheckHandler
        print(f"http://127.0.0.1:{server.server_port}/__tests__/", flush=True)
        print(f"UI checks: open http://127.0.0.1:{server.server_port}/ and import /__tests__/ui.js in the browser console.", flush=True)
        print("Responsive checks: import /__tests__/layout.js from the same root page.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
