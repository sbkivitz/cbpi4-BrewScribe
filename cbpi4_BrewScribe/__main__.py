"""Loopback-only development harness, not a replacement CraftBeerPi server."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .service import APIError, BrewDayService
from .assets import Asset
from .store import BrewDayStore
from .summary import Download, SummaryManager, download_disposition
from .temperature_logs import TemperatureLogs
from .host import ReadOnlyCraftBeerPi

logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 5


def _reject_constant(_value):
    raise ValueError("Nonfinite JSON numbers are not supported")


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object keys are not supported")
        result[key] = value
    return result


class DevelopmentServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, port: int, store: BrewDayStore, summaries=None, vessels=None, recipe=None, settings=None, reminder=None, reminder_client=None):
        self.service = BrewDayService(store, summaries=summaries, vessels=vessels, recipe=recipe, settings=settings, reminder=reminder)
        self.reminder_client = reminder_client
        self._stop_recipe = threading.Event()
        self._recipe_thread = None
        super().__init__(("127.0.0.1", port), Handler)

    def _observe_recipe(self):
        while not self._stop_recipe.is_set():
            try:
                self.service.observe_recipe()
            except APIError:
                # The service reports and retains the failure; keep trying.
                pass
            self._stop_recipe.wait(1)

    def serve_forever(self, poll_interval=0.5):
        if self.service.recipe is not None:
            self._recipe_thread = threading.Thread(target=self._observe_recipe)
            self._recipe_thread.start()
        try:
            super().serve_forever(poll_interval)
        finally:
            self._stop_recipe.set()
            if self._recipe_thread is not None:
                self._recipe_thread.join(timeout=10)
                if self._recipe_thread.is_alive():
                    raise RuntimeError("The BrewScribe recipe observer did not stop")


class Handler(BaseHTTPRequestHandler):
    server_version = "BrewScribe-Development"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(REQUEST_TIMEOUT_SECONDS)

    def _check_origin(self, writing: bool):
        port = self.server.server_address[1]
        host = self.headers.get("Host", "")
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            raise APIError(403, "The development server accepts localhost requests only")
        origin = self.headers.get("Origin")
        if writing and origin is not None and origin != f"http://{host}":
            raise APIError(403, "Cross-origin changes are not allowed")

    def _send(self, status: int, value):
        if isinstance(value, Asset):
            self.send_response(status)
            self.send_header("Content-Type", value.content_type)
            self.send_header("Content-Length", str(len(value.content)))
            self.send_header("Cache-Control", value.cache_control)
            self.send_header("Content-Security-Policy", value.content_security_policy)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(value.content)
            return
        if isinstance(value, Download):
            try:
                source = value.path.open("rb")
            except OSError:
                logger.exception("BrewScribe could not open the prepared summary download")
                self._send(503, {"error": "The summary download could not be opened; retry the request"})
                return
            with source:
                self.send_response(status)
                self.send_header("Content-Type", value.content_type)
                self.send_header("Content-Length", str(os.fstat(source.fileno()).st_size))
                self.send_header("Content-Disposition", download_disposition(value.filename))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    self.wfile.write(chunk)
            return
        data = json.dumps(value, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if getattr(self, "_renewed_session_cookie", None):
            self.send_header("Set-Cookie", self._renewed_session_cookie)
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        if self.headers.get_content_type() != "application/json":
            raise APIError(415, "Send changes as application/json")
        length = self.headers.get("Content-Length")
        if length is None:
            raise APIError(411, "Content-Length is required")
        try:
            length = int(length)
        except ValueError as error:
            raise APIError(400, "Invalid Content-Length") from error
        if not 0 < length <= MAX_BODY_BYTES:
            raise APIError(413, "Request body must be from 1 byte to 1 MiB")
        if self.headers.get("Transfer-Encoding") is not None:
            raise APIError(400, "Chunked requests are not supported by this development harness")
        try:
            raw = self.rfile.read(length)
        except TimeoutError as error:
            self.close_connection = True
            raise APIError(408, "The request body was not received before the timeout") from error
        if len(raw) != length:
            raise APIError(400, "Incomplete request body")
        try:
            return json.loads(
                raw, parse_constant=_reject_constant, object_pairs_hook=_unique_keys
            )
        except (ValueError, UnicodeDecodeError, RecursionError) as error:
            raise APIError(400, "Request body must be valid JSON with unique keys and finite numbers") from error

    def _handle(self, writing: bool):
        self._renewed_session_cookie = None
        try:
            self._check_origin(writing)
            body = self._body() if writing else None
            reader = None
            client = self.server.reminder_client
            if client is not None and self.command == "GET" and urlsplit(self.path).path == "/api/reminder":
                browser_host = urlsplit("http://" + self.headers["Host"]).hostname
                cookie = self.headers.get("Cookie") if browser_host == urlsplit(client.url).hostname else None
                reader = lambda: client.reminder(cookie, on_session_cookie=self._renew_session)
            status, value = self.server.service.handle(self.command, self.path, body, reminder_reader=reader)
        except APIError as error:
            status, value = error.status, {"error": str(error)}
            if error.sign_in_url:
                value["sign_in_url"] = error.sign_in_url
        except sqlite3.Error:
            logger.exception("BrewScribe could not access its local database")
            status, value = 500, {"error": "The local brew-day database could not be accessed"}
        self._send(status, value)

    def _renew_session(self, cookie):
        self._renewed_session_cookie = cookie

    def do_GET(self):
        self._handle(False)

    def do_POST(self):
        self._handle(True)

    def log_message(self, fmt, *args):
        # Avoid writing user-entered query strings or measurements to access logs.
        logger.info("%s %s", self.command, urlsplit(self.path).path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--temperature-logs", type=Path)
    parser.add_argument("--sensor", action="append", default=[])
    parser.add_argument("--temperature-unit", choices=("c", "f", "unknown"), default="unknown")
    parser.add_argument("--craftbeerpi-url", help="Read vessels and recipe activity from this localhost CraftBeerPi origin; GET requests only")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    if args.sensor and args.temperature_logs is None:
        parser.error("--sensor requires --temperature-logs")
    try:
        host = ReadOnlyCraftBeerPi(args.craftbeerpi_url) if args.craftbeerpi_url else None
    except ValueError as error:
        parser.error(str(error))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    store = BrewDayStore(args.database)
    temperatures = None if args.temperature_logs is None else TemperatureLogs(
        args.temperature_logs,
        [{"sensor_id": sensor, "unit": args.temperature_unit} for sensor in args.sensor],
    )
    summaries = SummaryManager(store, store.path.with_suffix(".archives"), temperatures)
    with DevelopmentServer(
        args.port, store, summaries=summaries,
        vessels=host.vessels if host else None,
        recipe=host.recipe if host else None,
        settings=host.settings if host else None,
        reminder_client=host,
    ) as server:
        logger.info("BrewScribe development API: http://127.0.0.1:%s/api/health", server.server_port)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            logger.info("Stopping the development harness; brew-day records remain saved")


if __name__ == "__main__":
    main()
