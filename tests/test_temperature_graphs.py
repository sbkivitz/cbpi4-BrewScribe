import csv
import hashlib
import io
import json
import math
import os
import re
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from cbpi4_BrewScribe.service import BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore
from cbpi4_BrewScribe.summary import SummaryError, SummaryManager
from cbpi4_BrewScribe.temperature_graphs import DISPLAY_BUCKETS, render_temperature_graphs
from cbpi4_BrewScribe.temperature_logs import TEMPERATURE_COLUMNS, TemperatureLogs


class GraphMarkup(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.series = []
        self.current = None
        self.tags = []
        self.links = []
        self.feed(text)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        self.tags.append((tag, attributes))
        if tag == "a":
            self.links.append(attributes["href"])
        if tag == "article" and attributes.get("class") == "temperature-series":
            self.current = {"attributes": attributes, "circles": [], "paths": [], "svgs": 0}
            self.series.append(self.current)
        if self.current is not None:
            if tag == "circle":
                self.current["circles"].append(attributes)
            elif tag == "path":
                self.current["paths"].append(attributes)
            elif tag == "svg":
                self.current["svgs"] += 1

    def handle_endtag(self, tag):
        if tag == "article":
            self.current = None


class TemperatureGraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.logs = self.root / "existing-logs"
        self.logs.mkdir()
        self.archives = self.root / "archives"

    def start(self, sensors=None, configured=True):
        if sensors is None:
            sensors = [{"sensor_id": "BK", "label": "Synthetic kettle fixture", "unit": "f"}]
        for sensor in sensors:
            (self.logs / f"sensor_{sensor['sensor_id']}.log").write_text(
                "before start,140\n", encoding="utf-8"
            )
        self.store = BrewDayStore(
            self.root / "brewday.sqlite3",
            clock=lambda: datetime(1970, 1, 1, tzinfo=timezone.utc),
        )
        self.manager = SummaryManager(
            self.store, self.archives, TemperatureLogs(self.logs, sensors) if configured else None
        )
        self.day_id = self.manager.start_day(
            day_id=str(uuid4()), started_at="2026-10-30T12:00:00Z",
            name="Synthetic graph fixture",
        ).day_id
        self.service = BrewDayService(self.store, self.manager)

    def append(self, text, sensor_id="BK"):
        with (self.logs / f"sensor_{sensor_id}.log").open("ab") as output:
            output.write(text.encode("utf-8"))

    def close(self):
        self.manager.finish_day(self.day_id, "manual")

    def download(self, manager=None):
        download = (manager or self.manager).download(self.day_id)
        with zipfile.ZipFile(download.path) as bundle:
            files = {name: bundle.read(name) for name in bundle.namelist()}
        text = files["summary.html"].decode("utf-8")
        return download, files, text, GraphMarkup(text)

    def fixture_csv(self, temperatures, **overrides):
        path = self.root / "graph-input.csv"
        with path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=TEMPERATURE_COLUMNS)
            writer.writeheader()
            for index, value in enumerate(temperatures, 1):
                writer.writerow({
                    "sensor_id": "fixture", "label": "Synthetic archived rows", "unit": "c",
                    "source_file": "sensor_fixture.log", "source_order": index,
                    "raw_timestamp": f"1970-01-01 raw sample {index}",
                    "raw_value": value, "temperature": value,
                    "time_quality": "source_timestamp_unverified", **overrides,
                })
        return path

    def assert_coordinates_finite(self, markup):
        for tag, attributes in markup.tags:
            for name in ("cx", "cy", "x", "y", "r"):
                if name in attributes:
                    self.assertTrue(math.isfinite(float(attributes[name])), (tag, attributes))
            if tag == "path":
                coordinates = re.sub(r"[MLHVmlhv ,]", " ", attributes["d"]).split()
                self.assertTrue(all(math.isfinite(float(value)) for value in coordinates))

    def test_download_has_offline_graph_with_exact_curve_and_original_csv(self):
        self.start()
        self.append(
            "2026-10-30 12:01:00,-10\n"
            "1970-01-01 00:01:00,0\n"
            "1969-12-31 backward clock,10\n"
        )
        self.close()
        _, files, text, markup = self.download()
        self.assertEqual(set(files), {
            "summary.html", "summary.json", "events.csv", "temperatures.csv",
            "clock-observations.json",
        })
        self.assertEqual(files["temperatures.csv"],
                         (self.archives / self.day_id / "temperatures.csv").read_bytes())
        rows = list(csv.DictReader(io.StringIO(files["temperatures.csv"].decode())))
        self.assertEqual([row["raw_timestamp"] for row in rows], [
            "2026-10-30 12:01:00", "1970-01-01 00:01:00", "1969-12-31 backward clock",
        ])
        self.assertEqual([float(row["temperature"]) for row in rows], [-10, 0, 10])
        self.assertEqual([row["source_order"] for row in rows], ["1", "2", "3"])
        graph = markup.series[0]
        self.assertEqual(graph["svgs"], 1)
        self.assertEqual([(point["cx"], point["cy"]) for point in graph["circles"]], [
            ("112.000", "288.000"), ("524.000", "158.000"), ("936.000", "28.000"),
        ])
        line = next(path for path in graph["paths"] if path.get("class") == "temperature-line")
        self.assertEqual(line["d"], "M 112.000 288.000 L 524.000 158.000 L 936.000 28.000")
        self.assertEqual(line["data-segment-count"], "1")
        self.assertIn("Sample order — NOT elapsed time", text)
        self.assertIn("do not align them in time", text)
        self.assertIn("Raw timestamp: 1970-01-01 00:01:00", text)
        self.assertIn("source_timestamp_unverified", text)
        policy = next(attrs["content"] for tag, attrs in markup.tags
                      if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy")
        self.assertIn("default-src 'none'", policy)
        self.assertEqual([link for link in markup.links if not link.startswith("#")],
                         ["temperatures.csv"])
        fragments = [link[1:] for link in markup.links if link.startswith("#")]
        self.assertEqual(len(fragments), 4)
        targets = {attributes.get("id") for _, attributes in markup.tags}
        self.assertTrue(all(fragment and fragment in targets for fragment in fragments))
        for tag, attributes in markup.tags:
            self.assertNotIn(tag, {"script", "iframe", "img", "image", "link", "object"})
            self.assertFalse(any(key.startswith("on") or key == "src" for key in attributes))
        self.assertNotIn("url(", text.lower())
        self.assert_coordinates_finite(markup)

    def test_stroke_only_chart_has_no_implicit_axis_fill(self):
        path = self.fixture_csv(["0", "1", "2"])
        markup = GraphMarkup(render_temperature_graphs(
            path, {"series": [], "temperature_status": "complete"},
        ))
        svgs = [attributes for tag, attributes in markup.tags if tag == "svg"]
        self.assertEqual(len(svgs), 1)
        self.assertEqual(svgs[0]["fill"], "none")
        for tag, attributes in markup.tags:
            if tag == "path":
                self.assertEqual(attributes.get("fill", "none"), "none")

    def test_multiple_sensors_have_separate_c_f_unknown_scales_and_missing_sensor(self):
        self.start([
            {"sensor_id": "BK", "label": "Synthetic F", "unit": "f"},
            {"sensor_id": "HLT", "label": "Synthetic C", "unit": "c"},
            {"sensor_id": "AUX", "label": "Synthetic unknown", "unit": "unknown"},
            {"sensor_id": "EMPTY", "label": "No new log readings", "unit": "c"},
        ])
        self.append("wrong clock,32\n1970-01-01,212\n")
        self.append("raw C one,-5\nraw C two,0\nraw C three,25\n", "HLT")
        self.append("not a date,400\n", "AUX")
        self.close()
        _, files, text, markup = self.download()
        graphs = {graph["attributes"]["data-sensor-id"]: graph for graph in markup.series}
        self.assertEqual(set(graphs), {"BK", "HLT", "AUX", "EMPTY"})
        self.assertEqual([graphs[key]["attributes"]["data-unit"] for key in graphs],
                         ["f", "c", "unknown", "c"])
        self.assertEqual(len(graphs["BK"]["circles"]), 2)
        self.assertEqual(len(graphs["HLT"]["circles"]), 3)
        self.assertEqual([(point["cx"], point["cy"]) for point in graphs["AUX"]["circles"]],
                         [("524.000", "158.000")])
        self.assertEqual(graphs["EMPTY"]["svgs"], 0)
        self.assertIn("Temperature (°F)", text)
        self.assertIn("Temperature (°C)", text)
        self.assertIn("unit unknown (no conversion assumed)", text)
        self.assertIn("no archived readings for this selected sensor/unit", text)
        self.assertEqual(json.loads(files["summary.json"])["temperatures"]["point_count"], 6)

    def test_invalid_nonfinite_missing_and_partial_source_rows_leave_gaps(self):
        self.start()
        self.append(
            "raw one,-5\nraw nan,NaN\nraw zero,0\nraw inf,Infinity\nraw negative inf,-Infinity\n"
            "not-a-record\nraw text,not-a-number\nraw empty,\nraw last,10\npartial close,30"
        )
        self.close()
        _, files, text, markup = self.download()
        graph = markup.series[0]
        self.assertEqual(graph["attributes"]["data-row-count"], "10")
        self.assertEqual(graph["attributes"]["data-point-count"], "3")
        self.assertEqual(graph["attributes"]["data-invalid-count"], "7")
        self.assertEqual(len(graph["circles"]), 3)
        line = next(path for path in graph["paths"] if path.get("class") == "temperature-line")
        self.assertEqual(line["data-segment-count"], "3")
        self.assertEqual(line["d"].count("M "), 3)
        self.assertNotIn("L ", line["d"])
        self.assertEqual(sum(path.get("class") == "temperature-gap" for path in graph["paths"]), 7)
        self.assertEqual([(float(p["cx"]), float(p["cy"])) for p in graph["circles"]], [
            (112, 288), (295.111, 201.333), (844.444, 28),
        ])
        for raw in ("not-a-record", "NaN", "Infinity", "not-a-number", "partial close"):
            self.assertIn(raw.encode(), files["temperatures.csv"])
            self.assertIn(raw, text)
        self.assertIn("partial record at the closing boundary", text)
        self.assertIn("invalid temperature records", text)
        self.assertIn("Invalid / missing — not plotted", text)
        self.assert_coordinates_finite(markup)

    def test_malformed_numeric_archive_cells_are_gaps_not_svg_coordinates(self):
        path = self.fixture_csv(["0", "-12.5", "bad", "NaN", "inf", "-Infinity", "", "2"])
        text = render_temperature_graphs(path, {"series": [], "temperature_status": "partial"})
        markup = GraphMarkup(text)
        graph = markup.series[0]
        self.assertEqual(graph["attributes"]["data-point-count"], "3")
        self.assertEqual(graph["attributes"]["data-invalid-count"], "5")
        line = next(path for path in graph["paths"] if path.get("class") == "temperature-line")
        self.assertEqual(line["data-segment-count"], "2")
        self.assertEqual(len(graph["circles"]), 3)
        self.assert_coordinates_finite(markup)

    def test_same_sensor_different_declared_units_are_never_joined_or_converted(self):
        path = self.fixture_csv(["0", "212", "20"])
        rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))
        rows[1]["unit"] = "f"
        with path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=TEMPERATURE_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        text = render_temperature_graphs(path, {"series": [], "temperature_status": "complete"})
        markup = GraphMarkup(text)
        self.assertEqual(len(markup.series), 2)
        celsius, fahrenheit = markup.series
        self.assertEqual(celsius["attributes"]["data-unit"], "c")
        self.assertEqual(fahrenheit["attributes"]["data-unit"], "f")
        line = next(path for path in celsius["paths"] if path.get("class") == "temperature-line")
        self.assertEqual(line["data-segment-count"], "2")
        self.assertNotIn("L ", line["d"])
        self.assertEqual([point["cx"] for point in celsius["circles"]], ["112.000", "936.000"])
        self.assertEqual(fahrenheit["circles"][0]["cx"], "524.000")
        self.assertIn("212", text)
        self.assertIn("unit boundary/boundaries", text)

    def test_empty_unconfigured_and_all_invalid_archives_do_not_fabricate_graphs(self):
        self.start(configured=False)
        self.close()
        _, _, text, markup = self.download()
        self.assertFalse(markup.series)
        self.assertNotIn("<svg", text)
        self.assertIn("No temperature source was set up", text)
        self.assertNotIn("archive status not_configured", text)
        self.assertIn("No temperatures have been invented", text)
        path = self.fixture_csv(["bad", "", "NaN"])
        text = render_temperature_graphs(path, {"series": [], "temperature_status": "partial"})
        self.assertNotIn("<svg", text)
        self.assertIn("all archived readings are invalid or missing", text)
        self.assertIn("3 invalid/missing readings", text)

    def test_rotation_breaks_the_line_without_sorting_wrong_clock_dates(self):
        self.start()
        self.append("2026-10-30 12:00,10\n")
        os.replace(self.logs / "sensor_BK.log", self.logs / "sensor_BK.log.1")
        (self.logs / "sensor_BK.log").write_text("1970-01-01,20\n1969-12-31,30\n", encoding="utf-8")
        self.close()
        _, files, text, markup = self.download()
        rows = list(csv.DictReader(io.StringIO(files["temperatures.csv"].decode())))
        self.assertEqual([row["raw_timestamp"] for row in rows],
                         ["2026-10-30 12:00", "1970-01-01", "1969-12-31"])
        line = next(path for path in markup.series[0]["paths"] if path.get("class") == "temperature-line")
        self.assertEqual(line["d"], "M 112.000 288.000 M 524.000 158.000 L 936.000 28.000")
        self.assertEqual(line["data-segment-count"], "2")
        self.assertIn("their duration is unknown", text)
        self.assertIn("source-file", text)
        self.assertIn("without an assumed time zone or clock correction", text)

    def test_untrusted_sensor_labels_raw_dates_and_log_text_are_escaped(self):
        label = 'Synthetic <img src=x onerror="bad()"> & "label"'
        timestamp = '<svg onload="bad()">1970 & raw</svg>'
        bad_value = '</title><script>unsafe()</script>'
        self.start([{"sensor_id": "BK", "label": label, "unit": "f"}])
        self.append(f"{timestamp},-12.5\nbad raw row,{bad_value}\n")
        self.close()
        _, files, text, markup = self.download()
        self.assertEqual(json.loads(files["summary.json"])["temperatures"]["series"][0]["label"], label)
        raw_rows = list(csv.DictReader(io.StringIO(files["temperatures.csv"].decode())))
        self.assertEqual(raw_rows[0]["raw_timestamp"], timestamp)
        self.assertIn(bad_value.encode(), files["temperatures.csv"])
        self.assertIn("&lt;img", text)
        self.assertIn("&lt;svg onload=&quot;bad()&quot;", text)
        self.assertIn("&lt;script&gt;unsafe()", text)
        self.assertNotIn("<script>", text)
        self.assertNotIn("<img", text)
        self.assertTrue(all(not key.startswith("on") for _, attrs in markup.tags for key in attrs))
        hostile_id = 'sensor" ><script>bad()</script>'
        path = self.fixture_csv(["1"], sensor_id=hostile_id, unit='unknown"><img src=x>',
                                source_file='x</title><script>bad()</script>')
        rendered = render_temperature_graphs(path, {"series": [], "temperature_status": "complete"})
        parsed = GraphMarkup(rendered)
        self.assertEqual(parsed.series[0]["attributes"]["data-sensor-id"], hostile_id)
        self.assertNotIn("<script>", rendered)
        self.assertNotIn("<img", rendered)
        self.assertIn("unrecognized declared unit", rendered)

    def test_spreadsheet_safe_sensor_id_stays_one_selected_series(self):
        self.start([{"sensor_id": "-BK", "label": "-Synthetic kettle", "unit": "f"}])
        self.append("raw fixture time,-5\n", "-BK")
        self.close()
        _, files, text, markup = self.download()
        self.assertEqual(len(markup.series), 1)
        self.assertEqual(markup.series[0]["attributes"]["data-point-count"], "1")
        self.assertIn("-Synthetic kettle", text)
        raw_rows = list(csv.DictReader(io.StringIO(files["temperatures.csv"].decode())))
        self.assertEqual(raw_rows[0]["sensor_id"], "'-BK")

    def test_skipped_backward_or_unreadable_source_orders_do_not_join_lines(self):
        path = self.fixture_csv(["10", "20", "30", "40", "50"])
        rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))
        for row, order in zip(rows, ["1", "3", "2", "bad", "5"]):
            row["source_order"] = order
        with path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=TEMPERATURE_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        text = render_temperature_graphs(path, {"series": [], "temperature_status": "partial"})
        markup = GraphMarkup(text)
        line = next(path for path in markup.series[0]["paths"] if path.get("class") == "temperature-line")
        self.assertEqual(line["data-segment-count"], "5")
        self.assertNotIn("L ", line["d"])
        self.assertEqual([point["cx"] for point in markup.series[0]["circles"]],
                         ["112.000", "318.000", "524.000", "730.000", "936.000"])
        self.assertIn("source-order", text)

    def test_missing_retained_segment_and_truncation_warnings_remain_in_html(self):
        self.start([
            {"sensor_id": "BK", "label": "Synthetic rotated source", "unit": "f"},
            {"sensor_id": "HLT", "label": "Synthetic truncated source", "unit": "c"},
        ])
        self.append("lost rotated reading,10\n")
        os.replace(self.logs / "sensor_BK.log", self.logs / "sensor_BK.log.1")
        (self.logs / "sensor_BK.log").write_text("retained replacement,20\n", encoding="utf-8")
        (self.logs / "sensor_BK.log.1").unlink()
        (self.logs / "sensor_HLT.log").write_text("1970,5\n", encoding="utf-8")
        self.close()
        _, files, text, markup = self.download()
        self.assertEqual(json.loads(files["summary.json"])["temperatures"]["temperature_status"], "partial")
        self.assertIn("no longer retained", text)
        self.assertIn("truncated or rewritten", text)
        self.assertIn("unknown positions and sizes", text)
        self.assertEqual([graph["attributes"]["data-point-count"] for graph in markup.series], ["1", "1"])

    def test_large_archive_uses_bounded_minmax_display_without_dropping_csv_rows(self):
        self.start()
        values = [str(index % 100) for index in range(2001)]
        values[0], values[1000], values[1001], values[-1] = "-123", "NaN", "999", "321"
        self.append("".join(f"1970 raw sample {index},{value}\n" for index, value in enumerate(values, 1)))
        self.close()
        _, files, text, markup = self.download()
        graph = markup.series[0]
        ranges = [path for path in graph["paths"] if path.get("class") == "temperature-range"]
        self.assertLessEqual(len(ranges), DISPLAY_BUCKETS)
        self.assertFalse(graph["circles"])
        self.assertEqual(sum(int(path["data-point-count"]) for path in ranges), 2000)
        self.assertEqual(sum(int(path["data-row-count"]) for path in ranges), 2001)
        self.assertEqual(min(float(path["data-min"]) for path in ranges), -123)
        self.assertEqual(max(float(path["data-max"]) for path in ranges), 999)
        self.assertTrue(any(float(path["data-max"]) == 321 for path in ranges[-1:]))
        self.assertEqual(len(list(csv.DictReader(io.StringIO(files["temperatures.csv"].decode())))), 2001)
        self.assertIn(b"1970 raw sample 2001", files["temperatures.csv"])
        self.assertIn("Display reduction: all 2001 archived rows", text)
        self.assertIn("Within-bucket order and individual gaps are not drawn", text)
        self.assertIn("no archived rows were removed", text)
        self.assertTrue(any(path.get("class") == "temperature-gap" for path in graph["paths"]))
        self.assertLess(len(graph["paths"]), DISPLAY_BUCKETS * 2 + 10)
        self.assert_coordinates_finite(markup)

    def test_constant_and_extreme_finite_values_have_finite_known_coordinates(self):
        for values, expected in (
            (["0", "0"], [("112.000", "158.000"), ("936.000", "158.000")]),
            (["-1.7976931348623157e308", "0", "1.7976931348623157e308"],
             [("112.000", "288.000"), ("524.000", "158.000"), ("936.000", "28.000")]),
        ):
            with self.subTest(values=values):
                path = self.fixture_csv(values)
                text = render_temperature_graphs(path, {"series": [], "temperature_status": "complete"})
                markup = GraphMarkup(text)
                self.assertEqual([(p["cx"], p["cy"]) for p in markup.series[0]["circles"]], expected)
                self.assert_coordinates_finite(markup)

    def test_late_upload_retry_restart_and_redownload_keep_original_cutoff_and_graph(self):
        self.start()
        self.append("1970 first,10\n1969 second,20\n")
        self.close()
        first_download, before, first_html, _ = self.download()
        original_zip = first_download.path.read_bytes()
        self.append("later server point,999\n")
        entry = {
            "entry_id": str(uuid4()), "kind": "note", "occurred_at": "2026-10-30T12:05:00Z",
            "source_id": "offline-phone", "data": {"text": "Late manual upload for closed fixture"},
        }
        endpoint = f"/api/days/{self.day_id}/entries"
        self.service.handle("POST", endpoint, {"entries": [entry]})
        self.service.handle("POST", endpoint, {"entries": [entry]})
        (self.logs / "sensor_BK.log").unlink()
        restarted = SummaryManager(BrewDayStore(self.store.path), self.archives)
        with patch.object(TemperatureLogs, "copy_interval", side_effect=AssertionError("Must not recopy")), \
             patch.object(TemperatureLogs, "capture_boundary", side_effect=AssertionError("Must not recapture")):
            restarted.finish_day(self.day_id, "manual")
            later_download, after, later_html, markup = self.download(restarted)
            self.assertEqual(restarted.download(self.day_id).path, later_download.path)
        self.assertEqual(first_download.path.read_bytes(), original_zip)
        self.assertNotEqual(first_download.path, later_download.path)
        self.assertEqual(before["temperatures.csv"], after["temperatures.csv"])
        self.assertEqual(
            first_html.split('<section aria-labelledby="temperature-graphs-heading">')[1].split("</section>")[0],
            later_html.split('<section aria-labelledby="temperature-graphs-heading">')[1].split("</section>")[0],
        )
        self.assertEqual(len(markup.series[0]["circles"]), 2)
        self.assertNotIn(b"later server point", after["temperatures.csv"])
        self.assertIn(entry["data"]["text"].encode(), after["summary.json"])

    def test_structural_csv_failures_and_graph_io_failures_are_not_successful_reports(self):
        self.start()
        self.append("1970 first,10\n")
        self.close()
        self.manager.prepare(self.day_id)
        path = self.archives / self.day_id / "temperatures.csv"
        manifest_path = path.with_suffix(".json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        original = path.read_bytes()
        for broken in (b"wrong,header\n", original.rsplit(b"\n", 2)[0] + b"\ntruncated\n",
                       original + b'"unclosed'):
            with self.subTest(broken=broken):
                path.write_bytes(broken)
                manifest["sha256"] = hashlib.sha256(broken).hexdigest()
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaisesRegex(SummaryError, "could not be graphed"):
                    self.manager.download(self.day_id)
                self.assertFalse(list(path.parent.glob("*.zip")))
        path.write_bytes(original)
        manifest["sha256"] = hashlib.sha256(original).hexdigest()
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with patch("cbpi4_BrewScribe.summary.render_temperature_graphs", side_effect=OSError("read failure")):
            with self.assertRaisesRegex(OSError, "read failure"):
                self.manager.download(self.day_id)
        self.assertFalse(list(path.parent.glob("*.zip")))


if __name__ == "__main__":
    unittest.main()
