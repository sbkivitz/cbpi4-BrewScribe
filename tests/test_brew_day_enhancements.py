"""Tests for Brew Day instant pre-boil gravity fix and inline water-treatment / yeast-pitch recording."""

import tempfile
import unittest
import uuid
from pathlib import Path

from cbpi4_BrewScribe.recipes import recipe_state
from cbpi4_BrewScribe.service import BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore
from cbpi4_BrewScribe.summary import SummaryManager

SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<RECIPES><RECIPE>
  <NAME>Sculpin Test IPA</NAME>
  <VERSION>1</VERSION><TYPE>All Grain</TYPE>
  <BATCH_SIZE>18.927</BATCH_SIZE>
  <BOIL_SIZE>24.227</BOIL_SIZE>
  <BOIL_TIME>60</BOIL_TIME>
  <EST_OG>1.065 SG</EST_OG>
  <EQUIPMENT>
    <NAME>20 gal HERMS</NAME><VERSION>1</VERSION>
    <BOIL_SIZE>24.227</BOIL_SIZE><BATCH_SIZE>18.927</BATCH_SIZE>
    <EVAP_RATE>15.6</EVAP_RATE><TRUB_CHILLER_LOSS>1.5</TRUB_CHILLER_LOSS>
    <TOP_UP_WATER>0</TOP_UP_WATER>
  </EQUIPMENT>
  <MISCS>
    <MISC><NAME>Gypsum (Calcium Sulfate)</NAME><VERSION>1</VERSION><TYPE>Water Agent</TYPE>
      <USE>Mash</USE><TIME>60</TIME><AMOUNT>0.006</AMOUNT><AMOUNT_IS_WEIGHT>TRUE</AMOUNT_IS_WEIGHT>
      <DISPLAY_AMOUNT>6.00 g</DISPLAY_AMOUNT></MISC>
    <MISC><NAME>Lactic Acid</NAME><VERSION>1</VERSION><TYPE>Water Agent</TYPE>
      <USE>Mash</USE><TIME>60</TIME><AMOUNT>0.003</AMOUNT><AMOUNT_IS_WEIGHT>FALSE</AMOUNT_IS_WEIGHT>
      <DISPLAY_AMOUNT>3.0 mL</DISPLAY_AMOUNT></MISC>
    <MISC><NAME>Whirlfloc Tablet</NAME><VERSION>1</VERSION><TYPE>Fining</TYPE>
      <USE>Boil</USE><TIME>15</TIME><AMOUNT>1</AMOUNT><AMOUNT_IS_WEIGHT>FALSE</AMOUNT_IS_WEIGHT>
      <DISPLAY_AMOUNT>1.00 Items</DISPLAY_AMOUNT></MISC>
  </MISCS>
  <YEASTS>
    <YEAST><NAME>Safale American</NAME><VERSION>1</VERSION><TYPE>Ale</TYPE><FORM>Dry</FORM>
      <LABORATORY>Fermentis</LABORATORY><PRODUCT_ID>US-05</PRODUCT_ID>
      <AMOUNT>0.023</AMOUNT><DISPLAY_AMOUNT>2 pkg</DISPLAY_AMOUNT>
      <MIN_TEMPERATURE>15.0</MIN_TEMPERATURE><MAX_TEMPERATURE>22.0</MAX_TEMPERATURE></YEAST>
  </YEASTS>
