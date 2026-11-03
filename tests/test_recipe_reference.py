import copy
import math
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from cbpi4_BrewScribe.recipe_reference import recipe_reference
from cbpi4_BrewScribe.recipes import recipe_definition, recipe_state
from cbpi4_BrewScribe.service import BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore


class RecipeReferenceTests(unittest.TestCase):
    def raw(self, values):
        return {
            "basic": {"name": "Explicit recipe facts", "brewing_reference": values},
            "steps": [],
        }

    def test_native_step_only_recipe_does_not_invent_grist_or_water(self):
        raw = {
            "basic": {"name": "Step recipe", "desc": "30 L water and 8 kg grain",
                      "batch_volume": 20, "total_water": 45},
            "steps": [],
        }
        self.assertEqual(recipe_reference(raw), ({}, {}))
        self.assertNotIn("reference_values", recipe_state(raw))

    def test_metric_ratio_uses_explicit_mash_water_not_sparge_or_batch_volume(self):
        raw = self.raw({
            "mash_water": {"value": 30, "unit": "l"},
            "sparge_water": {"value": 15, "unit": "l"},
            "grist": {"value": 8, "unit": "kg"},
        })
        facts, supplied = recipe_reference(raw)
        self.assertEqual(facts["water_grist_ratio"]["l_per_kg"], 3.75)
        self.assertAlmostEqual(facts["water_grist_ratio"]["us_qt_per_lb"], 1.7974, places=4)
        self.assertEqual(facts["sparge_water"], {"value": 15, "unit": "l"})
        self.assertEqual(supplied, raw["basic"]["brewing_reference"])

    def test_imperial_ratio_has_explicit_us_volume_and_mass_units(self):
        facts, _ = recipe_reference(self.raw({
            "mash_water": {"value": 5, "unit": "US gal"},
            "grist": {"value": 10, "unit": "lb"},
        }))
        self.assertAlmostEqual(facts["water_grist_ratio"]["us_qt_per_lb"], 2)
        self.assertEqual(facts["mash_water"]["unit"], "l")
        self.assertEqual(facts["grist"]["unit"], "kg")

    def test_ambiguous_gallons_or_missing_units_are_not_assumed(self):
        for quantity in ({"value": 5, "unit": "gal"}, {"value": 5}, 5):
            with self.subTest(quantity=quantity):
                facts, _ = recipe_reference(self.raw({
                    "mash_water": quantity, "grist": {"value": 10, "unit": "lb"},
                }))
                self.assertNotIn("water_grist_ratio", facts)
                self.assertTrue(facts["warnings"])

    def test_missing_or_zero_denominator_never_produces_a_ratio(self):
        for values in (
            {"mash_water": {"value": 30, "unit": "l"}},
            {"mash_water": {"value": 30, "unit": "l"}, "grist": {"value": 0, "unit": "kg"}},
            {"sparge_water": {"value": 30, "unit": "l"}, "grist": {"value": 8, "unit": "kg"}},
        ):
            with self.subTest(values=values):
                facts, _ = recipe_reference(self.raw(values))
                self.assertNotIn("water_grist_ratio", facts)

    def test_chloride_sulfate_direction_and_absolute_concentrations_are_retained(self):
        facts, _ = recipe_reference(self.raw({
            "water_ions_ppm": {"chloride": 150, "sulfate": 75, "calcium": 60, "sodium": 0},
            "mash_ph_target": 5.4,
        }))
        self.assertEqual(facts["chloride_sulfate_ratio"], 2)
        self.assertEqual(facts["ions_ppm"], {"chloride": 150, "sulfate": 75, "calcium": 60, "sodium": 0})
        self.assertEqual(facts["mash_ph_target"], 5.4)

    def test_zero_chloride_is_known_but_zero_sulfate_is_not_an_infinite_target(self):
        facts, _ = recipe_reference(self.raw({"chloride_ppm": 0, "sulfate_ppm": 75}))
        self.assertEqual(facts["chloride_sulfate_ratio"], 0)
        for chloride in (0, 100):
            facts, _ = recipe_reference(self.raw({"chloride_ppm": chloride, "sulfate_ppm": 0}))
            self.assertNotIn("chloride_sulfate_ratio", facts)
            self.assertEqual(facts["ions_ppm"]["sulfate"], 0)
            self.assertTrue(facts["warnings"])

    def test_explicit_supplied_ratios_are_available_without_inventing_quantities(self):
        facts, _ = recipe_reference(self.raw({
            "water_grist_ratio": {"value": 1.5, "unit": "US qt/lb"},
            "chloride_sulfate_ratio": "2:1",
        }))
        self.assertAlmostEqual(facts["water_grist_ratio"]["us_qt_per_lb"], 1.5)
        self.assertEqual(facts["chloride_sulfate_ratio"], 2)
        self.assertNotIn("grist", facts)
        self.assertNotIn("mash_water", facts)
        self.assertNotIn("ions_ppm", facts)
        self.assertTrue(any("absolute ion concentrations" in value for value in facts["warnings"]))

    def test_conflicting_ratios_are_explicit_and_never_override_given_quantities(self):
        facts, _ = recipe_reference(self.raw({
            "mash_water": {"value": 30, "unit": "l"},
            "grist": {"value": 10, "unit": "kg"},
            "water_grist_ratio": {"value": 5, "unit": "L/kg"},
            "chloride_ppm": 50, "sulfate_ppm": 100, "chloride_sulfate_ratio": 2,
        }))
        self.assertEqual(facts["water_grist_ratio"]["l_per_kg"], 3)
        self.assertEqual(facts["chloride_sulfate_ratio"], .5)
        self.assertEqual(sum("differs" in value for value in facts["warnings"]), 2)

    def test_conflicting_or_invalid_ion_maps_do_not_discard_unambiguous_direct_values(self):
        facts, _ = recipe_reference(self.raw({
            "water_ions_ppm": None, "chloride_ppm": 50, "sulfate_ppm": 100,
        }))
        self.assertEqual(facts["chloride_sulfate_ratio"], .5)
        self.assertTrue(facts["warnings"])
        facts, _ = recipe_reference(self.raw({
            "water_ions_ppm": {"chloride": 150, "sulfate": 100}, "chloride_ppm": 50,
        }))
        self.assertNotIn("chloride", facts["ions_ppm"])
        self.assertNotIn("chloride_sulfate_ratio", facts)
        self.assertTrue(facts["warnings"])

    def test_ambiguous_or_zero_supplied_ratio_denominators_are_not_used(self):
        for value in ("2:0", "1:2:3", True, float("inf")):
            with self.subTest(value=value):
                facts, _ = recipe_reference(self.raw({"chloride_sulfate_ratio": value}))
                self.assertNotIn("chloride_sulfate_ratio", facts)
                self.assertTrue(facts["warnings"])
        facts, _ = recipe_reference(self.raw({
            "water_grist_ratio": {"value": 1.5, "unit": "qt/lb"},
        }))
        self.assertNotIn("water_grist_ratio", facts)
        self.assertTrue(facts["warnings"])

    def test_invalid_optional_values_are_explicit_and_never_guessed(self):
        for value in (True, -1, "bad", float("nan"), float("inf"), None):
            with self.subTest(value=value):
                facts, _ = recipe_reference(self.raw({"chloride_ppm": value, "sulfate_ppm": 75}))
                self.assertNotIn("chloride", facts.get("ions_ppm", {}))
                self.assertNotIn("chloride_sulfate_ratio", facts)
                self.assertTrue(facts["warnings"])

    def test_impossible_ph_and_invalid_reference_structure_have_warnings(self):
        facts, _ = recipe_reference(self.raw({"mash_ph_target": 15}))
        self.assertNotIn("mash_ph_target", facts)
        self.assertTrue(facts["warnings"])
        facts, supplied = recipe_reference(self.raw("not an object"))
        self.assertTrue(facts["warnings"])
        self.assertEqual(supplied["brewing_reference"], "not an object")

    def test_explicit_numeric_strings_and_direct_basic_metadata_are_supported(self):
        raw = {"basic": {"name": "Direct", "mash_water": {"value": "32", "unit": "L"},
                         "grain_weight": {"value": "8", "unit": "kg"},
                         "chloride_ppm": "50", "sulfate_ppm": "100"}, "steps": []}
        facts, _ = recipe_reference(raw)
        self.assertEqual(facts["water_grist_ratio"]["l_per_kg"], 4)
        self.assertEqual(facts["chloride_sulfate_ratio"], .5)

    def test_overflow_is_explained_without_nonfinite_output(self):
        facts, _ = recipe_reference(self.raw({
            "mash_water": {"value": 1e308, "unit": "US gal"},
            "grist": {"value": .001, "unit": "kg"},
        }))
        self.assertNotIn("water_grist_ratio", facts)
        self.assertTrue(facts["warnings"])
        self.assertTrue(math.isfinite(facts["grist"]["value"]))

    def test_normalization_detaches_reference_input_and_definition_tracks_changes(self):
        raw = self.raw({"mash_water": {"value": 30, "unit": "l"},
                        "grist": {"value": 8, "unit": "kg"}})
        original = copy.deepcopy(raw)
        snapshot = recipe_state(raw)
        self.assertEqual(raw, original)
        raw["basic"]["brewing_reference"]["grist"]["value"] = 10
        self.assertEqual(snapshot["reference_input"]["grist"]["value"], 8)
        self.assertNotEqual(recipe_definition(snapshot), recipe_definition(recipe_state(raw)))

    def test_reference_snapshot_changes_are_immutable_recipe_observations(self):
        with tempfile.TemporaryDirectory() as root:
            store = BrewDayStore(Path(root) / "recipe.sqlite3")
            day = store.start_day()
            raw = self.raw({"mash_water": {"value": 30, "unit": "l"},
                            "grist": {"value": 8, "unit": "kg"}})
            store.observe_recipe(recipe_state(raw))
            raw["basic"]["brewing_reference"]["grist"]["value"] = 10
            store.observe_recipe(recipe_state(raw))
            snapshots = [entry.data["recipe"] for entry in store.entries(day.day_id)
                         if entry.kind == "step" and entry.data.get("event") == "recipe_observed"]
            self.assertEqual([item["reference_values"]["water_grist_ratio"]["l_per_kg"] for item in snapshots],
                             [3.75, 3])
            self.assertEqual(snapshots[0]["reference_input"]["grist"]["value"], 8)

    def test_actual_checkpoint_response_has_evidence_without_fake_dismissal_or_completion(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "recipe.sqlite3"
            store = BrewDayStore(path)
            day = store.start_day()
            raw = {
                "basic": {"name": "Boil response"},
                "steps": [{"id": "boil", "name": "Boil", "type": "BoilStep",
                           "status": "A", "props": {"Kettle": "bk"}}],
            }
            store.observe_recipe(recipe_state(raw))
            prompt = store.recipe_prompts(day.day_id)[0]
            self.assertEqual(prompt["measurement_stage"], "boil")
            self.assertEqual(prompt["recorded_entries"], [])
            entry = {
                "entry_id": str(uuid4()), "kind": "addition",
                "occurred_at": "2026-10-30T12:00:00Z", "source_id": "test-browser",
                "data": {"vessel": "Boil Kettle", "vessel_id": "bk", "name": "Hops",
                         "amount": 1, "unit": "oz", "addition_type": "hops",
                         "measurement_stage": "boil", "recipe_prompt_id": prompt["prompt_id"]},
            }
            service = BrewDayService(store)
            service.handle("POST", f"/api/days/{day.day_id}/entries", {"entries": [entry]})
            service.handle("POST", f"/api/days/{day.day_id}/entries", {"entries": [entry]})
            result = BrewDayStore(path).recipe_prompts(day.day_id)[0]
            self.assertEqual(result["status"], "pending")
            self.assertEqual(result["recorded_entries"], [entry["entry_id"]])
            self.assertEqual(store.open_day().day_id, day.day_id)
            self.assertFalse(any(item.data.get("event") == "checkpoint_dismissal_received"
                                 for item in store.entries(day.day_id)))
