"""Report-only regressions: readable display with unchanged original records."""

import copy
import csv
import io
import json
import tempfile
import unittest
import zipfile
from dataclasses import asdict
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfoNotFoundError

from cbpi4_BrewScribe.report import display_timestamp, display_zone, render_report, _duration, _reading_overview
from cbpi4_BrewScribe.store import BrewDayStore, Entry
from cbpi4_BrewScribe.summary import SummaryManager
from cbpi4_BrewScribe.recipes import recipe_state


class PrimaryContent(HTMLParser):
    def __init__(self, value):
        super().__init__()
        self.hidden = False
        self.text = []
        self.tags = []
        self.attributes = []
        self.feed(value)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attributes.extend(attrs)
        if tag == "details" and ("class", "raw-details") in attrs:
            self.hidden = True

    def handle_endtag(self, tag):
        if tag == "details":
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def report_summary(entries=()):
    return {
        "display_time_zone": "UTC",
        "day": {
            "day_id": str(uuid4()), "name": "Test batch", "started_at": "2026-10-30T12:00:00Z",
            "finished_at": "2026-10-30T16:00:00Z", "recipe": {},
        },
        "entries": list(entries), "recipe_prompts": [], "calculations": [], "warnings": [],
        "scope": "Includes entries received through receipt sequence #10. Disconnected clients may hold pending entries.",
        "temperatures": {"temperature_status": "not_configured", "point_count": 0},
    }


def report_entry(kind, data, sequence=1, **overrides):
    return {
        "entry_id": str(uuid4()), "day_id": str(uuid4()), "kind": kind, "data": data,
        "sequence": sequence, "occurred_at": "2026-10-30T15:00:00Z",
        "received_at": "2026-10-30T16:00:00Z", "source_id": "phone",
        "timing": {"occurred_time_quality": "client_reported"}, **overrides,
    }