</RECIPE></RECIPES>"""


class BrewDayEnhancementsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.xml_path = self.root / "upload" / "sculpin.xml"
        self.xml_path.parent.mkdir(parents=True, exist_ok=True)
        self.xml_path.write_text(SAMPLE_XML, encoding="utf-8")
        self.store = BrewDayStore(self.root / "brewscribe.db")
        self.recipe = {
            "basic": {"name": "Sculpin Test IPA"},
            "steps": [
                {"id": "s1", "name": "Heat strike water", "type": "BrewStart", "status": "A", "props": {"Kettle": "hlt"}},
                {"id": "s2", "name": "Boil Step", "type": "BoilStep", "status": "I", "props": {"Kettle": "bk", "Timer": 60}},
            ],
        }
        self.vessels = [
            {"id": "hlt", "name": "HLT"},
            {"id": "mt", "name": "Mash Tun"},
            {"id": "bk", "name": "Boil Kettle"},
        ]
        self.service = BrewDayService(
            self.store,
            vessels=lambda: self.vessels,
            recipe=lambda: self.recipe,
            settings=lambda: {"temperature_unit": "f", "clock_format": "12-hour"},
        )
        self.service.summaries = SummaryManager(self.store, self.root / "exports", recipe_file=self.xml_path)
        self.day_id = str(uuid.uuid4())
        status, _ = self.service.handle("POST", "/api/days", {
            "day_id": self.day_id, "started_at": "2026-12-16T18:00:00Z", "name": "Sculpin Test IPA",
        })
        self.assertIn(status, (200, 201))
        self.service.handle("POST", f"/api/days/{self.day_id}/recipe-link", {
            "entry_id": str(uuid.uuid4()), "recipe": recipe_state(self.recipe),
        })
        self.service.observe_recipe()

    def tearDown(self):
        self.tmp.cleanup()

    def _reminder(self, title):
        status, body = self.service.handle("GET", "/api/brew-day/readings")
        self.assertEqual(status, 200)
        return next(r for r in body["reminders"] if r["title"] == title)

    def test_preboil_gravity_check_high_low_and_on_target(self):
        # Planned post-boil volume: 24.227 L * (1 - 0.156) = 20.448 L = 5.402 gal, planned OG = 1.065 (351 pts)
        # 1) High gravity: 6.40 gal @ 1.062 -> 396.8 pts -> projected OG 1.073 (+8 pts) -> dilution water
        status, res = self.service.handle("POST", "/api/brew-day/readings", {
            "day_id": self.day_id,
            "title": "BrewScribe: Record before-boil readings",
            "readings": [
                {"entry_id": str(uuid.uuid4()), "kind": "volume", "value": 6.40, "unit": "us_gal"},
                {"entry_id": str(uuid.uuid4()), "kind": "gravity", "value": 1.062, "instrument": "hydrometer",
                 "scale": "sg", "temperature": 68, "temperature_unit": "f"},
            ],
        })
        self.assertEqual(status, 201)
        gc = res.get("gravity_check")
        self.assertIsNotNone(gc)
        self.assertEqual(gc["status"], "high")
        self.assertGreater(gc["delta_points"], 5)
        self.assertGreater(gc["dilution_water"], 0.4)
        self.assertIn("add", gc["summary"])
        self.assertIn("water before boil", gc["summary"])
        # Also surfaced on GET /api/brew-day/readings
        self.assertEqual(self._reminder("BrewScribe: Record before-boil readings")["gravity_check"]["status"], "high")

        # 2) Low gravity: 6.40 gal @ 1.048 -> 307.2 pts -> projected OG 1.057 (-8 pts) -> boil longer or DME
        status, res_low = self.service.handle("POST", "/api/brew-day/readings", {
            "day_id": self.day_id,
            "title": "BrewScribe: Record before-boil readings",
            "readings": [
                {"entry_id": str(uuid.uuid4()), "kind": "gravity", "value": 1.048, "instrument": "hydrometer",
                 "scale": "sg", "temperature": 68, "temperature_unit": "f"},
            ],
        })
        self.assertEqual(status, 201)
        gc_low = res_low["gravity_check"]
        self.assertEqual(gc_low["status"], "low")
        self.assertLess(gc_low["delta_points"], -5)
        self.assertGreater(gc_low["extra_minutes"], 10)
        self.assertGreater(gc_low["dme_amount"], 0.5)
        self.assertIn("DME", gc_low["summary"])

        # 3) On target: 6.40 gal @ 1.055 -> 352 pts -> projected OG 1.065 (0 pts)
        status, res_ok = self.service.handle("POST", "/api/brew-day/readings", {
            "day_id": self.day_id,
            "title": "BrewScribe: Record before-boil readings",
            "readings": [
                {"entry_id": str(uuid.uuid4()), "kind": "gravity", "value": 1.055, "instrument": "hydrometer",
                 "scale": "sg", "temperature": 68, "temperature_unit": "f"},
            ],
        })
        self.assertEqual(status, 201)
        self.assertEqual(res_ok["gravity_check"]["status"], "on_target")
        self.assertIn("on target", res_ok["gravity_check"]["summary"])

    def test_inline_water_treatments_on_strike_water_reminder(self):
        rem = self._reminder("BrewScribe: Record strike water")
        names = [t["name"] for t in rem.get("treatments", [])]
        self.assertEqual(names, ["Gypsum (Calcium Sulfate)", "Lactic Acid"])
        self.assertEqual(rem["treatments"][0]["amount"], 6.0)
        self.assertEqual(rem["treatments"][0]["unit"], "g")
        self.assertEqual(rem["treatments"][1]["unit"], "mL")

        body = {
            "day_id": self.day_id,
            "title": "BrewScribe: Record strike water",
            "readings": [
                {"entry_id": str(uuid.uuid4()), "kind": "volume", "value": 12.5, "unit": "us_gal"},
            ],
            "additions": [
                {"entry_id": str(uuid.uuid4()), "name": "Gypsum (Calcium Sulfate)", "amount": 6.0, "unit": "g",
                 "addition_type": "water"},
                {"entry_id": str(uuid.uuid4()), "name": "Lactic Acid", "amount": 3.0, "unit": "mL",
                 "addition_type": "water"},
            ],
        }
        status, receipt = self.service.handle("POST", "/api/brew-day/readings", body)
        self.assertEqual(status, 201)
        self.assertEqual(len(receipt["saved"]), 3)
        self.assertIn("Gypsum (Calcium Sulfate) 6 g", receipt["text"])
        # Idempotent retry returns 200 with exact same receipt
        self.assertEqual(self.service.handle("POST", "/api/brew-day/readings", body), (200, receipt))
        # GET now marks both treatments as saved
        rem_after = self._reminder("BrewScribe: Record strike water")
        self.assertTrue(all(t["saved"] is not None for t in rem_after["treatments"]))
        # Because both treatments were already recorded in HLT, Check mash pH omits them
        rem_mash = self._reminder("Check mash pH")
        self.assertNotIn("treatments", rem_mash)

    def test_held_back_water_treatments_carry_over_to_check_mash_ph(self):
        # Record only Lactic Acid in HLT; hold Gypsum back for the Mash Tun
        status, _ = self.service.handle("POST", "/api/brew-day/readings", {
            "day_id": self.day_id,
            "title": "BrewScribe: Record strike water",
            "readings": [{"entry_id": str(uuid.uuid4()), "kind": "volume", "value": 20.0, "unit": "us_gal"}],
            "additions": [
                {"entry_id": str(uuid.uuid4()), "name": "Lactic Acid", "amount": 3.0, "unit": "mL",
                 "addition_type": "water"},
            ],
        })
        self.assertEqual(status, 201)

        # Check mash pH now offers ONLY the remaining Gypsum for Mash Tun dosing
        rem_mash = self._reminder("Check mash pH")
        self.assertEqual([t["name"] for t in rem_mash.get("treatments", [])], ["Gypsum (Calcium Sulfate)"])
        self.assertIsNone(rem_mash["treatments"][0]["saved"])

        # Save mash pH + Gypsum atomically at mash_start (Mash Tun)
        status, receipt = self.service.handle("POST", "/api/brew-day/readings", {
            "day_id": self.day_id,
            "title": "Check mash pH",
            "readings": [{"entry_id": str(uuid.uuid4()), "kind": "ph", "value": 5.38}],
            "additions": [
                {"entry_id": str(uuid.uuid4()), "name": "Gypsum (Calcium Sulfate)", "amount": 6.0, "unit": "g",
                 "addition_type": "water"},
            ],
        })
        self.assertEqual(status, 201)
        self.assertEqual(receipt["vessel"], "Mash Tun")
        self.assertIn("pH 5.38", receipt["text"])
        self.assertIn("Gypsum (Calcium Sulfate) 6 g", receipt["text"])
        rem_mash_after = self._reminder("Check mash pH")
        self.assertIsNotNone(rem_mash_after["treatments"][0]["saved"])

    def test_inline_yeast_pitch_on_transfer_reminder(self):
        rem = self._reminder("BrewScribe: Record final volume and OG")
        self.assertEqual(len(rem.get("yeasts", [])), 1)
        self.assertEqual(rem["yeasts"][0]["name"], "Safale American")
        self.assertEqual(rem["yeasts"][0]["amount"], 2.0)
        self.assertEqual(rem["yeasts"][0]["unit"], "packet")

        body = {
            "day_id": self.day_id,
            "title": "BrewScribe: Record final volume and OG",
            "readings": [
                {"entry_id": str(uuid.uuid4()), "kind": "volume", "value": 5.10, "unit": "us_gal"},
                {"entry_id": str(uuid.uuid4()), "kind": "gravity", "value": 1.064, "instrument": "hydrometer",
                 "scale": "sg", "temperature": 66, "temperature_unit": "f"},
            ],
            "additions": [
                {"entry_id": str(uuid.uuid4()), "name": "Safale American", "amount": 2, "unit": "packet",
                 "addition_type": "yeast", "temperature": 66, "temperature_unit": "f"},
            ],
        }
        status, receipt = self.service.handle("POST", "/api/brew-day/readings", body)
        self.assertEqual(status, 201)
        self.assertIn("Safale American 2 packet at 66 °F", receipt["text"])
        rem_after = self._reminder("BrewScribe: Record final volume and OG")
        self.assertEqual(rem_after["yeasts"][0]["saved"]["temperature"], 66)

        # Unsupported stage rejects additions cleanly
        with self.assertRaises(ValueError):
            self.service.handle("POST", "/api/brew-day/readings", {
                "day_id": self.day_id,
                "title": "BrewScribe: Record before-boil readings",
                "readings": [],
                "additions": [
                    {"entry_id": str(uuid.uuid4()), "name": "Gypsum", "amount": 5, "unit": "g", "addition_type": "water"},
                ],
            })


if __name__ == "__main__":
    unittest.main()
