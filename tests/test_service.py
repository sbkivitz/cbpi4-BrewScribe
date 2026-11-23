import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = BrewDayStore(Path(self.temp.name) / "brewday.sqlite3")
        self.service = BrewDayService(self.store)
        self.start = {
            "day_id": str(uuid4()),
            "started_at": "2026-10-25T13:00:00-07:00",
        }
        self.status, result = self.service.handle("POST", "/api/days", self.start)
        self.day = result["day"]
        self.path = f"/api/days/{self.day['day_id']}"

    def entry(self, kind="volume", data=None):
        return {
            "entry_id": str(uuid4()), "kind": kind,
            "occurred_at": "2026-10-25T20:00:00Z", "source_id": "browser-one",
            "data": {"vessel": "BK", "value": 5.0, "unit": "us_gal"} if data is None else data,
        }

    def assert_error(self, status, method, path, body=None):
        with self.assertRaises(APIError) as caught:
            self.service.handle(method, path, body)
        self.assertEqual(caught.exception.status, status)

    def test_start_is_retry_safe_even_if_the_response_was_lost(self):
        _, replay = self.service.handle("POST", "/api/days", self.start)
        self.assertEqual(replay["day"], self.day)
        self.assertEqual(len(self.store.list_days()), 1)

    def test_conflicting_start_is_not_silently_attached_to_the_open_day(self):
        self.assert_error(
            409, "POST", "/api/days",
            {"day_id": str(uuid4()), "started_at": self.start["started_at"]},
        )

    def test_changed_start_details_raise_a_conflict(self):
        self.assert_error(
            409, "POST", "/api/days", {**self.start, "name": "Different day"}
        )

    def test_null_or_nonstring_required_start_fields_cannot_bypass_idempotency(self):
        for field in ("day_id", "started_at"):
            for value in (None, "", 42, False, {}):
                with self.subTest(field=field, value=value):
                    self.assert_error(400, "POST", "/api/days", {**self.start, field: value})
        self.assertEqual(len(self.store.list_days()), 1)
        self.assertEqual(self.store.open_day().day_id, self.start["day_id"])

    def test_out_of_range_dates_are_reported_without_creating_a_record(self):
        self.service.handle("POST", self.path + "/finish", {})
        for timestamp in (
            "0001-01-01T00:00:00+01:00",
            "9999-12-31T23:59:59-01:00",
        ):
            with self.subTest(timestamp=timestamp):
                self.assert_error(
                    400, "POST", "/api/days",
                    {"day_id": str(uuid4()), "started_at": timestamp},
                )
        self.assertEqual(len(self.store.list_days()), 1)
        self.assertIsNone(self.store.open_day())

    def test_snapshot_contains_cursor_and_only_requested_new_entries(self):
        _, initial = self.service.handle("GET", self.path)
        cursor = initial["last_sequence"]
        entry = self.entry()
        _, result = self.service.handle("POST", self.path + "/entries", {"entries": [entry]})
        _, state = self.service.handle("GET", self.path + f"?after_sequence={cursor}")
        self.assertEqual(state["entries"], result["entries"])
        self.assertGreater(state["last_sequence"], cursor)
        self.assertEqual(state["entries"][0]["data"], entry["data"])

    def test_raw_hydrometer_reading_can_be_saved_without_a_guessed_correction(self):
        entry = self.entry("gravity", {
            "vessel": "BK", "instrument": "hydrometer", "value": 1.050, "scale": "sg",
        })
        _, result = self.service.handle("POST", self.path + "/entries", {"entries": [entry]})
        self.assertEqual(result["entries"][0]["data"], entry["data"])

    def test_refractometer_and_addition_and_note_can_be_saved(self):
        values = [
            self.entry("gravity", {
                "vessel": "BK", "instrument": "refractometer", "value": 12.5,
                "scale": "brix", "wort_correction_factor": 1.04,
            }),
            self.entry("addition", {
                "vessel": "BK", "name": "Water", "amount": 0.5, "unit": "us_gal",
            }),
            self.entry("note", {"text": "Sample collected before mixing"}),
        ]
        _, result = self.service.handle("POST", self.path + "/entries", {"entries": values})
        self.assertEqual(len(result["entries"]), 3)

    def test_invalid_manual_measurements_do_not_write_any_of_the_batch(self):
        invalid = [
            self.entry(data={"vessel": "BK", "value": True, "unit": "us_gal"}),
            self.entry(data={"vessel": "BK", "value": -1, "unit": "us_gal"}),
            self.entry(data={"vessel": "BK", "value": 5, "unit": "gal"}),
            self.entry(data={"vessel": "BK", "value": 5, "unit": "l", "temperature": 100}),
            self.entry(data={"vessel": "BK", "value": 5, "unit": "l", "temperature": -300, "temperature_unit": "c"}),
            self.entry("gravity", {"vessel": "BK", "instrument": "hydrometer", "value": 12, "scale": "unknown"}),
            self.entry("note", {"text": ""}),
            self.entry("sensor", {"value": 150}),
            self.entry(kind=[]),
        ]
        for value in invalid:
            with self.subTest(value=value):
                self.assert_error(
                    400, "POST", self.path + "/entries",
                    {"entries": [self.entry(), value]},
                )
        self.assertEqual(len(self.store.entries(self.day["day_id"])), 1)

    def test_all_gravity_scales_keep_the_original_value_and_instrument(self):
        for instrument in ("hydrometer", "refractometer"):
            for scale, value in (("sg", 1.05347), ("brix", 13.237), ("plato", 12.9876)):
                with self.subTest(instrument=instrument, scale=scale):
                    submitted = self.entry("gravity", {"vessel": "BK", "instrument": instrument,
                                                      "scale": scale, "value": value})
                    _, result = self.service.handle("POST", self.path + "/entries", {"entries": [submitted]})
                    self.assertEqual(result["entries"][0]["data"], submitted["data"])
                    _, retry = self.service.handle("POST", self.path + "/entries", {"entries": [submitted]})
                    self.assertEqual(result["entries"][0]["sequence"], retry["entries"][0]["sequence"])
        for bad in (-1, 101, True):
            submitted = self.entry("gravity", {"vessel": "BK", "instrument": "hydrometer",
                                              "scale": "plato", "value": bad})
            self.assert_error(400, "POST", self.path + "/entries", {"entries": [submitted]})

    def test_unknown_fields_and_spoofed_automatic_events_are_rejected(self):
        self.assert_error(400, "POST", "/api/days", {**self.start, "origin": "recipe"})
        self.assert_error(400, "POST", "/api/days", {**self.start, "unknown": 1})
        self.assert_error(400, "POST", self.path + "/finish", {"reason": "clean_shutdown"})

    def test_whirlfloc_cannot_bypass_tablet_identity_through_hops_or_weight_units(self):
        before = len(self.store.entries(self.day["day_id"]))
        for name, unit, kind in [
            ("Whirlfloc", "g", "hops"), ("Whirfloc", "oz", "hops"),
            ("Whirlfloc", "g", "fining"), ("Whirlfloc", "tablet", "water"),
        ]:
            with self.subTest(name=name, unit=unit, kind=kind):
                record = self.entry("addition", {"vessel": "BK", "name": name, "amount": 1,
                                                  "unit": unit, "addition_type": kind})
                self.assert_error(400, "POST", self.path + "/entries", {"entries": [record]})
        self.assertEqual(len(self.store.entries(self.day["day_id"])), before)
        valid = self.entry("addition", {"vessel": "BK", "name": "Whirlfloc", "amount": .5,
                                        "unit": "tablet", "addition_type": "fining"})
        self.assertEqual(self.service.handle("POST", self.path + "/entries", {"entries": [valid]})[0], 200)

    def test_unchanged_legacy_fining_retries_are_not_revalidated_or_rewritten(self):
        legacy = self.entry("addition", {"vessel": "BK", "name": "Citra", "amount": 1,
                                         "unit": "g", "addition_type": "hops"})
        self.service.handle("POST", self.path + "/entries", {"entries": [legacy]})
        legacy["data"]["name"] = "Whirlfloc"
        # Represents a record already accepted by an older version.
        with self.store._connection(write=True) as db:
            db.execute("UPDATE entries SET data=? WHERE entry_id=?",
                       (json.dumps(legacy["data"], sort_keys=True, separators=(",", ":")), legacy["entry_id"]))
        _, retry = self.service.handle("POST", self.path + "/entries", {"entries": [legacy]})
        self.assertEqual(retry["entries"][0]["data"], legacy["data"])
        changed = {**legacy, "data": {**legacy["data"], "amount": 2}}
        self.assert_error(409, "POST", self.path + "/entries", {"entries": [changed]})
        self.assertEqual(len([entry for entry in self.store.entries(self.day["day_id"])
                              if entry.entry_id == legacy["entry_id"]]), 1)

    def test_missing_and_invalid_records_return_explicit_errors(self):
        self.assert_error(404, "GET", "/api/days/" + str(uuid4()))
        self.assert_error(400, "GET", "/api/days/not-a-uuid")
        self.assert_error(404, "GET", "/api/unrecognized")
        self.assert_error(405, "GET", self.path + "/finish")

    def test_bad_cursor_and_batch_shapes_are_rejected(self):
        self.assert_error(400, "GET", self.path + "?after_sequence=-1")
        self.assert_error(400, "GET", self.path + "?after_sequence=0&after_sequence=1")
        self.assert_error(400, "GET", self.path + "?unknown=1")
        self.assert_error(400, "GET", self.path + "?after_sequence=9223372036854775808")
        _, state = self.service.handle(
            "GET", self.path + "?after_sequence=9223372036854775807"
        )
        self.assertEqual(state["entries"], [])
        for entries in ([], {}, [self.entry()] * 201):
            self.assert_error(400, "POST", self.path + "/entries", {"entries": entries})

    def test_summary_download_passes_one_explicit_display_time_zone(self):
        with patch.object(self.service.summaries, "download", return_value={"download": True}) as download:
            status, response = self.service.handle(
                "GET", self.path + "/summary/download?time_zone=America%2FLos_Angeles",
            )
            self.assertEqual((status, response), (200, {"download": True}))
            download.assert_called_once_with(self.day["day_id"], time_zone="America/Los_Angeles",
                                             clock_format="24-hour")
        with patch.object(self.service.summaries, "download", return_value={"download": True}) as download:
            self.service.handle("GET", self.path + "/summary/download")
            download.assert_called_once_with(self.day["day_id"], time_zone="UTC", clock_format="24-hour")

    def test_the_report_follows_craftbeerpis_clock_setting_as_it_is_when_asked_for(self):
        for settings, expected in (
            (lambda: {"temperature_unit": "f", "clock_format": "12-hour"}, "12-hour"),
            (lambda: {"temperature_unit": "f", "clock_format": "24-hour"}, "24-hour"),
            (lambda: {"temperature_unit": "f"}, "24-hour"), (lambda: {"clock_format": "12-Hour"}, "24-hour"),
            (lambda: {"temperature_unit": "f", "clock_format": "noon"}, "24-hour"), (None, "24-hour"),
        ):
            self.service.settings = settings
            for route in ("download", "view"):
                with self.subTest(expected=expected, route=route), \
                        patch.object(self.service.summaries, route, return_value={"report": True}) as called:
                    self.service.handle("GET", f"{self.path}/summary/{route}")
                    called.assert_called_once_with(self.day["day_id"], time_zone="UTC", clock_format=expected)

        def unreadable():
            raise OSError("CraftBeerPi can't be reached")

        self.service.settings = unreadable
        with patch.object(self.service.summaries, "view", return_value={"report": True}) as view, \
                self.assertLogs("cbpi4_BrewScribe.service", level="ERROR"):
            self.service.handle("GET", f"{self.path}/summary/view")
        view.assert_called_once_with(self.day["day_id"], time_zone="UTC", clock_format="24-hour")

    def test_summary_download_rejects_ambiguous_or_empty_zone_queries(self):
        with patch.object(self.service.summaries, "download") as download:
            for query in ("?time_zone=", "?time_zone=UTC&time_zone=America%2FLos_Angeles",
                          "?zone=UTC", "?time_zone=" + "x" * 129):
                with self.subTest(query=query):
                    self.assert_error(400, "GET", self.path + "/summary/download" + query)
            download.assert_not_called()

    def test_finished_day_accepts_late_entries_without_reopening(self):
        self.service.handle("POST", self.path + "/finish", {})
        self.service.handle("POST", self.path + "/entries", {"entries": [self.entry()]})
        _, result = self.service.handle("GET", self.path)
        self.assertEqual(result["day"]["status"], "finished")
        self.assertEqual(len(result["entries"]), 3)


if __name__ == "__main__":
    unittest.main()