class ReportRenderingTests(unittest.TestCase):
    def test_plato_is_labeled_as_plato_without_becoming_a_brix_measurement(self):
        entry = report_entry("gravity", {"vessel": "Mash Tun", "instrument": "hydrometer",
                                         "scale": "plato", "value": 12.3456})
        original = copy.deepcopy(entry)
        report = render_report(report_summary([entry]), "")
        if isinstance(report, bytes):
            report = report.decode()
        self.assertIn("12.35 °P", report)
        self.assertEqual(entry, original)

    def primary(self, summary):
        return " ".join(PrimaryContent(render_report(summary, "")).text)

    def test_overview_uses_received_readings_with_actual_context_not_inferred_final_results(self):
        summary = report_summary([
            report_entry("volume", {"value": 20, "unit": "l", "vessel": "HLT", "measurement_stage": "strike_water"}, 2),
            report_entry("volume", {"value": 6.25, "unit": "us_gal", "vessel": "Boil Kettle", "measurement_stage": "pre_boil"}, 8),
            report_entry("gravity", {"value": 1.05, "scale": "sg", "vessel": "Boil Kettle",
                                     "temperature": 68, "temperature_unit": "f"}, 9),
            report_entry("ph", {"value": 5.35, "vessel": "Mash Tun", "measurement_stage": "mash_start",
                                "temperature": 21, "temperature_unit": "c"}, 10),
        ])
        before = copy.deepcopy(summary)
        value = _reading_overview(summary)
        self.assertIn("6.25 US gal", value)
        self.assertNotIn("20 L", value)
        for expected in ["1.050 SG", "68 °F", "5.35", "21 °C", "Before boil", "Early mash",
                         "not inferred final results", "Last received reading"]:
            self.assertIn(expected, value)
        self.assertEqual(summary, before)
        empty = _reading_overview(report_summary())
        self.assertEqual(empty.count("Not recorded"), 3)
        self.assertNotIn("0 L", empty)

    def test_unknown_elapsed_time_is_not_rendered_as_zero_and_typed_tablets_are_retained(self):
        summary = report_summary([
            report_entry("addition", {"amount": amount, "unit": "tablet", "name": "Campden tablet",
                                     "quantity_input": raw}, i)
            for i, (amount, raw) in enumerate([(.5, "1/2 tablet"), (1, "1 tablet"), (2, "2 tablets")])
        ])
        summary["calculations"] = [{
            "kind": "volume_change", "vessel": "BK", "volume_unit": "l",
            "from_volume": 26, "to_volume": 23, "volume_change": -3,
            "elapsed_minutes": None, "entry_ids": [], "assumptions": "Compared in receipt order.",
        }]
        before = copy.deepcopy(summary)
        text = self.primary(summary)
        for expected in ["26 to 23 L (-3 L change); elapsed time unknown",
                         "0.5 tablets Campden tablet", "1 tablet Campden tablet",
                         "2 tablets Campden tablet", "Typed quantity: 1/2 tablet."]:
            self.assertIn(expected, text)
        self.assertNotIn("over 0 sec", text)
        self.assertEqual(summary, before)

    def test_elapsed_display_keeps_minutes_seconds_without_mutating_exact_timing(self):
        for seconds, label in [(0, "0 sec"), (.1, "less than 1 second"), (2.134, "about 2 sec"),
                               (59.55, "about 59 sec"), (59.999, "about 59 sec"),
                               (60, "1 min 0 sec"), (67.335, "about 1 min 7 sec"),
                               (73.421, "about 1 min 13 sec"), (285.875, "about 4 min 46 sec"),
                               (3661, "1 hr 1 min 1 sec")]:
            self.assertEqual(_duration(seconds / 60), label)
        summary = report_summary()
        summary["calculations"] = [{
            "kind": kind, "volume_unit": "l", "elapsed_minutes": 67335 / 60000,
            "vessel": "Boil Kettle", "from_volume": 5, "to_volume": 12, "volume_change": 7,
            "rate_per_minute": 7 / (67335 / 60000), "entry_ids": [],
        } for kind in ("average_volume_flow", "volume_change")]
        before = copy.deepcopy(summary)
        self.assertEqual(self.primary(summary).count("about 1 min 7 sec"), 2)
        self.assertEqual(summary, before)

    def test_ph_does_not_pad_precision_and_rates_are_explicitly_approximate(self):
        summary = report_summary([
            report_entry("ph", {"value": value, "vessel": "Mash tun"}, i)
            for i, value in enumerate((5.9, 5, 5.91), 1)
        ])
        rates = (5.5355, -.123456789, 0, .000123456789, 12345.6789)
        summary["calculations"] = [{
            "kind": "average_volume_flow", "vessel": "Boil kettle", "volume_unit": "l",
            "rate_per_minute": rate, "entry_ids": [],
        } for rate in rates]
        before = copy.deepcopy(summary)
        text = self.primary(summary)
        for expected in ("Mash tun · 5.9", "Mash tun · 5", "Mash tun · 5.91",
                         "about 5.5 L/min", "about -0.12 L/min", "about 0 L/min",
                         "about 0.00012 L/min", "about 1.2e+04 L/min"):
            self.assertIn(expected, text)
        self.assertNotIn("5.90", text)
        self.assertNotIn("5.00", text)
        self.assertNotIn("5.536 L/min", text)
        self.assertEqual(summary, before)

    def test_numeric_precision_limits_and_unpadded_recipe_target_are_honest(self):
        summary = report_summary([report_entry("ph", {"value": 5.3, "vessel": "Mash tun"})])
        summary["day"]["recipe"] = {
            "name": "Planned pH", "reference_values": {"mash_ph_target": 5.4},
        }
        before = copy.deepcopy(summary)
        text = self.primary(summary)
        self.assertIn("Mash tun · 5.3", text)
        self.assertIn("5.4", text)
        self.assertNotIn("5.40", text)
        self.assertIn("saved numeric values", text)
        self.assertIn("Typed trailing zeros in readings are not retained", text)
        self.assertNotIn("original precision", text)
        self.assertEqual(summary, before)

    def test_readings_additions_sample_temperatures_and_stages_are_human_readable(self):
        summary = report_summary([
            report_entry("volume", {"value": 20.123456789, "unit": "us_gal", "vessel": "Hot liquor tank", "measurement_stage": "strike_water"}),
            report_entry("gravity", {"value": 1.056789, "scale": "sg", "instrument": "hydrometer", "vessel": "Boil kettle", "measurement_stage": "pre_boil", "temperature": 68.123456, "temperature_unit": "f"}, 2),
            report_entry("ph", {"value": 5.23456789, "vessel": "Mash tun", "measurement_stage": "mash_start", "temperature": 21.123456, "temperature_unit": "c"}, 3),
            report_entry("addition", {"amount": 1.123456789, "unit": "oz", "name": "Cascade", "vessel": "Boil kettle", "measurement_stage": "boil", "addition_type": "hops", "alpha_acid_percent": 5.6789}, 4),
            report_entry("addition", {"amount": 3.14159265, "unit": "g", "name": "Calcium chloride", "vessel": "Hot liquor tank", "measurement_stage": "strike_water", "addition_type": "water"}, 5),
        ])
        before = copy.deepcopy(summary)
        text = self.primary(summary)
        for expected in ("Strike water", "Early mash", "Before boil", "Boil",
                         "Hot liquor tank · 20.123 US gal", "Boil kettle · 1.057 SG",
                         "Sample temperature: 68.1 °F", "Mash tun · 5.23", "Sample temperature: 21.1 °C",
                         "Hop addition", "1.123 oz Cascade", "Alpha acid: 5.68%",
                         "Water addition", "3.142 g Calcium chloride"):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.assertNotIn("20.123456789", text)
        self.assertNotIn("measurement_stage", text)
        self.assertNotIn(summary["day"]["day_id"], text)
        self.assertEqual(summary, before)

    def test_timeline_preserves_receipt_order_even_when_event_times_go_backwards(self):
        summary = report_summary([
            report_entry("note", {"text": "Arrived first"}, 8, occurred_at="2026-10-30T15:00:00Z"),
            report_entry("note", {"text": "Older offline note"}, 13, occurred_at="2026-10-29T15:00:00Z"),
        ])
        text = self.primary(summary)
        self.assertLess(text.index("Receipt #8"), text.index("Receipt #13"))
        self.assertLess(text.index("Arrived first"), text.index("Older offline note"))
        self.assertIn("Receipt order is upload order", text)
        self.assertIn("client-reported; clock not verified", text)

    def test_tiny_nonzero_and_extreme_values_stay_readable_and_custom_units_are_not_reinterpreted(self):
        summary = report_summary([
            report_entry("addition", {"vessel": "Hot liquor tank", "amount": 0.000000123456789, "unit": "custom drops", "name": "Treatment"}),
            report_entry("volume", {"vessel": "Boil kettle", "value": 1.234567890123e100, "unit": "l"}, 2),
            report_entry("addition", {"vessel": "Hot liquor tank", "amount": 2, "unit": "gal", "name": "Water"}, 3),
        ])
        text = self.primary(summary)
        self.assertIn("1.235e-07 custom drops", text)
        self.assertIn("1.235e+100 L", text)
        self.assertIn("2 gal Water", text)
        self.assertNotIn("2 US gal Water", text)
        self.assertNotIn("1.234567890123", text)

    def test_recipe_names_and_step_states_replace_internal_identifiers(self):
        prompt_id, step_id = str(uuid4()), "recipe-step-opaque"
        summary = report_summary([
            report_entry("ph", {"value": 5.2, "vessel": "Mash tun", "recipe_prompt_id": prompt_id, "measurement_stage": "mash_start"}),
            report_entry("step", {"event": "step_state_observed", "step": {"id": step_id, "name": "Saccharification rest", "status": "D"}}, 2),
            report_entry("step", {"event": "checkpoint_dismissal_received", "prompt_id": prompt_id}, 3),
            report_entry("step", {"event": "recipe_observed", "recipe": {"name": "Porter recipe", "steps": [{"id": step_id, "name": "Saccharification rest", "status": "A"}]}}, 4),
        ])
        summary["recipe_prompts"] = [{"prompt_id": prompt_id, "step_id": step_id, "step_name": "Saccharification rest", "recipe_name": "Porter recipe"}]
        text = self.primary(summary)
        self.assertIn("Recipe step: Saccharification rest", text)
        self.assertIn("Recipe: Porter recipe", text)
        self.assertIn("Saccharification rest — done", text)
        self.assertIn("Saccharification rest — active", text)
        self.assertIn("Dismissal does not confirm measurements", text)
        self.assertNotIn(prompt_id, text)
        self.assertNotIn(step_id, text)

    def test_unknown_recipe_and_stage_names_are_explicit_without_showing_codes(self):
        prompt_id = str(uuid4())
        summary = report_summary([
            report_entry("note", {"text": "Before transfer", "recipe_prompt_id": prompt_id, "measurement_stage": "unknown_stage_code"}),
            report_entry("step", {"event": "checkpoint_dismissal_received", "prompt_id": prompt_id}, 2),
        ])
        text = self.primary(summary)
        self.assertIn("Recipe checkpoint name unavailable", text)
        self.assertIn("Stage name unavailable", text)
        self.assertNotIn(prompt_id, text)
        self.assertNotIn("unknown_stage_code", text)
        self.assertIn(prompt_id, render_report(summary, ""))

    def test_dismissal_identifies_saved_reminder_stage_and_phase_without_recrediting_readings(self):
        first, last = str(uuid4()), str(uuid4())
        summary = report_summary([
            report_entry("ph", {"value": 5.36, "vessel": "Mash tun", "measurement_stage": "mash_end"}),
            report_entry("step", {"event": "checkpoint_dismissal_received", "prompt_id": first}, 2),
            report_entry("step", {"event": "checkpoint_dismissal_received", "prompt_id": last}, 3),
        ])
        summary["recipe_prompts"] = [
            {"prompt_id": first, "step_name": "Mash <A>", "measurement_stage": "mash_start", "phase": "A", "recorded_entries": []},
            {"prompt_id": last, "step_name": "Mash <A>", "measurement_stage": "mash_end", "phase": "D", "recorded_entries": []},
        ]
        before = copy.deepcopy(summary)
        text = self.primary(summary)
        self.assertIn("Recipe step: Mash <A> · Early mash reminder (observed active)", text)
        self.assertIn("Recipe step: Mash <A> · End of mash reminder (observed done)", text)
        self.assertEqual(text.count("Dismissal does not confirm measurements or additions."), 2)
        self.assertIn("Mash &lt;A&gt;", render_report(summary, ""))
        self.assertEqual(summary, before)
        self.assertNotIn("recipe_prompt_id", summary["entries"][0]["data"])

    def test_calculations_are_formatted_and_linked_to_human_receipt_numbers(self):
        volume = report_entry("volume", {"vessel": "Boil kettle", "value": 20, "unit": "us_gal", "measurement_stage": "pre_boil"}, 7)
        brix = report_entry("gravity", {"vessel": "Mash tun", "value": 12.3456789, "scale": "brix", "instrument": "refractometer"}, 8)
        summary = report_summary([volume, brix])
        summary["calculations"] = [
            {"kind": "average_volume_flow", "vessel": "Boil kettle", "vessel_id": "opaque-vessel-code", "volume_unit": "us_gal", "rate_per_minute": 0.123456789, "entry_ids": [volume["entry_id"]], "assumptions": "Same vessel and temperature basis."},
            {"kind": "refractometer_sg_estimate", "estimated_sg": 1.048765432, "wort_correction_factor": 1.03456789, "temperature_status": "needs_temperature", "entry_ids": [brix["entry_id"]]},
        ]
        text = self.primary(summary)
        for expected in ("about 0.12 US gal/min", "1.049 SG", "Wort correction factor: 1.035",
                         "Readings received as #7", "Readings received as #8", "Before boil",
                         "Sample temperature or compensation conditions need confirmation", "not a measured SG"):
            self.assertIn(expected, text)
        for code in ("opaque-vessel-code", volume["entry_id"], brix["entry_id"], "refractometer_sg_estimate", "1.048765432"):
            self.assertNotIn(code, text)

    def test_naive_unparseable_and_estimated_times_keep_their_qualification(self):
        summary = report_summary([
            report_entry("note", {"text": "Naive date"}, occurred_at="2026-10-30 15:00:00"),
            report_entry("note", {"text": "Bad date"}, 2, occurred_at="not-a-date"),
            report_entry("note", {"text": "Clock recovered"}, 3, occurred_at="1970-01-01T00:00:00Z", timing={
                "occurred_time_quality": "estimated", "estimated_occurred_at": "2026-10-30T15:00:00Z",
            }),
        ])
        text = self.primary(summary)
        self.assertIn("2026-10-30 15:00:00 — original value; time zone unknown", text)
        self.assertIn("not-a-date — original value; time zone unknown", text)
        self.assertIn("Estimated event time: 2026-10-30 15:00:00 UTC", text)
        self.assertIn("Original event time: 1970-01-01 00:00:00 UTC", text)
        self.assertIn("unverified; retained unchanged", text)

    def test_actual_lifecycle_actions_and_header_keep_the_clock_quality(self):
        summary = report_summary([
            report_entry("lifecycle", {"action": "started"}, timing={
                "occurred_time_quality": "synchronized",
            }),
            report_entry("lifecycle", {"action": "finished", "reason": "manual"}, 2, occurred_at="1970-01-01T00:00:00Z", timing={
                "occurred_time_quality": "estimated", "estimated_occurred_at": "2026-10-30T16:00:00Z",
            }),
        ])
        text = self.primary(summary)
        self.assertIn("Brew log started", text)
        self.assertIn("Brew log closed", text)
        self.assertIn("Closed by the brewer.", text)
        self.assertIn("clock synchronized", text)
        self.assertIn("Estimated event time: 2026-10-30 16:00:00 UTC", text)
        self.assertIn("Original event time: 1970-01-01", text)

    def test_local_display_handles_the_repeated_hour_at_dst_boundary(self):
        zone = display_zone("America/Los_Angeles")
        self.assertEqual(display_timestamp("2026-11-01T08:30:00Z", zone), "2026-11-01 01:30:00 PDT (UTC-07:00)")
        self.assertEqual(display_timestamp("2026-11-01T09:30:00Z", zone), "2026-11-01 01:30:00 PST (UTC-08:00)")
        self.assertEqual(display_timestamp("2026-03-08T10:30:00Z", zone), "2026-03-08 03:30:00 PDT (UTC-07:00)")
        self.assertEqual(display_timestamp("2026-10-30T15:00:00Z", display_zone("Asia/Kolkata")), "2026-10-30 20:30:00 IST (UTC+05:30)")

    def test_requested_timezone_is_used_in_report_without_rewriting_originals(self):
        summary = report_summary([report_entry("note", {"text": "Afternoon note"})])
        summary["display_time_zone"] = "America/Los_Angeles"
        before = copy.deepcopy(summary)
        text = self.primary(summary)
        self.assertIn("2026-10-30 08:00:00 PDT (UTC-07:00)", text)
        self.assertEqual(summary, before)
        self.assertIn("2026-10-30T15:00:00Z", render_report(summary, ""))

    def test_missing_timezone_database_is_a_clear_failure_not_local_fallback(self):
        with patch("cbpi4_BrewScribe.report.ZoneInfo", side_effect=ZoneInfoNotFoundError("missing")):
            with self.assertRaisesRegex(RuntimeError, "tzdata dependency"):
                display_zone("America/Los_Angeles")
            self.assertEqual(display_zone("UTC"), timezone.utc)
        with patch("cbpi4_BrewScribe.report.ZoneInfo", side_effect=OSError("cannot read")):
            with self.assertRaisesRegex(RuntimeError, "could not be read"):
                display_zone("America/Los_Angeles")
        with patch("cbpi4_BrewScribe.report.ZoneInfo", side_effect=ValueError("Invalid TZif data")):
            with self.assertRaisesRegex(RuntimeError, "could not be read"):
                display_zone("America/Los_Angeles")

    def test_untrusted_names_notes_units_and_raw_details_cannot_inject_markup(self):
        attack = '</pre><script>alert("unsafe")</script><img src="https://unsafe.example">'
        summary = report_summary([
            report_entry("note", {"text": attack, "recipe_prompt_id": "opaque"}),
            report_entry("addition", {"vessel": attack, "amount": 2, "unit": attack, "name": attack}, 2),
        ])
        summary["day"]["name"] = attack
        summary["warnings"] = [attack]
        summary["recipe_prompts"] = [{"prompt_id": "opaque", "step_name": attack, "recipe_name": attack}]
        value = render_report(summary, "")
        parsed = PrimaryContent(value)
        self.assertNotIn("script", parsed.tags)
        self.assertNotIn("img", parsed.tags)
        self.assertIn("&lt;script&gt;", value)
        self.assertIn(attack, " ".join(parsed.text))

    def test_offline_document_has_semantics_csp_local_downloads_and_no_active_content(self):
        value = render_report(report_summary(), "")
        parsed = PrimaryContent(value)
        self.assertEqual(parsed.tags.count("h1"), 1)
        self.assertIn("main", parsed.tags)
        self.assertIn("head", parsed.tags)
        for tag in ("script", "iframe", "img", "link", "object", "embed"):
            self.assertNotIn(tag, parsed.tags)
        self.assertIn("default-src 'none'; style-src 'unsafe-inline'", value)
        links = [item for name, item in parsed.attributes if name == "href"]
        self.assertEqual(links, ["#reading-overview", "#temperature-history", "#calculations-heading", "#entries-heading"])
        targets = {item for name, item in parsed.attributes if name == "id"}
        self.assertTrue(all(link[1:] in targets for link in links))
        self.assertIn(("data-brewscribe-report", "1"), parsed.attributes)
        for filename in ("summary.json", "events.csv", "temperatures.csv", "clock-observations.json"):
            self.assertIn(f"<code>{filename}</code>", value)
        self.assertFalse(any(name.startswith("on") for name, _ in parsed.attributes))
        self.assertIn("No supported calculations", value)
        self.assertIn("No entries received", value)

    def test_only_known_normalized_recipe_references_are_shown_as_planned(self):
        summary = report_summary()
        summary["day"]["recipe"] = {
            "name": "Porter recipe",
            "reference_values": {
                "mash_water": {"value": 35.123456, "unit": "l"},
                "sparge_water": {"value": 0, "unit": "l"},
                "grist": {"value": 10, "unit": "kg"},
                "water_grist_ratio": {"l_per_kg": 3.5123456, "us_qt_per_lb": 1.6834567},
                "ions_ppm": {"chloride": 100.123456, "sulfate": 50, "calcium": 75, "magnesium": 5, "sodium": 0, "bicarbonate": 40},
                "chloride_sulfate_ratio": 2.00246912, "mash_ph_target": 5.234567,
                "warnings": ["Recipe values are planned; verify the source water."],
            },
            "reference_input": {"MashWater": "35.123456 l"},
        }
        before = copy.deepcopy(summary)
        text = self.primary(summary)
        for expected in ("Recipe reference values", "Porter recipe", "35.123 L", "0 L", "10 kg",
                         "3.512 L/kg · 1.683 US qt/lb", "100.12 ppm", "50 ppm", "75 ppm", "5 ppm", "0 ppm", "40 ppm",
                         "Chloride : sulfate", "2:1", "5.23", "not actual readings or recorded additions",
                         "Missing values are not assumed", "verify the source water"):
            self.assertIn(expected, text)
        self.assertNotIn("reference_input", text)
        self.assertNotIn("35.123456", text)
        self.assertEqual(summary, before)

    def test_reference_snapshots_remain_distinct_and_exact_duplicates_are_not_repeated(self):
        first = {"name": "Porter recipe", "reference_values": {"water_grist_ratio": {"l_per_kg": 3}}}
        second = {"name": "Porter recipe", "reference_values": {"water_grist_ratio": {"l_per_kg": 4}}}
        summary = report_summary([
            report_entry("step", {"event": "recipe_observed", "recipe": first}, 2),
            report_entry("step", {"event": "recipe_observed", "recipe": second}, 5),
        ])
        summary["day"]["recipe"] = first
        text = self.primary(summary)
        self.assertEqual(text.count("3 L/kg"), 1)
        self.assertEqual(text.count("4 L/kg"), 1)
        self.assertIn("Saved when the log started", text)
        self.assertIn("Saved at receipt #5", text)
        self.assertNotIn("Saved at receipt #2", text)

    def test_recipe_stated_units_precede_approximate_conversions_without_changing_snapshots(self):
        recipe = recipe_state({"basic": {"name": "Stated units", "brewing_reference": {
            "mash_water": {"value": 7.5, "unit": "us_gal"},
            "sparge_water": {"value": 0, "unit": "l"},
            "grain_weight": {"value": "18", "unit": "lbs "},
        }}, "steps": []})
        summary = report_summary()
        summary["day"]["recipe"] = recipe
        before = copy.deepcopy(summary)
        text = self.primary(summary)
        for expected in ("7.5 US gal (about 28.4 L)", "18 lb (about 8.16 kg)", "0 L"):
            self.assertIn(expected, text)
        self.assertEqual(summary, before)
        for value in (None, True, "", "wrong", 8):
            recipe["reference_input"]["mash_water"]["value"] = value
            text = self.primary(summary)
            self.assertIn("28.391 L", text)
            self.assertNotIn("7.5 US gal", text)

    def test_equal_normalized_facts_with_different_stated_units_keep_both_historical_observations(self):
        first = recipe_state({"basic": {"brewing_reference": {
            "mash_water": {"value": 7.5, "unit": "us_gal"},
        }}, "steps": []})
        second = copy.deepcopy(first)
        second["reference_input"]["mash_water"] = first["reference_values"]["mash_water"].copy()
        summary = report_summary([report_entry("step", {"recipe": second}, 5)])
        summary["day"]["recipe"] = first
        text = self.primary(summary)
        self.assertIn("7.5 US gal (about 28.4 L)", text)
        self.assertIn("28.39058838 L", text)
        self.assertIn("Saved at receipt #5", text)

    def test_missing_unknown_or_unusable_recipe_facts_are_not_invented(self):
        for recipe in ({}, {"name": "Names only"}, {
            "name": "Unsupported facts",
            "reference_values": {
                "water_grist_ratio": {"l_per_kg": "unknown", "us_qt_per_lb": -2},
                "chloride_sulfate_ratio": None, "mash_ph_target": 20,
                "ions_ppm": {"chloride": True, "sulfate": -20},
                "mash_water": {"value": 20, "unit": "unknown"},
            },
        }):
            with self.subTest(recipe=recipe):
                summary = report_summary()
                summary["day"]["recipe"] = recipe
                text = self.primary(summary)
                self.assertNotIn("Recipe reference values", text)
                self.assertNotIn("ppm", text)
                self.assertNotIn("L/kg", text)

    def test_reference_names_and_notices_are_escaped(self):
        summary = report_summary()
        summary["day"]["recipe"] = {
            "name": "<script>unsafe()</script>",
            "reference_values": {"mash_ph_target": 5.2, "warnings": ["<img src=x onerror=unsafe()>"]},
        }
        parsed = PrimaryContent(render_report(summary, ""))
        self.assertNotIn("script", parsed.tags)
        self.assertNotIn("img", parsed.tags)
        self.assertIn("<script>unsafe()</script>", " ".join(parsed.text))


