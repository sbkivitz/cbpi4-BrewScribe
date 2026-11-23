"""Saving a reading from Brew Day's reminder pop-up: what BrewScribe would save it as, and saving it as its page does."""

import copy
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from cbpi4_BrewScribe.native_reminders import checkpoint_plan
from cbpi4_BrewScribe.recipe_reference import mash_ph_target
from cbpi4_BrewScribe.recipes import recipe_state
from cbpi4_BrewScribe.reminder_readings import READINGS, READING_REMINDERS, STAGE_NAMES, current_recipe_context, reading_text
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore
from cbpi4_BrewScribe.summary import SummaryManager

WEB = Path(__file__).resolve().parents[1] / "cbpi4_BrewScribe" / "web"
EARLY, LATE = "Check mash pH", "BrewScribe: Check mash pH before mash-out"
VESSELS = [{"id": "hlt-id", "name": "HLT"}, {"id": "mash-id", "name": "Mash Tun"}, {"id": "bk-id", "name": "Boil Kettle"}]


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
        for title, reminder in READING_REMINDERS.items():
            with self.subTest(title=title):
                self.assertIn(title, page_reminders)
                self.assertEqual(page_reminders[title]["stage"], reminder["stage"])
                self.assertEqual(page_reminders[title].get("needs") or [page_reminders[title]["focus"]],
                                 list(reminder["readings"]))
        page = (WEB / "app.js").read_text(encoding="utf-8")
        for stage, name in STAGE_NAMES.items():
            self.assertTrue(f'{{id: "{stage}", name: "{name}"' in page, f"BrewScribe's page doesn't call {stage} {name!r}")

    def test_the_server_follows_a_sparge_to_the_stage_the_page_follows_it_to(self):
        """A running sparge opens Sparge water, as the HLT is read before the sparge pump starts, and a finished one
        Last runnings, here as in the page's own rule (recipe.js currentRecipeContext)."""
        recipes = [{"name": "Sparge", "steps": [
            step("rest", "Rest", "MashStep", "D", "mash-id"), step("sparge", "Sparge", "MashStep", status, "mash-id"),
            step("boil", "Boil", "BoilStep", "I", "bk-id"),
        ]} for status in ("A", "D")]
        script = ("const page = await import(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2])"
                  ".map(recipe => page.currentRecipeContext(recipe, []).stage)));")
        server = [current_recipe_context(recipe, [])["stage"] for recipe in recipes]
        self.assertEqual(server, ["sparge_water", "last_runnings"])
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
                                                           for target in (5.4, 5, "5.4", False)]
        cases = [[file_ph, recipe] for file_ph in (5.2, 14, None, "5.2", True) for recipe in recipes]
        script = ("const page = await import(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2])"
                  ".map(([filePh, recipe]) => page.mashPhTarget(filePh, recipe) ?? null)));")
        server = [mash_ph_target(file_ph, recipe) for file_ph, recipe in cases]
        self.assertEqual(self.node(script, (WEB / "math.js").as_uri(), json.dumps(cases)), server)
        # The file's mash pH, else CraftBeerPi's recipe's target, else none.
        self.assertEqual(server[:len(recipes)], [5.2] * len(recipes))
        self.assertEqual(server[2 * len(recipes):3 * len(recipes)], [None, None, None, 5.4, 5, None, None])

    def test_with_no_open_log_every_reminder_is_listed_and_nothing_can_be_saved(self):
        answer = self.readings()
        self.assertEqual(answer["log"], None)
        self.assertEqual(answer["why_not"], "No BrewScribe log is open, so there's nowhere to save it. Start one on "
                                            "BrewScribe's page.")
        self.assertEqual(answer["temperature_unit"], "f")
        self.assertEqual([item["title"] for item in answer["reminders"]], [EARLY, LATE])
        for item in answer["reminders"]:
            self.assertEqual((item["vessel"], item["vessel_problem"], item["readings"][0]["saved"]), (None, None, None))
        error = self.refused({"entry_id": str(uuid4()), "day_id": str(uuid4()), "title": EARLY, "kind": "ph", "value": 5.4})
        self.assertEqual((error.status, error.reason), (409, "no_open_log"))
        self.assertEqual(self.store.list_days(), [])

    def test_an_open_log_answers_each_reminder_with_its_stage_vessel_and_page(self):
        day_id = self.start()

        def reading(sample):
            return {"kind": "ph", "label": "pH", "min": 0, "max": 14, "decimals": 2, "sample_temperature": sample,
                    "sample_usual": {"min": 50, "max": 95}, "target": None, "saved": None}

        self.assertEqual(self.readings(), {
            "log": {"day_id": day_id, "name": "Pale ale"}, "why_not": None, "temperature_unit": "f",
            "reminders": [
                {"title": EARLY, "stage": "mash_start", "stage_name": "Early mash", "vessel": "Mash Tun",
                 "vessel_problem": None, "page": "/#stage=mash_start&focus=ph", "readings": [reading("optional")]},
                {"title": LATE, "stage": "mash_end", "stage_name": "End of mash", "vessel": "Mash Tun",
                 "vessel_problem": None, "page": "/#stage=mash_end&focus=ph", "readings": [reading("asked")]},
            ],
        })
        self.service.settings = lambda: {"temperature_unit": "c"}
        answer = self.readings()
        self.assertEqual((answer["temperature_unit"], answer["reminders"][0]["readings"][0]["sample_usual"]),
                         ("c", {"min": 10, "max": 35}))

    def test_only_the_reminder_whose_words_ask_for_the_samples_temperature_asks_for_it(self):
        day_id = self.start()
        self.assertEqual([item["readings"][0]["sample_temperature"] for item in self.readings()["reminders"]],
                         ["optional", "asked"])
        # BrewScribe's end-of-mash reminder says to record the sample's temperature. CraftBeerPi's early one doesn't.
        now, _ = checkpoint_plan({"steps": [step("rest", "Rest", "MashStep", "D"), step("out", "Mash out", "HeatStep", "A")]})
        self.assertIn("record its actual temperature",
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
                self.assertEqual([item["readings"][0]["sample_usual"] for item in answer["reminders"]], [usual, usual])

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
            return [item["readings"][0]["target"] for item in self.readings()["reminders"]]

        self.raw["basic"]["brewing_reference"] = {"mash_ph_target": 5.4}
        self.assertEqual(targets(), [None, None])
        day_id = self.start()
        self.assertEqual(targets(), [5.4, 5.4])
        # CraftBeerPi now has the recipe with another target, so it's another recipe: the log keeps the one it confirmed.
        self.raw["basic"]["brewing_reference"] = {"mash_ph_target": 5.2}
        self.assertEqual(targets(), [5.4, 5.4])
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

    def test_target_is_the_recipe_files_mash_ph_before_craftbeerpis_target(self):
        upload = Path(self.temp.name) / "upload" / "beer.xml"
        upload.parent.mkdir()
        self.service.summaries = SummaryManager(self.store, Path(self.temp.name) / "archives", recipe_file=upload)

        def targets():
            return [item["readings"][0]["target"] for item in self.readings()["reminders"]]

        # The file's mash pH, else CraftBeerPi's recipe's target, else none; a file pH out of reach doesn't count.
        for file_ph, reference, target in (("5.2", None, 5.2), (None, 5.4, 5.4), ("5.2", 5.4, 5.2), (None, None, None),
                                           ("15", 5.4, 5.4)):
            with self.subTest(file_ph=file_ph, reference=reference):
                mash = "" if file_ph is None else f"<MASH><PH>{file_ph}</PH></MASH>"
                upload.write_text(f"<RECIPES><RECIPE><NAME>Pale ale</NAME>{mash}</RECIPE></RECIPES>", encoding="utf-8")
                self.raw["basic"].pop("brewing_reference", None)
                if reference is not None:
                    self.raw["basic"]["brewing_reference"] = {"mash_ph_target": reference}
                # With no open log there's no brew to aim for.
                self.assertEqual(targets(), [None, None])
                day_id = self.start()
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
             "The recipe has ambiguous actual mash step vessels. Choose the actual vessel."),
            ("no Mash Tun", [{}], VESSELS[::2], None, "No unique Mash Tun is identified. Choose the actual vessel."),
            ("two Mash Tuns", [{}], [*VESSELS, {"id": "mash-two", "name": " mash  TUN "}], None,
             "More than one configured vessel matches Mash Tun. Choose the actual vessel."),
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
            ({**good, "title": "BrewScribe: Check first runnings"}, "BrewScribe takes no readings for that reminder"),
            ({**good, "kind": "gravity"}, "BrewScribe saves only pH for that reminder"),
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
            "The recipe has ambiguous actual mash step vessels. Choose the actual vessel. This reading wasn't saved: "
            "record it on BrewScribe's page.")))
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
        problem = ("BrewScribe can't read CraftBeerPi's kettles and recipe just now, so it can't tell which vessel to "
                   "save the reading against.")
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


if __name__ == "__main__":
    unittest.main()
