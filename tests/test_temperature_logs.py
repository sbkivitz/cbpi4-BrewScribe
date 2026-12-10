import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cbpi4_BrewScribe.temperature_logs import TemperatureLogs


class TemperatureLogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "sensor_BK.log"
        self.source.write_bytes(b"2026-10-25 12:00:00.000,140.0\n")
        self.reader = TemperatureLogs(self.root, [{"sensor_id": "BK", "unit": "f"}])
        self.destination = self.root / "archive.csv"

    def test_truncated_source_is_not_silently_reported_complete(self):
        start = self.reader.capture_boundary()
        self.source.write_bytes(b"1970-01-01,150.0\n")
        end = self.reader.capture_boundary()
        result = self.reader.copy_interval(start, end, self.destination)
        self.assertEqual(result["temperature_status"], "partial")
        self.assertEqual(result["point_count"], 1)
        self.assertTrue(any("truncated" in warning for warning in result["warnings"]))

    def test_output_failure_is_not_mistaken_for_a_missing_source_segment(self):
        start = self.reader.capture_boundary()
        with self.source.open("ab") as output:
            output.write(b"2026-10-25 13:00:00.000,150.0\n")
        end = self.reader.capture_boundary()
        original = csv.DictWriter.writerow

        def fail_for_data(writer, row):
            if row["sensor_id"] == "BK":
                raise OSError("disk full")
            return original(writer, row)

        with patch.object(csv.DictWriter, "writerow", fail_for_data):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.reader.copy_interval(start, end, self.destination)

    def test_lost_closing_segment_is_explicit(self):
        start = self.reader.capture_boundary()
        with self.source.open("ab") as output:
            output.write(b"2026-10-25 13:00:00.000,150.0\n")
        end = self.reader.capture_boundary()
        self.source.unlink()
        result = self.reader.copy_interval(start, end, self.destination)
        self.assertEqual(result["temperature_status"], "unavailable")
        self.assertTrue(any("no longer available" in warning for warning in result["warnings"]))

    def test_new_log_without_a_starting_segment_does_not_claim_verified_retention(self):
        self.source.unlink()
        start = self.reader.capture_boundary()
        self.source.write_bytes(b"1970-01-01 00:01:00.000,150.0\n")
        result = self.reader.copy_interval(
            start, self.reader.capture_boundary(), self.destination
        )
        self.assertEqual(result["temperature_status"], "partial")
        self.assertTrue(any("no starting log segment" in warning for warning in result["warnings"]))

    def test_empty_selection_is_explicitly_not_configured(self):
        reader = TemperatureLogs(self.root, [])
        start = reader.capture_boundary()
        result = reader.copy_interval(start, reader.capture_boundary(), self.destination)
        self.assertEqual(result["temperature_status"], "not_configured")
        self.assertEqual(result["point_count"], 0)

    def test_clock_move_markers_are_retained_without_counting_as_invalid_measurements(self):
        start = self.reader.capture_boundary()
        with self.source.open("ab") as output:
            output.write(b"2026-10-25 11:00:00.000,clock moved -3600.000\n"
                         b"2026-10-25 11:00:01.000,141.0\n")
        result = self.reader.copy_interval(start, self.reader.capture_boundary(), self.destination)
        self.assertEqual((result["row_count"], result["point_count"]), (2, 1))
        self.assertEqual(result["temperature_status"], "complete")
        self.assertFalse(any("invalid temperature" in warning for warning in result["warnings"]))
        self.assertIn("clock moved -3600.000", self.destination.read_text())

    def test_sensor_selection_rejects_duplicate_ids_and_ambiguous_units(self):
        with self.assertRaises(ValueError):
            TemperatureLogs(self.root, [{"sensor_id": "BK"}, {"sensor_id": "BK"}])
        with self.assertRaises(ValueError):
            TemperatureLogs(self.root, [{"sensor_id": "BK", "unit": "fahrenheit"}])


if __name__ == "__main__":
    unittest.main()