class ReportDownloadTests(unittest.TestCase):
    def test_json_csv_and_clock_provenance_preserve_full_original_precision(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = BrewDayStore(root / "test.sqlite3", clock=lambda: datetime(2026, 10, 30, 22, tzinfo=timezone.utc))
            manager = SummaryManager(store, root / "archives")
            day = manager.start_day(name="Precision batch")
            original_data = {
                "vessel": "Mash tun", "vessel_id": "opaque-vessel-id", "value": 5.234567890123,
                "temperature": 21.123456789, "temperature_unit": "c", "measurement_stage": "mash_start",
            }
            store.append(day.day_id, [Entry(str(uuid4()), "ph", "2026-10-30T21:59:00Z", "phone", original_data)])
            manager.finish_day(day.day_id, "manual")
            before = store.snapshot(day.day_id, include_clock_observations=True)
            download = manager.download(day.day_id, "America/Los_Angeles")
            with zipfile.ZipFile(download.path) as bundle:
                summary = json.loads(bundle.read("summary.json"))
                rows = list(csv.DictReader(io.StringIO(bundle.read("events.csv").decode("utf-8"))))
                clocks = json.loads(bundle.read("clock-observations.json"))
                report = bundle.read("summary.html").decode("utf-8")
            self.assertEqual(summary["entries"], [asdict(entry) for entry in before["entries"]])
            self.assertEqual(summary["day"], asdict(before["day"]))
            self.assertEqual(clocks, before["clock_observations"])
            ph = next(row for row in rows if row["kind"] == "ph")
            self.assertEqual(json.loads(ph["data_json"]), original_data)
            self.assertEqual(ph["raw_occurred_at"], before["entries"][1].occurred_at)
            self.assertEqual(ph["raw_received_at"], before["entries"][1].received_at)
            self.assertIn("Mash tun · 5.23", report)
            self.assertIn("Brew log started", report)
            self.assertIn("Brew log closed", report)
            self.assertIn("21.1 °C", report)
            self.assertIn("5.234567890123", report)
            self.assertIn("Archived temperature timestamps remain exactly as logged", report)

    def test_linked_manual_receipt_addresses_a_pending_recipe_checkpoint_without_dismissing_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = BrewDayStore(root / "test.sqlite3", clock=lambda: datetime(2026, 10, 30, 22, tzinfo=timezone.utc))
            manager = SummaryManager(store, root / "archives")
            day = manager.start_day(name="Recipe receipts")
            store.observe_recipe({
                "name": "Porter recipe", "steps": [
                    {"id": "mash-step", "name": "Mash rest", "type": "MashStep", "status": "A", "props": {}},
                ],
            })
            prompt = store.recipe_prompts(day.day_id)[0]
            entry_id = str(uuid4())
            store.append(day.day_id, [Entry(entry_id, "ph", "2026-10-30T21:59:00Z", "phone", {
                "vessel": "Mash tun", "value": 5.2, "recipe_prompt_id": prompt["prompt_id"],
            })])
            manager.finish_day(day.day_id, "manual")
            download = manager.download(day.day_id)
            with zipfile.ZipFile(download.path) as bundle:
                summary = json.loads(bundle.read("summary.json"))
            saved = summary["recipe_prompts"][0]
            self.assertEqual(saved["status"], "pending")
            self.assertEqual(saved["recorded_entries"], [entry_id])
            self.assertFalse(any("unconfirmed" in warning for warning in summary["warnings"]))

    def test_a_withdrawn_reading_no_longer_answers_its_checkpoint_but_a_correction_does(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = BrewDayStore(root / "test.sqlite3", clock=lambda: datetime(2026, 10, 30, 22, tzinfo=timezone.utc))
            day = SummaryManager(store, root / "archives").start_day(name="Taken back")
            store.observe_recipe({"name": "Porter recipe", "steps": [
                {"id": "mash-step", "name": "Mash rest", "type": "MashStep", "status": "A", "props": {}},
            ]})
            prompt_id = store.recipe_prompts(day.day_id)[0]["prompt_id"]
            reading = lambda value, **extra: Entry(str(uuid4()), "ph", "2026-10-30T21:59:00Z", "phone", {
                "vessel": "Mash tun", "value": value, "recipe_prompt_id": prompt_id, **extra,
            })
            first = reading(5.42)
            store.append(day.day_id, [first])
            fixed = reading(5.24, replaces=first.entry_id)
            store.append(day.day_id, [fixed])
            self.assertEqual(store.recipe_prompts(day.day_id)[0]["recorded_entries"], [fixed.entry_id])
            store.append(day.day_id, [Entry(str(uuid4()), "withdrawal", "2026-10-30T22:00:00Z", "phone", {
                "withdraws": [fixed.entry_id],
            })])
            self.assertEqual(store.recipe_prompts(day.day_id)[0]["recorded_entries"], [])


if __name__ == "__main__":
    unittest.main()
