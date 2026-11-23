import http.client
import json
import socket
import sys
import tempfile
import threading
import unittest
from importlib.resources import files
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from cbpi4_BrewScribe.__main__ import DevelopmentServer
from cbpi4_BrewScribe.store import BrewDayStore


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.server = DevelopmentServer(0, BrewDayStore(Path(self.temp.name) / "brewday.sqlite3"))
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.stop)
        self.port = self.server.server_port

    def stop(self):
        self.server.shutdown()
        self.thread.join(timeout=10)
        self.server.server_close()
        if self.thread.is_alive():
            raise RuntimeError("The local HTTP test server did not stop")

    def request(self, method, path, body=None, headers=None, raw=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            outgoing = {"Content-Type": "application/json"} if body is not None or raw is not None else {}
            outgoing.update(headers or {})
            connection.request(
                method, path, body=raw if raw is not None else (json.dumps(body) if body is not None else None),
                headers=outgoing,
            )
            response = connection.getresponse()
            raw_response = response.read()
            value = (
                json.loads(raw_response)
                if response.getheader("Content-Type", "").startswith("application/json")
                else raw_response
            )
            return response.status, value, dict(response.getheaders())
        finally:
            connection.close()

    def test_complete_local_round_trip_and_retry(self):
        status, health, _ = self.request("GET", "/api/health")
        self.assertEqual((status, health["status"]), (200, "ok"))
        body = {"day_id": str(uuid4()), "started_at": "2026-10-25T20:00:00Z"}
        status, result, headers = self.request("POST", "/api/days", body)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        day_id = result["day"]["day_id"]
        entry = {
            "entry_id": str(uuid4()), "kind": "volume",
            "occurred_at": "2026-10-25T20:10:00Z",
            "source_id": "browser-two", "data": {"vessel": "BK", "value": 6.5, "unit": "us_gal"},
        }
        path = f"/api/days/{day_id}"
        status, accepted, _ = self.request("POST", path + "/entries", {"entries": [entry]})
        self.assertEqual(status, 200)
        status, replay, _ = self.request("POST", path + "/entries", {"entries": [entry]})
        self.assertEqual(replay, accepted)
        status, snapshot, _ = self.request("GET", path)
        self.assertEqual(status, 200)
        self.assertEqual(len(snapshot["entries"]), 2)

    def test_bundled_font_files_and_licenses_are_served_with_their_correct_types(self):
        from cbpi4_BrewScribe.assets import ASSETS, FONT_FILES

        for name in FONT_FILES:
            path = f"/fonts/{name}"
            with self.subTest(path=path):
                status, content, headers = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Content-Type"], ASSETS[path][1])
                if name.endswith(".woff2"):
                    self.assertTrue(content.startswith(b"wOF2"))
                elif name.endswith(".txt"):
                    self.assertIn(b"SIL OPEN FONT LICENSE Version 1.1", content)
        self.assertEqual(self.request("GET", "/fonts/not-a-font.woff2")[0], 404)

    def test_icons_and_manifest_are_served_with_their_types_and_exact_bytes(self):
        web = files("cbpi4_BrewScribe").joinpath("web")
        for name, content_type in (
            ("icon.svg", "image/svg+xml"), ("icon-32.png", "image/png"), ("apple-touch-icon.png", "image/png"),
            ("icon-192.png", "image/png"), ("icon-512.png", "image/png"), ("icon-maskable-512.png", "image/png"),
            ("manifest.webmanifest", "application/manifest+json"),
        ):
            with self.subTest(name=name):
                status, content, headers = self.request("GET", "/" + name)
                self.assertEqual((status, headers["Content-Type"]), (200, content_type))
                self.assertEqual(content, web.joinpath(name).read_bytes())

    def test_cross_origin_and_rebound_host_requests_are_rejected(self):
        status, _, _ = self.request(
            "POST", "/api/days", {}, headers={"Origin": "https://unrelated.invalid"}
        )
        self.assertEqual(status, 403)
        status, _, _ = self.request("GET", "/api/health", headers={"Host": "unrelated.invalid"})
        self.assertEqual(status, 403)

    def test_brew_day_saves_a_reading_and_other_websites_are_refused(self):
        service = self.server.service
        service.vessels = lambda: [{"id": "mash-id", "name": "Mash Tun"}]
        service.recipe = lambda: {"basic": {"name": ""}, "steps": []}
        day = service.store.start_day()
        reading = {"entry_id": str(uuid4()), "day_id": day.day_id, "title": "Check mash pH", "kind": "ph", "value": 5.4}
        status, _, _ = self.request("POST", "/api/brew-day/readings", reading,
                                    headers={"Origin": "https://unrelated.invalid"})
        self.assertEqual(status, 403)
        self.assertEqual(self.request("GET", "/api/brew-day/readings", headers={"Host": "unrelated.invalid"})[0], 403)
        self.assertIsNone(service.store.entry(reading["entry_id"]))
        status, receipt, headers = self.request("POST", "/api/brew-day/readings", reading)
        self.assertEqual((status, receipt["text"], headers["Cache-Control"]),
                         (201, "pH 5.40 saved in BrewScribe (Early mash, Mash Tun)", "no-store"))
        status, answer, _ = self.request("GET", "/api/brew-day/readings")
        saved = answer["reminders"][0]["readings"][0]["saved"]
        self.assertEqual((status, answer["reminders"][0]["page"], saved["value"], saved["text"]),
                         (200, "/#stage=mash_start&focus=ph", 5.4, "pH 5.40"))
        status, refused, _ = self.request("POST", "/api/brew-day/readings", {**reading, "value": 5.5})
        self.assertEqual((status, refused["reason"]), (409, "entry_id_reused"))

    def test_past_brews_and_leaving_a_brew_out_are_refused_to_other_websites(self):
        status, result, _ = self.request("GET", "/api/history")
        self.assertEqual((status, result["brews"], result["complete"]), (200, [], True))
        summaries = self.server.service.summaries
        day = summaries.start_day(name="Pale ale")
        summaries.finish_day(day.day_id, "manual")
        path = f"/api/days/{day.day_id}/history"
        body = {"entry_id": str(uuid4()), "action": "leave_out", "reason": "Stuck sparge"}
        status, _, _ = self.request("POST", path, body, headers={"Origin": "https://unrelated.invalid"})
        self.assertEqual(status, 403)
        self.assertEqual(self.server.service.store.left_out(), {})
        status, result, headers = self.request("POST", path, body)
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        self.assertEqual(result["history"]["brews"][0]["status"], "left_out")

    def test_invalid_json_and_duplicate_keys_are_rejected(self):
        for raw in ('{"day_id":NaN}', '{"day_id":1,"day_id":2}', '{'):
            with self.subTest(raw=raw):
                status, result, _ = self.request("POST", "/api/days", raw=raw)
                self.assertEqual(status, 400)
                self.assertIn("error", result)

    def test_wrong_content_type_and_oversized_body_are_rejected(self):
        status, _, _ = self.request(
            "POST", "/api/days", raw="{}", headers={"Content-Type": "text/plain"}
        )
        self.assertEqual(status, 415)
        status, _, _ = self.request(
            "POST", "/api/days", raw="{}", headers={"Content-Length": "1048577"}
        )
        self.assertEqual(status, 413)

    def test_incomplete_upload_times_out_and_releases_the_request_thread(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            with patch("cbpi4_BrewScribe.__main__.REQUEST_TIMEOUT_SECONDS", 0.1):
                connection.putrequest("POST", "/api/days")
                connection.putheader("Content-Type", "application/json")
                connection.putheader("Content-Length", "3")
                connection.endheaders()
                connection.send(b"{")
                response = connection.getresponse()
                self.assertEqual(response.status, 408)
                self.assertIn("timeout", json.loads(response.read())["error"])
        finally:
            connection.close()

    def test_connection_that_sends_nothing_times_out_and_is_logged_without_an_error(self):
        errors = []
        self.server.handle_error = lambda *_args: errors.append(sys.exc_info()[1])
        with patch("cbpi4_BrewScribe.__main__.REQUEST_TIMEOUT_SECONDS", 0.1), \
                self.assertLogs("cbpi4_BrewScribe.__main__", level="INFO") as logs, \
                socket.create_connection(("127.0.0.1", self.port), timeout=2) as client:
            self.assertEqual(client.recv(1), b"")
        self.assertEqual(errors, [])
        self.assertIn("INFO:cbpi4_BrewScribe.__main__:- -", logs.output)

    def test_validation_overflow_returns_json_instead_of_dropping_the_connection(self):
        start = {"day_id": str(uuid4()), "started_at": "2026-10-25T20:00:00Z"}
        self.assertEqual(self.request("POST", "/api/days", start)[0], 200)
        path = f"/api/days/{start['day_id']}?after_sequence=9223372036854775808"
        status, result, _ = self.request("GET", path)
        self.assertEqual(status, 400)
        self.assertIn("error", result)
        self.assertEqual(
            self.request("POST", f"/api/days/{start['day_id']}/finish", {})[0], 200
        )
        status, result, _ = self.request(
            "POST", "/api/days",
            {"day_id": str(uuid4()), "started_at": "0001-01-01T00:00:00+01:00"},
        )
        self.assertEqual(status, 400)
        self.assertIn("error", result)

    def test_closed_brew_day_has_a_real_client_download(self):
        import csv
        import io
        import zipfile
        from cbpi4_BrewScribe.summary import SummaryManager
        from cbpi4_BrewScribe.temperature_logs import TemperatureLogs

        logs = Path(self.temp.name) / "existing-logs"
        logs.mkdir()
        source = logs / "sensor_BK.log"
        before = b"2026-10-25 12:00:00.000,140.0\n"
        during = b"2026-10-25 13:00:00.000,150.0\n1970-01-01 00:01:00.000,151.0\n"
        source.write_bytes(before)
        store = self.server.service.store
        self.server.service.summaries = SummaryManager(
            store, store.path.with_suffix(".archives"),
            TemperatureLogs(logs, [{"sensor_id": "BK", "unit": "f"}]),
        )
        start = {"day_id": str(uuid4()), "started_at": "2026-10-25T20:00:00Z"}
        self.assertEqual(self.request("POST", "/api/days", start)[0], 200)
        source.write_bytes(before + during)
        path = f"/api/days/{start['day_id']}"
        status, closed, _ = self.request("POST", path + "/finish", {})
        self.assertEqual(status, 200)
        source.write_bytes(before + during + b"2026-10-25 14:00:00.000,180.0\n")
        status, payload, headers = self.request("GET", closed["summary"]["download_url"])
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/zip")
        self.assertIn("attachment;", headers["Content-Disposition"])
        self.assertEqual(len(payload), int(headers["Content-Length"]))
        with zipfile.ZipFile(io.BytesIO(payload)) as bundle:
            self.assertIn("summary.html", bundle.namelist())
            expected_report = bundle.read("summary.html")
            expected_csv = bundle.read("temperatures.csv")
            rows = list(csv.DictReader(io.StringIO(bundle.read("temperatures.csv").decode())))
            self.assertEqual([float(row["temperature"]) for row in rows], [150, 151])
        self.assertIn("2026-10-25%2020-00-00%20UTC", headers["Content-Disposition"])
        status, report, headers = self.request("GET", closed["summary"]["view_url"])
        self.assertEqual(status, 200)
        self.assertEqual(report, expected_report)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Content-Disposition", headers)
        self.assertIn("frame-ancestors 'self'", headers["Content-Security-Policy"])
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        status, csv_content, headers = self.request("GET", path + "/summary/temperatures.csv")
        self.assertEqual(status, 200)
        self.assertEqual(csv_content, expected_csv)
        self.assertEqual(headers["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attachment;", headers["Content-Disposition"])
        self.assertIn("BrewScribe%20temperatures.csv", headers["Content-Disposition"])
        self.assertIn("2026-10-25%2020-00-00%20UTC", headers["Content-Disposition"])
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_download_open_failure_returns_an_explicit_retryable_response(self):
        from cbpi4_BrewScribe.summary import Download

        missing = Path(self.temp.name) / "missing.zip"
        with patch.object(
            self.server.service, "handle",
            return_value=(200, Download(missing, "application/zip", "summary.zip")),
        ), self.assertLogs("cbpi4_BrewScribe.__main__", level="ERROR"):
            status, value, _ = self.request("GET", "/api/days/example/summary/download")
        self.assertEqual(status, 503)
        self.assertIn("retry", value["error"])

    def test_dashboard_and_offline_assets_are_served_without_exposing_other_files(self):
        status, page, headers = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Finish brew day", page)
        self.assertIn(b"Download summary ZIP", page)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        for path in ("/app.js", "/storage.js", "/math.js", "/service-worker.js", "/style.css"):
            status, content, _ = self.request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertTrue(content)
        self.assertEqual(self.request("GET", "/../store.py")[0], 404)
        self.assertEqual(self.request("GET", "/store.py")[0], 404)

if __name__ == "__main__":
    unittest.main()
