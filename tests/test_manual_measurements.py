import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from uuid import uuid4

from cbpi4_BrewScribe.calculations import refractometer_estimate
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore, superseded_entries
from cbpi4_BrewScribe.summary import SummaryManager


class ManualMeasurementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = BrewDayStore(Path(self.temp.name) / "brewday.sqlite3")
        self.service = BrewDayService(self.store)
        self.day = self.store.start_day()
        self.target = f"/api/days/{self.day.day_id}/entries"

    def entry(self, kind, **data):
        return {
            "entry_id": str(uuid4()), "kind": kind, "occurred_at": "2026-10-29T21:00:00Z",
            "source_id": "manual-browser", "data": {"vessel": "Mash Tun", "vessel_id": "mash-id", **data},
        }

    def test_ph_and_stage_work_without_any_recipe_connection(self):
        entry = self.entry("ph", value=5.3, temperature=20, temperature_unit="c", measurement_stage="mash")
        _, response = self.service.handle("POST", self.target, {"entries": [entry]})
        self.assertEqual(response["entries"][0]["data"], entry["data"])
        self.assertEqual(self.store.get_day(self.day.day_id).recipe, {})
        self.assertEqual(self.service.handle("POST", self.target, {"entries": [entry]})[1], response)

    def withdrawal(self, *targets):
        return {**self.entry("withdrawal"), "data": {"withdraws": list(targets)}}

    def test_correct_and_undo_add_entries_and_leave_the_originals_in_the_log(self):
        # Correct... and Undo never edit the log; they add entries naming what they take back.
        first, second = (self.entry("volume", value=value, unit="us_gal", measurement_stage="mash_start") for value in (7.5, 7.0))
        ph = self.entry("ph", value=5.42, measurement_stage="mash_start")
        self.service.handle("POST", self.target, {"entries": [first, second, ph]})
        fixed = self.entry("volume", value=6.5, unit="us_gal", measurement_stage="mash_start", replaces=first["entry_id"])
        undo = self.withdrawal(ph["entry_id"])
        _, response = self.service.handle("POST", self.target, {"entries": [fixed, undo]})
        self.assertEqual([entry["data"] for entry in response["entries"]], [fixed["data"], undo["data"]])
        self.assertEqual(self.service.handle("POST", self.target, {"entries": [fixed, undo]})[1], response)
        stored = self.store.entries(self.day.day_id)
        self.assertTrue({first["entry_id"], ph["entry_id"]} <= {entry.entry_id for entry in stored})
        self.assertEqual(superseded_entries(stored), {
            first["entry_id"]: ("replaced", fixed["entry_id"]), ph["entry_id"]: ("withdrawn", undo["entry_id"]),
        })
        calculations, _ = SummaryManager._calculations(stored)
        self.assertEqual([(item["from_volume"], item["to_volume"]) for item in calculations], [(7.0, 6.5)])

    def test_corrections_and_withdrawals_must_name_a_reading_already_in_this_log(self):
        ph = self.entry("ph", value=5.42)
        self.service.handle("POST", self.target, {"entries": [ph]})
        started = self.store.entries(self.day.day_id)[0].entry_id
        for bad in (
            self.withdrawal(str(uuid4())), self.withdrawal(), self.withdrawal(started),
            self.withdrawal(ph["entry_id"], ph["entry_id"]), self.withdrawal(ph["entry_id"].upper()),
            {**self.entry("withdrawal"), "data": {"withdraws": [ph["entry_id"]], "vessel": "Mash Tun"}},
            self.entry("volume", value=7, unit="us_gal", replaces=ph["entry_id"]),
            self.entry("ph", value=5.3, replaces=str(uuid4())),
        ):
            with self.subTest(bad=bad), self.assertRaises(APIError):
                self.service.handle("POST", self.target, {"entries": [bad]})
        self.assertEqual(len(self.store.entries(self.day.day_id)), 2)

    def test_the_report_keeps_taken_back_entries_but_reads_only_the_ones_that_stand(self):
        ph, wrong = self.entry("ph", value=5.42, measurement_stage="mash_start"), self.entry("ph", value=4.2)
        self.service.handle("POST", self.target, {"entries": [ph, wrong]})
        self.service.handle("POST", self.target, {"entries": [
            self.entry("ph", value=5.24, measurement_stage="mash_start", replaces=ph["entry_id"]),
            self.withdrawal(wrong["entry_id"]),
        ]})
        self.service.summaries.finish_day(self.day.day_id, "manual")
        with zipfile.ZipFile(self.service.summaries.download(self.day.day_id).path) as archive:
            page = archive.read("summary.html").decode()
        sheet, log = page.split('<details class="entries">')
        self.assertIn('<td class="n ph">5.24</td>', sheet)
        self.assertNotIn("5.42", sheet)
        self.assertNotIn("4.20", sheet)
        self.assertIn("1 entry was corrected and 1 withdrawn. This sheet shows the latest values; the entry log keeps "
                      "every version.", sheet)
        self.assertRegex(log, r"pH 5\.42 · Mash Tun · Early mash \(replaced by #\d+\)")
        self.assertRegex(log, r"pH 4\.20 · Mash Tun · no stage \(withdrawn by #\d+\)")
        self.assertRegex(log, r"pH 5\.24 · Mash Tun · Early mash \(corrects #\d+\)")
        self.assertRegex(log, r"Took back #\d+")

    def test_strike_water_and_water_additions_keep_original_quantity_and_units(self):
        readings = [
            self.entry("volume", value=8, unit="us_gal", measurement_stage="strike_water"),
            self.entry("addition", name="Calcium chloride", amount=3.25, unit="g",
                       addition_type="water", quantity_input="3.25g", measurement_stage="strike_water"),
            self.entry("addition", name="Lactic acid (88%)", amount=2.5, unit="mL",
                       addition_type="water", quantity_input="2.5 mL", measurement_stage="mash_start"),
        ]
        _, response = self.service.handle("POST", self.target, {"entries": readings})
        self.assertEqual([entry["data"] for entry in response["entries"]], [entry["data"] for entry in readings])
        self.assertEqual(self.service.handle("POST", self.target, {"entries": readings})[1], response)
        self.assertEqual(len([entry for entry in self.store.entries(self.day.day_id) if entry.kind == "addition"]), 2)

    def sparge(self, **changes):
        """A Sparge water volume from the HLT, as BrewScribe's page saves one worked out from the HLT's levels. A change
        to None leaves that field out."""
        data = {"vessel": "HLT", "vessel_id": "hlt-id", "value": 5.4, "unit": "us_gal", "basis": "observed",
                "measurement_stage": "sparge_water", "level_before": 10, "level_after": 4.6, **changes}
        return {**self.entry("volume"), "data": {key: value for key, value in data.items() if value is not None}}

    def test_sparge_water_keeps_the_hlts_levels_or_a_typed_volume_and_any_reading_may_use_its_stage(self):
        stage = {"measurement_stage": "sparge_water"}
        entries = [
            self.sparge(),
            # To a computer, 10.04 less 4.6 is 5.4399999999999995: the page rounds it to the decimals typed.
            self.sparge(value=5.44, level_before=10.04),
            self.sparge(value=5.5, level_before=None, level_after=None),
            self.entry("ph", vessel="HLT", value=5.62, **stage),
            self.entry("gravity", vessel="HLT", value=1.002, scale="sg", instrument="hydrometer", **stage),
            self.entry("addition", vessel="HLT", name="Lactic acid", amount=2, unit="mL", addition_type="water", **stage),
            {**self.entry("note"), "data": {"text": "Sparge water ran clear", **stage}},
        ]
        _, response = self.service.handle("POST", self.target, {"entries": entries})
        self.assertEqual([entry["data"] for entry in response["entries"]], [entry["data"] for entry in entries])

    def test_the_hlts_levels_follow_the_sparge_waters_rules_in_plain_words(self):
        for changes, words in (
            ({"level_after": None}, "The HLT's levels before and after the sparge go together: send both, or neither"),
            ({"level_before": None}, "go together"),
            ({"measurement_stage": "strike_water"}, "belong only to a Sparge water reading"),
            ({"measurement_stage": None}, "belong only to a Sparge water reading"),
            ({"level_before": "10"}, "The HLT's level before the sparge must be a number"),
            ({"level_after": True}, "The HLT's level after the sparge must be a number"),
            ({"level_before": float("inf")}, "The HLT's level before the sparge must be finite"),
            ({"level_before": 4.6, "level_after": -1, "value": 5.6}, "The HLT's levels can't be negative"),
            ({"level_after": 10, "value": 0}, "The HLT's level after the sparge must be lower than its level before"),
            ({"level_after": 12, "value": 0}, "must be lower than its level before"),
            ({"value": 5.3}, "The sparge water must be the HLT's level before the sparge less its level after"),
            ({"value": 5.4001}, "less its level after"),
            # When the kept level before was given comes only with the levels, as a time with its time zone.
            ({"level_before": None, "level_after": None, "value": 5.5, "level_before_at": "2026-11-22T18:00:00Z"},
             "When the HLT's level before the sparge was given goes only with both levels"),
            ({"level_before_at": "2026-11-22 18:00"}, "must be a time with its time zone"),
            ({"level_before_at": 1764000000}, "must be a time with its time zone"),
        ):
            with self.subTest(changes=changes), self.assertRaises(APIError) as caught:
                self.service.handle("POST", self.target, {"entries": [self.sparge(**changes)]})
            self.assertIn(words, str(caught.exception))
            self.assertEqual(caught.exception.status, 400)
        self.assertEqual(len(self.store.entries(self.day.day_id)), 1)
        # With both levels it's kept as sent.
        given = self.sparge(level_before_at="2026-11-22T18:00:00.000Z")
        _, response = self.service.handle("POST", self.target, {"entries": [given]})
        self.assertEqual(response["entries"][0]["data"]["level_before_at"], "2026-11-22T18:00:00.000Z")

    def test_the_download_never_compares_the_sparge_water_with_the_hlts_volumes(self):
        # Sparge water is what went from the HLT into the mash tun, not what the HLT held.
        hlt = {"vessel": "HLT", "vessel_id": "hlt-id", "unit": "us_gal"}
        self.service.handle("POST", self.target, {"entries": [
            self.entry("volume", **hlt, value=15, measurement_stage="strike_water"), self.sparge(),
            self.entry("volume", **hlt, value=4.5, measurement_stage="first_runnings"),
        ]})
        calculations, _ = SummaryManager._calculations(self.store.entries(self.day.day_id))
        self.assertEqual([(item["from_volume"], item["to_volume"]) for item in calculations], [(15, 4.5)])

    def test_water_additions_cannot_carry_hop_metadata_or_invalid_raw_quantity(self):
        for data in (
            {"addition_type": "water", "alpha_acid_percent": 10},
            {"addition_type": "invented"}, {"addition_type": "water", "quantity_input": ""},
            {"addition_type": "water", "quantity_input": 3},
            {"addition_type": "water", "quantity_input": "x" * 129},
        ):
            with self.subTest(data=data), self.assertRaises(APIError):
                self.service.handle("POST", self.target, {"entries": [
                    self.entry("addition", name="Gypsum", amount=3, unit="g", **data),
                ]})
        self.assertEqual(len(self.store.entries(self.day.day_id)), 1)

    def test_mixed_worksheet_readings_save_together_without_sharing_sample_metadata(self):
        readings = [
            self.entry("volume", value=20, unit="us_gal", basis="observed", measurement_stage="mash_start"),
            self.entry("gravity", value=12, scale="brix", instrument="refractometer",
                       temperature=72, temperature_unit="f", wort_correction_factor=1.04,
                       temperature_compensation="yes", atc_range_confirmed=True,
                       measurement_stage="mash_start"),
            self.entry("ph", value=5.35, temperature=20, temperature_unit="c", measurement_stage="mash_start"),
        ]
        clock = str(uuid4())
        for reading in readings:
            reading["source_clock"] = {"clock_id": clock, "monotonic_ms": 1000}
        _, response = self.service.handle("POST", self.target, {"entries": readings})
        self.assertEqual([entry["kind"] for entry in response["entries"]], ["volume", "gravity", "ph"])
        self.assertEqual([entry["data"] for entry in response["entries"]], [entry["data"] for entry in readings])
        self.service.handle("POST", self.target, {"entries": readings})
        actual = [entry for entry in self.store.entries(self.day.day_id) if entry.kind in {"volume", "gravity", "ph"}]
        self.assertEqual(len(actual), 3)
        self.assertEqual([entry.entry_id for entry in actual], [entry["entry_id"] for entry in readings])
        self.assertNotIn("temperature", actual[0].data)
        self.assertEqual((actual[1].data["temperature"], actual[1].data["temperature_unit"]), (72, "f"))
        self.assertEqual((actual[2].data["temperature"], actual[2].data["temperature_unit"]), (20, "c"))

    def test_invalid_filled_worksheet_reading_prevents_partial_bundle_save(self):
        readings = [
            self.entry("volume", value=20, unit="us_gal"),
            self.entry("gravity", value=12, scale="sg", instrument="hydrometer"),
            self.entry("ph", value=5.35, temperature=20, temperature_unit="c"),
        ]
        with self.assertRaises(APIError):
            self.service.handle("POST", self.target, {"entries": readings})
        self.assertEqual(len(self.store.entries(self.day.day_id)), 1)

    def test_invalid_ph_and_temperature_do_not_partially_save_a_batch(self):
        good = self.entry("ph", value=5.3)
        for data in (
            {"value": -0.1}, {"value": 14.1}, {"value": True}, {"value": float("nan")},
            {"value": 5.3, "temperature": 20}, {"value": 5.3, "temperature": -274, "temperature_unit": "c"},
            {"value": 5.3, "measurement_stage": "invented"},
        ):
            with self.subTest(data=data), self.assertRaises(APIError):
                self.service.handle("POST", self.target, {"entries": [good, self.entry("ph", **data)]})
        self.assertEqual(len(self.store.entries(self.day.day_id)), 1)

    def test_early_and_end_mash_readings_remain_distinct_in_the_download(self):
        entries = [
            self.entry("ph", value=value, temperature=20, temperature_unit="c", measurement_stage=stage)
            for stage, value in (("mash_start", 5.3), ("mash_end", 5.4))
        ]
        _, response = self.service.handle("POST", self.target, {"entries": entries})
        self.assertEqual([entry["data"] for entry in response["entries"]], [entry["data"] for entry in entries])
        self.service.summaries.finish_day(self.day.day_id, "manual")
        with zipfile.ZipFile(self.service.summaries.download(self.day.day_id).path) as archive:
            summary = json.loads(archive.read("summary.json"))
        readings = [entry["data"] for entry in summary["entries"] if entry["kind"] == "ph"]
        self.assertEqual(readings, [entry["data"] for entry in entries])

    def test_refractometer_metadata_and_raw_brix_survive_export(self):
        entry = self.entry(
            "gravity", instrument="refractometer", scale="brix", value=12,
            wort_correction_factor=1.04, temperature_compensation="yes", atc_range_confirmed=True,
        )
        self.service.handle("POST", self.target, {"entries": [entry]})
        saved = self.store.entries(self.day.day_id)[-1]
        self.assertEqual(saved.data, entry["data"])
        calculations, warnings = SummaryManager._calculations([saved])
        self.assertEqual(calculations[0]["kind"], "refractometer_sg_estimate")
        self.assertAlmostEqual(calculations[0]["estimated_sg"], 1.046441535179445)
        self.assertTrue(calculations[0]["suitable_for_advice"])
        self.assertEqual(warnings, [])

    def test_runnings_are_distinct_from_each_other_and_mixed_kettle_ph_without_a_recipe(self):
        entries = [
            self.entry(
                "ph", vessel="Boil Kettle", vessel_id="boil-id", value=value,
                temperature=68, temperature_unit="f", measurement_stage=stage,
            )
            for stage, value in (("first_runnings", 5.4), ("last_runnings", 5.9), ("pre_boil", 5.5))
        ]
        _, response = self.service.handle("POST", self.target, {"entries": entries})
        self.assertEqual([entry["data"] for entry in response["entries"]], [entry["data"] for entry in entries])
        self.service.summaries.finish_day(self.day.day_id, "manual")
        with zipfile.ZipFile(self.service.summaries.download(self.day.day_id).path) as archive:
            summary = json.loads(archive.read("summary.json"))
        readings = [entry["data"] for entry in summary["entries"] if entry["kind"] == "ph"]
        self.assertEqual(readings, [entry["data"] for entry in entries])

    def test_acid_addition_and_before_after_ph_keep_actual_data_and_receipt_order(self):
        readings = [
            self.entry("ph", value=5.7, temperature=20, temperature_unit="c", measurement_stage="mash_start"),
            self.entry(
                "addition", name="Lactic acid (88% w/w)", amount=1.5, unit="mL",
                measurement_stage="mash_start",
            ),
            self.entry("ph", value=5.4, temperature=20, temperature_unit="c", measurement_stage="mash_start"),
        ]
        _, response = self.service.handle("POST", self.target, {"entries": readings})
        _, replay = self.service.handle("POST", self.target, {"entries": readings})
        self.assertEqual(replay, response)
        actual = [entry for entry in self.store.entries(self.day.day_id) if entry.kind in {"ph", "addition"}]
        self.assertEqual([entry.kind for entry in actual], ["ph", "addition", "ph"])
        self.assertEqual([entry.data for entry in actual], [entry["data"] for entry in readings])
        self.assertEqual([entry.sequence for entry in actual], sorted(entry.sequence for entry in actual))

    def test_hops_preserve_weight_alpha_acid_and_unknown_percent_in_export(self):
        entries = [
            self.entry("addition", name="Citra", amount=2.125, unit="oz",
                       addition_type="hops", alpha_acid_percent=12.5679),
            self.entry("addition", name="Old hops", amount=10, unit="g",
                       addition_type="hops", alpha_acid_percent=0),
            self.entry("addition", name="Unknown alpha", amount=1, unit="oz", addition_type="hops"),
        ]
        _, response = self.service.handle("POST", self.target, {"entries": entries})
        self.assertEqual([entry["data"] for entry in response["entries"]], [entry["data"] for entry in entries])
        self.assertEqual(self.service.handle("POST", self.target, {"entries": entries})[1], response)
        self.service.summaries.finish_day(self.day.day_id, "manual")
        with zipfile.ZipFile(self.service.summaries.download(self.day.day_id).path) as archive:
            summary = json.loads(archive.read("summary.json"))
        additions = [entry["data"] for entry in summary["entries"] if entry["kind"] == "addition"]
        self.assertEqual(additions, [entry["data"] for entry in entries])

    def test_invalid_hop_metadata_rejects_the_whole_batch(self):
        good = self.entry("addition", name="Citra", amount=1, unit="oz", addition_type="hops")
        for invalid in (
            {"alpha_acid_percent": -0.1}, {"alpha_acid_percent": 100.1},
            {"alpha_acid_percent": True}, {"alpha_acid_percent": float("nan")},
            {"alpha_acid_percent": "12.5"}, {"unit": "mL"},
            {"addition_type": "unknown"}, {"addition_type": None},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(APIError):
                bad = self.entry("addition", **{**good["data"], **invalid})
                self.service.handle("POST", self.target, {"entries": [good, bad]})
        with self.assertRaises(APIError):
            self.service.handle("POST", self.target, {"entries": [
                self.entry("addition", name="Water", amount=1, unit="l", alpha_acid_percent=5),
            ]})
        self.assertEqual(len(self.store.entries(self.day.day_id)), 1)

    def test_changed_hop_alpha_cannot_overwrite_an_original_entry(self):
        entry = self.entry("addition", name="Citra", amount=1, unit="oz",
                           addition_type="hops", alpha_acid_percent=12.5)
        self.service.handle("POST", self.target, {"entries": [entry]})
        entry["data"]["alpha_acid_percent"] = 13
        with self.assertRaises(APIError) as caught:
            self.service.handle("POST", self.target, {"entries": [entry]})
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(self.store.entries(self.day.day_id)[-1].data["alpha_acid_percent"], 12.5)

    def test_temperature_and_wort_factor_are_not_guessed(self):
        result = refractometer_estimate(12)
        self.assertAlmostEqual(result["estimated_sg"], 1.0483782421572725)
        self.assertIsNone(result["wort_correction_factor"])
        self.assertFalse(result["suitable_for_advice"])
        self.assertEqual(result["temperature_status"], "needs_temperature")
        self.assertEqual(len(result["warnings"]), 2)
        # The page sets a Brix OG against the plan with these same SGs (tests/browser_math.test.mjs)
        self.assertEqual(refractometer_estimate(12.4)["estimated_sg"], 1.0500618564954323)
        self.assertEqual(refractometer_estimate(15.3)["estimated_sg"], 1.0624125831866809)

    def test_atc_requires_confirmed_conditions_and_is_not_applied_twice(self):
        pending = refractometer_estimate(12, 1.04, temperature_compensation="yes")
        confirmed = refractometer_estimate(12, 1.04, temperature_compensation="yes", atc_range_confirmed=True)
        self.assertFalse(pending["suitable_for_advice"])
        self.assertTrue(confirmed["suitable_for_advice"])
        self.assertEqual(pending["estimated_sg"], confirmed["estimated_sg"])

    def test_sample_at_calibration_temperature_is_usable_but_hot_sample_is_not_fake_corrected(self):
        cold = refractometer_estimate(12, 1.04, 68, "f", 68, "no")
        hot = refractometer_estimate(12, 1.04, 140, "f", 68, "no")
        self.assertTrue(cold["suitable_for_advice"])
        self.assertFalse(hot["suitable_for_advice"])
        self.assertEqual(hot["temperature_status"], "needs_instrument_correction")
        self.assertEqual(cold["estimated_sg"], hot["estimated_sg"])
        self.assertAlmostEqual(
            cold["estimated_sg"], refractometer_estimate(12, 1.04, 20, "c", 20, "no")["estimated_sg"]
        )

    def test_brix_formula_reference_values_and_input_bounds(self):
        self.assertEqual(refractometer_estimate(0)["estimated_sg"], 1)
        self.assertAlmostEqual(refractometer_estimate(10)["estimated_sg"], 1.040, places=3)
        self.assertAlmostEqual(refractometer_estimate(20)["estimated_sg"], 1.083, places=3)
        for args in ((True,), (-1,), (41,), (float("nan"),), (12, 0), (12, -1), (12, 0.1), (12, 1e-320)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                refractometer_estimate(*args)

    def test_raw_out_of_conversion_range_reading_is_retained_with_an_explicit_report_warning(self):
        entry = self.entry("gravity", instrument="refractometer", scale="brix", value=45)
        self.service.handle("POST", self.target, {"entries": [entry]})
        calculations, warnings = SummaryManager._calculations([self.store.entries(self.day.day_id)[-1]])
        self.assertEqual(calculations, [])
        self.assertIn("0 to 40", warnings[0])


if __name__ == "__main__":
    unittest.main()
