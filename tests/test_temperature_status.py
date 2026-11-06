import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore
from cbpi4_BrewScribe.summary import SummaryManager
from cbpi4_BrewScribe.temperature_logs import TemperatureLogs


class TemperatureStatusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.logs = self.root / "logs"
        self.logs.mkdir()
        self.path = self.logs / "sensor_BK.log"
        self.path.write_text("before start,140\n", encoding="utf-8")
        self.store = BrewDayStore(self.root / "test.sqlite3")
        self.reader = TemperatureLogs(self.logs, [{"sensor_id": "BK", "label": "Boil kettle", "unit": "f"}])
        self.summaries = SummaryManager(self.store, self.root / "archives", self.reader)
        self.service = BrewDayService(self.store, self.summaries)
        self.day_id = str(uuid4())

    def status(self, day_id=None):
        return self.service.handle("GET", "/api/temperature-status" +
                                   (f"?day_id={day_id}" if day_id else ""))[1]

    def start(self):
        self.summaries.start_day(day_id=self.day_id, started_at="2026-11-06T16:00:00Z")

    def test_preflight_names_real_selected_logs_without_claiming_new_brew_data(self):
        result = self.status()
        self.assertEqual(result["state"], "available")
        self.assertEqual(result["sources"][0]["label"], "Boil kettle")
        self.assertFalse(result["sources"][0]["has_new_bytes"])
        self.assertNotIn(str(self.logs), json.dumps(result))

    def test_absent_sensor_file_is_explicit_not_success_shaped(self):
        self.path.unlink()
        result = self.status()
        self.assertEqual(result["state"], "unavailable")
        self.assertFalse(result["sources"][0]["available"])
        self.assertTrue(result["warnings"])

    def test_missing_directory_is_explicit(self):
        self.path.unlink()
        self.logs.rmdir()
        self.assertEqual(self.status()["state"], "unavailable")

    def test_no_sensor_selection_is_not_configured(self):
        self.reader.sensors.clear()
        result = self.status()
        self.assertFalse(result["configured"])
        self.assertEqual(result["state"], "not_configured")
        self.assertTrue(result["warnings"])

    def test_waits_until_new_bytes_exist_for_the_actual_brew(self):
        self.start()
        self.assertEqual(self.status(self.day_id)["state"], "waiting")
        with self.path.open("a", encoding="utf-8") as output:
            output.write("actual interval,151\n")
        result = self.status(self.day_id)
        self.assertEqual(result["state"], "available")
        self.assertTrue(result["sources"][0]["has_new_bytes"])

    def test_current_configuration_cannot_rebind_an_open_brew(self):
        self.start()
        self.reader.sensors.clear()
        self.assertEqual(self.status()["state"], "not_configured")
        self.assertEqual(self.status(self.day_id)["sources"][0]["sensor_id"], "BK")

    def test_lost_starting_segment_is_reported_before_finish(self):
        self.start()
        self.path.rename(self.logs / "unretained-old-file")
        self.path.write_text("replacement interval,151\n", encoding="utf-8")
        result = self.status(self.day_id)
        self.assertEqual(result["state"], "warning")
        self.assertFalse(result["sources"][0]["starting_interval_retained"])

    def test_unknown_temperature_unit_is_not_claimed_as_verified(self):
        self.reader.sensors[0]["unit"] = "unknown"
        result = self.status()
        self.assertEqual(result["state"], "warning")
        self.assertEqual(result["sources"][0]["unit"], "unknown")

    def test_status_is_read_only_and_does_not_create_archives(self):
        self.start()
        before = self.store.snapshot(self.day_id)
        boundaries = self.store.temperature_boundaries(self.day_id)
        self.status(self.day_id)
        self.assertEqual(self.store.snapshot(self.day_id), before)
        self.assertEqual(self.store.temperature_boundaries(self.day_id), boundaries)
        self.assertFalse((self.root / "archives").exists())

    def test_finished_day_status_cannot_include_later_live_points(self):
        self.start()
        self.summaries.finish_day(self.day_id, "manual")
        with self.assertRaises(APIError) as caught:
            self.status(self.day_id)
        self.assertEqual(caught.exception.status, 409)

    def test_unsupported_method_and_queries_are_rejected(self):
        for method, route, expected in [
            ("POST", "/api/temperature-status", 405),
            ("GET", "/api/temperature-status?unexpected=1", 400),
            ("GET", f"/api/temperature-status?day_id={self.day_id}&day_id={self.day_id}", 400),
            ("GET", "/api/temperature-status?day_id=", 400),
            ("GET", f"/api/temperature-status?day_id={self.day_id}", 404),
        ]:
            with self.subTest(route=route), self.assertRaises(APIError) as caught:
                self.service.handle(method, route, {})
            self.assertEqual(caught.exception.status, expected)
