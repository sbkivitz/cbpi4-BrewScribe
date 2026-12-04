"""Saving readings from Brew Day's reminder pop-ups: what BrewScribe would save them as, and saving them as its page does."""

import copy
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from cbpi4_BrewScribe.native_reminders import checkpoint_plan
from cbpi4_BrewScribe.recipe_reference import mash_ph_target
from cbpi4_BrewScribe.recipes import recipe_state
from cbpi4_BrewScribe.reminder_readings import (
    LINK_FOCUS, READINGS, READING_REMINDERS, STAGE_NAMES, current_recipe_context, reading_text,
)
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore
from cbpi4_BrewScribe.summary import SummaryManager

WEB = Path(__file__).resolve().parents[1] / "cbpi4_BrewScribe" / "web"
EARLY, LATE = "Check mash pH", "BrewScribe: Check mash pH before mash-out"
STRIKE, BEFORE, AFTER = ("BrewScribe: Record strike water", "BrewScribe: HLT level before the sparge",
                         "BrewScribe: HLT level after the sparge")
FIRST, LAST = "BrewScribe: Check first runnings", "BrewScribe: Check last runnings"
PRE, POST, FINAL = ("BrewScribe: Record before-boil readings", "BrewScribe: Record after-boil readings",
                    "BrewScribe: Record final volume and OG")
REVIEW = "BrewScribe: Review the finished brew"
VESSELS = [{"id": "hlt-id", "name": "HLT"}, {"id": "mash-id", "name": "Mash Tun"}, {"id": "bk-id", "name": "Boil Kettle"}]
# A recipe file with what Brew Day's boxes take from it: the OG, the boil volume (26.4978702 L, 7.00 US gal) and the
# sparge water (18.9270589 L, 5.00 US gal), with no top-up water. Its mash pH is BeerSmith's mash profile's, never a
# target.
RECIPE_FILE = (b"<RECIPES><RECIPE><NAME>Pale ale</NAME><EST_OG>1.053 SG</EST_OG><BOIL_SIZE>26.4978702</BOIL_SIZE>"
               b"<EQUIPMENT><TOP_UP_WATER>0</TOP_UP_WATER></EQUIPMENT><MASH><PH>5.2</PH><MASH_STEPS>"
               b"<MASH_STEP><NAME>Saccharification</NAME><INFUSE_AMOUNT>15.1</INFUSE_AMOUNT></MASH_STEP>"
               b"<MASH_STEP><NAME>Batch sparge</NAME><INFUSE_AMOUNT>18.9270589</INFUSE_AMOUNT></MASH_STEP>"
               b"</MASH_STEPS></MASH></RECIPE></RECIPES>")


def step(step_id, name, kind, status, kettle=None):
    return {"id": step_id, "name": name, "type": kind, "status": status, "props": {"Kettle": kettle} if kettle else {}}


class ReminderReadingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = datetime(2026, 11, 22, 18, 41, 7, tzinfo=timezone.utc)
        self.store = BrewDayStore(Path(self.temp.name) / "brewday.sqlite3", clock=lambda: self.now)
        self.vessels = copy.deepcopy(VESSELS)
        # CraftBeerPi at the first mash rest: dough-in done, the rest running, mash-out heating and the boil to come.
        self.raw = {"basic": {"name": "Pale ale"}, "steps": [
            step("dough", "Dough in", "MashInStep", "D", "mash-id"),
            step("rest", "Saccharification", "MashStep", "A", "mash-id"),
            step("mash-out", "Mash out", "HeatStep", "I", "hlt-id"),
            step("boil", "Boil", "BoilStep", "I", "bk-id"),
        ]}
        self.service = BrewDayService(self.store, vessels=lambda: copy.deepcopy(self.vessels),
                                      recipe=lambda: copy.deepcopy(self.raw), settings=lambda: {"temperature_unit": "f"})

    def start(self, link=True):
        """A brew started on BrewScribe's page, following CraftBeerPi's recipe when link is true, as Start offers."""
        day_id = str(uuid4())
        self.service.handle("POST", "/api/days", {"day_id": day_id, "started_at": "2026-11-22T18:00:00Z", "name": "Pale ale"})
        self.link = None
        if link:
            confirmed = self.service.handle("POST", f"/api/days/{day_id}/recipe-link",
                                            {"entry_id": str(uuid4()), "recipe": recipe_state(self.raw)})[1]
            self.link = confirmed["recipe_link"]["entry_id"]
        self.service.observe_recipe()
        return day_id

    def move(self, **statuses):
        for item in self.raw["steps"]:
            item["status"] = statuses.get(item["id"].replace("-", "_"), item["status"])
        self.service.observe_recipe()

    def prompt(self, day_id, step_id, phase):
        return next(prompt["prompt_id"] for prompt in self.store.recipe_prompts(day_id)
                    if prompt.get("step_id") == step_id and prompt.get("phase") == phase)

    def readings(self):
        status, answer = self.service.handle("GET", "/api/brew-day/readings")
        self.assertEqual(status, 200)
        return answer

    def reminder(self, title):
        return next(item for item in self.readings()["reminders"] if item["title"] == title)

    def post(self, day_id, title=EARLY, **changes):
        body = {"entry_id": str(uuid4()), "day_id": day_id, "title": title, "kind": "ph", "value": 5.42, **changes}
        return body, self.service.handle("POST", "/api/brew-day/readings", body)

    def refused(self, body):
        with self.assertRaises(APIError) as caught:
            self.service.handle("POST", "/api/brew-day/readings", body)
        return caught.exception

    def page_entry(self, day_id, kind, data, occurred_at="2026-11-22T18:30:00Z"):
        entry = {"entry_id": str(uuid4()), "kind": kind, "occurred_at": occurred_at, "source_id": "browser", "data": data}
        self.service.handle("POST", f"/api/days/{day_id}/entries", {"entries": [entry]})
        return entry["entry_id"]

    def ph_entries(self):
        return [entry for day in self.store.list_days() for entry in self.store.entries(day.day_id) if entry.kind == "ph"]

    def node(self, script, *arguments):
        """What a script, run as a module in Node.js with these arguments, printed as JSON."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("Needs Node.js to run BrewScribe's page code")
        result = subprocess.run([node, "--input-type=module", "-e", script, *arguments],
                                capture_output=True, text=True, timeout=60, check=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(result.stdout)

    def test_the_reminders_are_the_ones_brewscribes_page_records_from(self):
        script = "const page = await import(process.argv[1]); console.log(JSON.stringify(page.REMINDER_TARGETS));"
        page_reminders = self.node(script, (WEB / "alarms.js").as_uri())
        self.assertEqual(set(page_reminders), set(READING_REMINDERS))
        for title, reminder in READING_REMINDERS.items():
            with self.subTest(title=title):
                target = page_reminders[title]
                self.assertEqual(target["stage"], reminder["stage"])
                asked = [item["kind"] for item in reminder["readings"] if item["asked"]]
                # RECORD on the page puts the cursor where Brew Day's link to the page does: the first reading asked.
                if "focus" in target or "needs" in target:
                    self.assertEqual(target.get("focus") or target["needs"][0], LINK_FOCUS[asked[0]])
                if "needs" in target:
                    self.assertEqual(target["needs"], asked)
        page = (WEB / "app.js").read_text(encoding="utf-8")
        for stage, name in STAGE_NAMES.items():
            self.assertTrue(f'{{id: "{stage}", name: "{name}"' in page, f"BrewScribe's page doesn't call {stage} {name!r}")

    def test_the_server_follows_a_sparge_to_the_stage_the_page_follows_it_to(self):
        """A running sparge opens Sparge water, as the HLT is read before the sparge pump starts, and a finished one
        Last runnings, here as in the page's own rule (recipe.js currentRecipeContext). BrewStart heating the HLT
        before the mash opens HLT water prep, as a heating step does."""
        recipes = [{"name": "Sparge", "steps": [
            step("rest", "Rest", "MashStep", "D", "mash-id"), step("sparge", "Sparge", "MashStep", status, "mash-id"),
            step("boil", "Boil", "BoilStep", "I", "bk-id"),
        ]} for status in ("A", "D")] + [{"name": "Ready by", "steps": [
            step("start", "BrewStart", "BrewStart", "A", None), step("in", "MashIn", "MashInStep", "I", "mash-id"),
            step("rest", "Rest", "MashStep", "I", "mash-id"),
        ]}]
        script = ("const page = await import(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2])"
                  ".map(recipe => page.currentRecipeContext(recipe, []).stage)));")
        server = [current_recipe_context(recipe, [])["stage"] for recipe in recipes]
        self.assertEqual(server, ["sparge_water", "last_runnings", "strike_water"])
        self.assertEqual(self.node(script, (WEB / "recipe.js").as_uri(), json.dumps(recipes)), server)

    def test_a_ph_is_written_as_brewscribes_page_writes_it(self):
        values = [5.4, 5.42, 5.425, 7, 0, 14, 5.1, 1e-7]
        script = ("const page = await import(process.argv[1]); console.log(JSON.stringify({decimals: page.PH_DECIMALS, "
                  "numbers: JSON.parse(process.argv[2]).map(value => page.readingNumber(value, page.PH_DECIMALS))}));")
        page = self.node(script, (WEB / "math.js").as_uri(), json.dumps(values))
        self.assertEqual(page["decimals"], READINGS["ph"]["decimals"])
        written = ["5.40", "5.42", "5.425", "7.00", "0.00", "14.00", "5.10", "1e-7"]
        self.assertEqual(page["numbers"], written)
        self.assertEqual([reading_text("ph", value) for value in values], [f"pH {number}" for number in written])

    def test_the_page_and_the_server_choose_the_same_mash_ph_target(self):
        recipes = [None, {}, {"reference_values": None}] + [{"reference_values": {"mash_ph_target": target}}
                                                           for target in (5.4, 5, "5.4", False, None)]
        script = ("const page = await import(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2])"
                  ".map(recipe => page.mashPhTarget(recipe) ?? null)));")
        server = [mash_ph_target(recipe) for recipe in recipes]
        self.assertEqual(self.node(script, (WEB / "math.js").as_uri(), json.dumps(recipes)), server)
        # CraftBeerPi's recipe's target, else none: a recipe without one has none on the page either.
        self.assertEqual(server, [None, None, None, 5.4, 5, None, None, None])

    def test_with_no_open_log_every_reminder_is_listed_and_nothing_can_be_saved(self):
        answer = self.readings()
        self.assertEqual(answer["log"], None)
        self.assertEqual(answer["why_not"], "No BrewScribe log is open, so there's nowhere to save it. Start one on "
                                            "BrewScribe's page.")
        self.assertEqual(answer["temperature_unit"], "f")
        self.assertEqual([item["title"] for item in answer["reminders"]], list(READING_REMINDERS))
        for item in answer["reminders"]:
            self.assertEqual((item["vessel"], item["vessel_problem"]), (None, None))
            self.assertEqual([reading["saved"] for reading in item["readings"]], [None] * len(item["readings"]))
        error = self.refused({"entry_id": str(uuid4()), "day_id": str(uuid4()), "title": EARLY, "kind": "ph", "value": 5.4})
        self.assertEqual((error.status, error.reason), (409, "no_open_log"))
        self.assertEqual(self.store.list_days(), [])

    def test_an_open_log_answers_each_reminder_with_its_stage_vessel_and_page(self):
        day_id = self.start()

        def reading(sample):
            return {"kind": "ph", "label": "pH", "asked": True, "min": 0, "max": 14, "decimals": 2,
                    "usual": {"min": 4, "max": 7, "start": 5.4}, "sample_temperature": sample,
                    "sample_usual": {"min": 50, "max": 95}, "target": None, "saved": None}

        answer = self.readings()
        self.assertEqual({key: value for key, value in answer.items() if key != "reminders"}, {
            "log": {"day_id": day_id, "name": "Pale ale"}, "why_not": None, "temperature_unit": "f",
            "volume_unit": "us_gal", "volume_label": "gal", "vessel_volumes": []})
        self.assertEqual(answer["reminders"][:2], [
            {"title": EARLY, "stage": "mash_start", "stage_name": "Early mash", "vessel": "Mash Tun",
             "vessel_problem": None, "page": "/#stage=mash_start&focus=ph", "readings": [reading("optional")]},
            {"title": LATE, "stage": "mash_end", "stage_name": "End of mash", "vessel": "Mash Tun",
             "vessel_problem": None, "page": "/#stage=mash_end&focus=ph", "readings": [reading("asked")]},
        ])
        self.service.settings = lambda: {"temperature_unit": "c"}
        answer = self.readings()
        self.assertEqual((answer["temperature_unit"], answer["reminders"][0]["readings"][0]["sample_usual"]),
                         ("c", {"min": 10, "max": 35}))

    def test_only_the_reminder_whose_words_ask_for_the_samples_temperature_asks_for_it(self):
        day_id = self.start()
        self.assertEqual([self.reminder(title)["readings"][0]["sample_temperature"] for title in (EARLY, LATE)],
                         ["optional", "asked"])
        # BrewScribe's end-of-mash reminder says to record the sample's temperature. CraftBeerPi's early one doesn't.
        now, _ = checkpoint_plan({"steps": [step("rest", "Rest", "MashStep", "D"), step("out", "Mash out", "HeatStep", "A")]})
        self.assertIn("record its temperature",
                      next(message for _, title, message in now if f"BrewScribe: {title}" == LATE))
        # Asked or not, a temperature is taken and never needed.
        for title, sample in ((EARLY, {"temperature": 68, "temperature_unit": "f"}), (LATE, {})):
            self.assertEqual(self.post(day_id, title, **sample)[1][0], 201)

    def test_sample_usual_is_the_usual_range_in_the_answers_temperature_unit(self):
        for settings, unit, usual in (
            (lambda: {"temperature_unit": "f"}, "f", {"min": 50, "max": 95}),
            (lambda: {"temperature_unit": "c"}, "c", {"min": 10, "max": 35}),
            (None, None, None), (lambda: {"temperature_unit": "K"}, None, None),
        ):
            with self.subTest(unit=unit):
                self.service.settings = settings
                answer = self.readings()
                self.assertEqual(answer["temperature_unit"], unit)
                self.assertEqual([item["readings"][0]["sample_usual"] for item in answer["reminders"][:2]], [usual, usual])

    def test_the_usual_sample_range_is_the_one_brewscribes_page_takes_without_asking(self):
        cases = []
        for unit in ("f", "c"):
            self.service.settings = lambda unit=unit: {"temperature_unit": unit}
            usual = self.reminder(LATE)["readings"][0]["sample_usual"]
            cases += [[usual["min"], unit], [usual["max"], unit], [usual["min"] - 0.1, unit], [usual["max"] + 0.1, unit]]
        script = ("const page = await import(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2])"
                  ".map(([value, unit]) => Boolean(page.sampleTemperatureWarning(value, unit)))));")
        self.assertEqual(self.node(script, (WEB / "math.js").as_uri(), json.dumps(cases)),
                         [False, False, True, True] * 2, f"Warnings from the page's check for {cases}")

    def test_without_a_recipe_file_target_is_the_mash_ph_target_of_the_logs_recipe(self):
        def targets():
            return [item["readings"][0]["target"] for item in self.readings()["reminders"][:2]]

        self.raw["basic"]["brewing_reference"] = {"mash_ph_target": 5.4}
        self.assertEqual(targets(), [None, None])
        day_id = self.start()
        self.assertEqual(targets(), [5.4, 5.4])
        # A target changed while the recipe is brewed leaves it the recipe the log follows: the new one shows.
        self.raw["basic"]["brewing_reference"] = {"mash_ph_target": 5.2}
        self.service.observe_recipe()
        self.assertEqual(targets(), [5.2, 5.2])
        # Another recipe loaded once the brew is under way isn't the log's: it keeps its own, as last seen.
        self.raw = {"basic": {"name": "Stout", "brewing_reference": {"mash_ph_target": 5.6}},
                    "steps": [step("stout", "Rest", "MashStep", "I", "mash-id")]}
        self.service.observe_recipe()
        self.assertEqual(targets(), [5.2, 5.2])
        # A log that follows no recipe shows CraftBeerPi's target, and none when it's missing or not a number.
        self.service.handle("POST", f"/api/days/{day_id}/finish", {})
        self.start(link=False)
        for reference, target in (({"mash_ph_target": 5.2}, 5.2), (None, None),
                                  ({"mash_ph_target": "about 5.4"}, None), ({"mash_ph_target": True}, None)):
            with self.subTest(reference=reference):
                self.raw["basic"].pop("brewing_reference", None)
                if reference is not None:
                    self.raw["basic"]["brewing_reference"] = reference
                self.assertEqual(targets(), [target, target])

    def test_the_target_is_craftbeerpis_mash_ph_target_whatever_the_recipe_files_mash_ph(self):
        upload = Path(self.temp.name) / "upload" / "beer.xml"
        upload.parent.mkdir()
        self.service.summaries = SummaryManager(self.store, Path(self.temp.name) / "archives", recipe_file=upload)

        def targets():
            return [item["readings"][0]["target"] for item in self.readings()["reminders"][:2]]

        # BeerSmith writes its mash profile's pH in the file, 5.4 in its stock profiles: never a target. Only the
        # mash_ph_target in CraftBeerPi's recipe's basic data is, given directly or under brewing_reference.
        for file_ph, reference, where, target in (("5.4", None, None, None), ("5.4", 5.2, "brewing_reference", 5.2),
                                                  ("5.4", 5.2, "basic", 5.2), (None, 5.2, "basic", 5.2),
                                                  ("5.2", 5.4, "brewing_reference", 5.4)):
            with self.subTest(file_ph=file_ph, reference=reference, where=where):
                mash = "" if file_ph is None else f"<MASH><PH>{file_ph}</PH></MASH>"
                upload.write_text(f"<RECIPES><RECIPE><NAME>Pale ale</NAME>{mash}</RECIPE></RECIPES>", encoding="utf-8")
                self.raw["basic"] = {"name": "Pale ale"}
                if where == "basic":
                    self.raw["basic"]["mash_ph_target"] = reference
                elif where == "brewing_reference":
                    self.raw["basic"]["brewing_reference"] = {"mash_ph_target": reference}
                # With no open log there's no brew to aim for.
                self.assertEqual(targets(), [None, None])
                day_id = self.start()
                # The brew has its recipe file, and its plan leaves the file's mash pH out.
                self.assertEqual(self.service.handle("GET", f"/api/days/{day_id}")[1]["recipe_plan"], {
                    "og": None, "top_up": False, "boil_litres": None, "sparge_litres": None, "yeasts": []})
                self.assertEqual(targets(), [target, target])
                self.service.handle("POST", f"/api/days/{day_id}/finish", {})

    def test_the_vessel_is_the_recipes_mash_kettle_else_the_only_mash_tun(self):
        self.vessels.append({"id": "copper-id", "name": "Copper"})
        self.start(link=False)
        rests = [item for item in self.raw["steps"] if item["type"] == "MashStep"]
        cases = (
            ("the recipe's kettle", [{"Kettle": "copper-id"}], self.vessels, "Copper", None),
            ("the only Mash Tun", [{}], self.vessels, "Mash Tun", None),
            ("ambiguous", [{"Kettle": "copper-id"}, {"Kettle": "mash-id"}], self.vessels, None,
             "BrewScribe can't tell which kettle: the recipe's mash steps don't all name the same one."),
            ("a kettle gone from both rests", [{"Kettle": "gone-id"}, {"Kettle": "gone-id"}], self.vessels, None,
             "BrewScribe can't tell which kettle: the recipe's mash steps name one CraftBeerPi no longer has."),
            ("no Mash Tun", [{}], VESSELS[::2], None, "BrewScribe can't tell which kettle: none is called Mash Tun."),
            ("two Mash Tuns", [{}], [*VESSELS, {"id": "mash-two", "name": " mash  TUN "}], None,
             "BrewScribe can't tell which kettle: more than one is called Mash Tun."),
        )
        for case, props, vessels, vessel, problem in cases:
            with self.subTest(case=case):
                self.raw["steps"] = [item for item in self.raw["steps"] if item["type"] != "MashStep"]
                self.raw["steps"][1:1] = [{**rests[0], "id": f"rest-{index}", "props": kettle}
                                          for index, kettle in enumerate(props)]
                self.service.vessels = lambda vessels=vessels: copy.deepcopy(vessels)
                for title in (EARLY, LATE):
                    answer = self.reminder(title)
                    self.assertEqual((answer["vessel"], answer["vessel_problem"]), (vessel, problem))

    def test_saved_is_the_reading_standing_in_the_stage_after_corrections_and_withdrawals(self):
        day_id = self.start()

        def saved():
            return self.reminder(EARLY)["readings"][0]["saved"]

        typed = self.page_entry(day_id, "ph", {"vessel": "Mash Tun", "vessel_id": "mash-id", "value": 5.38,
                                               "measurement_stage": "mash_start"})
        self.assertEqual(saved()["entry_id"], typed)
        body, _ = self.post(day_id)
        self.assertEqual(saved(), {"entry_id": body["entry_id"], "value": 5.42, "text": "pH 5.42",
                                   "occurred_at": "2026-11-22T18:41:07.000000Z"})
        self.assertIsNone(self.reminder(LATE)["readings"][0]["saved"])
        # Correct… on BrewScribe's page: a new entry that keeps the reading's time and names the one it replaces.
        original = self.store.entry(body["entry_id"])
        corrected = self.page_entry(day_id, "ph", {**original.data, "value": 5.4, "replaces": body["entry_id"]},
                                    original.occurred_at)
        self.assertEqual((saved()["entry_id"], saved()["text"]), (corrected, "pH 5.40"))
        self.page_entry(day_id, "withdrawal", {"withdraws": [corrected]})
        self.assertEqual(saved()["entry_id"], typed)
        self.page_entry(day_id, "withdrawal", {"withdraws": [typed]})
        self.assertIsNone(saved())

    def test_a_reading_is_timed_on_receipt_and_sending_it_again_is_safe(self):
        day_id = self.start()
        body, (status, receipt) = self.post(day_id, value=5, temperature=68.5, temperature_unit="f")
        self.assertEqual((status, receipt), (201, {
            "entry_id": body["entry_id"], "day_id": day_id, "stage": "mash_start", "vessel": "Mash Tun",
            "text": "pH 5.00 saved in BrewScribe (Early mash, Mash Tun)",
        }))
        entry = self.store.entry(body["entry_id"])
        self.assertEqual((entry.source_id, entry.occurred_at, entry.received_at),
                         ("brew-day", "2026-11-22T18:41:07.000000Z", "2026-11-22T18:41:07.000000Z"))
        self.assertTrue(entry.timing["source_clock_trusted"])
        self.now += timedelta(minutes=3)
        self.assertEqual(self.service.handle("POST", "/api/brew-day/readings", {**body, "value": 5.0}), (200, receipt))
        self.service.handle("POST", f"/api/days/{day_id}/finish", {})
        self.assertEqual(self.service.handle("POST", "/api/brew-day/readings", body), (200, receipt))
        self.assertEqual([item.entry_id for item in self.ph_entries()], [body["entry_id"]])
        self.assertEqual(self.store.entry(body["entry_id"]).occurred_at, "2026-11-22T18:41:07.000000Z")

    def test_a_wrong_reading_is_refused_with_a_sentence_and_nothing_is_saved(self):
        day_id = self.start()
        good = {"entry_id": str(uuid4()), "day_id": day_id, "title": EARLY, "kind": "ph", "value": 5.42}
        cases = (
            ([], "Send the reading as a JSON object"),
            ({**good, "vessel": "Mash Tun"}, "BrewScribe doesn't take vessel with a reading"),
            ({key: value for key, value in good.items() if key != "day_id"}, "The reading is missing day_id"),
            ({**good, "entry_id": "reading-1"}, "entry_id must be a UUID"),
            ({**good, "day_id": 7}, "day_id must be a UUID"),
            ({**good, "title": "Brewing Complete"}, "BrewScribe takes no readings for that reminder"),
            ({**good, "kind": "gravity"}, "BrewScribe saves only pH for that reminder"),
            ({**good, "title": "BrewScribe: Record before-boil readings"},
             "BrewScribe saves only volume and gravity for that reminder"),
            ({**good, "title": "BrewScribe: Check first runnings", "kind": "gravity"},
             "Only a pH can be sent on its own. Send the other readings in readings."),
            ({**good, "value": "5.42"}, "pH must be a number"),
            ({**good, "value": True}, "pH must be a number"),
            ({**good, "value": 14.01}, "pH must be between 0 and 14"),
            ({**good, "value": -0.1}, "pH must be between 0 and 14"),
            ({**good, "temperature": 68}, "A temperature reading needs both its value and unit"),
            ({**good, "temperature_unit": "f"}, "A temperature reading needs both its value and unit"),
            ({**good, "temperature": 20, "temperature_unit": "K"}, "Temperature unit must be c or f"),
            ({**good, "temperature": -500, "temperature_unit": "f"}, "Temperature cannot be below absolute zero"),
        )
        for body, sentence in cases:
            with self.subTest(sentence=sentence):
                error = self.refused(body)
                self.assertEqual((error.status, str(error), error.reason), (400, sentence, None))
        self.assertEqual(self.ph_entries(), [])

    def test_a_reading_that_cant_be_saved_as_asked_says_why(self):
        day_id = self.start()
        body, _ = self.post(day_id)
        cases = (
            ({**body, "value": 5.5}, "entry_id_reused"),
            ({**body, "title": LATE}, "entry_id_reused"),
            ({**body, "entry_id": str(uuid4()), "day_id": str(uuid4())}, "log_changed"),
        )
        for request, reason in cases:
            with self.subTest(reason=reason):
                self.assertEqual(self.refused(request).reason, reason)
        # The ambiguous vessel blocks only a new reading; one already saved is still answered.
        self.raw["steps"].insert(2, step("second", "Second rest", "MashStep", "I", "hlt-id"))
        self.service.handle("POST", f"/api/days/{day_id}/recipe-link",
                            {"entry_id": str(uuid4()), "recipe": None})
        error = self.refused({**body, "entry_id": str(uuid4()), "title": LATE})
        self.assertEqual((error.status, error.reason, str(error)), (409, "vessel_unknown", (
            "BrewScribe can't tell which kettle: the recipe's mash steps don't all name the same one. This reading "
            "wasn't saved. Record it on BrewScribe's page.")))
        self.assertEqual(self.service.handle("POST", "/api/brew-day/readings", body)[0], 200)
        self.service.handle("POST", f"/api/days/{day_id}/finish", {})
        error = self.refused({**body, "entry_id": str(uuid4())})
        self.assertEqual((error.status, error.reason, error.body()), (409, "no_open_log", {
            "error": "No BrewScribe log is open, so there's nowhere to save it. Start one on BrewScribe's page.",
            "reason": "no_open_log",
        }))
        later = self.start()
        error = self.refused({**body, "entry_id": str(uuid4())})
        self.assertEqual((error.reason, str(error)), ("log_changed", (
            "BrewScribe's open log has changed, so this reading wasn't saved. Check BrewScribe's page, then try again.")))
        self.assertEqual([entry.day_id for entry in self.store.entries(day_id) if entry.kind == "ph"], [day_id])
        self.assertEqual([entry for entry in self.store.entries(later) if entry.kind == "ph"], [])

    def test_the_entry_is_the_one_the_page_saves_after_record_on_the_same_reminder(self):
        """Each expected value follows the page's rules in app.js: entryData's fields, then the recipe link while
        CraftBeerPi still has the log's recipe, the recipe reminder RECORD leaves open, and the stage."""
        day_id = self.start()
        rest = self.prompt(day_id, "rest", "A")

        def saved(title, value, **sample):
            body, (status, _) = self.post(day_id, title, value=value, **sample)
            self.assertEqual(status, 201)
            entry = self.store.entry(body["entry_id"])
            self.assertEqual((entry.kind, entry.source_id), ("ph", "brew-day"))
            return entry.data

        # At the running rest, RECORD keeps the page on Early mash, following the recipe: the rest's own reminder, and
        # the rest's kettle.
        self.assertEqual(saved(EARLY, 5.42, temperature=68.5, temperature_unit="f"), {
            "vessel": "Mash Tun", "vessel_id": "mash-id", "value": 5.42, "temperature": 68.5, "temperature_unit": "f",
            "recipe_link_id": self.link, "recipe_prompt_id": rest, "measurement_stage": "mash_start"})
        # End of mash isn't where the recipe is, and the recipe has no reminder for it yet: only the recipe link.
        self.assertEqual(saved(LATE, 5.35), {"vessel": "Mash Tun", "vessel_id": "mash-id", "value": 5.35,
                                             "recipe_link_id": self.link, "measurement_stage": "mash_end"})
        # At mash-out the page follows the recipe to End of mash, with mash-out's reminder. The sample comes from the
        # mash, not the vessel heating it.
        self.move(rest="D", mash_out="A")
        mash_out = self.prompt(day_id, "mash-out", "A")
        self.assertEqual(saved(LATE, 5.31), {"vessel": "Mash Tun", "vessel_id": "mash-id", "value": 5.31,
                                             "recipe_link_id": self.link, "recipe_prompt_id": mash_out,
                                             "measurement_stage": "mash_end"})
        # Early mash is then the recipe's latest reminder for that stage: the rest's.
        self.assertEqual(saved(EARLY, 5.36), {"vessel": "Mash Tun", "vessel_id": "mash-id", "value": 5.36,
                                              "recipe_link_id": self.link, "recipe_prompt_id": rest,
                                              "measurement_stage": "mash_start"})
        # A setting changed while the recipe is brewed (the running mash-out's temperature) leaves it the recipe the
        # log follows: readings keep its link and reminders.
        self.raw["steps"][2]["props"]["Temp"] = 170
        self.service.observe_recipe()
        self.assertEqual(saved(EARLY, 5.37), {"vessel": "Mash Tun", "vessel_id": "mash-id", "value": 5.37,
                                              "recipe_link_id": self.link, "recipe_prompt_id": rest,
                                              "measurement_stage": "mash_start"})
        # Once CraftBeerPi has another recipe the page stops linking readings to the log's, but its vessel still comes
        # from the log's recipe.
        self.raw = {"basic": {"name": "Stout"}, "steps": [step("stout", "Rest", "MashStep", "A", "bk-id")]}
        self.service.observe_recipe()
        self.assertEqual(saved(EARLY, 5.2), {"vessel": "Mash Tun", "vessel_id": "mash-id", "value": 5.2,
                                             "measurement_stage": "mash_start"})
        # A log that follows no recipe: no recipe link or reminder, and the vessel from CraftBeerPi's recipe.
        self.service.handle("POST", f"/api/days/{day_id}/finish", {})
        day_id = self.start(link=False)
        self.assertEqual(saved(EARLY, 5.25), {"vessel": "Boil Kettle", "vessel_id": "bk-id", "value": 5.25,
                                              "measurement_stage": "mash_start"})

    def test_brewscribe_without_craftbeerpi_cant_tell_the_vessel(self):
        day_id = self.start(link=False)
        problem = "BrewScribe can't tell which kettle: it can't read CraftBeerPi's kettles and recipe right now."
        self.service.vessels = None
        answer = self.reminder(EARLY)
        self.assertEqual((answer["vessel"], answer["vessel_problem"]), (None, problem))
        for vessels, recipe in ((lambda: [{"id": "", "name": "Broken"}], lambda: copy.deepcopy(self.raw)),
                                (lambda: copy.deepcopy(VESSELS), lambda: {"basic": {}, "steps": "broken"})):
            self.service.vessels, self.service.recipe = vessels, recipe
            with self.assertLogs("cbpi4_BrewScribe.service", "ERROR"):
                answer = self.reminder(EARLY)
            self.assertEqual((answer["vessel"], answer["vessel_problem"]), (None, problem))
        with self.assertLogs("cbpi4_BrewScribe.service", "ERROR"):
            error = self.refused({"entry_id": str(uuid4()), "day_id": day_id, "title": EARLY, "kind": "ph", "value": 5.4})
        self.assertEqual(error.reason, "vessel_unknown")
        self.assertEqual(self.ph_entries(), [])


