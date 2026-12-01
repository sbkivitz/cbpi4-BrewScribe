import copy
import json
import sqlite3
import tempfile
import threading
import time
import unittest
import zipfile
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from cbpi4_BrewScribe.__main__ import DevelopmentServer
from cbpi4_BrewScribe.recipes import checkpoint, recipe_definition, recipe_state, step_phase
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "brewday.sqlite3"
        self.store = BrewDayStore(self.path)
        self.raw = {
            "basic": {"name": "Practice recipe"},
            "steps": [
                {"id": "boil", "name": "Boil", "type": "BoilStep", "status": "I",
                 "props": {"Kettle": "boil-vessel", "Timer": "60", "_elapsed_seconds": 0}},
                {"id": "cool", "name": "Cool down", "type": "NotificationStep", "status": "I", "props": {}},
            ],
        }
        self.service = BrewDayService(self.store, recipe=lambda: copy.deepcopy(self.raw))
        self.day = self.store.start_day()
        self.target = f"/api/days/{self.day.day_id}"

    def observe(self):
        return self.service.handle("GET", "/api/recipe")[1]

    def test_shared_phase_aliases_and_types_do_not_guess_flow_from_heat_or_temperature(self):
        cases = json.loads(Path(__file__).with_name("recipe_phase_cases.json").read_text(encoding="utf-8"))
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(step_phase(case), case["phase"])

    def test_imported_sparge_checkpoint_opens_sparge_water_then_the_runnings_not_early_mash(self):
        steps = [
            {"id": "rest", "name": "Rest", "type": "MashStep", "status": "D", "props": {}},
            {"id": "sparge", "name": "Sparge", "type": "MashStep", "status": "A", "props": {"Kettle": "mash", "Temp": 168}},
            {"id": "boil", "name": "Boil", "type": "BoilStep", "status": "I", "props": {"Kettle": "bk"}},
        ]
        prompt = checkpoint(str(uuid4()), "Imported", steps[1], recipe_steps=steps, previous_status="I")
        # The HLT is read before the sparge pump starts, so the running sparge opens Sparge water; the runnings follow.
        self.assertEqual(prompt["measurement_stage"], "sparge_water")
        self.assertEqual(prompt["followup_stages"], ["sparge_water", "first_runnings", "last_runnings"])
        self.assertIn("read the HLT's level before the sparge starts and again when it ends", prompt["message"])
        self.assertIn("not proof of flow", prompt["message"])
        steps[1]["status"] = "D"
        done = checkpoint(str(uuid4()), "Imported", steps[1], recipe_steps=steps)
        self.assertEqual(done["measurement_stage"], "last_runnings")
        self.assertEqual(done["followup_stages"], ["first_runnings", "last_runnings"])
        self.assertNotIn("HLT's level", done["message"])
        steps[1].update(name="Mash-Out", status="A")
        self.assertEqual(checkpoint(str(uuid4()), "Imported", steps[1], recipe_steps=steps)["measurement_stage"],
                         "mash_end")

    def step_events(self):
        return [entry for entry in self.store.entries(self.day.day_id) if entry.kind == "step"]

    def test_existing_recipe_is_snapshotted_without_inventing_earlier_steps_or_readings(self):
        self.observe()
        self.assertEqual(len(self.step_events()), 1)
        self.assertEqual(self.step_events()[0].data["event"], "recipe_observed")
        self.assertNotIn("_elapsed_seconds", self.step_events()[0].data["recipe"]["steps"][0]["props"])
        self.assertEqual(self.store.recipe_prompts(self.day.day_id), [])
        self.assertFalse(any(entry.kind in {"volume", "gravity", "addition"} for entry in self.store.entries(self.day.day_id)))

    def test_a_recipe_from_the_recipe_book_names_its_own_file_without_becoming_another_recipe(self):
        before = self.observe()["recipe"]
        self.assertEqual(set(before), {"name", "steps"})
        entries = self.store.entries(self.day.day_id)
        # As LOAD from CraftBeerPi's Recipe Book leaves the brew steps' basic data
        own = {"source_xml": "recipes/Practice_recipe-1.xml", "source_xml_recipe": "Practice recipe"}
        self.raw["basic"].update(own)
        after = self.observe()["recipe"]
        self.assertEqual(after, {**before, **own})
        # The same recipe: a log that sees them appear records nothing new and asks nothing again
        self.assertEqual(recipe_definition(after), recipe_definition(before))
        self.assertEqual(self.store.entries(self.day.day_id), entries)
        # A brew's entries say which file its recipe came from
        self.store.finish_day(self.day.day_id)
        day = self.store.start_day()
        self.observe()
        self.assertEqual([entry.data["recipe"] for entry in self.store.entries(day.day_id)
                          if entry.data.get("event") == "recipe_observed"], [after])
        # Paths CraftBeerPi never writes, and either field without the other, are left out
        for odd in ({"source_xml": "../step_data.json"}, {"source_xml": "/etc/passwd"},
                    {"source_xml": "C:\\recipes\\a.xml"}, {"source_xml": "recipes/../a.xml"},
                    {"source_xml": "recipes/sub/a.xml"}, {"source_xml": "recipes/a.xml\n"},
                    {"source_xml": "recipes/a b.xml"}, {"source_xml": "recipes/.xml"}, {"source_xml": "recipes/a.yaml"},
                    {"source_xml": None}, {"source_xml_recipe": None}, {"source_xml_recipe": 7}):
            with self.subTest(odd=odd):
                self.assertEqual(recipe_state({**self.raw, "basic": {"name": "Practice recipe", **own, **odd}}), before)
        for key, value in own.items():
            with self.subTest(only=key):
                self.assertEqual(recipe_state({**self.raw, "basic": {"name": "Practice recipe", key: value}}), before)

    def test_active_done_stop_error_and_reset_are_durable_observations(self):
        self.observe()
        for state in ("A", "S", "A", "E", "D", "I"):
            self.raw["steps"][0]["status"] = state
            self.observe()
        transitions = [entry for entry in self.step_events() if entry.data["event"] == "step_state_observed"]
        self.assertEqual([entry.data["step"]["status"] for entry in transitions], ["A", "S", "A", "E", "D", "I"])
        self.assertEqual(len(self.store.recipe_prompts(self.day.day_id)), 5)
        self.assertTrue(all(entry.timing["source_clock_trusted"] for entry in transitions))
        self.assertEqual(self.store.open_day().status, "active")

    def test_timer_updates_polling_and_restart_do_not_duplicate_events_or_reminders(self):
        self.raw["steps"][0]["status"] = "A"
        self.observe()
        events = self.step_events()
        self.raw["steps"][0]["props"]["_elapsed_seconds"] = 120
        self.observe()
        reopened = BrewDayService(BrewDayStore(self.path), recipe=lambda: self.raw)
        reopened.observe_recipe()
        self.assertEqual(self.step_events(), events)
        self.assertEqual(len(self.store.recipe_prompts(self.day.day_id)), 1)

    def test_repeated_activation_replaces_only_unanswered_same_recipe_step_stage_phase(self):
        self.raw["steps"][0]["type"] = "MashStep"
        self.raw["steps"][0]["status"] = "A"
        self.observe()
        original_entries = self.store.entries(self.day.day_id)
        first = self.store.recipe_prompts(self.day.day_id)[0]
        for status in ("I", "A"):
            self.raw["steps"][0]["status"] = status
            self.observe()
        prompts = self.store.recipe_prompts(self.day.day_id)
        self.assertEqual(len(prompts), 2)
        self.assertEqual(prompts[0]["superseded_by"], prompts[1]["prompt_id"])
        self.assertEqual(prompts[0]["status"], "pending")
        self.assertEqual(prompts[0]["recorded_entries"], [])
        self.assertNotIn("superseded_by", prompts[1])
        self.assertEqual(self.store.entries(self.day.day_id)[:len(original_entries)], original_entries)
        latest_id = prompts[1]["prompt_id"]
        self.service.handle("POST", self.target + "/entries", {"entries": [{
            "entry_id": str(uuid4()), "kind": "ph", "occurred_at": "2026-10-30T23:00:00Z",
            "source_id": "private", "data": {"vessel": "Mash", "value": 5.41,
                "recipe_prompt_id": latest_id, "measurement_stage": "mash_start"},
        }]})
        for status in ("I", "A"):
            self.raw["steps"][0]["status"] = status
            self.observe()
        prompts = self.store.recipe_prompts(self.day.day_id)
        self.assertEqual(len(prompts[1]["recorded_entries"]), 1)
        self.assertNotIn("superseded_by", prompts[1])
        self.assertEqual(prompts[2]["recorded_entries"], [])
        self.raw["steps"][0]["status"] = "D"
        self.observe()
        self.assertEqual(self.store.recipe_prompts(self.day.day_id)[-1]["measurement_stage"], "mash_end")
        self.assertNotIn("superseded_by", self.store.recipe_prompts(self.day.day_id)[2])
        _, _ = self.service.handle("POST", self.target + "/finish", {})
        _, download = self.service.handle("GET", self.target + "/summary/download")
        with zipfile.ZipFile(download.path) as bundle:
            summary = json.loads(bundle.read("summary.json"))
        self.assertTrue(any("2 recipe checkpoints remain unconfirmed" in w for w in summary["warnings"]))
        self.assertEqual(summary["recipe_prompts"][0]["prompt_id"], first["prompt_id"])
        self.assertEqual(BrewDayStore(self.path).recipe_prompts(self.day.day_id), summary["recipe_prompts"])

    def test_replacement_does_not_cross_recipe_snapshot_or_dismissed_reminders(self):
        self.raw["steps"][0]["status"] = "A"
        self.observe()
        first = self.store.recipe_prompts(self.day.day_id)[0]
        self.store.dismiss_recipe_prompt(self.day.day_id, first["prompt_id"])
        for status in ("I", "A"):
            self.raw["steps"][0]["status"] = status
            self.observe()
        second = self.store.recipe_prompts(self.day.day_id)[1]
        self.raw["basic"]["name"] = "Different recipe with same step ids"
        self.observe()
        prompts = self.store.recipe_prompts(self.day.day_id)
        self.assertEqual(len(prompts), 3)
        self.assertEqual(prompts[0]["status"], "dismissed")
        self.assertTrue(all("superseded_by" not in p for p in prompts))
        self.assertEqual(prompts[1]["prompt_id"], second["prompt_id"])

    def test_short_step_can_be_observed_done_without_fabricating_a_start_time(self):
        self.observe()
        self.raw["steps"][0]["status"] = "D"
        self.observe()
        transition = self.step_events()[-1]
        self.assertEqual(transition.data["previous_status"], "I")
        self.assertEqual(transition.data["step"]["status"], "D")
        self.assertIn("intermediate", transition.data["timing_note"])

    def test_recipe_completion_prompts_but_does_not_close_or_control_the_brew(self):
        self.observe()
        for step in self.raw["steps"]:
            step["status"] = "D"
        self.observe()
        prompts = self.store.recipe_prompts(self.day.day_id)
        self.assertEqual(len(prompts), 3)
        self.assertEqual(prompts[-1]["actions"], ["close"])
        self.assertEqual(self.store.open_day().day_id, self.day.day_id)
        self.observe()
        self.assertEqual(len(self.store.recipe_prompts(self.day.day_id)), 3)

    def test_first_observation_of_an_already_finished_recipe_does_not_prompt_fake_completion(self):
        for step in self.raw["steps"]:
            step["status"] = "D"
        self.observe()
        self.assertEqual(self.store.recipe_prompts(self.day.day_id), [])

    def test_heat_completion_keeps_the_original_strike_reminder_and_transition(self):
        self.raw["steps"] = [
            {"id": "heat", "name": "Heat", "type": "HeatStep", "status": "A", "props": {"Kettle": "hlt"}},
            {"id": "mash", "name": "Mash", "type": "MashStep", "status": "I", "props": {"Kettle": "mash"}},
        ]
        self.observe()
        original = self.store.recipe_prompts(self.day.day_id)[0]
        self.service.handle("POST", self.target + "/entries", {"entries": [{
            "entry_id": str(uuid4()), "kind": "volume", "occurred_at": "2026-10-30T23:00:00Z",
            "source_id": "private", "data": {"vessel": "HLT", "vessel_id": "hlt", "unit": "l", "value": 30,
                "measurement_stage": "strike_water", "recipe_prompt_id": original["prompt_id"]},
        }]})
        before = self.store.entries(self.day.day_id)
        self.raw["steps"][0]["status"] = "D"
        self.raw["steps"][1]["status"] = "A"
        self.observe()
        prompts = self.store.recipe_prompts(self.day.day_id)
        strike = [p for p in prompts if p.get("measurement_stage") == "strike_water"]
        self.assertEqual(len(strike), 1)
        self.assertEqual(strike[0]["prompt_id"], original["prompt_id"])
        self.assertEqual(len(strike[0]["recorded_entries"]), 1)
        self.assertEqual(self.store.entries(self.day.day_id)[:len(before)], before)
        self.assertTrue(any(e.data.get("step", {}).get("id") == "heat" and e.data["step"]["status"] == "D"
                            for e in self.step_events()))
        self.assertTrue(any(p.get("measurement_stage") == "mash_start" for p in prompts))

    def test_heat_done_without_an_observed_start_still_offers_a_strike_reminder(self):
        self.raw["steps"][0]["type"] = "HeatStep"
        self.raw["steps"][1]["type"] = "MashStep"
        self.observe()
        self.raw["steps"][0]["status"] = "D"
        self.observe()
        self.assertEqual(self.store.recipe_prompts(self.day.day_id)[0]["measurement_stage"], "strike_water")

    def test_brewstart_heating_the_hlt_is_hlt_water_prep(self):
        self.raw["steps"] = [
            {"id": "start", "name": "BrewStart", "type": "BrewStart", "status": "A", "props": {}},
            {"id": "in", "name": "MashIn", "type": "MashInStep", "status": "I", "props": {"Kettle": "mash"}},
            {"id": "mash", "name": "Mash", "type": "MashStep", "status": "I", "props": {"Kettle": "mash"}},
        ]
        self.observe()
        self.assertEqual(self.store.recipe_prompts(self.day.day_id)[0]["measurement_stage"], "strike_water")

    def test_a_setting_changed_while_a_step_runs_is_recorded_without_asking_anything_again(self):
        self.raw["steps"] = [
            {"id": "start", "name": "BrewStart", "type": "BrewStart", "status": "A",
             "props": {"Ready_Temp": 165, "StartTime": "11:00"}},
            {"id": "mash", "name": "Mash", "type": "MashStep", "status": "I", "props": {"Kettle": "mash"}},
        ]
        self.observe()
        events = self.step_events()
        # As Brew Day's strike box and BrewStart's start time change them while BrewStart heats the HLT
        self.raw["steps"][0]["props"].update(Ready_Temp=167.5, StartTime="10:45")
        self.observe()
        added = self.step_events()[len(events):]
        self.assertEqual([(entry.data["event"], entry.data.get("settings_changed")) for entry in added],
                         [("recipe_observed", True)])
        self.assertEqual(added[0].data["recipe"]["steps"][0]["props"]["Ready_Temp"], 167.5)
        # The strike water asked as it heated isn't asked again when it's done
        self.raw["steps"][0]["status"] = "D"
        self.observe()
        asked = [(prompt["step_id"], prompt["phase"]) for prompt in self.store.recipe_prompts(self.day.day_id)]
        self.assertEqual(asked, [("start", "A")])
        self.assertEqual(self.step_events()[-1].data["previous_status"], "A")
        # A reset and START ask again, in place of the unanswered question from before the setting changed
        for status in ("I", "A"):
            self.raw["steps"][0]["status"] = status
            self.observe()
        prompts = self.store.recipe_prompts(self.day.day_id)
        self.assertEqual(len(prompts), 2)
        self.assertEqual(prompts[0]["superseded_by"], prompts[1]["prompt_id"])

    def test_reset_heat_cycle_does_not_borrow_an_earlier_active_reminder(self):
        self.raw["steps"][0]["type"] = "HeatStep"
        self.raw["steps"][1]["type"] = "MashStep"
        self.observe()
        for status in ("A", "D", "I", "D"):
            self.raw["steps"][0]["status"] = status
            self.observe()
        prompts = self.store.recipe_prompts(self.day.day_id)
        strike = [prompt for prompt in prompts if prompt.get("measurement_stage") == "strike_water"]
        self.assertEqual([prompt["phase"] for prompt in strike], ["A", "D"])
        self.assertTrue(all(not prompt["recorded_entries"] for prompt in strike))

    def test_recipe_finish_notice_is_not_counted_as_a_missing_measurement(self):
        self.raw["steps"] = [{"id": "finish", "name": "Finish", "type": "NotificationStep", "status": "I", "props": {}}]
        self.observe()
        self.raw["steps"][0]["status"] = "D"
        self.observe()
        prompt = self.store.recipe_prompts(self.day.day_id)[0]
        self.service.handle("POST", self.target + "/entries", {"entries": [{
            "entry_id": str(uuid4()), "kind": "note", "occurred_at": "2026-10-30T23:00:00Z",
            "source_id": "private", "data": {"text": "Actual final check", "recipe_prompt_id": prompt["prompt_id"]},
        }]})
        _, closed = self.service.handle("POST", self.target + "/finish", {})
        _, download = self.service.handle("GET", self.target + "/summary/download")
        with zipfile.ZipFile(download.path) as bundle:
            summary = json.loads(bundle.read("summary.json"))
        self.assertFalse(any("unconfirmed" in warning for warning in summary["warnings"]))
        completion = [p for p in summary["recipe_prompts"] if p["kind"] == "recipe_complete"]
        self.assertEqual(len(completion), 1)
        self.assertEqual(completion[0]["status"], "pending")
        self.assertEqual(closed["day"]["status"], "finished")

    def test_existing_mash_step_gets_distinct_early_and_end_ph_guidance(self):
        self.raw["steps"][0]["type"] = "MashStep"
        self.observe()
        self.raw["steps"][0]["status"] = "A"
        self.observe()
        early = self.store.recipe_prompts(self.day.day_id)[0]
        self.assertEqual(early["measurement_stage"], "mash_start")
        self.assertNotIn("followup_stages", early)
        self.assertIn("15 minutes after the grain and water were mixed", early["message"])
        self.assertIn("not a timed alarm", early["message"])
        self.assertIn("68-77 F", early["message"])
        self.assertIn("ph", early["actions"])
        self.raw["steps"][0]["status"] = "D"
        self.observe()
        end = self.store.recipe_prompts(self.day.day_id)[-1]
        self.assertEqual(end["measurement_stage"], "mash_end")
        self.assertEqual(end["phase"], "D")
        self.assertNotEqual(early["prompt_id"], end["prompt_id"])
        self.assertIn("before mash-out or transfer", end["message"])
        self.assertIn("add its sampling time in Notes", end["message"])
        self.assertIn("timestamp remains the time you press Save", end["message"])
        self.assertNotIn("Record the actual sampling time if", end["message"])
        self.assertEqual(end["followup_stages"], ["first_runnings", "last_runnings"])
        self.assertIn("while collection is still in progress", end["message"])
        self.assertFalse(any(entry.kind == "ph" for entry in self.store.entries(self.day.day_id)))

    def test_multiple_mash_rests_only_label_the_first_start_and_final_completion(self):
        self.raw["steps"] = [
            {"id": identity, "name": identity, "type": "MashStep", "status": "I", "props": {"Kettle": "mash"}}
            for identity in ("first", "middle", "last")
        ]
        self.observe()
        for step in self.raw["steps"]:
            for status in ("A", "D"):
                step["status"] = status
                self.observe()
        stages = [
            prompt["measurement_stage"] for prompt in self.store.recipe_prompts(self.day.day_id)
            if "measurement_stage" in prompt
        ]
        self.assertEqual(stages, ["mash_start", "mash_end"])
        self.assertEqual(
            sum("followup_stages" in prompt for prompt in self.store.recipe_prompts(self.day.day_id)), 1
        )

    def test_runnings_followups_survive_restart_and_preserve_distinct_late_readings(self):
        self.raw["steps"][0]["type"] = "MashStep"
        self.observe()
        self.raw["steps"][0]["status"] = "D"
        self.observe()
        prompt = self.store.recipe_prompts(self.day.day_id)[0]
        self.assertEqual(prompt["followup_stages"], ["first_runnings", "last_runnings"])
        reopened = BrewDayStore(self.path)
        self.assertEqual(reopened.recipe_prompts(self.day.day_id), [prompt])
        BrewDayService(reopened, recipe=lambda: self.raw).observe_recipe()
        self.assertEqual(reopened.recipe_prompts(self.day.day_id), [prompt])
        self.service.summaries.finish_day(self.day.day_id, "manual")
        entries = [{
            "entry_id": str(uuid4()), "kind": "ph", "occurred_at": "2026-10-29T21:00:00Z",
            "source_id": "offline-browser", "data": {
                "vessel": "Boil Kettle", "vessel_id": "receiving-kettle",
                "value": value, "temperature": 20, "temperature_unit": "c",
                "measurement_stage": stage, "recipe_prompt_id": prompt["prompt_id"],
            },
        } for stage, value in (("first_runnings", 5.4), ("last_runnings", 5.9))]
        self.service.handle("POST", self.target + "/entries", {"entries": entries})
        self.service.handle("POST", self.target + "/entries", {"entries": entries})
        self.assertEqual(
            [entry.data for entry in reopened.entries(self.day.day_id) if entry.kind == "ph"],
            [entry["data"] for entry in entries],
        )
        self.assertEqual(reopened.get_day(self.day.day_id).status, "finished")

    def test_pause_error_and_resume_do_not_claim_end_of_mash_or_repeat_early_label(self):
        self.raw["steps"][0]["type"] = "MashStep"
        self.observe()
        for status in ("A", "S", "A", "E", "A"):
            self.raw["steps"][0]["status"] = status
            self.observe()
        stages = [
            prompt["measurement_stage"] for prompt in self.store.recipe_prompts(self.day.day_id)
            if "measurement_stage" in prompt
        ]
        self.assertEqual(stages, ["mash_start"])

    def test_last_rest_done_is_not_whole_mash_done_if_another_rest_is_not_done(self):
        self.raw["steps"] = [
            {"id": identity, "name": identity, "type": "MashStep", "status": "I", "props": {}}
            for identity in ("first", "last")
        ]
        self.observe()
        self.raw["steps"][-1]["status"] = "D"
        self.observe()
        self.assertTrue(self.store.recipe_prompts(self.day.day_id))
        self.assertFalse(any(
            prompt.get("measurement_stage") == "mash_end"
            for prompt in self.store.recipe_prompts(self.day.day_id)
        ))

    def test_custom_step_names_do_not_guess_mash_semantics(self):
        self.raw["steps"][0].update(type="CustomMashStep", name="Mash rest")
        self.observe()
        for status in ("A", "D"):
            self.raw["steps"][0]["status"] = status
            self.observe()
        self.assertTrue(self.store.recipe_prompts(self.day.day_id))
        self.assertTrue(all(
            "measurement_stage" not in prompt for prompt in self.store.recipe_prompts(self.day.day_id)
        ))

    def test_no_open_log_means_no_automatic_start_and_no_activity_added_to_a_closed_day(self):
        self.store.finish_day(self.day.day_id)
        before = self.store.entries(self.day.day_id)
        self.raw["steps"][0]["status"] = "A"
        self.assertIsNone(self.observe()["recording_day_id"])
        self.assertEqual(self.store.entries(self.day.day_id), before)
        self.assertIsNone(self.store.open_day())

    def test_checkpoint_dismissals_are_shared_retry_safe_and_do_not_create_readings(self):
        self.raw["steps"][0]["status"] = "A"
        self.observe()
        prompt = self.store.recipe_prompts(self.day.day_id)[0]
        body = {"prompt_id": prompt["prompt_id"]}
        _, first = self.service.handle("POST", self.target + "/prompts", body)
        _, replay = self.service.handle("POST", self.target + "/prompts", body)
        self.assertEqual(first, replay)
        self.assertEqual(self.store.recipe_prompts(self.day.day_id)[0]["status"], "dismissed")
        self.assertEqual(sum(event.data.get("event") == "checkpoint_dismissal_received" for event in self.step_events()), 1)
        entry = {
            "entry_id": str(uuid4()), "kind": "note", "occurred_at": "2026-10-29T21:00:00Z",
            "source_id": "offline-device", "data": {"text": "Late reading context", "recipe_prompt_id": prompt["prompt_id"]},
        }
        self.store.finish_day(self.day.day_id)
        self.service.handle("POST", self.target + "/entries", {"entries": [entry]})
        self.assertEqual(self.store.entries(self.day.day_id)[-1].data, entry["data"])
        entry["entry_id"] = str(uuid4())
        entry["data"]["recipe_prompt_id"] = str(uuid4())
        with self.assertRaises(APIError) as caught:
            self.service.handle("POST", self.target + "/entries", {"entries": [entry]})
        self.assertEqual(caught.exception.status, 400)

    def test_recipe_events_checkpoints_and_baseline_commit_together(self):
        self.raw["steps"][0]["status"] = "A"
        with patch("cbpi4_BrewScribe.store.checkpoint", side_effect=OSError("interrupted write")):
            with self.assertLogs("cbpi4_BrewScribe.service", level="ERROR"):
                with self.assertRaises(APIError):
                    self.observe()
        self.assertEqual(self.step_events(), [])
        self.assertEqual(self.store.recipe_prompts(self.day.day_id), [])
        self.observe()
        self.assertEqual(len(self.step_events()), 2)
        self.assertEqual(len(self.store.recipe_prompts(self.day.day_id)), 1)

    def test_concurrent_observers_do_not_duplicate_the_same_step(self):
        self.raw["steps"][0]["status"] = "A"
        snapshot = recipe_state(self.raw)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: self.store.observe_recipe(snapshot), range(4)))
        self.assertEqual(len(self.step_events()), 2)
        self.assertEqual(len(self.store.recipe_prompts(self.day.day_id)), 1)

    def test_summary_includes_outstanding_checkpoints_and_dismissal_changes_the_zip_revision(self):
        self.raw["steps"][0]["status"] = "A"
        self.observe()
        self.service.summaries.finish_day(self.day.day_id, "manual")
        first = self.service.summaries.download(self.day.day_id)
        with zipfile.ZipFile(first.path) as archive:
            summary = json.loads(archive.read("summary.json"))
        self.assertEqual(len(summary["recipe_prompts"]), 1)
        self.assertTrue(any("recipe checkpoint" in warning and "unconfirmed" in warning
                            for warning in summary["warnings"]))
        self.store.dismiss_recipe_prompt(self.day.day_id, summary["recipe_prompts"][0]["prompt_id"])
        second = self.service.summaries.download(self.day.day_id)
        self.assertNotEqual(first.path, second.path)
        with zipfile.ZipFile(second.path) as archive:
            summary = json.loads(archive.read("summary.json"))
        self.assertFalse(any("recipe checkpoint" in warning and "unconfirmed" in warning
                             for warning in summary["warnings"]))

    def test_version_three_database_migrates_without_changing_existing_entries(self):
        before = self.store.entries(self.day.day_id)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE recipe_prompts")
            db.execute("DROP TABLE recipe_tracking")
            db.execute("DROP TABLE kept_levels")
            db.execute("PRAGMA user_version=3")
        migrated = BrewDayStore(self.path)
        self.assertEqual(migrated.entries(self.day.day_id), before)
        self.assertEqual(migrated.recipe_prompts(self.day.day_id), [])

    def test_invalid_recipe_does_not_replace_the_last_durable_observation(self):
        self.observe()
        before = self.step_events()
        for change in (
            lambda value: value["steps"][0].update(status="unknown"),
            lambda value: value["steps"].append(value["steps"][0]),
            lambda value: value["steps"][0]["props"].update(Temp=float("nan")),
        ):
            raw = copy.deepcopy(self.raw)
            change(raw)
            with self.assertRaises(ValueError):
                recipe_state(raw)
        self.assertEqual(self.step_events(), before)

    def test_standalone_recorder_runs_without_any_browser_requests(self):
        server = DevelopmentServer(0, self.store, recipe=lambda: copy.deepcopy(self.raw))
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not self.step_events() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(self.step_events()[0].data["event"], "recipe_observed")
            self.raw["steps"][0]["status"] = "A"
            deadline = time.monotonic() + 5
            while not self.store.recipe_prompts(self.day.day_id) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(len(self.store.recipe_prompts(self.day.day_id)), 1)
        finally:
            server.shutdown()
            thread.join(timeout=10)
            server.server_close()
            self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
