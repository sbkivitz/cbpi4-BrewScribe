import copy
import csv
import html
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from types import SimpleNamespace

from cbpi4_BrewScribe import __version__
from cbpi4_BrewScribe.assets import Asset
from cbpi4_BrewScribe.report import display_zone
from cbpi4_BrewScribe.report_data import build, observed_recipe_names
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore
from cbpi4_BrewScribe.summary import SummaryError, SummaryManager, download_disposition, _download_filename
from cbpi4_BrewScribe.temperature_logs import TemperatureLogs


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.logs = self.root / "source"
        self.logs.mkdir()
        self.active = self.logs / "sensor_BK.log"
        self.active.write_bytes(b"2026-10-25 12:00:00.000,140.0\n")
        self.store = BrewDayStore(
            self.root / "brewday.sqlite3",
            clock=lambda: datetime(1970, 1, 1, tzinfo=timezone.utc),
        )
        self.reader = TemperatureLogs(
            self.logs, [{"sensor_id": "BK", "label": "Boil kettle", "unit": "f"}]
        )
        self.summaries = SummaryManager(self.store, self.root / "archives", self.reader)
        self.service = BrewDayService(self.store, self.summaries)
        self.start = {"day_id": str(uuid4()), "started_at": "2026-10-25T19:00:00Z"}
        _, response = self.service.handle("POST", "/api/days", self.start)
        self.day_id = response["day"]["day_id"]
        self.path = f"/api/days/{self.day_id}"

    def append(self, text):
        with self.active.open("ab") as output:
            output.write(text.encode("utf-8"))

    def close(self):
        return self.service.handle("POST", self.path + "/finish", {})[1]

    def bundle(self):
        _, download = self.service.handle("GET", self.path + "/summary/download")
        with zipfile.ZipFile(download.path) as bundle:
            values = {name: bundle.read(name) for name in bundle.namelist()}
            dates = [item.date_time for item in bundle.infolist()]
        return values, dates

    def test_finished_report_view_matches_the_archive_without_changing_records(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        self.close()
        before = self.store.snapshot(self.day_id, include_clock_observations=True)
        self.service.settings = lambda: {"temperature_unit": "f", "clock_format": "12-hour"}
        status, view = self.service.handle(
            "GET", self.path + "/summary/view?time_zone=America%2FLos_Angeles",
        )
        self.assertEqual(status, 200)
        self.assertIsInstance(view, Asset)
        self.assertEqual(view.content_type, "text/html; charset=utf-8")
        self.assertEqual(view.cache_control, "no-store")
        self.assertIn("frame-ancestors 'self'", view.content_security_policy)
        self.assertIn("default-src 'none'", view.content_security_policy)
        self.assertIn("font-src data:", view.content_security_policy)
        self.assertIn("img-src data:", view.content_security_policy)
        download = self.summaries.download(self.day_id, "America/Los_Angeles", "12-hour")
        with zipfile.ZipFile(download.path) as bundle:
            self.assertEqual(view.content, bundle.read("summary.html"))
        self.assertIn(b"Sun 25 Oct 2026", view.content)
        self.assertIn(b"12:00 PM", view.content)
        self.assertNotIn(b"<script", view.content.lower())
        self.assertEqual(before, self.store.snapshot(self.day_id, include_clock_observations=True))

    def test_report_view_requires_a_finished_day_and_valid_single_time_zone(self):
        with self.assertRaises(APIError) as active:
            self.service.handle("GET", self.path + "/summary/view")
        self.assertEqual(active.exception.status, 409)
        self.close()
        for query in ["?time_zone=NoSuch/Zone", "?time_zone=UTC&time_zone=UTC", "?other=UTC"]:
            with self.subTest(query=query), self.assertRaises(APIError) as invalid:
                self.service.handle("GET", self.path + "/summary/view" + query)
            self.assertEqual(invalid.exception.status, 400)
        with self.assertRaises(APIError) as writing:
            self.service.handle("POST", self.path + "/summary/view", {})
        self.assertEqual(writing.exception.status, 405)

    def test_download_filename_uses_recorded_name_and_brew_start_in_requested_zone(self):
        self.close()
        original = 'Crème / <Pale> IPA: "A"\r\n'
        day = self.summaries.start_day(
            day_id=str(uuid4()), started_at="2026-11-04T17:30:00Z", name=original,
        )
        self.summaries.finish_day(day.day_id, "manual")
        download = self.summaries.download(day.day_id, "America/Los_Angeles")
        self.assertEqual(download.filename, "Crème Pale IPA A - 2026-11-04 09-30-00 PST - BrewScribe.zip")
        disposition = download_disposition(download.filename)
        self.assertIn('filename="Creme Pale IPA A - ', disposition)
        self.assertIn("filename*=UTF-8''Cr%C3%A8me%20Pale%20IPA%20A", disposition)
        self.assertNotIn("\r", disposition)
        self.assertNotIn("\n", disposition)
        self.assertEqual(self.store.get_day(day.day_id).name, original)
        self.assertEqual(self.summaries.download(day.day_id, "America/Los_Angeles"), download)
        utc = self.summaries.download(day.day_id, "UTC")
        self.assertIn("2026-11-04 17-30-00 UTC", utc.filename)

    def test_download_disposition_rejects_header_and_path_characters(self):
        for name in ["", "bad\r\nX-Header: yes.zip", 'bad"name.zip', "parent/name.zip", "parent\\name.zip"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                download_disposition(name)

    def test_extreme_start_filename_uses_labelled_utc_without_changing_archived_records(self):
        self.close()
        for started, zone, stamp in [
            ("0001-01-01T00:00:00Z", "America/Los_Angeles", "0001-01-01 00-00-00 UTC"),
            ("9999-12-31T23:59:59Z", "Pacific/Kiritimati", "9999-12-31 23-59-59 UTC"),
        ]:
            with self.subTest(started=started, zone=zone):
                day = self.summaries.start_day(
                    day_id=str(uuid4()), started_at=started, name="Recorded clock limit",
                )
                self.summaries.finish_day(day.day_id, "manual")
                before = self.store.snapshot(day.day_id, include_clock_observations=True)
                download = self.summaries.download(day.day_id, zone)
                self.assertEqual(download.filename, f"Recorded clock limit - {stamp} - BrewScribe.zip")
                original_zip = download.path.read_bytes()
                with zipfile.ZipFile(download.path) as bundle:
                    summary = json.loads(bundle.read("summary.json"))
                    self.assertEqual(summary["day"]["started_at"], day.started_at)
                    self.assertEqual(summary["display_time_zone"], zone)
                    original_html = bundle.read("summary.html")
                self.assertEqual(self.summaries.view(day.day_id, zone).content, original_html)
                self.assertEqual(download.path.read_bytes(), original_zip)
                self.assertEqual(before, self.store.snapshot(day.day_id, include_clock_observations=True))
                self.assertEqual(self.store.get_day(day.day_id).started_at, day.started_at)

    def test_filename_keeps_dst_labels_and_does_not_hide_other_conversion_errors(self):
        zone = display_zone("America/Los_Angeles")
        for started, label in [
            ("2026-11-01T08:30:00Z", "2026-11-01 01-30-00 PDT"),
            ("2026-11-01T09:30:00Z", "2026-11-01 01-30-00 PST"),
        ]:
            with self.subTest(started=started):
                day = SimpleNamespace(name="DST brew", started_at=started)
                self.assertEqual(_download_filename(day, zone), f"DST brew - {label} - BrewScribe.zip")
        with self.assertRaises(TypeError):
            _download_filename(SimpleNamespace(name="Brew", started_at="2026-11-04T17:30:00Z"), object())

    def test_corrupt_archived_report_view_is_an_explicit_storage_error(self):
        self.close()
        download = self.summaries.download(self.day_id)
        download.path.write_bytes(b"not a ZIP")
        with self.assertRaises(SummaryError):
            self.summaries.view(self.day_id)

    def test_temperature_csv_is_the_exact_frozen_archive_with_a_readable_filename(self):
        self.append("2026-10-25 13:01:00.000,150.0\n1970-01-01 00:01:00.000,151.0\n")
        self.close()
        issued = self.summaries.download(self.day_id)
        with zipfile.ZipFile(issued.path) as bundle:
            archived = bundle.read("temperatures.csv")
        original_zip = issued.path.read_bytes()
        before = self.store.snapshot(self.day_id, include_clock_observations=True)
        self.append("2026-10-25 14:01:00.000,180.0\n")
        status, download = self.service.handle(
            "GET", self.path + "/summary/temperatures.csv?time_zone=America%2FLos_Angeles",
        )
        self.assertEqual(status, 200)
        self.assertEqual(download.content_type, "text/csv; charset=utf-8")
        self.assertIn("2026-10-25 12-00-00 PDT", download.filename)
        self.assertTrue(download.filename.endswith("BrewScribe temperatures.csv"))
        self.assertEqual(download.path.read_bytes(), archived)
        self.assertNotIn(b"180.0", archived)
        self.assertEqual(issued.path.read_bytes(), original_zip)
        self.assertEqual(before, self.store.snapshot(self.day_id, include_clock_observations=True))

    def test_temperature_csv_uses_unicode_safety_and_the_same_extreme_date_fallback(self):
        self.close()
        original = 'Crème / IPA: "A"\r\n'
        day = self.summaries.start_day(
            day_id=str(uuid4()), started_at="0001-01-01T00:00:00Z", name=original,
        )
        self.append("1970-01-01 00:01:00.000,150.0\n")
        self.summaries.finish_day(day.day_id, "manual")
        download = self.summaries.temperature_csv(day.day_id, "America/Los_Angeles")
        self.assertEqual(download.filename, "Crème IPA A - 0001-01-01 00-00-00 UTC - BrewScribe temperatures.csv")
        self.assertIn("filename*=UTF-8''Cr%C3%A8me%20IPA%20A", download_disposition(download.filename))
        self.assertEqual(self.store.get_day(day.day_id).name, original)
        self.assertEqual(self.store.get_day(day.day_id).started_at, day.started_at)

    def test_temperature_csv_reports_active_missing_and_corrupt_archives_explicitly(self):
        with self.assertRaises(APIError) as active:
            self.service.handle("GET", self.path + "/summary/temperatures.csv")
        self.assertEqual(active.exception.status, 409)
        self.close()
        with self.assertRaises(APIError) as empty:
            self.service.handle("GET", self.path + "/summary/temperatures.csv")
        self.assertEqual(empty.exception.status, 404)
        self.assertIn("No archived temperature rows", str(empty.exception))
        with self.assertRaises(APIError) as missing:
            self.service.handle("GET", f"/api/days/{uuid4()}/summary/temperatures.csv")
        self.assertEqual(missing.exception.status, 404)
        folder = self.summaries._folder(self.day_id)
        (folder / "temperatures.csv").write_bytes(b"tampered")
        with self.assertLogs("cbpi4_BrewScribe.service", level="ERROR"), self.assertRaises(APIError) as corrupt:
            self.service.handle("GET", self.path + "/summary/temperatures.csv")
        self.assertEqual(corrupt.exception.status, 503)

    def test_temperature_csv_rejects_bad_queries_and_writes(self):
        self.close()
        for query in ["?time_zone=NoSuch/Zone", "?time_zone=UTC&time_zone=UTC", "?other=UTC"]:
            with self.subTest(query=query), self.assertRaises(APIError) as invalid:
                self.service.handle("GET", self.path + "/summary/temperatures.csv" + query)
            self.assertEqual(invalid.exception.status, 400)
        with self.assertRaises(APIError) as writing:
            self.service.handle("POST", self.path + "/summary/temperatures.csv", {})
        self.assertEqual(writing.exception.status, 405)

    def test_volume_spot_checks_show_actual_change_and_interval_not_a_runoff_rate(self):
        for milliseconds, stages in [(2134, ("post_boil", "transfer")), (2134, ("boil", "boil")), (120000, ("pre_boil", "post_boil"))]:
            clock_id = str(uuid4())
            entries = [
                SimpleNamespace(kind="volume", entry_id=str(i), sequence=i, timing={"source_clock": {"clock_id": clock_id, "monotonic_ms": ms}},
                    data={"vessel": "Boil Kettle", "vessel_id": "bk", "value": volume, "unit": "l", "measurement_stage": stage})
                for i, (ms, volume, stage) in enumerate(zip((0, milliseconds), (21.125, 20.5), stages))
            ]
            original = json.dumps([e.data for e in entries], sort_keys=True)
            calculations, warnings = SummaryManager._calculations(entries)
            self.assertEqual(warnings, [])
            change = calculations[0]
            self.assertEqual(change["kind"], "volume_change")
            self.assertEqual(change["volume_change"], -.625)
            self.assertEqual(change["elapsed_minutes"], milliseconds / 60000)
            self.assertNotIn("rate_per_minute", change)
            self.assertEqual(json.dumps([e.data for e in entries], sort_keys=True), original)

    def test_sample_temperature_slips_are_flagged_without_changing_raw_data(self):
        entries = [SimpleNamespace(kind=kind, sequence=i, data={"temperature": temperature, "temperature_unit": unit})
            for i, (kind, temperature, unit) in enumerate([("ph", 23, "f"), ("gravity", 64, "c"), ("ph", 23, "c")])]
        calculations, warnings = SummaryManager._calculations(entries)
        self.assertEqual(calculations, [])
        self.assertEqual(len(warnings), 2)
        self.assertIn("23 F", warnings[0])
        self.assertIn("64 C", warnings[1])
        self.assertEqual(entries[0].data["temperature"], 23)

    def test_returning_to_a_stage_does_not_bridge_an_intervening_different_stage(self):
        clock = str(uuid4())
        entries = [
            SimpleNamespace(kind="volume", entry_id=str(i), sequence=i,
                timing={"source_clock": {"clock_id": clock, "monotonic_ms": ms}},
                data={"vessel": "Boil Kettle", "vessel_id": "bk", "unit": "us_gal",
                      "value": volume, "measurement_stage": stage})
            for i, (ms, volume, stage) in enumerate([
                (0, 6.4, "pre_boil"), (1000, 6.2, "boil"), (65000, 6.15, "pre_boil"),
            ])
        ]
        calculations, warnings = SummaryManager._calculations(entries)
        self.assertEqual(warnings, [])
        self.assertEqual([c["entry_ids"] for c in calculations], [["0", "1"], ["1", "2"]])
        self.assertTrue(all(c["kind"] == "volume_change" and "rate_per_minute" not in c
                            for c in calculations))

    def test_summary_keeps_every_adjacent_volume_interval_and_earlier_runoff_rate(self):
        readings = [(0, 5, "first_runnings"), (67335, 12, "first_runnings"),
                    (120000, 24, "pre_boil"), (180000, 26, "boil"),
                    (240000, 23, "post_boil"), (300000, 21, "transfer")]
        clock = str(uuid4())
        entries = [
            SimpleNamespace(kind="volume", entry_id=str(i), sequence=i,
                timing={"source_clock": {"clock_id": clock, "monotonic_ms": ms}},
                data={"vessel": "Boil Kettle", "vessel_id": "bk", "value": volume,
                      "unit": "l", "measurement_stage": stage})
            for i, (ms, volume, stage) in enumerate(readings)
        ]
        before = json.dumps([entry.data for entry in entries], sort_keys=True)
        calculations, warnings = SummaryManager._calculations(entries)
        self.assertEqual(warnings, [])
        self.assertEqual(len(calculations), 5)
        self.assertEqual([c["entry_ids"] for c in calculations], [[str(i), str(i+1)] for i in range(5)])
        self.assertEqual(calculations[0]["kind"], "average_volume_flow")
        self.assertAlmostEqual(calculations[0]["rate_per_minute"], 7 / (67335 / 60000))
        self.assertEqual(calculations[0]["elapsed_minutes"], 67335 / 60000)
        self.assertTrue(all(c["kind"] == "volume_change" and "rate_per_minute" not in c for c in calculations[1:]))
        for key, changed in [("unit", "us_gal"), ("basis", "temperature_corrected"), ("vessel_id", "hlt")]:
            with self.subTest(key=key):
                last = entries[-1].data.copy()
                entries[-1].data[key] = changed
                self.assertEqual(len(SummaryManager._calculations(entries)[0]), 4)
                entries[-1].data = last
        entries[-1].timing["source_clock"]["clock_id"] = str(uuid4())
        cross_reload = SummaryManager._calculations(entries)[0]
        self.assertEqual(len(cross_reload), 5)
        self.assertIsNone(cross_reload[-1]["elapsed_minutes"])
        self.assertNotIn("rate_per_minute", cross_reload[-1])
        self.assertIn("receipt order", cross_reload[-1]["assumptions"])
        self.assertEqual(json.dumps([entry.data for entry in entries], sort_keys=True), before)

    def test_reload_and_missing_timing_retain_plain_differences_not_rates(self):
        first, other = str(uuid4()), str(uuid4())
        entries = [
            SimpleNamespace(kind="volume", entry_id=str(i), sequence=i,
                timing={"source_clock": {"clock_id": clock, "monotonic_ms": ms}} if clock else None,
                data={"vessel": "Boil Kettle", "vessel_id": "bk", "unit": "l", "value": amount})
            for i, (clock, ms, amount) in enumerate([
                (first, 100000, 26), (other, 1000, 23), (first, 200000, 21), (None, 0, 20),
            ])
        ]
        before = json.dumps([vars(entry) for entry in entries], sort_keys=True)
        comparisons, warnings = SummaryManager._calculations(entries)
        self.assertEqual([c["entry_ids"] for c in comparisons], [["0", "1"], ["1", "2"], ["2", "3"]])
        self.assertEqual([c["volume_change"] for c in comparisons], [-3, -2, -1])
        self.assertTrue(all(c["kind"] == "volume_change" and c["elapsed_minutes"] is None
                            and "rate_per_minute" not in c for c in comparisons))
        self.assertTrue(any("receipt order" in warning for warning in warnings))
        self.assertEqual(json.dumps([vars(entry) for entry in entries], sort_keys=True), before)

    def test_late_receipts_keep_capture_order_within_one_browser_block(self):
        clock = str(uuid4())
        entries = [
            SimpleNamespace(kind="volume", entry_id=str(ms), sequence=i,
                timing={"source_clock": {"clock_id": clock, "monotonic_ms": ms}},
                data={"vessel": "BK", "value": amount, "unit": "l"})
            for i, (ms, amount) in enumerate([(120000, 21), (0, 26), (60000, 23)])
        ]
        comparisons, warnings = SummaryManager._calculations(entries)
        self.assertFalse(warnings)
        self.assertEqual([c["entry_ids"] for c in comparisons], [["0", "60000"], ["60000", "120000"]])
        self.assertEqual([c["rate_per_minute"] for c in comparisons], [-3, -2])

    def test_no_temperature_copy_exists_until_close(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        self.assertFalse((self.root / "archives").exists())
        boundary = self.store.temperature_boundaries(self.day_id)
        self.assertIsNotNone(boundary["start"])
        self.assertIsNone(boundary["end"])
        self.assertEqual(len(self.store.entries(self.day_id)), 1)

    def test_close_copies_only_the_batch_interval_and_preserves_clock_regressions(self):
        self.append(
            "2026-10-25 13:01:00.000,150.0\n"
            "1970-01-01 00:01:00.000,151.0\n"
            "1970-01-01 00:01:00.000,152.0\n"
        )
        closed = self.close()
        self.assertEqual(closed["summary"]["point_count"], 3)
        self.assertEqual(closed["summary"]["temperature_status"], "complete")
        files, _ = self.bundle()
        rows = list(csv.DictReader(io.StringIO(files["temperatures.csv"].decode())))
        self.assertEqual([float(row["temperature"]) for row in rows], [150, 151, 152])
        self.assertEqual([row["source_order"] for row in rows], ["1", "2", "3"])
        self.assertEqual(rows[1]["raw_timestamp"], rows[2]["raw_timestamp"])
        self.assertEqual(rows[0]["time_quality"], "source_timestamp_unverified")
        self.assertIn(b"Temperature timestamps are retained as logged", files["summary.json"])

    def test_normal_log_rotation_does_not_duplicate_old_samples_or_drop_new_ones(self):
        old_backup = self.logs / "sensor_BK.log.1"
        old_backup.write_bytes(b"2026-10-24 13:00:00.000,120.0\n")
        # A boundary captured before that backup existed would treat it as new.
        # Use a second day to establish a realistic inventory with the backup present.
        self.close()
        start = {"day_id": str(uuid4()), "started_at": self.start["started_at"]}
        _, response = self.service.handle("POST", "/api/days", start)
        day_id = response["day"]["day_id"]
        self.append("2026-10-25 13:01:00.000,150.0\n")
        os.replace(old_backup, self.logs / "sensor_BK.log.2")
        os.replace(self.active, old_backup)
        self.active.write_bytes(
            b"1970-01-01 00:01:00.000,151.0\n1970-01-01 00:02:00.000,152.0\n"
        )
        _, closed = self.service.handle("POST", f"/api/days/{day_id}/finish", {})
        self.assertEqual(closed["summary"]["point_count"], 3)
        _, download = self.service.handle("GET", f"/api/days/{day_id}/summary/download")
        with zipfile.ZipFile(download.path) as bundle:
            rows = list(csv.DictReader(io.StringIO(bundle.read("temperatures.csv").decode())))
        self.assertEqual([float(row["temperature"]) for row in rows], [150, 151, 152])

    def test_post_close_points_are_not_copied_on_retry_or_redownload(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        first = self.close()["summary"]
        self.append("2026-10-25 14:01:00.000,170.0\n")
        second = self.close()["summary"]
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertEqual(second["point_count"], 1)
        self.active.unlink()
        with patch.object(TemperatureLogs, "copy_interval", side_effect=AssertionError("Must not recopy")):
            files, _ = self.bundle()
        rows = list(csv.DictReader(io.StringIO(files["temperatures.csv"].decode())))
        self.assertEqual([float(row["temperature"]) for row in rows], [150])

    def test_late_browser_entries_update_the_summary_without_recopying_temperatures(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        self.close()
        before, _ = self.bundle()
        entry = {
            "entry_id": str(uuid4()), "kind": "note", "occurred_at": "2026-10-25T19:05:00Z",
            "source_id": "phone", "data": {"text": "Saved offline, uploaded after close"},
        }
        self.service.handle("POST", self.path + "/entries", {"entries": [entry]})
        after, _ = self.bundle()
        self.assertEqual(before["temperatures.csv"], after["temperatures.csv"])
        self.assertNotEqual(before["summary.json"], after["summary.json"])
        self.assertIn(entry["data"]["text"].encode(), after["summary.json"])

    def test_rotated_away_start_segment_is_reported_as_partial(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        rotated = self.logs / "sensor_BK.log.1"
        os.replace(self.active, rotated)
        self.active.write_bytes(b"1970-01-01 00:01:00.000,151.0\n")
        rotated.unlink()
        result = self.close()["summary"]
        self.assertEqual(result["temperature_status"], "partial")
        self.assertTrue(any("no longer retained" in warning for warning in result["warnings"]))
        self.assertEqual(result["point_count"], 1)

    def test_same_size_rewrite_is_detected_instead_of_returning_an_empty_archive(self):
        original_size = self.active.stat().st_size
        self.active.write_bytes(b"2026-10-25 13:00:00.000,150.0\n")
        self.assertEqual(self.active.stat().st_size, original_size)
        result = self.close()["summary"]
        self.assertEqual(result["temperature_status"], "partial")
        self.assertEqual(result["point_count"], 1)
        self.assertTrue(any("rewritten" in warning for warning in result["warnings"]))

    def test_partial_or_malformed_rows_remain_visible_but_are_not_trusted_numeric_points(self):
        self.append("not-a-temperature-row\n1970-01-01 00:01:00.000,NaN\n1970-01-01 00:02:00.000,15")
        result = self.close()["summary"]
        self.assertEqual(result["row_count"], 3)
        self.assertEqual(result["point_count"], 0)
        self.assertEqual(result["temperature_status"], "partial")
        files, _ = self.bundle()
        self.assertIn(b"not-a-temperature-row", files["temperatures.csv"])
        self.assertTrue(any("partial record" in warning for warning in result["warnings"]))

    def test_download_is_a_self_contained_bundle_and_does_not_include_local_paths(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        self.close()
        with patch("zipfile.time.localtime", return_value=(1970, 1, 1, 0, 0, 0, 0, 1, 0)):
            files, dates = self.bundle()
        self.assertEqual(set(files), {
            "summary.html", "summary.json", "events.csv", "temperatures.csv",
            "clock-observations.json",
        })
        self.assertTrue(all(date[0] == 1980 for date in dates))
        for data in files.values():
            self.assertNotIn(str(self.root).encode(), data)
        self.assertIn(b"1970-01-01", files["summary.json"])
        self.assertIn(b"About this record", files["summary.html"])

    def test_missing_source_configuration_is_explicit_not_a_fake_complete_temperature_archive(self):
        self.close()
        service = BrewDayService(self.store)
        start = {"day_id": str(uuid4()), "started_at": self.start["started_at"]}
        _, response = service.handle("POST", "/api/days", start)
        day_id = response["day"]["day_id"]
        _, closed = service.handle("POST", f"/api/days/{day_id}/finish", {})
        self.assertEqual(closed["summary"]["temperature_status"], "not_configured")
        self.assertTrue(closed["summary"]["warnings"])
        _, download = service.handle("GET", f"/api/days/{day_id}/summary/download")
        self.assertTrue(download.path.is_file())

    def test_open_day_cannot_be_downloaded_as_a_final_summary(self):
        with self.assertRaises(APIError) as caught:
            self.service.handle("GET", self.path + "/summary/download")
        self.assertEqual(caught.exception.status, 409)

    def test_archived_data_corruption_is_reported_and_not_overwritten(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        self.close()
        archived = self.root / "archives" / self.day_id / "temperatures.csv"
        archived.write_bytes(b"corrupted")
        with self.assertRaises(SummaryError):
            self.summaries.prepare(self.day_id)
        self.assertEqual(archived.read_bytes(), b"corrupted")

    def test_completed_csv_is_recovered_if_power_fails_before_the_manifest_commit(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        with patch("cbpi4_BrewScribe.summary._atomic_json", side_effect=OSError("interrupted")), \
             self.assertLogs("cbpi4_BrewScribe.service", level="ERROR"):
            with self.assertRaises(APIError) as caught:
                self.close()
        self.assertEqual(caught.exception.status, 503)
        self.assertEqual(self.store.get_day(self.day_id).status, "finished")
        self.active.unlink()
        result = self.summaries.prepare(self.day_id)
        self.assertEqual(result["temperature_status"], "recovered_unverified")
        self.assertEqual(result["point_count"], 1)
        self.assertTrue(any("interrupted close" in warning for warning in result["warnings"]))

    def test_interrupted_copy_retries_after_restart_without_including_post_close_points(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        with patch.object(TemperatureLogs, "copy_interval", side_effect=OSError("disk full")), \
             self.assertLogs("cbpi4_BrewScribe.service", level="ERROR"):
            with self.assertRaises(APIError) as caught:
                self.close()
        self.assertEqual(caught.exception.status, 503)
        closing_boundary = self.store.temperature_boundaries(self.day_id)["end"]
        self.assertIsNotNone(closing_boundary)
        self.assertFalse((self.root / "archives" / self.day_id / "temperatures.csv").exists())
        self.append("2026-10-25 14:01:00.000,170.0\n")
        restarted = BrewDayStore(self.store.path)
        manager = SummaryManager(restarted, self.root / "archives")
        download = manager.download(self.day_id)
        with zipfile.ZipFile(download.path) as bundle:
            rows = list(csv.DictReader(io.StringIO(bundle.read("temperatures.csv").decode())))
        self.assertEqual([float(row["temperature"]) for row in rows], [150])
        self.assertEqual(restarted.temperature_boundaries(self.day_id)["end"], closing_boundary)

    def test_start_and_its_file_boundary_commit_in_the_same_transaction(self):
        self.close()
        with self.store._connection(write=True) as db:
            db.execute(
                """CREATE TRIGGER reject_boundary BEFORE INSERT ON temperature_boundaries
                   BEGIN SELECT RAISE(ABORT, 'interrupted boundary write'); END"""
            )
        new_start = {"day_id": str(uuid4()), "started_at": self.start["started_at"]}
        with self.assertRaises(sqlite3.IntegrityError):
            self.summaries.start_day(**new_start)
        self.assertIsNone(self.store.open_day())
        with self.store._connection() as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM entries WHERE day_id=?", (new_start["day_id"],)
            ).fetchone()[0], 0)
        with self.store._connection(write=True) as db:
            db.execute("DROP TRIGGER reject_boundary")
        day = self.summaries.start_day(**new_start)
        self.assertIsNotNone(self.store.temperature_boundaries(day.day_id)["start"])

    def test_finish_and_its_file_boundary_commit_in_the_same_transaction(self):
        with self.store._connection(write=True) as db:
            db.execute(
                """CREATE TRIGGER reject_boundary BEFORE UPDATE ON temperature_boundaries
                   BEGIN SELECT RAISE(ABORT, 'interrupted boundary write'); END"""
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.summaries.finish_day(self.day_id, "manual")
        self.assertEqual(self.store.get_day(self.day_id).status, "active")
        self.assertEqual(len(self.store.entries(self.day_id)), 1)
        self.assertIsNone(self.store.temperature_boundaries(self.day_id)["end"])
        with self.store._connection(write=True) as db:
            db.execute("DROP TRIGGER reject_boundary")
        self.close()
        self.assertIsNotNone(self.store.temperature_boundaries(self.day_id)["end"])

    def test_legacy_close_without_a_saved_boundary_does_not_guess_a_later_cutoff(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        self.store.finish_day(self.day_id)
        self.append("2026-10-25 14:01:00.000,170.0\n")
        result = self.summaries.prepare(self.day_id)
        self.assertEqual(result["temperature_status"], "unavailable")
        self.assertEqual(result["point_count"], 0)
        self.assertTrue(any("closing boundary" in warning for warning in result["warnings"]))

    def test_source_rewritten_after_close_is_reported_instead_of_archiving_replacement_values(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        self.summaries.finish_day(self.day_id, "manual")
        self.active.write_bytes(
            b"2026-10-25 12:00:00.000,140.0\n2026-10-25 13:01:00.000,999.0\n"
        )
        result = self.summaries.prepare(self.day_id)
        self.assertEqual(result["temperature_status"], "unavailable")
        self.assertEqual(result["point_count"], 0)
        self.assertTrue(any("could not be archived" in warning for warning in result["warnings"]))

    def test_invalid_cached_manifest_is_an_explicit_error(self):
        self.close()
        path = self.root / "archives" / self.day_id / "temperatures.json"
        original = path.read_text()
        for value in ([], {}, {"warnings": []}, {**json.loads(original), "point_count": -1}):
            with self.subTest(value=value):
                path.write_text(json.dumps(value), encoding="utf-8")
                with self.assertRaises(SummaryError):
                    self.summaries.prepare(self.day_id)
        path.write_text(original, encoding="utf-8")
        self.summaries.prepare(self.day_id)

    def test_csv_formula_text_is_escaped_without_changing_the_numeric_temperature(self):
        self.append("=untrusted(),-12.5\n")
        self.close()
        files, _ = self.bundle()
        row = list(csv.DictReader(io.StringIO(files["temperatures.csv"].decode())))[0]
        self.assertEqual(row["raw_timestamp"], "'=untrusted()")
        self.assertEqual(row["raw_value"], "'-12.5")
        self.assertEqual(float(row["temperature"]), -12.5)

    def test_archive_contains_all_relevant_clock_observations_not_just_the_latest_200(self):
        self.close()
        with self.store._connection(write=True) as db:
            clock_id = db.execute("SELECT clock_id FROM clock_observations").fetchone()[0]
            for index in range(250):
                db.execute(
                    """INSERT INTO clock_observations
                       (clock_id, monotonic_ms, wall_time, sync_state, reason)
                       VALUES (?, ?, ?, 'synchronized', 'synchronized_anchor')""",
                    (clock_id, index * 60_000, "2026-10-25T18:00:00Z"),
                )
            db.execute(
                """INSERT INTO clock_observations
                   (clock_id, monotonic_ms, wall_time, sync_state, reason)
                   VALUES (?, 0, '2026-10-25T18:00:00Z', 'unknown', 'first_observation')""",
                (str(uuid4()),),
            )
        files, _ = self.bundle()
        observations = json.loads(files["clock-observations.json"])
        self.assertEqual(len(observations), 251)
        self.assertEqual({item["clock_id"] for item in observations}, {clock_id})
        self.assertEqual(observations[0]["reason"], "first_observation")

    def test_new_event_summary_does_not_overwrite_an_existing_open_download_on_windows(self):
        self.close()
        first = self.summaries.download(self.day_id)
        with first.path.open("rb") as open_download:
            original = open_download.read()
            entry = {
                "entry_id": str(uuid4()), "kind": "note", "occurred_at": "2026-10-25T19:05:00Z",
                "source_id": "phone", "data": {"text": "Late note"},
            }
            self.service.handle("POST", self.path + "/entries", {"entries": [entry]})
            later = self.summaries.download(self.day_id)
            self.assertNotEqual(first.path, later.path)
            self.assertEqual(first.path.read_bytes(), original)
            self.assertEqual(self.summaries.download(self.day_id).path, later.path)

    def test_invalid_sensor_ids_cannot_select_arbitrary_files(self):
        for sensor_id in ("../other", "BK.log/other", "", "a\\b"):
            with self.subTest(sensor_id=sensor_id), self.assertRaises(ValueError):
                TemperatureLogs(self.logs, [{"sensor_id": sensor_id}])

    def test_summary_html_escapes_notes_and_preserves_original_json(self):
        entry = {
            "entry_id": str(uuid4()), "kind": "note", "occurred_at": "2026-10-25T19:05:00Z",
            "source_id": "phone", "data": {"text": "<script>unsafe()</script>"},
        }
        self.service.handle("POST", self.path + "/entries", {"entries": [entry]})
        self.close()
        files, _ = self.bundle()
        self.assertNotIn(b"<script>unsafe()", files["summary.html"])
        self.assertIn(b"&lt;script&gt;unsafe()", files["summary.html"])
        self.assertIn(b"<script>unsafe()", files["summary.json"])

    def test_timezone_variants_have_safe_separate_immutable_cache_paths(self):
        self.append("1970-01-01 00:01:00.000,151.123456789\n")
        self.close()
        utc = self.summaries.download(self.day_id, clock_format="12-hour")
        snapshot = self.store.snapshot(self.day_id)
        self.assertEqual(utc.path.name, (
            f"summary-{snapshot['last_sequence']}-{snapshot['clock_revision']}-{__version__}-12-hour.zip"
        ))
        original = utc.path.read_bytes()
        local = self.summaries.download(self.day_id, "America/Los_Angeles", "12-hour")
        other = self.summaries.download(self.day_id, "Europe/London", "12-hour")
        self.assertEqual(len({utc.path, local.path, other.path}), 3)
        self.assertEqual(local.path.parent, utc.path.parent)
        self.assertNotIn("America", local.path.name)
        self.assertRegex(local.path.name, r"-tz-[a-f0-9]{64}\.zip$")
        self.assertEqual(utc.path.read_bytes(), original)
        for zone, download, opened in (("UTC", utc, b"7:00 PM"), ("America/Los_Angeles", local, b"12:00 PM"),
                                       ("Europe/London", other, b"7:00 PM")):
            self.assertEqual(self.summaries.download(self.day_id, zone, "12-hour").path, download.path)
            with zipfile.ZipFile(download.path) as bundle:
                self.assertEqual(json.loads(bundle.read("summary.json"))["display_time_zone"], zone)
                self.assertIn(b"Log open</span><span class=\"val lo\"><span class=\"nw\">" + opened,
                              bundle.read("summary.html"))
        with zipfile.ZipFile(utc.path) as first, zipfile.ZipFile(local.path) as second:
            for name in ("temperatures.csv", "events.csv", "clock-observations.json"):
                self.assertEqual(first.read(name), second.read(name))
            self.assertIn(b"1970-01-01 00:01:00.000", second.read("temperatures.csv"))
            self.assertIn(b"151.123456789", second.read("temperatures.csv"))

    def test_each_clock_setting_keeps_its_own_report_and_the_same_data_files(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        self.close()
        snapshot = self.store.snapshot(self.day_id)
        named = f"summary-{snapshot['last_sequence']}-{snapshot['clock_revision']}-{__version__}"
        zone = "America/Los_Angeles"
        twelve = self.summaries.download(self.day_id, zone, "12-hour")
        twenty_four = self.summaries.download(self.day_id, zone, "24-hour")
        self.assertRegex(twelve.path.name, rf"^{re.escape(named)}-12-hour-tz-[a-f0-9]{{64}}\.zip$")
        self.assertRegex(twenty_four.path.name, rf"^{re.escape(named)}-24-hour-tz-[a-f0-9]{{64}}\.zip$")
        self.assertEqual(self.summaries.download(self.day_id, clock_format="24-hour").path.name,
                         f"{named}-24-hour.zip")
        # Only exactly "12-hour" is 12-hour, as CraftBeerPi reads it; none, or any other value, is 24-hour.
        for setting, kept in (("12-HOUR", twenty_four), (None, twenty_four), ("13-hour", twenty_four)):
            self.assertEqual(self.summaries.download(self.day_id, zone, setting).path, kept.path)
        self.assertEqual(self.summaries.download(self.day_id, zone).path, twenty_four.path)
        # Only the report's times of day change: the download's name and its data files don't.
        self.assertEqual(twelve.filename, twenty_four.filename)
        with zipfile.ZipFile(twelve.path) as first, zipfile.ZipFile(twenty_four.path) as second:
            for name in ("summary.json", "events.csv", "temperatures.csv", "clock-observations.json"):
                self.assertEqual(first.read(name), second.read(name), name)
            self.assertIn(b'<span class="val lo"><span class="nw">12:00 PM</span>', first.read("summary.html"))
            self.assertIn(b'<span class="val lo"><span class="nw">12:00</span>', second.read("summary.html"))
        # Through the API the report follows CraftBeerPi's setting as it is when the report is asked for.
        query = "?time_zone=America%2FLos_Angeles"
        for settings, kept, opened in (
            (lambda: {"temperature_unit": "f", "clock_format": "12-hour"}, twelve, b"12:00 PM<"),
            (lambda: {"temperature_unit": "f"}, twenty_four, b"12:00<"), (None, twenty_four, b"12:00<"),
        ):
            self.service.settings = settings
            self.assertEqual(self.service.handle("GET", self.path + "/summary/download" + query)[1].path, kept.path)
            view = self.service.handle("GET", self.path + "/summary/view" + query)[1]
            self.assertIn(b'<span class="val lo"><span class="nw">' + opened, view.content)

    def test_invalid_timezone_is_rejected_before_archiving(self):
        for zone in (None, 42, "", "../UTC", "/UTC", "UTC\\other", "America//Los_Angeles",
                     " UTC", "UTC ", "America/../UTC", "UTC\n", "a" * 129, "Not/AZone",
                     "localtime", "posixrules", "posix/America/Los_Angeles", "right/UTC"):
            with self.subTest(zone=zone), self.assertRaises(ValueError):
                self.summaries.download(self.day_id, zone)
        self.assertFalse((self.root / "archives").exists())

    def test_missing_timezone_data_is_an_explicit_summary_runtime_failure(self):
        with patch("cbpi4_BrewScribe.summary.display_zone", side_effect=RuntimeError("Time zone data unavailable; install tzdata")):
            with self.assertRaisesRegex(SummaryError, "install tzdata"):
                self.summaries.download(self.day_id, "America/Los_Angeles")
        self.assertFalse((self.root / "archives").exists())

    def test_local_late_upload_never_changes_an_earlier_zip_or_temperature_cutoff(self):
        self.append("2026-10-25 13:01:00.000,150.0\n")
        self.close()
        early = self.summaries.download(self.day_id, "America/Los_Angeles")
        original = early.path.read_bytes()
        self.append("2026-10-25 14:01:00.000,999.0\n")
        self.service.handle("POST", self.path + "/entries", {"entries": [{
            "entry_id": str(uuid4()), "kind": "note", "occurred_at": "2026-10-25T18:05:00Z",
            "source_id": "phone", "data": {"text": "Uploaded later"},
        }]})
        with patch.object(TemperatureLogs, "copy_interval", side_effect=AssertionError("Must not recopy")):
            later = self.summaries.download(self.day_id, "America/Los_Angeles")
        self.assertNotEqual(early.path, later.path)
        self.assertEqual(early.path.read_bytes(), original)
        with zipfile.ZipFile(early.path) as first, zipfile.ZipFile(later.path) as second:
            self.assertEqual(first.read("temperatures.csv"), second.read("temperatures.csv"))
            summary = json.loads(second.read("summary.json"))
            self.assertIn(f"receipt sequence #{summary['last_sequence']}", summary["scope"])
            self.assertNotIn("last_sequence", summary["scope"])
            self.assertIn("Disconnected clients", summary["scope"])

    def test_existing_default_archive_is_returned_without_rewriting_old_contents(self):
        self.close()
        cached = self.summaries.download(self.day_id)
        cached.path.write_bytes(b"An already-issued legacy ZIP is never rewritten")
        with patch("cbpi4_BrewScribe.summary.render_report", side_effect=AssertionError("Must not render")):
            same = self.summaries.download(self.day_id)
        self.assertEqual(cached.path, same.path)
        self.assertEqual(same.path.read_bytes(), b"An already-issued legacy ZIP is never rewritten")


class RecipeSnapshotTests(unittest.TestCase):
    """Each brew keeps a copy of its recipe file when its log opens: the recipe's own BeerXML file from CraftBeerPi's
    Recipe Book, which the brew steps name after LOAD (source_xml), else beer.xml when it holds the brew's recipe."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.upload = self.root / "upload" / "beer.xml"
        self.upload.parent.mkdir()
        self.upload.write_bytes(b"<RECIPES><RECIPE><NAME>First recipe</NAME><IBU>30.0 IBUs</IBU></RECIPE></RECIPES>")
        self.store = BrewDayStore(self.root / "brewday.sqlite3")
        # The temporary folder stands in for CraftBeerPi's config folder too, with its recipes folder.
        self.summaries = SummaryManager(self.store, self.root / "archives", recipe_file=self.upload,
                                        config_folder=self.root)

    def kept(self, day_id):
        return self.root / "archives" / day_id / "recipe.xml"

    def record(self, day_id):
        return json.loads((self.root / "archives" / day_id / "recipe.json").read_text(encoding="utf-8"))

    def start(self, current=None):
        """A brew whose log opens while CraftBeerPi's brew steps are current, as recipe_state gives them."""
        return self.summaries.start_day(day_id=str(uuid4()), started_at="2026-10-25T19:00:00Z", current_recipe=current)

    def own_file(self, file_id, name, og="1.048", path=None):
        """A Recipe Book recipe's own BeerXML file as CraftBeerPi writes it: UTF-8, under a UTF-8 declaration, with
        the one recipe imported."""
        path = path or self.root / "recipes" / f"{file_id}.xml"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(f'<?xml version="1.0" encoding="UTF-8"?>\n<RECIPES>\n<RECIPE><NAME>{name}</NAME><EST_OG>{og}'
                         "</EST_OG></RECIPE>\n</RECIPES>".encode("utf-8"))
        return path

    @staticmethod
    def loaded(name, file_id=None, file_name=None):
        """The brew steps' basic data after LOAD from the Recipe Book: with the recipe's own file when file_id is
        given, whose recipe is file_name, the name the recipe had when it was imported."""
        basic = {"name": name}
        if file_id is not None:
            basic.update(source_xml=f"recipes/{file_id}.xml", source_xml_recipe=file_name or name)
        return basic

    def service(self, raw):
        return BrewDayService(self.store, self.summaries, recipe=lambda: copy.deepcopy(raw))

    def open_log(self, service):
        return service.handle("POST", "/api/days", {"day_id": str(uuid4()), "started_at": "2026-10-25T19:00:00Z"})[1][
            "day"]["day_id"]

    def page(self, day_id):
        """The finished brew's report as text."""
        self.summaries.finish_day(day_id, "manual")
        with zipfile.ZipFile(self.summaries.download(day_id).path) as bundle:
            page = bundle.read("summary.html").decode()
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page.split("<body>", 1)[-1])))

    def test_the_recipe_file_is_kept_once_when_the_brew_starts_and_its_report_uses_that_copy(self):
        # As on a CraftBeerPi before 4.7.7.post65: no brew steps name a recipe file of their own, so it's beer.xml
        day = self.start(self.loaded("First recipe"))
        original = self.upload.read_bytes()
        self.assertEqual(self.kept(day.day_id).read_bytes(), original)
        self.assertEqual(self.record(day.day_id), {"from": "beer.xml"})
        self.upload.write_bytes(b"<RECIPES><RECIPE><NAME>Second recipe</NAME></RECIPE></RECIPES>")
        self.assertEqual(self.summaries.start_day(day_id=day.day_id, started_at="2026-10-25T19:00:00Z",
                                                  current_recipe=self.loaded("Second recipe")), day)
        self.assertEqual(self.kept(day.day_id).read_bytes(), original)
        self.assertEqual(sorted(path.name for path in self.kept(day.day_id).parent.iterdir()),
                         ["recipe.json", "recipe.xml"])
        self.store.observe_recipe({"name": "First recipe", "steps": []})
        self.summaries.finish_day(day.day_id, "manual")
        with zipfile.ZipFile(self.summaries.download(day.day_id).path) as bundle:
            page = bundle.read("summary.html").decode()
            self.assertNotIn("recipe.xml", bundle.namelist())
        self.assertIn("beer.xml, the last BeerXML file uploaded to CraftBeerPi. BrewScribe kept a copy of it for this "
                      "brew.", page)
        self.assertIn('30.0<span class="u">IBU</span>', page)

    def test_a_missing_or_oversized_recipe_file_or_a_failed_copy_never_stops_a_start(self):
        steps = self.loaded("First recipe")
        self.upload.unlink()
        day = self.start(steps)
        self.assertFalse(self.kept(day.day_id).exists())
        self.store.finish_day(day.day_id)
        self.upload.write_bytes(b"<RECIPES>" + b" " * (2 * 1024 * 1024) + b"</RECIPES>")
        with self.assertLogs("cbpi4_BrewScribe.summary", level="WARNING"):
            day = self.start(steps)
        self.assertFalse(self.kept(day.day_id).exists())
        self.store.finish_day(day.day_id)
        self.upload.write_bytes(b"<RECIPES><RECIPE><NAME>First recipe</NAME></RECIPE></RECIPES>")
        with patch("cbpi4_BrewScribe.summary.os.replace", side_effect=OSError("disk full")), \
                self.assertLogs("cbpi4_BrewScribe.summary", level="ERROR"):
            day = self.start(steps)
        self.assertEqual(self.store.get_day(day.day_id).status, "active")
        self.assertFalse(self.kept(day.day_id).exists())
        self.assertEqual(list(self.kept(day.day_id).parent.iterdir()), [])

    def test_an_open_brews_snapshot_carries_the_plan_from_the_file_its_report_uses(self):
        def recipe(name, og, top_up, mash_ph=None):
            mash = "" if mash_ph is None else f"<MASH><PH>{mash_ph}</PH></MASH>"
            return (f"<RECIPES><RECIPE><NAME>{name}</NAME><EST_OG>{og}</EST_OG><EQUIPMENT><TOP_UP_WATER>{top_up}"
                    f"</TOP_UP_WATER></EQUIPMENT>{mash}</RECIPE></RECIPES>").encode()

        self.upload.write_bytes(recipe("First recipe", "1.022 SG", "0.0000000", "5.2000000"))
        service = BrewDayService(self.store, self.summaries)
        day = self.start(self.loaded("First recipe"))

        def plan():
            return service.handle("GET", f"/api/days/{day.day_id}")[1]["recipe_plan"]

        # Until the brew follows a recipe, no recipe in the file is the brew's
        self.assertIsNone(plan())
        self.store.observe_recipe({"name": "First recipe", "steps": []})
        # The file's mash pH is BeerSmith's mash profile's, never a target, so the plan leaves it out; a file with no
        # yeast has none
        rest = {"boil_litres": None, "sparge_litres": None, "yeasts": []}
        self.assertEqual(plan(), {"og": 1.022, "top_up": False, **rest})
        # The copy kept for the brew counts, as for the report's targets
        self.upload.write_bytes(recipe("First recipe", "1.0500000", "7.5708672", "5.4"))
        self.assertEqual(plan(), {"og": 1.022, "top_up": False, **rest})
        self.kept(day.day_id).unlink()
        self.assertEqual(plan(), {"og": 1.05, "top_up": True, **rest})
        self.upload.write_bytes(recipe("First recipe", "0.990", ""))
        self.assertEqual(plan(), {"og": None, "top_up": False, **rest})
        # The boil volume and the sparge water, in litres, as the report plans them: the recipe's boil size, and the
        # mash step named for the sparge that adds water.
        self.upload.write_bytes(
            b"<RECIPES><RECIPE><NAME>First recipe</NAME><BOIL_SIZE>26.4978702</BOIL_SIZE><MASH><MASH_STEPS>"
            b"<MASH_STEP><NAME>Saccharification</NAME><INFUSE_AMOUNT>15.1</INFUSE_AMOUNT></MASH_STEP>"
            b"<MASH_STEP><NAME>Batch sparge</NAME><INFUSE_AMOUNT>18.9270589</INFUSE_AMOUNT></MASH_STEP>"
            b"</MASH_STEPS></MASH></RECIPE></RECIPES>")
        self.assertEqual(plan(), {"og": None, "top_up": False, "boil_litres": 26.4978702,
                                  "sparge_litres": 18.9270589, "yeasts": []})
        self.upload.write_bytes(recipe("Second recipe", "1.050", "0", "5.2"))
        self.assertIsNone(plan())
        self.upload.unlink()
        self.assertIsNone(plan())
        # A file that can't be read costs the page its plan, never the brew's entries
        with patch.object(self.summaries, "recipe_plan", side_effect=OSError("private test failure")), \
                self.assertLogs("cbpi4_BrewScribe.service", level="ERROR"):
            snapshot = service.handle("GET", f"/api/days/{day.day_id}")[1]
        self.assertIsNone(snapshot["recipe_plan"])
        self.assertTrue(snapshot["entries"])
        self.upload.write_bytes(recipe("First recipe", "1.050", "0"))
        self.summaries.finish_day(day.day_id, "manual")
        self.assertIsNone(plan())

    def test_a_recipe_file_whose_characters_arent_in_its_declared_encoding_still_plans_the_brew(self):
        # The file declares UTF-8 but writes ö as Windows-1252 does, and CraftBeerPi calls the recipe Kolsch.
        self.upload.write_bytes(b'<?xml version="1.0" encoding="UTF-8"?><RECIPES><RECIPE><NAME>K\xf6lsch</NAME>'
                                b"<EST_OG>1.048 SG</EST_OG><BOIL_TIME>60</BOIL_TIME><MASH><PH>5.3</PH></MASH>"
                                b"</RECIPE></RECIPES>")
        service = BrewDayService(self.store, self.summaries)
        day = self.start(self.loaded("Kolsch"))
        self.store.observe_recipe({"name": "Kolsch", "steps": []})
        self.assertEqual(service.handle("GET", f"/api/days/{day.day_id}")[1]["recipe_plan"],
                         {"og": 1.048, "top_up": False, "boil_litres": None, "sparge_litres": None, "yeasts": []})
        self.summaries.finish_day(day.day_id, "manual")
        with zipfile.ZipFile(self.summaries.download(day.day_id).path) as bundle:
            page = bundle.read("summary.html").decode()
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page.split("<body>", 1)[-1])))
        for planned in ("Recipe Kölsch", "Original gravity Planned 1.048", "Mash pH Planned No target",
                        "Boil Planned 60 min", "BrewScribe kept a copy of it for this brew."):
            self.assertIn(planned, text)

    def test_an_open_brews_plan_gives_its_yeasts_in_the_reports_words_and_unit(self):
        """Each yeast in the recipe file, in the file's order, as Final volume / transfer shows it: the report's words
        without the attenuation, temperatures in the unit the brew's report gives them in. That's the unit of the
        temperature logs the brew opened with, else the one the file shows its mash steps in, else °C."""
        # As BeerSmith writes them: Cablecar ferments at 55–65 °F; the champagne yeast goes in the secondary
        yeasts = ("<YEASTS><YEAST><NAME>Cablecar</NAME><LABORATORY>Imperial Yeast</LABORATORY>"
                  "<PRODUCT_ID>L05</PRODUCT_ID><FORM>Liquid</FORM><DISPLAY_AMOUNT>2.0 pkg</DISPLAY_AMOUNT>"
                  "<ATTENUATION>75.0000000</ATTENUATION><MIN_TEMPERATURE>12.7777778</MIN_TEMPERATURE>"
                  "<MAX_TEMPERATURE>18.3333333</MAX_TEMPERATURE><ADD_TO_SECONDARY>FALSE</ADD_TO_SECONDARY></YEAST>"
                  "<YEAST><NAME>Champagne Yeast</NAME><LABORATORY>White Labs</LABORATORY>"
                  "<PRODUCT_ID>WLP715</PRODUCT_ID><FORM>Liquid</FORM><DISPLAY_AMOUNT>1.0 pkg</DISPLAY_AMOUNT>"
                  "<ADD_TO_SECONDARY>true</ADD_TO_SECONDARY></YEAST></YEASTS>")
        logs = self.root / "logs"
        logs.mkdir()

        def brew(units, shown):
            """A brew of the recipe whose temperature logs are in units (None for no logs), with the file's one mash
            step shown in its own unit ("152.0 F"), or no mash step (None): the plan's yeasts while it's open, and its
            report's text once it's finished."""
            reader = None if units is None else TemperatureLogs(
                logs, [{"sensor_id": f"probe{index}", "unit": unit} for index, unit in enumerate(units)])
            summaries = SummaryManager(self.store, self.root / "archives", reader, recipe_file=self.upload)
            mash = "" if shown is None else (f"<MASH><MASH_STEPS><MASH_STEP><NAME>Rest</NAME><DISPLAY_STEP_TEMP>{shown}"
                                             "</DISPLAY_STEP_TEMP></MASH_STEP></MASH_STEPS></MASH>")
            self.upload.write_text(f"<RECIPES><RECIPE><NAME>First recipe</NAME>{yeasts}{mash}</RECIPE></RECIPES>",
                                   encoding="utf-8")
            day = summaries.start_day(day_id=str(uuid4()), started_at="2026-10-25T19:00:00Z",
                                      current_recipe=self.loaded("First recipe"))
            self.store.observe_recipe({"name": "First recipe", "steps": []})
            plan = summaries.recipe_plan(day.day_id)["yeasts"]
            summaries.finish_day(day.day_id, "manual")
            with zipfile.ZipFile(summaries.download(day.day_id).path) as bundle:
                page = bundle.read("summary.html").decode()
            return plan, re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page.split("<body>", 1)[-1])))

        cablecar = {"name": "Cablecar", "laboratory": "Imperial Yeast", "product_id": "L05", "form": "Liquid",
                    "amount_text": "2.0 pkg", "min_c": 12.7777778, "max_c": 18.3333333, "add_to_secondary": False}
        champagne = {"name": "Champagne Yeast", "laboratory": "White Labs", "product_id": "WLP715", "form": "Liquid",
                     "amount_text": "1.0 pkg", "min_c": None, "max_c": None, "add_to_secondary": True,
                     "text": "Champagne Yeast (White Labs WLP715): liquid, 1.0 pkg, added in secondary"}
        fahrenheit, celsius = "ferments 55–65 °F", "ferments 13–18 °C"
        for units, shown, ferments in ((["f"], None, fahrenheit), (["c"], "152.0 F", celsius),
                                       (None, "152.0 F", fahrenheit), (["c", "f"], None, celsius),
                                       (["f", "unknown"], "66.7 C", celsius), (None, None, celsius)):
            with self.subTest(units=units, shown=shown):
                plan, report = brew(units, shown)
                self.assertEqual(plan, [
                    {**cablecar, "text": f"Cablecar (Imperial Yeast L05): liquid, 2.0 pkg, {ferments}"}, champagne])
                # The report says the same, in the same unit, with the attenuation
                self.assertIn(f"Yeast Cablecar (Imperial Yeast L05) Liquid · 2.0 pkg · 75 % attenuation · {ferments} "
                              "Champagne Yeast (White Labs WLP715) Liquid · 1.0 pkg · added in secondary "
                              "Equipment", report)

    def test_a_brew_from_the_recipe_book_keeps_the_recipes_own_file_when_its_log_opens(self):
        own = self.own_file("kolsch-id", "Kölsch")
        day = self.start(self.loaded("Kölsch", "kolsch-id"))
        self.assertEqual(self.kept(day.day_id).read_bytes(), own.read_bytes())
        self.assertEqual(self.record(day.day_id), {"from": "source_xml", "source_xml": "recipes/kolsch-id.xml",
                                                   "source_xml_recipe": "Kölsch"})
        # The brewer deletes the recipe from the Recipe Book mid-brew, and CraftBeerPi its file: the brew has its copy
        own.unlink()
        self.store.observe_recipe({**self.loaded("Kölsch", "kolsch-id"), "steps": []})
        self.assertEqual(self.summaries.recipe_plan(day.day_id)["og"], 1.048)
        text = self.page(day.day_id)
        for said in ("Recipe Kölsch", "Original gravity Planned 1.048",
                     "Recipe file The recipe's own BeerXML file from CraftBeerPi's Recipe Book, "
                     "config/recipes/kolsch-id.xml. BrewScribe kept a copy of it for this brew."):
            self.assertIn(said, text)

    def test_import_a_import_b_brew_a_from_the_book_gives_as_planned_values(self):
        # Importing A, then B, leaves beer.xml holding B; the Recipe Book keeps each in a file of its own
        self.upload.write_bytes(b'<?xml version="1.0" encoding="ISO-8859-1"?><RECIPES><RECIPE><NAME>B</NAME>'
                                b"<EST_OG>1.060</EST_OG></RECIPE></RECIPES>")
        a = self.own_file("a-id", "A", "1.048")
        self.own_file("b-id", "B", "1.060")
        # Brewing A, as imported and renamed in the recipe editor since: its file still calls it A
        for name, names in (("A", ["A"]), ("Our A", ["A", "Our A"])):
            with self.subTest(name=name):
                service = self.service({"basic": self.loaded(name, "a-id", "A"), "steps": []})
                day_id = self.open_log(service)
                service.observe_recipe()
                self.assertEqual(observed_recipe_names(self.store.entries(day_id)), names)
                self.assertEqual((self.kept(day_id).read_bytes(), self.record(day_id)["source_xml"]),
                                 (a.read_bytes(), "recipes/a-id.xml"))
                self.assertEqual(service.handle("GET", f"/api/days/{day_id}")[1]["recipe_plan"]["og"], 1.048)
                service.handle("POST", f"/api/days/{day_id}/finish", {})

    def test_the_recipes_own_file_is_kept_only_from_the_recipes_folder_and_only_with_the_recipe(self):
        # beer.xml holds the brew's recipe too, so a brew whose own file can't be kept keeps beer.xml
        self.upload.write_bytes("<RECIPES><RECIPE><NAME>Kölsch</NAME></RECIPE></RECIPES>".encode("utf-8"))
        outside = self.own_file(None, "Kölsch", path=self.root / "elsewhere" / "kolsch.xml")
        self.own_file("kolsch-id", "Kölsch")
        self.own_file("other-id", "Stout")
        doctype = self.own_file("doctype-id", "Kölsch")
        doctype.write_bytes(doctype.read_bytes().replace(b"<RECIPES>", b"<!DOCTYPE RECIPES><RECIPES>"))
        with self.own_file("big-id", "Kölsch").open("ab") as output:
            output.write(b" " * (2 * 1024 * 1024))
        (self.root / "recipes" / "folder-id.xml").mkdir()
        cases = [("deleted", "recipes/gone-id.xml"), ("a folder", "recipes/folder-id.xml"),
                 ("for another recipe", "recipes/other-id.xml"), ("with a document type", "recipes/doctype-id.xml"),
                 ("over 2 MB", "recipes/big-id.xml"),
                 # Never in the brew steps CraftBeerPi writes, and so never taken from them
                 ("outside the config folder", "../elsewhere/kolsch.xml"), ("absolute", str(outside)),
                 ("in another folder", "elsewhere/kolsch.xml"), ("with a backslash", "recipes\\kolsch-id.xml")]
        try:
            (self.root / "recipes" / "link-id.xml").symlink_to(outside)
            cases.append(("a link out of the recipes folder", "recipes/link-id.xml"))
        except OSError:  # Windows lets only some accounts make links
            pass
        unconfigured = SummaryManager(self.store, self.root / "archives", recipe_file=self.upload)
        cases.append(("BrewScribe not told CraftBeerPi's config folder", "recipes/kolsch-id.xml"))
        for case, source_xml in cases:
            with self.subTest(case=case):
                summaries = unconfigured if case.startswith("BrewScribe not told") else self.summaries
                steps = {"name": "Kölsch", "source_xml": source_xml, "source_xml_recipe": "Kölsch"}
                day = summaries.start_day(day_id=str(uuid4()), current_recipe=steps)
                self.assertEqual(self.record(day.day_id), {"from": "beer.xml"})
                self.assertEqual(self.kept(day.day_id).read_bytes(), self.upload.read_bytes())
                self.store.finish_day(day.day_id)

    def test_without_its_own_file_a_brew_keeps_beer_xml_only_when_it_holds_the_recipe(self):
        # The recipe was deleted from the Recipe Book before the log opened. Since it was imported, it may have been
        # renamed: beer.xml is matched by the name it had in its own file, as the brew steps keep it.
        for steps, uploaded, kept in (
            (self.loaded("Kölsch", "gone-id"), "Kölsch", True),
            (self.loaded("Kölsch", "gone-id"), "KOLSCH", True),
            (self.loaded("Kölsch", "gone-id"), "Stout", False),
            (self.loaded("Our Kölsch", "gone-id", "Kölsch"), "Kölsch", True),
            (self.loaded("Our Kölsch", "gone-id", "Kölsch"), "Our Kölsch", False),
        ):
            with self.subTest(steps=steps["name"], uploaded=uploaded):
                self.upload.write_bytes(f"<RECIPES><RECIPE><NAME>{uploaded}</NAME></RECIPE></RECIPES>".encode("utf-8"))
                day = self.start(steps)
                self.assertEqual(self.kept(day.day_id).exists(), kept)
                if kept:
                    self.assertEqual(self.record(day.day_id), {"from": "beer.xml"})
                else:
                    self.assertFalse(self.kept(day.day_id).parent.exists())
                self.store.finish_day(day.day_id)

    def test_a_log_opened_before_a_recipe_is_loaded_keeps_its_copy_when_it_first_sees_one(self):
        own = self.own_file("kolsch-id", "Kölsch")
        raw = {"basic": {}, "steps": []}
        service = self.service(raw)
        day_id = self.open_log(service)
        service.observe_recipe()
        self.assertFalse(self.kept(day_id).exists())
        raw["basic"] = self.loaded("Kölsch", "kolsch-id")
        service.observe_recipe()
        self.assertEqual((self.kept(day_id).read_bytes(), self.record(day_id)["from"]),
                         (own.read_bytes(), "source_xml"))
        # The log sees the brew steps every second; it doesn't try again for the same recipe
        with patch.object(SummaryManager, "_keep_recipe", side_effect=AssertionError("Tried again")):
            service.observe_recipe()
        service.handle("POST", f"/api/days/{day_id}/finish", {})
        # A log that opened with the recipe loaded but couldn't keep its file then tries again when it first sees it
        raw["basic"] = self.loaded("Kölsch", "later-id")
        day_id = self.open_log(service)
        self.assertFalse(self.kept(day_id).exists())
        later = self.own_file("later-id", "Kölsch")
        service.observe_recipe()
        self.assertEqual(self.kept(day_id).read_bytes(), later.read_bytes())

    def test_a_copy_of_the_recipes_own_file_is_never_replaced_and_a_copy_of_beer_xml_is_by_one(self):
        a = self.own_file("a-id", "A")
        self.own_file("b-id", "B", "1.060")
        raw = {"basic": self.loaded("First recipe"), "steps": []}
        service = self.service(raw)
        day_id = self.open_log(service)
        upload = self.upload.read_bytes()
        self.assertEqual((self.kept(day_id).read_bytes(), self.record(day_id)), (upload, {"from": "beer.xml"}))
        # Another recipe without a file of its own doesn't replace it, even with beer.xml holding it
        self.upload.write_bytes(b"<RECIPES><RECIPE><NAME>Second recipe</NAME></RECIPE></RECIPES>")
        raw["basic"] = self.loaded("Second recipe")
        service.observe_recipe()
        self.assertEqual((self.kept(day_id).read_bytes(), self.record(day_id)), (upload, {"from": "beer.xml"}))
        # Brew steps that name the recipe's own file do, as after LOAD from the Recipe Book
        raw["basic"] = self.loaded("A", "a-id")
        service.observe_recipe()
        self.assertEqual((self.kept(day_id).read_bytes(), self.record(day_id)["source_xml"]),
                         (a.read_bytes(), "recipes/a-id.xml"))
        # And that copy stays: through another book recipe loaded mid-brew, beer.xml's recipe and a start sent again
        raw["basic"] = self.loaded("B", "b-id")
        service.observe_recipe()
        raw["basic"] = self.loaded("Second recipe")
        service.observe_recipe()
        self.summaries.start_day(day_id=day_id, started_at="2026-10-25T19:00:00Z",
                                 current_recipe=self.loaded("B", "b-id"))
        self.assertEqual((self.kept(day_id).read_bytes(), self.record(day_id)["source_xml"]),
                         (a.read_bytes(), "recipes/a-id.xml"))

    def test_without_a_copy_the_report_and_past_brews_use_the_recipes_own_file_as_it_is_now(self):
        own = self.own_file("a-id", "A", "1.048")
        # CraftBeerPi's brew steps couldn't be read as the log opened, and no copy was kept since
        day = self.start()
        self.store.observe_recipe({**self.loaded("A", "a-id"), "steps": []})
        self.summaries.finish_day(day.day_id, "manual")
        self.assertFalse(self.kept(day.day_id).exists())
        with patch("cbpi4_BrewScribe.summary.build", wraps=build) as worked:
            self.summaries.history()
            self.summaries.history()
            self.assertEqual(worked.call_count, 1)
            # Past brews works the brew out again once its recipe file changes, and when it's gone
            own.write_bytes(own.read_bytes().replace(b"1.048", b"1.050"))
            self.summaries.history()
            self.assertEqual(worked.call_count, 2)
            with zipfile.ZipFile(self.summaries.download(day.day_id).path) as bundle:
                page = bundle.read("summary.html").decode()
            own.unlink()
            self.summaries.history()
            self.assertEqual(worked.call_count, 3)
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page.split("<body>", 1)[-1])))
        for said in ("Original gravity Planned 1.050",
                     "Recipe file The recipe's own BeerXML file from CraftBeerPi's Recipe Book, "
                     "config/recipes/a-id.xml. BrewScribe kept no copy for this brew, so this is the file as it "
                     "is now."):
            self.assertIn(said, text)


if __name__ == "__main__":
    unittest.main()