class EveryReminderTests(unittest.TestCase):
    """Every BrewScribe reminder that asks for a reading: what Brew Day's box offers, the readings it saves together,
    the HLT's level kept before the sparge until the level after, and the newest volume read in each vessel."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = datetime(2026, 11, 22, 18, 41, 7, tzinfo=timezone.utc)
        self.path = Path(self.temp.name) / "brewday.sqlite3"
        self.store = BrewDayStore(self.path, clock=lambda: self.now)
        self.vessels = copy.deepcopy(VESSELS)
        # CraftBeerPi at the sparge: the strike water heated in the HLT, the rest done, the boil to come.
        self.raw = {"basic": {"name": "Pale ale"}, "steps": [
            step("strike", "Strike water", "MashInStep", "D", "hlt-id"),
            step("rest", "Saccharification", "MashStep", "D", "mash-id"),
            step("sparge", "Sparge", "SpargeStep", "A", "hlt-id"),
            step("boil", "Boil", "BoilStep", "I", "bk-id"),
            step("whirlpool", "Whirlpool", "WhirlpoolStep", "I", "bk-id"),
        ]}
        self.upload = Path(self.temp.name) / "upload" / "beer.xml"
        self.upload.parent.mkdir()
        self.upload.write_bytes(RECIPE_FILE)
        self.service = self.connect(self.store)

    def connect(self, store):
        return BrewDayService(store, SummaryManager(store, Path(self.temp.name) / "archives", recipe_file=self.upload),
                              vessels=lambda: copy.deepcopy(self.vessels), recipe=lambda: copy.deepcopy(self.raw),
                              settings=lambda: {"temperature_unit": "f"})

    def start(self, link=True, started_at="2026-11-22T18:00:00Z"):
        day_id = str(uuid4())
        self.service.handle("POST", "/api/days", {"day_id": day_id, "started_at": started_at, "name": "Pale ale"})
        if link:
            self.service.handle("POST", f"/api/days/{day_id}/recipe-link",
                                {"entry_id": str(uuid4()), "recipe": recipe_state(self.raw)})
        self.service.observe_recipe()
        return day_id

    def finish(self, day_id):
        self.service.handle("POST", f"/api/days/{day_id}/finish", {})

    def answer(self):
        status, answer = self.service.handle("GET", "/api/brew-day/readings")
        self.assertEqual(status, 200)
        return answer

    def reminder(self, title):
        return next(item for item in self.answer()["reminders"] if item["title"] == title)

    def reading(self, title, kind):
        return next(item for item in self.reminder(title)["readings"] if item["kind"] == kind)

    def send(self, day_id, title, *readings):
        body = {"day_id": day_id, "title": title,
                "readings": [{"entry_id": str(uuid4()), **reading} for reading in readings]}
        return body, self.service.handle("POST", "/api/brew-day/readings", body)

    def refused(self, body):
        with self.assertRaises(APIError) as caught:
            self.service.handle("POST", "/api/brew-day/readings", body)
        return caught.exception

    def page_entry(self, day_id, kind, data, occurred_at="2026-11-22T18:30:00Z"):
        entry = {"entry_id": str(uuid4()), "kind": kind, "occurred_at": occurred_at, "source_id": "browser", "data": data}
        self.service.handle("POST", f"/api/days/{day_id}/entries", {"entries": [entry]})
        return entry["entry_id"]

    def volume(self, day_id, unit, stage="strike_water", value=20):
        return self.page_entry(day_id, "volume", {"vessel": "HLT", "vessel_id": "hlt-id", "value": value, "unit": unit,
                                                  "basis": "observed", "measurement_stage": stage})

    def kept(self, day_id):
        return self.service.handle("GET", f"/api/days/{day_id}")[1]["kept_level"]

    def from_brew_day(self, day_id):
        return [entry for entry in self.store.entries(day_id) if entry.source_id == "brew-day"]

    def volumes(self):
        return self.answer()["vessel_volumes"]

    def read(self, day_id, vessel, value, occurred_at, stage=None, **data):
        """A volume read in one of CraftBeerPi's kettles and typed on BrewScribe's page, timed when Save was pressed."""
        kettle = next(item for item in VESSELS if item["name"] == vessel)
        return self.page_entry(day_id, "volume", {
            "vessel": vessel, "vessel_id": kettle["id"], "value": value, "unit": "us_gal", "basis": "observed", **data,
            **({"measurement_stage": stage} if stage else {})}, occurred_at)

    def test_every_reminder_that_asks_for_a_reading_offers_them_in_the_order_asked(self):
        self.start()
        expected = {
            EARLY: ("mash_start", "Mash Tun", "ph", [("ph", True)]),
            LATE: ("mash_end", "Mash Tun", "ph", [("ph", True)]),
            STRIKE: ("strike_water", "HLT", "volume", [("volume", True)]),
            BEFORE: ("sparge_water", "HLT", "level-before", [("level", True)]),
            FIRST: ("first_runnings", "Boil Kettle", "gravity", [("gravity", True), ("ph", False)]),
            LAST: ("last_runnings", "Boil Kettle", "gravity", [("gravity", True), ("ph", False), ("volume", False)]),
            AFTER: ("sparge_water", "HLT", "level-after", [("sparge_water", True)]),
            PRE: ("pre_boil", "Boil Kettle", "volume", [("volume", True), ("gravity", True)]),
            POST: ("post_boil", "Boil Kettle", "volume", [("volume", True), ("gravity", True), ("ph", False)]),
            FINAL: ("transfer", "Boil Kettle", "volume", [("volume", True), ("gravity", True)]),
            REVIEW: ("transfer", "Boil Kettle", "volume", [("volume", True), ("gravity", True)]),
        }
        usual = {"ph": {"min": 4, "max": 7, "start": 5.4}, "gravity": {"min": 1.0, "max": 1.12, "start": 1.05}}
        answer = self.answer()
        self.assertEqual((answer["volume_unit"], answer["volume_label"]), ("us_gal", "gal"))
        self.assertEqual([item["title"] for item in answer["reminders"]], list(expected))
        for item in answer["reminders"]:
            stage, vessel, focus, readings = expected[item["title"]]
            with self.subTest(title=item["title"]):
                self.assertEqual((item["stage"], item["stage_name"], item["vessel"], item["vessel_problem"], item["page"]),
                                 (stage, STAGE_NAMES[stage], vessel, None, f"/#stage={stage}&focus={focus}"))
                self.assertEqual([(reading["kind"], reading["asked"]) for reading in item["readings"]], readings)
                for reading in item["readings"]:
                    # A pH's sample temperature is asked where the reminder's words ask for it, a hydrometer's always;
                    # volumes, levels and the sparge water have none, as the kettle's log has their temperature.
                    sample = {"ph": "asked" if stage in ("mash_end", "post_boil") else "optional", "gravity": "asked"}
                    self.assertEqual(reading["sample_temperature"], sample.get(reading["kind"], "none"))
                    self.assertEqual(reading["sample_usual"], {"min": 50, "max": 95} if reading["kind"] in sample else None)
                    self.assertEqual(reading["usual"], usual.get(reading["kind"], {"min": 0, "max": 20, "start": 5}))
                    self.assertIsNone(reading["saved"])
        volume = {"asked": True, "unit": "us_gal", "min": 0, "max": None, "decimals": 2,
                  "usual": {"min": 0, "max": 20, "start": 5}, "sample_temperature": "none", "sample_usual": None,
                  "saved": None}
        self.assertEqual(self.reading(STRIKE, "volume"), {"kind": "volume", "label": "Volume", **volume, "target": None})
        self.assertEqual(self.reading(BEFORE, "level"),
                         {"kind": "level", "label": "HLT level before the sparge", **volume, "target": None})
        self.assertEqual(self.reading(AFTER, "sparge_water"), {
            "kind": "sparge_water", "label": "Sparge water", **volume, "level_before": None,
            "target": {"value": 5.0, "unit": "us_gal", "text": "recipe sparge 5.00 gal"}})

    def test_targets_are_the_open_brews_recipe_file_in_the_answers_volume_unit(self):
        def targets():
            return {(item["title"], reading["kind"]): reading["target"] for item in self.answer()["reminders"]
                    for reading in item["readings"] if reading["target"] is not None}

        # With no open brew there's nothing to aim for.
        self.assertEqual(targets(), {})
        day_id = self.start()
        og = {"value": 1.053, "scale": "sg", "text": "recipe OG 1.053"}
        boil = {"value": 7.0, "unit": "us_gal", "text": "recipe boil volume 7.00 gal"}
        # The boil volume where it says how much to collect and where it's read; the sparge water; the OG at the
        # transfer, and after the boil when no top-up water dilutes it in the fermenter. No mash pH target: the file's
        # mash pH is BeerSmith's mash profile's, and CraftBeerPi's recipe has no mash_ph_target.
        self.assertEqual(targets(), {
            (LAST, "volume"): boil,
            (AFTER, "sparge_water"): {"value": 5.0, "unit": "us_gal", "text": "recipe sparge 5.00 gal"},
            (PRE, "volume"): boil, (POST, "gravity"): og, (FINAL, "gravity"): og, (REVIEW, "gravity"): og,
        })
        # In litres once the open brew's volumes are mostly litres.
        self.volume(day_id, "l")
        self.assertEqual(self.reading(PRE, "volume")["target"],
                         {"value": 26.5, "unit": "l", "text": "recipe boil volume 26.5 L"})
        self.assertEqual(self.reading(AFTER, "sparge_water")["target"],
                         {"value": 18.9, "unit": "l", "text": "recipe sparge 18.9 L"})
        # With top-up water the OG is taken in the fermenter, so After boil has none.
        self.finish(day_id)
        self.upload.write_bytes(RECIPE_FILE.replace(b"<TOP_UP_WATER>0<", b"<TOP_UP_WATER>7.5708672<"))
        self.start()
        self.assertIsNone(self.reading(POST, "gravity")["target"])
        self.assertEqual(self.reading(FINAL, "gravity")["target"], og)

    def test_the_volume_unit_is_the_reports_in_four_steps(self):
        def unit():
            answer = self.answer()
            return answer["volume_unit"], answer["volume_label"]

        # 4. Neither BrewScribe's brews nor CraftBeerPi's temperature unit say: no unit, so no volume boxes.
        self.service.settings = None
        self.assertEqual(unit(), (None, None))
        self.assertEqual({key: self.reading(STRIKE, "volume")[key] for key in ("unit", "decimals", "usual")},
                         {"unit": None, "decimals": None, "usual": None})
        # 3. CraftBeerPi's temperature unit: °F gives US gallons, °C litres.
        self.service.settings = lambda: {"temperature_unit": "c"}
        self.assertEqual(unit(), ("l", "L"))
        self.service.settings = lambda: {"temperature_unit": "f"}
        self.assertEqual(unit(), ("us_gal", "gal"))
        # 2. The unit most used by the newest brew with any volume readings.
        older = self.start(started_at="2026-11-01T18:00:00Z")
        self.volume(older, "us_gal")
        self.finish(older)
        newer = self.start(started_at="2026-11-08T18:00:00Z")
        for unit_used in ("l", "l", "us_gal"):
            self.volume(newer, unit_used)
        self.finish(newer)
        self.finish(self.start(started_at="2026-11-15T18:00:00Z"))
        day_id = self.start()
        self.assertEqual(unit(), ("l", "L"))
        # 1. The unit most used by the open brew's volume readings, US gallons on a tie.
        self.volume(day_id, "us_gal")
        self.assertEqual(unit(), ("us_gal", "gal"))
        self.volume(day_id, "l")
        self.assertEqual(unit(), ("us_gal", "gal"))
        self.volume(day_id, "l")
        self.assertEqual(unit(), ("l", "L"))
        self.assertEqual({key: self.reading(STRIKE, "volume")[key] for key in ("unit", "decimals", "usual")},
                         {"unit": "l", "decimals": 1, "usual": {"min": 0, "max": 80, "start": 20}})

    def test_gravity_starts_in_the_choice_of_the_newest_gravity_reading(self):
        def chosen():
            reading = self.reading(FIRST, "gravity")
            return reading["chosen"], reading["usual"], reading["sample_temperature"]

        gravity = {"vessel": "Boil Kettle", "vessel_id": "bk-id", "measurement_stage": "first_runnings"}
        older = self.start(started_at="2026-11-01T18:00:00Z")
        self.assertEqual(chosen(), ({"instrument": "hydrometer", "scale": "sg"},
                                    {"min": 1.0, "max": 1.12, "start": 1.05}, "asked"))
        self.page_entry(older, "gravity", {**gravity, "instrument": "refractometer", "scale": "brix", "value": 12.4})
        self.assertEqual(chosen(), ({"instrument": "refractometer", "scale": "brix"},
                                    {"min": 0, "max": 25, "start": 12}, "optional"))
        self.finish(older)
        # The newest brew with one, until the open brew has its own.
        day_id = self.start()
        self.assertEqual(chosen()[0], {"instrument": "refractometer", "scale": "brix"})
        self.page_entry(day_id, "gravity", {**gravity, "instrument": "hydrometer", "scale": "plato", "value": 12.0})
        self.assertEqual(chosen(), ({"instrument": "hydrometer", "scale": "plato"},
                                    {"min": 0, "max": 25, "start": 12}, "asked"))
        # A pair Brew Day doesn't offer starts in SG.
        self.page_entry(day_id, "gravity", {**gravity, "instrument": "refractometer", "scale": "sg", "value": 1.05},
                        occurred_at="2026-11-22T18:35:00Z")
        self.assertEqual(chosen()[0], {"instrument": "hydrometer", "scale": "sg"})

    def test_the_refractometer_setup_is_the_newest_brix_reading_saved_with_a_factor(self):
        def setup():
            return self.reading(FIRST, "gravity")["refractometer"]

        brix = {"vessel": "Boil Kettle", "vessel_id": "bk-id", "instrument": "refractometer", "scale": "brix",
                "measurement_stage": "first_runnings"}
        day_id = self.start()
        self.assertIsNone(setup())
        # With no setup, Brew Day's Brix is saved as read: no factor is ever guessed.
        body, (status, _) = self.send(day_id, FIRST, {"kind": "gravity", "value": 12.0, "instrument": "refractometer",
                                                      "scale": "brix"})
        self.assertEqual(status, 201)
        self.assertEqual({key: value for key, value in self.store.entry(body["readings"][0]["entry_id"]).data.items()
                          if key not in ("recipe_link_id", "recipe_prompt_id")}, {
            "vessel": "Boil Kettle", "vessel_id": "bk-id", "instrument": "refractometer", "scale": "brix",
            "value": 12.0, "temperature_compensation": "unknown", "atc_range_confirmed": False,
            "measurement_stage": "first_runnings"})
        self.assertIsNone(setup())
        # The page saves its setup with each Brix reading. The setup is the factor, the temperature compensation and
        # the calibration temperature; the sample's own temperature and its ATC check belong to that one reading.
        self.page_entry(day_id, "gravity", {**brix, "value": 12.2, "wort_correction_factor": 1.04,
                                            "temperature_compensation": "yes", "atc_range_confirmed": True,
                                            "temperature": 70, "temperature_unit": "f", "calibration_temperature": 68},
                        occurred_at="2026-11-22T18:31:00Z")
        self.assertEqual(setup(), {"wort_correction_factor": 1.04, "temperature_compensation": "yes",
                                   "calibration_temperature": 68, "calibration_temperature_unit": "f"})
        # The newest by its time: one read earlier but saved later doesn't replace it.
        self.page_entry(day_id, "gravity", {**brix, "value": 12.1, "wort_correction_factor": 1.02,
                                            "temperature_compensation": "no"}, occurred_at="2026-11-22T18:20:00Z")
        self.assertEqual(setup()["wort_correction_factor"], 1.04)
        # Brew Day's Brix is saved with the setup current then, its ATC range unconfirmed, and its calibration
        # temperature in the sample's unit.
        body, _ = self.send(day_id, FIRST, {"kind": "gravity", "value": 12.5, "instrument": "refractometer",
                                            "scale": "brix", "temperature": 20, "temperature_unit": "c"})
        data = self.store.entry(body["readings"][0]["entry_id"]).data
        self.assertEqual({key: data[key] for key in ("value", "wort_correction_factor", "temperature_compensation",
                                                     "atc_range_confirmed", "temperature", "temperature_unit",
                                                     "calibration_temperature")},
                         {"value": 12.5, "wort_correction_factor": 1.04, "temperature_compensation": "yes",
                          "atc_range_confirmed": False, "temperature": 20, "temperature_unit": "c",
                          "calibration_temperature": 20.0})
        # From any brew: the next brew starts with it.
        self.finish(day_id)
        self.start()
        self.assertEqual(setup(), {"wort_correction_factor": 1.04, "temperature_compensation": "yes",
                                   "calibration_temperature": 20.0, "calibration_temperature_unit": "c"})

    def test_a_refractometer_setup_taken_back_is_never_used_again(self):
        def factor():
            setup = self.reading(FIRST, "gravity")["refractometer"]
            return setup and setup["wort_correction_factor"]

        brix = {"vessel": "Boil Kettle", "vessel_id": "bk-id", "instrument": "refractometer", "scale": "brix",
                "measurement_stage": "first_runnings", "temperature_compensation": "yes"}
        day_id = self.start()
        self.page_entry(day_id, "gravity", {**brix, "value": 12.0, "wort_correction_factor": 1.04},
                        occurred_at="2026-11-22T18:20:00Z")
        wrong = self.page_entry(day_id, "gravity", {**brix, "value": 12.1, "wort_correction_factor": 1.4},
                                occurred_at="2026-11-22T18:31:00Z")
        self.assertEqual(factor(), 1.4)
        # Withdrawn, its factor goes with it, and the one before stands again.
        self.page_entry(day_id, "withdrawal", {"withdraws": [wrong]})
        self.assertEqual(factor(), 1.04)
        # Corrected, the correction is the reading that stands, with its own factor.
        typo = self.page_entry(day_id, "gravity", {**brix, "value": 12.2, "wort_correction_factor": 10.4},
                               occurred_at="2026-11-22T18:32:00Z")
        self.page_entry(day_id, "gravity", {**brix, "value": 12.2, "wort_correction_factor": 1.04, "replaces": typo},
                        occurred_at="2026-11-22T18:32:00Z")
        self.assertEqual(factor(), 1.04)

    def test_brix_asks_for_the_samples_temperature_only_without_temperature_compensation(self):
        def samples():
            return {choice["scale"]: choice["sample_temperature"] for choice in self.reading(FIRST, "gravity")["choices"]}

        brix = {"vessel": "Boil Kettle", "vessel_id": "bk-id", "instrument": "refractometer", "scale": "brix",
                "measurement_stage": "first_runnings", "value": 12.0, "wort_correction_factor": 1.04}
        day_id = self.start()
        # No setup: a refractometer's compensation usually covers the sample's temperature, so it's offered.
        self.assertEqual(samples(), {"sg": "asked", "brix": "optional", "plato": "asked"})
        for minute, compensation, sample in ((31, "unknown", "optional"), (32, "yes", "optional"), (33, "no", "asked")):
            with self.subTest(compensation=compensation):
                self.page_entry(day_id, "gravity", {**brix, "temperature_compensation": compensation},
                                occurred_at=f"2026-11-22T18:{minute}:00Z")
                self.assertEqual(samples(), {"sg": "asked", "brix": sample, "plato": "asked"})
        # The reading starts in °Bx now, and asks as °Bx does.
        self.assertEqual(self.reading(FIRST, "gravity")["sample_temperature"], "asked")

    def test_the_vessel_follows_the_page_for_the_hlt_and_the_boil_kettle_or_says_why_not(self):
        def vessels():
            return {item["stage"]: (item["vessel"], item["vessel_problem"]) for item in self.answer()["reminders"]}

        hlt_stages, boil_stages = ("strike_water", "sparge_water"), ("first_runnings", "last_runnings", "pre_boil",
                                                                    "post_boil", "transfer")
        self.vessels.append({"id": "copper-id", "name": "Copper"})
        self.start(link=False)
        # The HLT by its name, whichever kettle the recipe heats the water in, as on the page; the boil step's kettle
        # for the runnings and the boil.
        self.raw["steps"][0]["props"] = {"Kettle": "mash-id"}
        self.raw["steps"][3]["props"] = {"Kettle": "copper-id"}
        found = vessels()
        self.assertEqual({stage: found[stage] for stage in hlt_stages + boil_stages},
                         {**{stage: ("HLT", None) for stage in hlt_stages},
                          **{stage: ("Copper", None) for stage in boil_stages}})
        # Without a kettle on the boil step, the only Boil Kettle; any spelling of the HLT's names.
        self.raw["steps"][3]["props"] = {}
        self.vessels[0]["name"] = " hot  liquor TANK "
        found = vessels()
        self.assertEqual([found[stage] for stage in hlt_stages + boil_stages],
                         [(" hot  liquor TANK ", None)] * 2 + [("Boil Kettle", None)] * 5)
        cases = (
            ("no HLT", [VESSELS[1], VESSELS[2]], {}, "strike_water",
             "BrewScribe can't tell which kettle: none is called HLT or Hot Liquor Tank."),
            ("two HLTs", [*VESSELS, {"id": "hlt-two", "name": "Hot Liquor Tank"}], {}, "sparge_water",
             "BrewScribe can't tell which kettle: more than one is called HLT or Hot Liquor Tank."),
            ("no Boil Kettle", VESSELS[:2], {}, "pre_boil",
             "BrewScribe can't tell which kettle: none is called Boil Kettle."),
            ("a kettle gone", VESSELS, {"Kettle": "gone-id"}, "first_runnings",
             "BrewScribe can't tell which kettle: the recipe's boil step names one CraftBeerPi no longer has."),
        )
        for case, configured, props, stage, problem in cases:
            with self.subTest(case=case):
                self.vessels = copy.deepcopy(configured)
                self.raw["steps"][3]["props"] = props
                self.assertEqual(vessels()[stage], (None, problem))

    def test_readings_from_one_reminder_are_saved_together_as_the_page_saves_them(self):
        day_id = self.start()
        volume = {"kind": "volume", "value": 6.4, "unit": "us_gal"}
        gravity = {"kind": "gravity", "value": 1.048, "instrument": "hydrometer", "scale": "sg", "temperature": 68,
                   "temperature_unit": "f"}
        body, (status, answer) = self.send(day_id, POST, volume, gravity)
        ids = [reading["entry_id"] for reading in body["readings"]]
        self.assertEqual((status, answer), (201, {
            "day_id": day_id, "stage": "post_boil", "vessel": "Boil Kettle",
            "saved": [{"entry_id": ids[0], "kind": "volume", "text": "6.40 gal"},
                      {"entry_id": ids[1], "kind": "gravity", "text": "1.048 SG"}],
            "text": "6.40 gal and 1.048 SG saved in BrewScribe (After boil, Boil Kettle)"}))
        saved = [self.store.entry(entry_id) for entry_id in ids]
        self.assertEqual({(entry.kind, entry.source_id, entry.occurred_at) for entry in saved},
                         {(kind, "brew-day", "2026-11-22T18:41:07.000000Z") for kind in ("volume", "gravity")})
        # The page's entries at After boil: its fields for each kind, the vessel, the recipe link and the stage.
        link = saved[0].data["recipe_link_id"]
        self.assertEqual([{key: value for key, value in entry.data.items() if key != "recipe_prompt_id"}
                          for entry in saved], [
            {"vessel": "Boil Kettle", "vessel_id": "bk-id", "value": 6.4, "unit": "us_gal", "basis": "observed",
             "recipe_link_id": link, "measurement_stage": "post_boil"},
            {"vessel": "Boil Kettle", "vessel_id": "bk-id", "instrument": "hydrometer", "scale": "sg", "value": 1.048,
             "temperature": 68, "temperature_unit": "f", "recipe_link_id": link, "measurement_stage": "post_boil"}])
        self.assertEqual(self.reading(POST, "volume")["saved"], {
            "entry_id": ids[0], "value": 6.4, "unit": "us_gal", "text": "6.40 gal",
            "occurred_at": "2026-11-22T18:41:07.000000Z"})
        self.assertEqual(self.reading(POST, "gravity")["saved"], {
            "entry_id": ids[1], "value": 1.048, "instrument": "hydrometer", "scale": "sg", "text": "1.048 SG",
            "occurred_at": "2026-11-22T18:41:07.000000Z"})
        # Sent again: the same answer, and nothing more saved.
        self.now += timedelta(minutes=2)
        self.assertEqual(self.service.handle("POST", "/api/brew-day/readings", body), (200, answer))
        # Each entry ID is saved once: with one more reading, only that one is added.
        ph = {"entry_id": str(uuid4()), "kind": "ph", "value": 5.3}
        status, more = self.service.handle("POST", "/api/brew-day/readings",
                                           {**body, "readings": [*body["readings"], ph]})
        self.assertEqual((status, more["text"]),
                         (201, "6.40 gal, 1.048 SG and pH 5.30 saved in BrewScribe (After boil, Boil Kettle)"))
        self.assertEqual(len(self.from_brew_day(day_id)), 3)
        self.finish(day_id)
        self.assertEqual(self.service.handle("POST", "/api/brew-day/readings", body), (200, answer))

    def test_nothing_is_saved_unless_every_reading_can_be(self):
        day_id = self.start()
        volume = {"kind": "volume", "value": 6.4, "unit": "us_gal"}
        gravity = {"kind": "gravity", "value": 1.05, "instrument": "hydrometer", "scale": "sg"}
        cases = (
            ([volume, {**gravity, "instrument": "refractometer", "scale": "plato"}], "Choose SG, °Bx or °P."),
            ([volume, {**gravity, "value": 1.6}], "SG must be between 0.9 and 1.5"),
            ([volume, {"kind": "ph", "value": 5.3}], "BrewScribe saves only volume and gravity for that reminder"),
            ([volume, volume], "Send volume once"),
            ([{**volume, "unit": "gal"}], "Send volumes in us_gal or l"),
            ([{**volume, "value": -1}], "A volume can't be negative"),
            ([{"kind": "volume", "value": 6.4}], "The volume reading is missing unit"),
            ([{**volume, "vessel": "HLT"}], "BrewScribe doesn't take vessel with volume"),
            ([], "Send one or more readings in readings"),
        )
        for readings, sentence in cases:
            with self.subTest(sentence=sentence):
                error = self.refused({"day_id": day_id, "title": PRE,
                                      "readings": [{"entry_id": str(uuid4()), **reading} for reading in readings]})
                self.assertEqual((error.status, str(error), error.reason), (400, sentence, None))
        twice = str(uuid4())
        error = self.refused({"day_id": day_id, "title": PRE,
                              "readings": [{"entry_id": twice, **volume}, {"entry_id": twice, **gravity}]})
        self.assertEqual((error.status, str(error)), (400, "Give each reading its own entry_id"))
        # An entry ID already saved with other content: neither reading is saved.
        used = self.page_entry(day_id, "note", {"text": "Boil started"})
        error = self.refused({"day_id": day_id, "title": PRE,
                              "readings": [{"entry_id": str(uuid4()), **volume}, {"entry_id": used, **gravity}]})
        self.assertEqual((error.status, error.reason), (409, "entry_id_reused"))
        # A vessel BrewScribe can't tell, another open log, or none.
        self.vessels = VESSELS[:2]
        error = self.refused({"day_id": day_id, "title": PRE, "readings": [{"entry_id": str(uuid4()), **volume}]})
        self.assertEqual((error.status, error.reason, str(error)), (409, "vessel_unknown", (
            "BrewScribe can't tell which kettle: the recipe's boil step names one CraftBeerPi no longer has. This "
            "reading wasn't saved. Record it on BrewScribe's page.")))
        self.vessels = copy.deepcopy(VESSELS)
        self.finish(day_id)
        self.assertEqual(self.refused({"day_id": day_id, "title": PRE,
                                       "readings": [{"entry_id": str(uuid4()), **volume}]}).reason, "no_open_log")
        self.start()
        self.assertEqual(self.refused({"day_id": day_id, "title": PRE,
                                       "readings": [{"entry_id": str(uuid4()), **volume}]}).reason, "log_changed")
        self.assertEqual(self.from_brew_day(day_id), [])

    def test_the_level_before_is_kept_and_the_level_after_saves_the_sparge_water(self):
        day_id = self.start()
        level, (status, answer) = self.send(day_id, BEFORE, {"kind": "level", "value": 10.0, "unit": "us_gal"})
        level_id = level["readings"][0]["entry_id"]
        self.assertEqual((status, answer), (201, {
            "day_id": day_id, "stage": "sparge_water", "vessel": "HLT",
            "saved": [{"entry_id": level_id, "kind": "level", "text": "HLT 10.00 gal before the sparge"}],
            "text": "HLT 10.00 gal before the sparge kept in BrewScribe until the level after (Sparge water, HLT)"}))
        # Kept, not saved: never an entry, but in both reminders' answers and in the brew for BrewScribe's page.
        self.assertEqual(self.from_brew_day(day_id), [])
        self.assertEqual(self.reading(BEFORE, "level")["saved"],
                         {"value": 10.0, "unit": "us_gal", "text": "HLT 10.00 gal before the sparge"})
        self.assertEqual(self.reading(AFTER, "sparge_water")["level_before"], {"value": 10.0, "text": "10.00 gal"})
        self.assertEqual(self.kept(day_id), {"entry_id": level_id, "value": 10.0, "unit": "us_gal", "vessel": "HLT",
                                             "vessel_id": "hlt-id", "source_id": "brew-day",
                                             "given_at": "2026-11-22T18:41:07.000000Z"})
        self.assertEqual(self.service.handle("POST", "/api/brew-day/readings", level), (200, answer))
        # The level after saves the sparge water, worked out in exact decimals, with when the level before was given.
        self.now += timedelta(minutes=40)
        body, (status, answer) = self.send(day_id, AFTER, {"kind": "sparge_water", "level_after": 4.6, "unit": "us_gal"})
        water_id = body["readings"][0]["entry_id"]
        self.assertEqual((status, answer["saved"], answer["text"]), (201, [
            {"entry_id": water_id, "kind": "sparge_water", "text": "5.40 gal (HLT 10.00 → 4.60)"}],
            "Sparge water 5.40 gal (HLT 10.00 → 4.60) saved in BrewScribe (Sparge water, HLT)"))
        entry = self.store.entry(water_id)
        self.assertEqual((entry.kind, entry.source_id), ("volume", "brew-day"))
        self.assertEqual({key: value for key, value in entry.data.items() if key not in ("recipe_link_id",
                                                                                          "recipe_prompt_id")}, {
            "vessel": "HLT", "vessel_id": "hlt-id", "value": 5.4, "level_before": 10.0, "level_after": 4.6,
            "level_before_at": "2026-11-22T18:41:07.000000Z", "unit": "us_gal", "basis": "observed",
            "measurement_stage": "sparge_water"})
        # The kept level goes; the level box shows the sparge water's level before.
        self.assertIsNone(self.kept(day_id))
        self.assertIsNone(self.reading(AFTER, "sparge_water")["level_before"])
        self.assertEqual(self.reading(AFTER, "sparge_water")["saved"], {
            "entry_id": water_id, "value": 5.4, "unit": "us_gal", "level_before": 10.0, "level_after": 4.6,
            "text": "5.40 gal (HLT 10.00 → 4.60)", "occurred_at": "2026-11-22T19:21:07.000000Z"})
        self.assertEqual(self.reading(BEFORE, "level")["saved"]["text"], "HLT 10.00 gal before the sparge")
        # Each sent again gets its answer, and the level isn't kept again.
        self.assertEqual(self.service.handle("POST", "/api/brew-day/readings", level)[0], 200)
        self.assertEqual(self.service.handle("POST", "/api/brew-day/readings", body), (200, answer))
        self.assertIsNone(self.kept(day_id))

    def test_the_sparge_water_is_refused_in_plain_words(self):
        day_id = self.start()

        def refused(**fields):
            error = self.refused({"day_id": day_id, "title": AFTER, "readings": [
                {"entry_id": str(uuid4()), "kind": "sparge_water", "unit": "us_gal", **fields}]})
            self.assertEqual((error.status, error.reason), (400, None))
            return str(error)

        self.assertEqual(refused(level_after=4.6), "Give the HLT's level before the sparge too.")
        self.assertEqual(refused(level_before=10, level_after=10),
                         "The HLT's level after the sparge should be lower than before it.")
        self.assertEqual(refused(level_after=4.6, value=5.4),
                         "Send the HLT's level after the sparge or the sparge volume, not both.")
        self.assertEqual(refused(level_before=10), "Give the HLT's level after the sparge too.")
        self.assertEqual(refused(), "Send the HLT's level after the sparge, or the sparge volume.")
        # A level kept in litres doesn't go with a level after in US gallons, and the level after must be lower.
        self.send(day_id, BEFORE, {"kind": "level", "value": 38, "unit": "l"})
        self.assertEqual(refused(level_after=4.6), "Give the HLT's level before the sparge too.")
        self.assertEqual(refused(level_after=38, unit="l"),
                         "The HLT's level after the sparge should be lower than before it.")
        self.assertEqual(self.from_brew_day(day_id), [])
        # Both levels sent: the level before sent is the one used.
        body, (status, _) = self.send(day_id, AFTER, {"kind": "sparge_water", "level_before": 40, "level_after": 20.5,
                                                      "unit": "l"})
        data = self.store.entry(body["readings"][0]["entry_id"]).data
        self.assertEqual((status, data["value"], data["level_before"], data["level_after"], "level_before_at" in data),
                         (201, 19.5, 40, 20.5, False))
        # The sparge volume typed instead: the value alone.
        body, (status, answer) = self.send(day_id, AFTER, {"kind": "sparge_water", "value": 5.5, "unit": "us_gal"})
        data = self.store.entry(body["readings"][0]["entry_id"]).data
        self.assertEqual((status, answer["text"]), (201, "Sparge water 5.50 gal saved in BrewScribe (Sparge water, HLT)"))
        self.assertEqual([key for key in ("level_before", "level_after", "level_before_at") if key in data], [])

    def test_the_kept_level_is_replaced_used_up_by_any_sparge_water_and_dropped_at_close(self):
        day_id = self.start()
        self.send(day_id, BEFORE, {"kind": "level", "value": 10.0, "unit": "us_gal"})
        # A new level replaces it, and its entry ID can't bring another level.
        self.now += timedelta(minutes=1)
        second, (status, _) = self.send(day_id, BEFORE, {"kind": "level", "value": 9.75, "unit": "us_gal"})
        self.assertEqual((status, self.kept(day_id)["value"], self.kept(day_id)["given_at"]),
                         (201, 9.75, "2026-11-22T18:42:07.000000Z"))
        error = self.refused({**second, "readings": [{**second["readings"][0], "value": 9.5}]})
        self.assertEqual((error.status, error.reason), (409, "entry_id_reused"))
        # BrewScribe's page keeps one in the same way, and Brew Day's level box shows it.
        page = {"entry_id": str(uuid4()), "value": 10.5, "unit": "us_gal", "vessel": "HLT", "vessel_id": "hlt-id",
                "source_id": "browser"}
        answer = self.service.handle("POST", f"/api/days/{day_id}/kept-level", page)
        self.assertEqual(answer, (200, {"kept_level": {**page, "given_at": "2026-11-22T18:42:07.000000Z"}}))
        self.assertEqual(self.service.handle("POST", f"/api/days/{day_id}/kept-level", page), answer)
        self.assertEqual(self.reading(BEFORE, "level")["saved"]["text"], "HLT 10.50 gal before the sparge")
        # A volume elsewhere leaves it; a sparge water saved on BrewScribe's page uses it up, as one from Brew Day does.
        self.volume(day_id, "us_gal")
        self.assertEqual(self.kept(day_id)["value"], 10.5)
        self.volume(day_id, "us_gal", "sparge_water", 5.5)
        self.assertIsNone(self.kept(day_id))
        # Closing the log drops it, and a closed log keeps none.
        self.send(day_id, BEFORE, {"kind": "level", "value": 10.0, "unit": "us_gal"})
        self.assertEqual(self.kept(day_id)["value"], 10.0)
        self.finish(day_id)
        self.assertIsNone(self.kept(day_id))
        error = self.refused({"day_id": day_id, "title": BEFORE, "readings": [
            {"entry_id": str(uuid4()), "kind": "level", "value": 10.0, "unit": "us_gal"}]})
        self.assertEqual(error.reason, "no_open_log")
        with self.assertRaises(APIError) as caught:
            self.service.handle("POST", f"/api/days/{day_id}/kept-level", {**page, "entry_id": str(uuid4())})
        self.assertEqual(caught.exception.status, 409)
        self.assertIsNone(self.kept(day_id))

    def test_the_kept_level_survives_a_restart_and_an_older_database_gets_its_place(self):
        day_id = self.start()
        self.send(day_id, BEFORE, {"kind": "level", "value": 10.0, "unit": "us_gal"})
        restarted = self.connect(BrewDayStore(self.path, clock=lambda: self.now))
        self.assertEqual(restarted.handle("GET", f"/api/days/{day_id}")[1]["kept_level"]["value"], 10.0)
        # A database from before BrewScribe kept levels opens with a place for them, and its brews as they were.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE kept_levels")
            db.execute("PRAGMA user_version=4")
        migrated = BrewDayStore(self.path, clock=lambda: self.now)
        self.assertIsNone(migrated.kept_level(day_id))
        self.assertEqual(migrated.entries(day_id), self.store.entries(day_id))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)

    def test_vessel_volumes_give_each_vessels_newest_volume_read_the_newest_first(self):
        # None with no log, or before anything is read.
        self.assertEqual(self.volumes(), [])
        day_id = self.start()
        self.assertEqual(self.volumes(), [])
        # The HLT's fill from Brew Day's box, timed when BrewScribe got it, and a boil kettle volume typed on
        # BrewScribe's page, timed when Save was pressed, before that.
        strike, _ = self.send(day_id, STRIKE, {"kind": "volume", "value": 9.5, "unit": "us_gal"})
        typed = self.read(day_id, "Boil Kettle", 7.125, "2026-11-22T18:30:00.250Z", "pre_boil")
        hlt = {"vessel_id": "hlt-id", "vessel": "HLT", "value": 9.5, "unit": "us_gal", "text": "9.50 gal",
               "typed": {"value": 9.5, "unit": "us_gal"}, "read_at": "2026-11-22T18:41:07.000000Z",
               "stage": "strike_water", "stage_name": "HLT water prep", "title": STRIKE, "reading": "volume",
               "entry_id": strike["readings"][0]["entry_id"], "corrected": False, "source": "brew_day"}
        before_boil = {"vessel_id": "bk-id", "vessel": "Boil Kettle", "value": 7.125, "unit": "us_gal",
                       "text": "7.125 gal", "typed": {"value": 7.125, "unit": "us_gal"},
                       "read_at": "2026-11-22T18:30:00.250000Z", "stage": "pre_boil", "stage_name": "Before boil",
                       "title": PRE, "reading": "volume", "entry_id": typed, "corrected": False, "source": "page"}
        self.assertEqual(self.volumes(), [hlt, before_boil])
        # Brew Day's volume after the boil is the boil kettle's newest now, so the kettle comes first. Its gravity isn't
        # a volume.
        self.now += timedelta(minutes=75)
        after, _ = self.send(day_id, POST, {"kind": "volume", "value": 6.4, "unit": "us_gal"},
                             {"kind": "gravity", "value": 1.052, "instrument": "hydrometer", "scale": "sg"})
        after_boil = {**before_boil, "value": 6.4, "text": "6.40 gal", "typed": {"value": 6.4, "unit": "us_gal"},
                      "read_at": "2026-11-22T19:56:07.000000Z", "stage": "post_boil", "stage_name": "After boil",
                      "title": POST, "entry_id": after["readings"][0]["entry_id"], "source": "brew_day"}
        self.assertEqual(self.volumes(), [after_boil, hlt])
        # A reading saved without a kettle ID counts by its vessel's name, apart from a kettle of that name; here with
        # no basis, which counts as read. Read in the same millisecond, the lowest entry ID stands, as for a reminder's
        # saved reading.
        fermenter = {"vessel": "Fermenter", "value": 5.5, "unit": "us_gal", "measurement_stage": "transfer"}
        self.page_entry(day_id, "volume", fermenter, "2026-11-22T19:50:00Z")
        newest = self.page_entry(day_id, "volume", {**fermenter, "value": 5.25}, "2026-11-22T19:52:00Z")
        no_id = self.page_entry(day_id, "volume", {**fermenter, "vessel": "Boil Kettle"}, "2026-11-22T19:40:00Z")
        tied = [self.read(day_id, "Mash Tun", value, "2026-11-22T18:20:00Z", "mash_end") for value in (3.5, 3.25)]
        self.assertEqual([(item["vessel_id"], item["vessel"], item["entry_id"]) for item in self.volumes()], [
            ("bk-id", "Boil Kettle", after_boil["entry_id"]), (None, "Fermenter", newest),
            (None, "Boil Kettle", no_id), ("hlt-id", "HLT", hlt["entry_id"]), ("mash-id", "Mash Tun", min(tied))])
        # A closed log is no longer read in.
        self.finish(day_id)
        self.assertEqual(self.volumes(), [])

    def test_a_correction_stands_in_its_readings_place_and_a_withdrawal_brings_back_the_one_before(self):
        day_id = self.start()
        first = self.read(day_id, "HLT", 9.0, "2026-11-22T18:05:00Z", "strike_water")
        kettle = self.read(day_id, "Boil Kettle", 7.0, "2026-11-22T18:30:00Z", "pre_boil")
        sent, _ = self.send(day_id, STRIKE, {"kind": "volume", "value": 9.5, "unit": "us_gal"})
        original = self.store.entry(sent["readings"][0]["entry_id"])
        # Correct… on BrewScribe's page saves a new entry with the reading's own time, naming the one it replaces.
        fixed = self.page_entry(day_id, "volume", {**original.data, "value": 9.25, "replaces": original.entry_id},
                                original.occurred_at)
        volumes = self.volumes()
        self.assertEqual(volumes[0], {
            "vessel_id": "hlt-id", "vessel": "HLT", "value": 9.25, "unit": "us_gal", "text": "9.25 gal",
            "typed": {"value": 9.25, "unit": "us_gal"}, "read_at": "2026-11-22T18:41:07.000000Z",
            "stage": "strike_water", "stage_name": "HLT water prep", "title": STRIKE, "reading": "volume",
            "entry_id": fixed, "corrected": True, "source": "page"})
        self.assertEqual([item["entry_id"] for item in volumes], [fixed, kettle])
        # Withdrawn, the HLT's reading before it takes its place, behind the boil kettle's newer one; with that one
        # withdrawn too, the HLT leaves the list.
        self.page_entry(day_id, "withdrawal", {"withdraws": [fixed]})
        self.assertEqual([(item["entry_id"], item["value"], item["corrected"]) for item in self.volumes()],
                         [(kettle, 7.0, False), (first, 9.0, False)])
        self.page_entry(day_id, "withdrawal", {"withdraws": [first]})
        self.assertEqual([item["entry_id"] for item in self.volumes()], [kettle])

    def test_the_hlts_levels_around_the_sparge_count_but_not_a_sparge_volume_typed_as_one(self):
        day_id = self.start()
        strike = self.read(day_id, "HLT", 9.0, "2026-11-22T18:05:00Z", "strike_water")
        # The level BrewScribe is keeping before the sparge, kept from BrewScribe's page, then from Brew Day's box.
        page = {"entry_id": str(uuid4()), "value": 10.5, "unit": "us_gal", "vessel": "HLT", "vessel_id": "hlt-id",
                "source_id": "browser"}
        self.service.handle("POST", f"/api/days/{day_id}/kept-level", page)
        level = {"vessel_id": "hlt-id", "vessel": "HLT", "value": 10.5, "unit": "us_gal", "text": "10.50 gal",
                 "typed": {"value": 10.5, "unit": "us_gal"}, "read_at": "2026-11-22T18:41:07.000000Z",
                 "stage": "sparge_water", "stage_name": "Sparge water", "title": BEFORE, "reading": "level_before",
                 "entry_id": page["entry_id"], "corrected": False, "source": "page"}
        self.assertEqual(self.volumes(), [level])
        self.now += timedelta(minutes=1)
        kept, _ = self.send(day_id, BEFORE, {"kind": "level", "value": 10.0, "unit": "us_gal"})
        level.update(value=10.0, text="10.00 gal", typed={"value": 10.0, "unit": "us_gal"},
                     read_at="2026-11-22T18:42:07.000000Z", entry_id=kept["readings"][0]["entry_id"], source="brew_day")
        self.assertEqual(self.volumes(), [level])
        # The sparge water saved from the two levels gives the level after, and the kept level goes.
        self.now += timedelta(minutes=40)
        water, _ = self.send(day_id, AFTER, {"kind": "sparge_water", "level_after": 4.6, "unit": "us_gal"})
        after = {**level, "value": 4.6, "text": "4.60 gal", "typed": {"value": 4.6, "unit": "us_gal"},
                 "read_at": "2026-11-22T19:22:07.000000Z", "title": AFTER, "reading": "level_after",
                 "entry_id": water["readings"][0]["entry_id"]}
        self.assertEqual(self.volumes(), [after])
        # A sparge water typed as one volume is the water used, not a level, and a reference volume wasn't read: newer
        # as they are, neither counts.
        self.now += timedelta(minutes=5)
        self.send(day_id, AFTER, {"kind": "sparge_water", "value": 5.5, "unit": "us_gal"})
        self.read(day_id, "Boil Kettle", 6.0, "2026-11-22T19:25:00Z", "pre_boil", basis="reference")
        self.assertEqual(self.volumes(), [after])
        # With the level after withdrawn, the HLT's newest is its fill again: the level kept before the sparge went
        # when the sparge water was saved.
        self.page_entry(day_id, "withdrawal", {"withdraws": [after["entry_id"]]})
        self.assertEqual([(item["vessel"], item["reading"], item["entry_id"]) for item in self.volumes()],
                         [("HLT", "volume", strike)])

    def test_vessel_volumes_are_in_the_answers_volume_unit_and_as_typed(self):
        def shown():
            return [(item["vessel"], item["value"], item["unit"], item["text"], item["typed"])
                    for item in self.volumes()]

        # With nothing to say which unit BrewScribe uses, each is in its own: here the HLT's level kept in litres.
        self.service.settings = None
        day_id = self.start()
        self.send(day_id, BEFORE, {"kind": "level", "value": 38, "unit": "l"})
        self.assertIsNone(self.answer()["volume_unit"])
        self.assertEqual(shown(), [("HLT", 38, "l", "38.0 L", {"value": 38, "unit": "l"})])
        # In US gallons, a reading typed in litres is converted and rounded to two decimals, and one typed in US
        # gallons is given as saved.
        self.service.settings = lambda: {"temperature_unit": "f"}
        self.now += timedelta(minutes=1)
        self.send(day_id, PRE, {"kind": "volume", "value": 7.125, "unit": "us_gal"})
        self.read(day_id, "Mash Tun", 20, "2026-11-22T18:20:00Z", "mash_end", unit="l")
        self.assertEqual(self.answer()["volume_unit"], "us_gal")
        self.assertEqual(shown(), [("Boil Kettle", 7.125, "us_gal", "7.125 gal", {"value": 7.125, "unit": "us_gal"}),
                                   ("HLT", 10.04, "us_gal", "10.04 gal", {"value": 38, "unit": "l"}),
                                   ("Mash Tun", 5.28, "us_gal", "5.28 gal", {"value": 20, "unit": "l"})])
        # Once the brew's volumes are mostly in litres, it's the other way round, to one decimal.
        self.read(day_id, "Mash Tun", 19.5, "2026-11-22T18:10:00Z", "mash_end", unit="l")
        self.assertEqual(self.answer()["volume_unit"], "l")
        self.assertEqual(shown(), [("Boil Kettle", 27.0, "l", "27.0 L", {"value": 7.125, "unit": "us_gal"}),
                                   ("HLT", 38, "l", "38.0 L", {"value": 38, "unit": "l"}),
                                   ("Mash Tun", 20, "l", "20.0 L", {"value": 20, "unit": "l"})])

    def test_title_is_the_reminder_that_asks_for_a_volume_in_the_stage_it_was_read_in(self):
        day_id = self.start()
        # The transfer's is the last reminder's title now, not an older BrewScribe's. No reminder asks for a volume in
        # the mash, older brews' During mash among its stages, at the first runnings or during the boil, nor for one
        # saved without a stage.
        cases = (("strike_water", "HLT water prep", STRIKE), ("mash_start", "Early mash", None),
                 ("mash", "During mash (earlier entry)", None), ("mash_end", "End of mash", None),
                 ("first_runnings", "First runnings", None), ("last_runnings", "Last runnings", LAST),
                 ("pre_boil", "Before boil", PRE), ("boil", "Boil", None), ("post_boil", "After boil", POST),
                 ("transfer", "Final volume / transfer", FINAL), (None, None, None))
        for minute, (stage, name, title) in enumerate(cases, start=1):
            with self.subTest(stage=stage):
                self.read(day_id, "Boil Kettle", 6.5, f"2026-11-22T18:{minute:02d}:00Z", stage)
                [volume] = self.volumes()
                self.assertEqual((volume["stage"], volume["stage_name"], volume["title"]), (stage, name, title))


if __name__ == "__main__":
    unittest.main()
