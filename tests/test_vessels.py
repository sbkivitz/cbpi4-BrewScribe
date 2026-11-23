import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from cbpi4_BrewScribe.host import ReadOnlyCraftBeerPi, vessel_list
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore
from cbpi4_BrewScribe.summary import SummaryManager


class VesselTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = BrewDayStore(Path(self.temp.name) / "brewday.sqlite3")
        self.configured = [{"id": "kettle-one", "name": "Boil Kettle"}]
        self.service = BrewDayService(self.store, vessels=lambda: self.configured)

    def test_only_live_ids_and_names_are_exposed(self):
        self.configured.append({"id": "kettle-two", "name": "HLT", "heater": "not-needed"})
        self.assertEqual(self.service.handle("GET", "/api/vessels"), (200, {"vessels": [
            {"id": "kettle-one", "name": "Boil Kettle"}, {"id": "kettle-two", "name": "HLT"},
        ]}))
        self.configured[0]["name"] = "Renamed kettle"
        self.assertEqual(self.service.handle("GET", "/api/vessels")[1]["vessels"][-1],
                         {"id": "kettle-one", "name": "Renamed kettle"})
        self.configured.clear()
        self.assertEqual(self.service.handle("GET", "/api/vessels")[1], {"vessels": []})

    def test_temperature_setting_is_host_owned_minimal_and_never_guessed(self):
        supplied = {"temperature_unit": "f", "unrelated": "not-exposed"}
        self.service.settings = lambda: supplied
        self.assertEqual(self.service.handle("GET", "/api/settings"),
                         (200, {"temperature_unit": "f", "clock_format": "24-hour"}))
        supplied["temperature_unit"] = "c"
        self.assertEqual(self.service.handle("GET", "/api/settings")[1],
                         {"temperature_unit": "c", "clock_format": "24-hour"})
        for invalid in (None, {}, {"temperature_unit": "F"}, {"temperature_unit": "unknown"}):
            self.service.settings = lambda: invalid
            with self.assertLogs("cbpi4_BrewScribe.service", level="ERROR"):
                with self.assertRaises(APIError) as caught:
                    self.service.handle("GET", "/api/settings")
            self.assertEqual(caught.exception.status, 503)
        self.service.settings = None
        for method, route, status in (
            ("GET", "/api/settings", 503), ("POST", "/api/settings", 405),
            ("GET", "/api/settings?unit=f", 400),
        ):
            with self.assertRaises(APIError) as caught:
                self.service.handle(method, route)
            self.assertEqual(caught.exception.status, status)

    def test_clock_setting_is_12_or_24_hour_and_24_hour_unless_craftbeerpi_says_otherwise(self):
        for clock, expected in (("12-hour", "12-hour"), ("24-hour", "24-hour"), ("12-HOUR", "24-hour"),
                                ("24-Hour", "24-hour"), (" 12-hour", "24-hour"), (None, "24-hour"), ("", "24-hour"),
                                ("12h", "24-hour"), ("noon", "24-hour"), (12, "24-hour")):
            with self.subTest(clock=clock):
                self.service.settings = lambda clock=clock: {"temperature_unit": "f", "clock_format": clock}
                self.assertEqual(self.service.handle("GET", "/api/settings")[1],
                                 {"temperature_unit": "f", "clock_format": expected})

    def test_local_harness_reads_host_units_with_get_and_does_not_expose_config(self):
        host = ReadOnlyCraftBeerPi("http://127.0.0.1:8000")
        for unit in ("F", "C"):
            with patch.object(host, "get", return_value={
                "TEMP_UNIT": {"value": unit}, "unrelated": {"value": "not-exposed"},
            }) as get:
                self.assertEqual(host.settings(), {"temperature_unit": unit.lower(), "clock_format": "24-hour"})
            get.assert_called_once_with("/config/")
        for setting in (None, "F", {}, {"value": "unknown"}):
            with patch.object(host, "get", return_value={"TEMP_UNIT": setting}):
                with self.assertRaises(ValueError):
                    host.settings()

    def test_local_harness_reads_craftbeerpis_clock_setting_and_24_hour_without_one(self):
        host = ReadOnlyCraftBeerPi("http://127.0.0.1:8010")
        missing = object()
        for clock, expected in (({"value": "12-hour"}, "12-hour"), ({"value": "24-hour"}, "24-hour"),
                                ({"value": "12-HOUR"}, "24-hour"), (missing, "24-hour"), ({}, "24-hour"),
                                ({"value": None}, "24-hour"), ({"value": "13-hour"}, "24-hour"),
                                ("12-hour", "24-hour")):
            config = {"TEMP_UNIT": {"value": "F"}, **({} if clock is missing else {"CLOCK_FORMAT": clock})}
            with self.subTest(clock=clock), patch.object(host, "get", return_value=config):
                self.assertEqual(host.settings(), {"temperature_unit": "f", "clock_format": expected})

    def test_missing_connection_or_invalid_configuration_is_not_a_fake_default_list(self):
        with self.assertRaises(APIError) as caught:
            BrewDayService(self.store).handle("GET", "/api/vessels")
        self.assertEqual(caught.exception.status, 503)
        for invalid in (None, {}, [None], [{"id": "", "name": "BK"}],
                        [{"id": "one", "name": "BK"}] * 2):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    vessel_list(invalid)
        self.configured[0]["name"] = ""
        with self.assertLogs("cbpi4_BrewScribe.service", level="ERROR"):
            with self.assertRaises(APIError) as caught:
                self.service.handle("GET", "/api/vessels")
        self.assertEqual(caught.exception.status, 503)

    def test_vessel_id_and_original_label_survive_rename_and_offline_late_upload(self):
        day = self.store.start_day()
        for kind, data in (
            ("volume", {"value": 5, "unit": "us_gal"}),
            ("gravity", {"value": 1.060, "instrument": "hydrometer", "scale": "sg"}),
            ("addition", {"amount": 1, "unit": "us_gal", "name": "Water"}),
        ):
            entry = {
                "entry_id": str(uuid4()), "kind": kind, "occurred_at": "2026-10-29T21:00:00Z",
                "source_id": "browser", "data": {"vessel": "Boil Kettle", "vessel_id": "kettle-one", **data},
            }
            self.configured.clear()
            _, result = self.service.handle("POST", f"/api/days/{day.day_id}/entries", {"entries": [entry]})
            self.assertEqual(result["entries"][0]["data"], entry["data"])
            entry["entry_id"] = str(uuid4())
            entry["data"]["vessel_id"] = ""
            with self.assertRaises(APIError):
                self.service.handle("POST", f"/api/days/{day.day_id}/entries", {"entries": [entry]})

    def test_summary_flow_uses_ids_instead_of_current_or_duplicate_labels(self):
        day = self.store.start_day()
        from cbpi4_BrewScribe.store import Entry
        clock = str(uuid4())
        entries = self.store.append(day.day_id, [
            Entry(str(uuid4()), "volume", "2026-10-29T21:00:00Z", "browser",
                  {"vessel": name, "vessel_id": identity, "value": value, "unit": "l"},
                  {"clock_id": clock, "monotonic_ms": ms})
            for name, identity, value, ms in (
                ("BK", "one", 5, 60000), ("Renamed", "one", 6, 120000),
                ("Renamed", "two", 100, 180000),
            )
        ])
        calculations, warnings = SummaryManager._calculations(entries)
        self.assertEqual(len(calculations), 1)
        self.assertEqual(calculations[0]["vessel_id"], "one")
        self.assertEqual(calculations[0]["vessel"], "Renamed")
        self.assertEqual(warnings, [])

    def test_local_harness_reads_only_the_host_kettle_endpoint(self):
        host = ReadOnlyCraftBeerPi("http://127.0.0.1:8000/")
        with patch.object(host, "get", return_value={"data": self.configured}) as get:
            self.assertEqual(host.vessels(), self.configured)
        get.assert_called_once_with("/kettle/")
        for url in ("https://example.com", "http://localhost:8000/kettle",
                    "http://user:password@localhost", "http://localhost?x=1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                ReadOnlyCraftBeerPi(url)

    def test_canonical_kettle_route_works_without_allowing_redirects(self):
        hits = []
        configured = self.configured

        class HostHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if self.path == "/kettle/":
                    body = json.dumps({"data": configured}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(302)
                    self.send_header("Location", "/kettle/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()

            def log_message(self, *_args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), HostHandler) as server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                host = ReadOnlyCraftBeerPi(f"http://127.0.0.1:{server.server_port}")
                self.assertEqual(host.vessels(), configured)
                with self.assertRaisesRegex(ValueError, "does not follow redirects"):
                    host.get("/kettle")
                self.assertEqual(hits, ["/kettle/", "/kettle"])
            finally:
                server.shutdown()
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive())


if __name__ == "__main__":
    unittest.main()
