import copy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from cbpi4_BrewScribe.recipes import recipe_state
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore
from cbpi4_BrewScribe.summary import SummaryManager


ROUTE = "/api/brew-day/additions"
RECIPE_XML = """<RECIPES><RECIPE><NAME>Pale ale</NAME><HOPS>
<HOP><NAME>Magnum</NAME><USE>Boil</USE><TIME>60</TIME><ALPHA>12.1</ALPHA></HOP>
<HOP><NAME>Stone and Sky</NAME><USE>First Wort</USE><DISPLAY_AMOUNT>1 oz</DISPLAY_AMOUNT></HOP>
<HOP><NAME>Cascade</NAME><USE>First Wort</USE><DISPLAY_AMOUNT>0.5 oz</DISPLAY_AMOUNT></HOP>
<HOP><NAME>Calypso</NAME><USE>Aroma</USE><TIME>20</TIME></HOP>
<HOP><NAME>Citra</NAME><USE>Aroma</USE><TIME>10</TIME></HOP>
</HOPS><MISCS><MISC><NAME>Whirlfloc Tablet</NAME><TYPE>Fining</TYPE><USE>Boil</USE><TIME>15</TIME>
<DISPLAY_AMOUNT>1 Items</DISPLAY_AMOUNT></MISC>
<MISC><NAME>Nutrient</NAME><TYPE>Other</TYPE><USE>Boil</USE><TIME>10</TIME>
<DISPLAY_AMOUNT>3 g</DISPLAY_AMOUNT></MISC>
<MISC><NAME>Kettle tablet</NAME><TYPE>Other</TYPE><USE>Boil</USE><TIME>5</TIME>
<DISPLAY_AMOUNT>2 Items</DISPLAY_AMOUNT></MISC></MISCS></RECIPE></RECIPES>"""


class BrewDayAdditionsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.store = BrewDayStore(root / "test.sqlite3")
        recipe_file = root / "beer.xml"
        recipe_file.write_text(RECIPE_XML, encoding="ascii")
        self.vessels = [{"id": "bk", "name": "Boil Kettle"}]
        self.live = {"basic": {"name": "Pale ale"}, "steps": [
            {"id": "boil", "name": "Boil", "status": "A", "type": "BoilStep", "props": {
                "Kettle": "bk", "Hop_1": 60, "Hop_1_text": "1 oz Magnum",
                "Hop_2": 15, "Hop_2_text": "1 Whirlfloc Tablet",
                "Hop_3": 10, "Hop_3_text": "3 g Nutrient",
                "Hop_4": 5, "Hop_4_text": "2 Kettle tablet", "First_Wort": "Yes",
                "First_Wort_text": "1 oz Stone and Sky and 0.5 oz Cascade",
            }},
            {"id": "whirl", "name": "Whirlpool Hop", "status": "I", "type": "NotificationStep", "props": {
                "Kettle": "bk", "Notification": "Target reached. Please add 1.50 oz Calypso now, "
                "then 1.00 oz Citra with 10 minutes left.",
            }},
        ]}
        self.service = BrewDayService(self.store, SummaryManager(self.store, root / "archives", recipe_file=recipe_file),
                                      vessels=lambda: self.vessels, recipe=lambda: self.live)

    def start(self, link=True):
        self.day = self.store.start_day(name="Pale ale").day_id
        self.link = str(uuid4())
        if link:
            self.service.handle("POST", f"/api/days/{self.day}/recipe-link",
                                {"entry_id": self.link, "recipe": recipe_state(self.live)})
        self.service.observe_recipe()

    def offers(self):
        status, response = self.service.handle("GET", ROUTE)
        self.assertEqual(status, 200)
        return {offer["addition_key"]: offer for offer in response["additions"]}

    def row(self, key, **changes):
        offer = self.offers()[key]
        actual = {field: offer["planned"][field] for field in ("type", "name", "amount", "unit")}
        return {"entry_id": str(uuid4()), "addition_key": key, "occurrence_id": offer["occurrence_id"],
                "actual": {**actual, **changes}}

    def post(self, *rows):
        return self.service.handle("POST", ROUTE, {"day_id": self.day, "recipe_link_id": self.link, "additions": list(rows)})

    def refuse(self, status, reason, *rows):
        with self.assertRaises(APIError) as caught:
            self.post(*rows)
        self.assertEqual((caught.exception.status, caught.exception.reason), (status, reason))
        return caught.exception

    def test_get_does_not_record_and_uses_structured_ingredients_for_each_slot(self):
        self.assertIsNone(self.service.handle("GET", ROUTE)[1]["log"])
        self.start(link=False)
        self.assertIsNone(self.service.handle("GET", ROUTE)[1]["recipe_link_id"])
        self.service.handle("POST", f"/api/days/{self.day}/recipe-link",
                            {"entry_id": self.link, "recipe": recipe_state(self.live)})
        offers = self.offers()
        self.assertEqual(offers["boil:Hop_1_text"]["planned"]["type"], "hops")
        self.assertEqual(offers["boil:Hop_2_text"]["planned"]["unit"], "tablet")
        self.assertEqual(offers["boil:Hop_2_text"]["planned"]["amount"], 1)
        self.assertEqual(offers["boil:Hop_3_text"]["planned"]["type"], "other")
        count = offers["boil:Hop_4_text"]["planned"]
        self.assertEqual((count["name"], count["amount"], count["unit"]), ("Kettle tablet", 2, "item"))
        self.assertEqual(offers["boil:First_Wort_text#1"]["planned"]["name"], "Stone and Sky")
        self.assertEqual(offers["boil:First_Wort_text#2"]["stage"], "pre_boil")
        self.assertEqual(offers["whirl:Notification#2"]["due_minutes"], 10)
        self.assertEqual(offers["whirl:Notification#2"]["stage"], "post_boil")
        self.assertFalse(any(entry.kind == "addition" for entry in self.store.entries(self.day)))

    def test_batch_records_actuals_and_retries_even_after_finish(self):
        self.start()
        hop = self.row("boil:Hop_1_text", name="Different hop", amount=28, unit="g", alpha_acid_percent=11.2)
        fining = self.row("boil:Hop_2_text", amount=.5)
        misc = self.row("boil:Hop_3_text", unit="mL", amount=2)
        status, receipt = self.post(hop, fining, misc)
        self.assertEqual(status, 201)
        self.assertEqual([item["entry_id"] for item in receipt["saved"]],
                         [hop["entry_id"], fining["entry_id"], misc["entry_id"]])
        saved = self.store.entry(hop["entry_id"])
        self.assertEqual((saved.data["name"], saved.data["amount"], saved.data["unit"], saved.data["alpha_acid_percent"]),
                         ("Different hop", 28, "g", 11.2))
        self.assertEqual((saved.data["vessel_id"], saved.data["measurement_stage"], saved.source_id),
                         ("bk", "boil", "brew-day"))
        self.assertEqual(self.offers()["boil:Hop_1_text"]["saved"]["name"], "Different hop")
        other = {**hop, "entry_id": str(uuid4())}
        self.assertEqual(self.refuse(409, "addition_recorded", other).body()["saved"]["entry_id"], saved.entry_id)
        self.live["steps"][0]["props"]["Hop_1_text"] = "2 oz Magnum"
        self.assertEqual(self.offers()["boil:Hop_1_text"]["saved"]["entry_id"], saved.entry_id)
        self.refuse(409, "addition_recorded", self.row("boil:Hop_1_text"))
        self.service.handle("POST", f"/api/days/{self.day}/finish", {})
        self.assertEqual(self.post(hop, fining, misc), (200, receipt))
        changed = {**hop, "actual": {**hop["actual"], "amount": 29}}
        self.refuse(409, "entry_id_reused", changed)

    def test_invalid_batch_saves_nothing_and_does_not_infer_tablets(self):
        self.start()
        hop = self.row("boil:Hop_1_text")
        fining = self.row("boil:Hop_2_text", name="Different name", unit="g")
        self.refuse(400, None, hop, fining)
        self.assertIsNone(self.store.entry(hop["entry_id"]))
        self.live["steps"][0]["props"]["Hop_2_text"] = "0.5 g Whirlfloc"
        self.assertIsNone(self.offers()["boil:Hop_2_text"]["planned"]["amount"])
        self.live["steps"][0]["props"]["First_Wort_text"] = "1 oz Unknown and 1 oz Other"
        self.assertTrue(self.offers()["boil:First_Wort_text#1"]["problem"])

    def test_changed_instruction_reset_and_unavailable_vessel_invalidate_old_offers(self):
        self.start()
        previous = self.row("boil:Hop_1_text")
        self.live["steps"][0]["props"]["Hop_1_text"] = "2 oz Magnum"
        self.refuse(409, "occurrence_changed", previous)
        current = self.row("boil:Hop_1_text")
        self.live["steps"][0]["status"] = "I"
        self.service.observe_recipe()
        self.live["steps"][0]["status"] = "A"
        self.service.observe_recipe()
        self.refuse(409, "occurrence_changed", current)
        self.vessels = []
        self.refuse(409, "vessel_unknown", self.row("boil:Hop_1_text"))

    def test_other_screen_can_correct_or_withdraw_the_record(self):
        self.start()
        row = self.row("boil:Hop_1_text")
        self.post(row)
        original = self.store.entry(row["entry_id"])
        body = {"entry_id": str(uuid4()), "kind": "addition", "source_id": "page", "occurred_at": original.occurred_at}
        duplicate = {**body, "data": {key: value for key, value in original.data.items()
                                      if key not in ("recipe_addition_occurrence", "recipe_addition_name")}}
        with self.assertRaisesRegex(APIError, "already recorded"):
            self.service.handle("POST", f"/api/days/{self.day}/entries", {"entries": [duplicate]})
        corrected = {**body, "data": {**original.data, "replaces": original.entry_id, "amount": 2}}
        self.service.handle("POST", f"/api/days/{self.day}/entries", {"entries": [corrected]})
        self.assertEqual(self.offers()["boil:Hop_1_text"]["saved"]["amount"], 2)
        withdrawal = {**body, "entry_id": str(uuid4()), "kind": "withdrawal",
                      "data": {"withdraws": [corrected["entry_id"]]}}
        self.service.handle("POST", f"/api/days/{self.day}/entries", {"entries": [withdrawal]})
        self.assertIsNone(self.offers()["boil:Hop_1_text"]["saved"])

    def test_worksheet_save_counts_and_does_not_carry_over_to_next_run(self):
        self.start()
        offer = self.row("boil:Hop_1_text")
        entry_id = str(uuid4())
        self.service.handle("POST", f"/api/days/{self.day}/entries", {"entries": [{
            "entry_id": entry_id, "kind": "addition", "source_id": "page", "occurred_at": self.store.get_day(self.day).started_at,
            "data": {"vessel": "Boil Kettle", "vessel_id": "bk", "measurement_stage": "boil",
                     "recipe_link_id": self.link, "recipe_hop_key": offer["addition_key"],
                     "addition_type": "hops", "name": "Magnum", "amount": 1, "unit": "oz"},
        }]})
        self.assertEqual(self.offers()["boil:Hop_1_text"]["saved"]["entry_id"], entry_id)
        self.refuse(409, "addition_recorded", offer)
        self.live["steps"][0]["status"] = "I"
        self.service.observe_recipe()
        self.live["steps"][0]["status"] = "A"
        self.service.observe_recipe()
        self.assertIsNone(self.offers()["boil:Hop_1_text"]["saved"])
        self.assertEqual(self.post(self.row("boil:Hop_1_text"))[0], 201)

    def test_concurrent_saves_keep_one_entry_for_the_occurrence(self):
        self.start()
        row = self.row("boil:Hop_1_text")
        barrier = Barrier(2)
        original = self.store.append_readings_on_receipt

        def together(*args, **kwargs):
            barrier.wait(timeout=5)
            return original(*args, **kwargs)

        self.store.append_readings_on_receipt = together

        def save(value):
            try:
                return self.post(value)[0]
            except APIError as error:
                return error.reason

        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(save, (row, {**copy.deepcopy(row), "entry_id": str(uuid4())})))
        self.assertCountEqual(responses, (201, "addition_recorded"))
        self.assertEqual(sum(entry.kind == "addition" for entry in self.store.entries(self.day)), 1)
